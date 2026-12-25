"""The provider's answer (as `provider.parse_response` maps it) -> IDUResult.

Rules, so a bad answer can never pass as a clean one:

  * a field that is MISSING (or null) gets the IDUResult default -- the
    provider had nothing for it;
  * a field that is PRESENT BUT THE WRONG TYPE fails the search
    (code "malformed", naming the field). Dropping it instead could hide a hit:
    an unreadable `pep_entries` read as "no PEP matches", an unreadable
    `insolvency` as "no insolvency";
  * keys IDUResult does not have are ignored;
  * an answer with no search reference AND no result data fails the search --
    CAT reads that as "the search did not run", so it must not look like a result.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from scrapers.idu.models import IDUConfig, IDUResult, PEPEntry, SummaryItem

from .client import IDUApiError

logger = logging.getLogger(__name__)

TEXT_FIELDS = ("search_id", "verdict", "score", "date_of_search", "sanction_result")
SECTION_FIELDS = ("address_detail", "credit_active", "dob_verification", "mortality", "gone_away",
                  "ccj", "insolvency", "company_director", "search_activity", "property_detail")
URL_FIELDS = ("pdf_url", "screenshot_url")
PEP_TEXT = ("match_score", "name", "last_updated", "country", "position", "reason", "list_type")
PEP_LISTS = ("aliases", "addresses")
KNOWN = set(TEXT_FIELDS + SECTION_FIELDS + URL_FIELDS
            + ("summary_items", "pep_entries", "address_links"))


def _malformed(field: str, expected: str, value: Any) -> IDUApiError:
    return IDUApiError(f"IDU API answer is malformed: '{field}' should be {expected}, "
                       f"got {type(value).__name__}", code="malformed")


def _text(field: str, value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise _malformed(field, "text", value)
    return str(value).strip()


def _url(field: str, value: Any) -> Optional[str]:
    text = _text(field, value)
    return text or None


def _section(field: str, value: Any) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise _malformed(field, "an object", value)
    return value


def _list(field: str, value: Any) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        raise _malformed(field, "a list", value)
    return value


def _text_list(field: str, value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    items = _list(field, value)
    return [t for t in (_text(f"{field}[{i}]", v) for i, v in enumerate(items)) if t]


def _summary_items(value: Any) -> list:
    items = []
    for i, raw in enumerate(_list("summary_items", value)):
        where = f"summary_items[{i}]"
        if not isinstance(raw, dict):
            raise _malformed(where, "an object", raw)
        label = _text(f"{where}.label", raw.get("label"))
        if not label:
            raise IDUApiError(f"IDU API answer is malformed: '{where}' has no label",
                              code="malformed")
        status = _text(f"{where}.status", raw.get("status")).lower() or "not_checked"
        items.append(SummaryItem(category=_text(f"{where}.category", raw.get("category")),
                                 label=label, status=status))
    return items


def _pep_entries(value: Any) -> list:
    entries = []
    for i, raw in enumerate(_list("pep_entries", value)):
        where = f"pep_entries[{i}]"
        if not isinstance(raw, dict):
            raise _malformed(where, "an object", raw)
        entries.append(PEPEntry(
            **{k: _text(f"{where}.{k}", raw.get(k)) for k in PEP_TEXT},
            **{k: _text_list(f"{where}.{k}", raw.get(k)) for k in PEP_LISTS},
        ))
    return entries


def _address_links(value: Any) -> list:
    links = _list("address_links", value)
    for i, raw in enumerate(links):
        if not isinstance(raw, dict):
            raise _malformed(f"address_links[{i}]", "an object", raw)
    return links


def to_idu_result(answer: Any, query: IDUConfig, scraped_at: str) -> IDUResult:
    """Build the IDUResult, or raise IDUApiError(code="malformed")."""
    if not isinstance(answer, dict):
        raise _malformed("answer", "an object", answer)

    unknown = sorted(set(answer) - KNOWN)
    if unknown:
        logger.info("IDU API: ignoring fields IDUResult does not have: %s", unknown)

    result = IDUResult(
        config=dict(query.__dict__),
        scraped_at=scraped_at,
        summary_items=_summary_items(answer.get("summary_items")),
        pep_entries=_pep_entries(answer.get("pep_entries")),
        address_links=_address_links(answer.get("address_links")),
        **{f: _text(f, answer.get(f)) for f in TEXT_FIELDS},
        **{f: _section(f, answer.get(f)) for f in SECTION_FIELDS},
        **{f: _url(f, answer.get(f)) for f in URL_FIELDS},
    )

    has_data = (result.summary_items or result.pep_entries
                or any(getattr(result, f) for f in SECTION_FIELDS))
    if not result.search_id and not has_data:
        raise IDUApiError("IDU API answered without a search reference or any result data",
                          code="malformed")
    return result
