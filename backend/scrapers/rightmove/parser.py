"""
Pure-text parsing for Rightmove's instant valuation page.

Everything here works on `page.inner_text("body")` rather than CSS classes:
Rightmove's class names are build hashes (e.g. `_findAddressButton_11uib_173`)
that change on every deploy, while the visible wording is stable.
"""
from __future__ import annotations

import re
from typing import List, Optional, Sequence

from .models import SaleRecord

# Full UK postcode, e.g. "TS16 0RA", "SW1A 1AA", "ts160ra"
_POSTCODE_RE = re.compile(r"\b([A-Z]{1,2}\d[A-Z\d]?)\s*(\d[A-Z]{2})\b", re.I)

# "£250,000" - a full figure (the headline estimate), not "£230k"
_FULL_MONEY_RE = re.compile(r"£\s?\d{1,3}(?:,\d{3})+")
# "£230k - £270k" / "£1.2m – £1.4m"
_RANGE_RE = re.compile(r"(£\s?[\d.,]+\s?[kKmM]?)\s*[-–—]\s*(£\s?[\d.,]+\s?[kKmM]?)")
# "+£30k (13.6%)" / "-£5k (-1.96%)" / "−£5k (−1.96%)"
_CHANGE_RE = re.compile(r"([+\-−]?\s?£\s?[\d.,]+\s?[kKmM]?)\s*\(\s*([+\-−]?\s?[\d.]+)\s*%\s*\)")
_UPDATED_RE = re.compile(r"Updated:?\s*(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})")
_LAST_SOLD_RE = re.compile(r"Since last sold:?\s*([A-Za-z]+\s+\d{4})")
_DATE_RE = re.compile(r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4})\b")
_TENURE_RE = re.compile(r"\b(Freehold|Leasehold|Commonhold)\b", re.I)


def extract_postcode(text: str) -> str:
    """Return the postcode in `text` normalised to "TS16 0RA", or ""."""
    m = None
    for m in _POSTCODE_RE.finditer(text or ""):
        pass  # take the last one: postcodes come at the end of an address
    if not m:
        return ""
    return f"{m.group(1).upper()} {m.group(2).upper()}"


def money_to_int(text: str) -> Optional[int]:
    """"£250,000" -> 250000, "£230k" -> 230000, "-£5k" -> -5000, "£1.2m" -> 1200000."""
    if not text:
        return None
    t = text.replace("−", "-").replace(" ", "").replace("£", "").replace(",", "")
    m = re.fullmatch(r"([+\-]?)(\d+(?:\.\d+)?)([kKmM]?)", t)
    if not m:
        return None
    sign, num, unit = m.groups()
    value = float(num) * {"": 1, "k": 1_000, "m": 1_000_000}[unit.lower()]
    return int(round(-value if sign == "-" else value))


def _clean_signed(text: str) -> str:
    return text.replace("−", "-").replace(" ", "")


def _section(text: str, start: str, ends: Sequence[str]) -> str:
    """Slice of `text` from heading `start` to the first of `ends` after it."""
    i = text.find(start)
    if i < 0:
        return ""
    stop = len(text)
    for e in ends:
        j = text.find(e, i + len(start))
        if 0 <= j < stop:
            stop = j
    return text[i:stop]


def parse_estimate(text: str) -> dict:
    """
    Read the 'Rightmove estimate' card. Returns {} when no estimate is shown.

    Order-tolerant: works whether the card's inner_text comes out
    label/value per column or all labels then all values.
    """
    sec = _section(
        text,
        "Rightmove estimate",
        ["Property sale history", "Get a free in-person agent valuation", "Request a free agent valuation"],
    )
    if not sec:
        return {}
    headline = _FULL_MONEY_RE.search(sec)
    if not headline:
        return {}

    out = {
        "estimate": headline.group(0).replace(" ", ""),
        "estimate_value": money_to_int(headline.group(0)),
    }

    rng = _RANGE_RE.search(sec)
    if rng:
        low, high = rng.group(1).replace(" ", ""), rng.group(2).replace(" ", "")
        out.update(estimate_range=f"{low} - {high}", estimate_low=money_to_int(low), estimate_high=money_to_int(high))

    upd = _UPDATED_RE.search(sec)
    if upd:
        out["estimate_updated"] = " ".join(upd.group(1).split())

    sold = _LAST_SOLD_RE.search(sec)
    if sold:
        out["last_sold"] = " ".join(sold.group(1).split())

    # Changes appear in reading order: since-last-sold first, then vs last month.
    # A property that has never sold has no since-last-sold change.
    changes = _CHANGE_RE.findall(sec)
    if changes and not sold and "Compared to last month" in sec:
        changes = [None] + changes
    for key, ch in zip(("change_since_last_sold", "change_vs_last_month"), changes):
        if ch is None:
            continue
        amount, pct = _clean_signed(ch[0]), _clean_signed(ch[1])
        if not amount.startswith(("+", "-")):
            amount = "+" + amount
        if not pct.startswith(("+", "-")):
            pct = ("-" if amount.startswith("-") else "+") + pct
        out[key] = amount
        out[key + "_pct"] = pct + "%"
    return out


def parse_sale_history(text: str) -> List[SaleRecord]:
    """Rows of the 'Property sale history' table, newest first as shown."""
    sec = _section(
        text,
        "Property sale history",
        ["House price data produced", "Show less", "Show more", "Market trends"],
    )
    if not sec:
        return []
    dates = list(_DATE_RE.finditer(sec))
    rows: List[SaleRecord] = []
    for i, m in enumerate(dates):
        chunk = sec[m.end(): dates[i + 1].start() if i + 1 < len(dates) else len(sec)]
        price = _FULL_MONEY_RE.search(chunk)
        if not price:
            continue
        tenure = _TENURE_RE.search(chunk)
        # Property type: the first cell after the price that is not a
        # percentage change or the tenure ("Detached", "Semi-Detached", "Flat"...)
        ptype = ""
        for cell in re.split(r"[\t\n]+", chunk[price.end():]):
            cell = cell.strip()
            if not cell or "%" in cell or "£" in cell or _TENURE_RE.fullmatch(cell):
                continue
            ptype = cell
            break
        rows.append(SaleRecord(
            date=" ".join(m.group(1).split()),
            price=price.group(0).replace(" ", ""),
            price_value=money_to_int(price.group(0)),
            property_type=ptype,
            tenure=tenure.group(1).capitalize() if tenure else "",
        ))
    return rows


# ── Address matching ────────────────────────────────────────────────────────

_WORD_RE = re.compile(r"[A-Z0-9]+")
_FLAT_SYNONYMS = {"APARTMENT": "FLAT", "APT": "FLAT", "FLT": "FLAT"}
# Words too common to tell two addresses apart
_NOISE = {"THE", "OF", "AND", "ROAD", "RD", "STREET", "ST", "LANE", "LN", "AVENUE", "AVE",
          "CLOSE", "DRIVE", "DR", "WAY", "COURT", "CT", "PLACE", "PL"}


def _tokens(address: str) -> List[str]:
    text = _POSTCODE_RE.sub(" ", (address or "").upper())
    return [_FLAT_SYNONYMS.get(t, t) for t in _WORD_RE.findall(text)]


def _numbers(tokens: Sequence[str]) -> set:
    """House/flat numbers: tokens starting with a digit ("15", "15A", "2B")."""
    return {t for t in tokens if t[0].isdigit()}


def match_address(query: str, options: Sequence[str]) -> Optional[int]:
    """
    Index of the option in Rightmove's address dropdown that is `query`, or None.

    House/flat numbers must agree exactly (so "15" never matches "115" or "15A"),
    then the option sharing the most words with the query wins. The query may
    carry extra words Rightmove leaves out (county, "Flat" etc.).
    """
    q = _tokens(query)
    q_nums, q_words = _numbers(q), set(q)
    best, best_score = None, 0.0
    for i, opt in enumerate(options):
        o = _tokens(opt)
        if not o or _numbers(o) != q_nums:
            continue
        o_words = set(o)
        shared = o_words & q_words
        distinctive = o_words - _NOISE
        if not distinctive:
            continue
        # Share of the option's distinctive words the query also has
        score = len(shared - _NOISE) / len(distinctive)
        if score > best_score:
            best, best_score = i, score
    return best if best_score >= 0.5 else None
