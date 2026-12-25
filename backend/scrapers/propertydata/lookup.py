"""
Property valuation from PropertyData: one /property call per address
(20 credits; 1 when the address is ambiguous; 0 when cached).

Uses PropertyData's own estimate, which blends the last sale price indexed to today
with floor area x local £/sqft. It deliberately does NOT call /valuation-sale: that
endpoint values on floor area alone and needs details we don't hold (bathrooms,
finish, parking). On 15 Coatham Vale, TS16 0RA it gave £180k against £250k from
both /property and Rightmove.

When PropertyData has no estimate (no recorded sale and no EPC floor area), the
result also carries `nearby_sales`: recent sold prices of nearby properties of the
same type (/sold-prices, 1 credit). That is local evidence, not a valuation.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Optional

from .client import PropertyDataClient, PropertyDataError
from .models import NearbySales, PropertyValuation

logger = logging.getLogger(__name__)

_POSTCODE_RE = re.compile(r"\b([A-Z]{1,2}\d[A-Z\d]?)\s*(\d[A-Z]{2})\b", re.I)

_FRIENDLY_ERRORS = {
    "not_configured": "PropertyData is not set up: add PROPERTYDATA_API_KEY to backend/.env",
    "X03": "PropertyData rejected the API key: check PROPERTYDATA_API_KEY in backend/.env",
    "X04": "PropertyData monthly credit limit reached: top up or wait for the next month",
    "X05": "The PropertyData account is cancelled",
    "X07": "PropertyData does not recognise that postcode",
    "X13": "PropertyData free-trial credit limit reached",
    "4601": "The address matches several properties: pick the right one below",
}


def _money(v) -> str:
    return f"£{v:,}" if isinstance(v, (int, float)) else ""


def _uk_date(iso: str) -> str:
    try:
        return datetime.strptime(iso[:10], "%Y-%m-%d").strftime("%d %b %Y")
    except (TypeError, ValueError):
        return iso or ""


def extract_postcode(text: str) -> str:
    m = _POSTCODE_RE.search(text or "")
    return f"{m.group(1).upper()} {m.group(2).upper()}" if m else ""


def full_address(address: str, postcode: str = "") -> str:
    """PropertyData wants the full address ending with the postcode."""
    address = (address or "").strip().rstrip(",")
    postcode = (postcode or "").strip().upper()
    if postcode and postcode.replace(" ", "") not in address.upper().replace(" ", ""):
        return f"{address}, {postcode}" if address else postcode
    return address


def _found(section) -> bool:
    return isinstance(section, dict) and section.get("data_status") == "found"


def value_property(address: str = "", postcode: str = "", uprn: str = "",
                   client: Optional[PropertyDataClient] = None) -> PropertyValuation:
    client = client or PropertyDataClient()
    query = full_address(address, postcode)
    result = PropertyValuation(scraped_at=datetime.now(timezone.utc).isoformat(),
                               query_address=query or uprn, postcode=extract_postcode(query))

    if not query and not uprn:
        result.error = "Give an address (ending with the postcode) or a UPRN"
        result.error_code = "missing_input"
        return result

    params = {"uprn": uprn} if uprn else {"address": query}
    try:
        body = client.get("property", params)
    except PropertyDataError as e:
        result.error = _FRIENDLY_ERRORS.get(e.code, e.message)
        result.error_code = e.code or None
        result.candidates = [
            {"uprn": str(c.get("uprn", "")), "address": c.get("address", "")}
            for c in (e.payload.get("candidates") or []) if isinstance(c, dict)
        ]
        # PropertyData charges 1 credit for 404 answers (no data / ambiguous), nothing for other errors
        # RR4: never the address, postcode or UPRN.
        logger.info("PropertyData /property failed (%s): %s %s (credits: %d)",
                    "uprn" if uprn and not query else "address", e.code, e.message[:200],
                    1 if e.http_status == 404 else 0)
        return result

    logger.info("PropertyData /property (%s): credits %s",  # RR4: never the address
                "uprn" if uprn and not query else "address",
                0 if body.get("_cached") else body.get("api_calls_cost", 20))
    _fill(result, body)
    if result.error_code == "no_estimate" and result.postcode:
        result.nearby_sales = nearby_sales(client, result.postcode, _sold_type(body.get("data") or {}))
    return result


# AddressBase classification codes -> PropertyData /sold-prices `type` filter
_TYPE_BY_CODE = {"RD02": "detached_house", "RD03": "semi-detached_house",
                 "RD04": "terraced_house", "RD06": "flat"}
_TYPE_LABELS = {"detached_house": "Detached houses", "semi-detached_house": "Semi-detached houses",
                "terraced_house": "Terraced houses", "flat": "Flats"}


def _sold_type(data: dict) -> str:
    """The property's type as a /sold-prices filter, or "" when unknown."""
    identity = data.get("identity") or {}
    code = (identity.get("classification_code") or "").upper()
    if code in _TYPE_BY_CODE:
        return _TYPE_BY_CODE[code]
    text = f"{identity.get('classification') or ''} {(data.get('building') or {}).get('property_type') or ''}".lower()
    for word, kind in (("semi", "semi-detached_house"), ("terrace", "terraced_house"),
                       ("detached", "detached_house"), ("flat", "flat"), ("maisonette", "flat")):
        if word in text:
            return kind
    return ""


def nearby_sales(client: PropertyDataClient, postcode: str, property_type: str = "") -> Optional[NearbySales]:
    """Recent sold prices of nearby properties of the same type (1 credit). None if unavailable."""
    params = {"postcode": postcode}
    if property_type:
        params["type"] = property_type
    try:
        body = client.get("sold-prices", params)
    except PropertyDataError as e:
        logger.info("PropertyData /sold-prices failed (%s): %s %s",  # RR4: never the postcode
                    property_type or "all", e.code, e.message[:200])
        return None

    data = body.get("data") or {}
    low, high = (list(data.get("80pc_range") or []) + [None, None])[:2]
    average = data.get("average")
    sales = sorted(data.get("raw_data") or [], key=lambda s: s.get("date") or "", reverse=True)
    return NearbySales(
        property_type=property_type,
        label=_TYPE_LABELS.get(property_type, "All property types"),
        postcode=body.get("postcode") or postcode,
        sales_analysed=data.get("points_analysed"),
        date_earliest=_uk_date(data.get("date_earliest") or ""),
        date_latest=_uk_date(data.get("date_latest") or ""),
        average=_money(average),
        average_value=average,
        range=f"{_money(low)} - {_money(high)}" if low is not None and high is not None else "",
        range_low=low,
        range_high=high,
        sales=[{"date": _uk_date(s.get("date", "")), "address": s.get("address", ""),
                "price": _money(s.get("price")), "price_value": s.get("price"),
                "bedrooms": s.get("bedrooms"), "tenure": (s.get("tenure") or "").capitalize()}
               for s in sales],
    )


def _fill(result: PropertyValuation, body: dict) -> None:
    data = body.get("data") or {}
    result.scraped_at = body.get("_retrieved_at") or result.scraped_at
    result.uprn = str(body.get("uprn") or "")

    identity = data.get("identity") or {}
    if _found(identity):
        result.matched_address = identity.get("address") or ""
        result.postcode = (identity.get("address_parts") or {}).get("postcode") or result.postcode

    sales = data.get("sales") or {}
    if _found(sales):
        txs = sorted(sales.get("transactions") or [], key=lambda t: t.get("date") or "", reverse=True)
        result.sale_history = [
            {"date": _uk_date(t.get("date", "")), "price": _money(t.get("price")), "price_value": t.get("price")}
            for t in txs
        ]
        if txs:
            result.last_sold = _uk_date(txs[0].get("date", ""))
            result.last_sold_price = txs[0].get("price")

    estimate = data.get("estimate") or {}
    if _found(estimate) and isinstance(estimate.get("estimate"), (int, float)):
        value = int(estimate["estimate"])
        result.estimate_value = value
        result.estimate = _money(value)
        result.confidence = estimate.get("confidence") or ""
        if result.last_sold_price:
            change = value - result.last_sold_price
            result.change_since_last_sold = f"{'+' if change >= 0 else '-'}£{abs(change):,}"
            result.change_since_last_sold_pct = f"{change / result.last_sold_price * 100:+.1f}%"
    else:
        result.error = _no_estimate_reason(data)
        result.error_code = "no_estimate"


def _no_estimate_reason(data: dict) -> str:
    """Why PropertyData could not value the property, in plain English."""
    status = (data.get("estimate") or {}).get("data_status", "missing")
    if status == "not_covered":
        return "PropertyData does not cover this area (e.g. Northern Ireland), so it has no estimate"
    if status == "unavailable":
        return "PropertyData's estimate is temporarily unavailable: try again later"
    missing = []
    if not _found(data.get("sales")):
        missing.append("no recorded sale (HM Land Registry, since 1995)")
    if not _found(data.get("building")):
        missing.append("no EPC certificate, so its floor area is unknown")
    if missing:
        return ("PropertyData found the property but cannot value it: it has "
                + " and ".join(missing) + ". Its estimate needs a past sale price or the floor area.")
    return f"PropertyData has no estimate for this property (status: {status})"
