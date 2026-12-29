import logging
import re
from datetime import datetime
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .models import EiirRecord

logger = logging.getLogger(__name__)

BASE_URL = "https://www.insolvencydirect.bis.gov.uk"

IVA_KEYWORDS = ("individual voluntary arrangement", "iva")

DOB_PATTERNS = [
    "%Y-%m-%d",
    "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %m %Y",
    "%d %B %Y", "%d %b %Y",
    "%B %d %Y", "%b %d %Y",
]


def parse_html(html: str) -> BeautifulSoup:
    """Parse a results page once, so the helpers below can share the tree
    (Phase 5, 16a). Safe because none of them modifies it: they only select,
    find and read text and attributes."""
    return BeautifulSoup(html, "html.parser")


def _soup(html) -> BeautifulSoup:
    """`html` as a tree: the shared one from parse_html(), or parsed now
    (callers and tests that pass the page text keep working unchanged)."""
    return html if isinstance(html, BeautifulSoup) else BeautifulSoup(html, "html.parser")


def normalise_dob(raw: str) -> Optional[str]:
    """
    Normalise a DOB string to ISO 'YYYY-MM-DD'. Returns None if no recognised
    date can be extracted. Tolerates extra surrounding text by extracting the
    first date-like substring before parsing.
    """
    if not raw:
        return None
    text = raw.strip()

    # Extract a date-shaped substring if there's surrounding text
    m = re.search(r"\b\d{1,2}[\s/.-]+(?:\d{1,2}|[A-Za-z]+)[\s/.-]+\d{2,4}\b|\b\d{4}-\d{2}-\d{2}\b", text)
    if m:
        text = m.group(0)
    text = re.sub(r"\s+", " ", text).strip()

    for fmt in DOB_PATTERNS:
        try:
            dt = datetime.strptime(text, fmt)
            if dt.year < 100:
                dt = dt.replace(year=dt.year + 1900)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def is_iva(insolvency_type: str) -> bool:
    """True if the type string indicates an Individual Voluntary Arrangement."""
    if not insolvency_type:
        return False
    t = insolvency_type.lower()
    return any(k in t for k in IVA_KEYWORDS)


def parse_results(html: "str | BeautifulSoup") -> list[EiirRecord]:
    """
    Parse the EIIR search-results page into EiirRecord rows.

    The page uses the GOV.UK Design System, so results typically render as a
    `<table class="govuk-table">`. We try the table first; if no rows are
    found we fall back to scanning for result links so layout tweaks on the
    live site don't silently break the scraper.
    """
    soup = _soup(html)
    records: list[EiirRecord] = []

    table = soup.select_one("table.govuk-table") or soup.select_one("table")
    if table:
        headers = [th.get_text(strip=True).lower() for th in table.select("thead th")]
        if not headers:
            first_row = table.select_one("tr")
            if first_row:
                headers = [c.get_text(strip=True).lower() for c in first_row.select("th")]

        body_rows = table.select("tbody tr") or table.select("tr")
        for row in body_rows:
            cells = row.find_all(["td"])
            if not cells:
                continue

            cell_text = [c.get_text(" ", strip=True) for c in cells]
            link_el = row.find("a", href=True)
            detail_url = urljoin(BASE_URL, link_el["href"]) if link_el else ""

            record = _row_to_record(headers, cells, cell_text, detail_url)
            if record.name or record.case_number:
                records.append(record)

    if not records:
        # Fallback: any anchor that points at a detail page. Scoped to the
        # main content area only — the un-scoped version used to match the
        # page's OWN site-chrome links (the header's "Individual Insolvency
        # Register" service-name link and the breadcrumb's "Home" link both
        # point at the bare site root "/eiir/", which contains neither
        # "search" nor "home" as a literal substring, so the old href-only
        # filter let them through and fabricated two fake "records" out of
        # navigation chrome on every genuine zero-result search). Real
        # result/detail links only ever appear inside <main>; breadcrumbs,
        # the header, and the "Related content" sidebar all sit outside it.
        main = soup.select_one("main") or soup
        for a in main.select("a[href*='/eiir/']"):
            href = a.get("href", "")
            href_path = href.split("?", 1)[0].rstrip("/")
            # Reject the bare site root and the search form itself — neither
            # can ever be a genuine record's detail page.
            if href_path in ("", "/eiir", "/eiir/search") or "/home/" in href.lower():
                continue
            # Nor can a results page: the pagination links ("1", "2", "Next")
            # point at /eiir/search-results/<term>/<n>/ and sit inside <main>.
            if "/search-results/" in href.lower():
                continue
            text = a.get_text(" ", strip=True)
            if not text:
                continue
            records.append(EiirRecord(name=text, detail_url=urljoin(BASE_URL, href)))

    logger.info("Parsed %d EIIR records", len(records))
    return records


def parse_next_page_url(html: "str | BeautifulSoup") -> Optional[str]:
    """
    Absolute URL of the next results page, or None on the last (or only) page.

    The register shows 10 results a page under a GOV.UK pagination nav whose
    "Next" link is `<div class="govuk-pagination__next"><a href=
    "/eiir/search-results/<term>/2/" rel="next">` (live, Dec 2026).
    """
    soup = _soup(html)
    link = (soup.select_one(".govuk-pagination__next a[href]")
            or soup.select_one("nav.govuk-pagination a[rel~=next][href]"))
    return urljoin(BASE_URL, link["href"]) if link else None


def is_results_page(html: "str | BeautifulSoup") -> bool:
    """
    True when `html` is the register's own results page — with results, or
    its genuine "We didn't find any results for 'X'" answer.

    ⚠️ NOT EVERY PAGE THE SITE SENDS IS AN ANSWER. Intermittently (live, Dec
    2026, more often under repeated searches) the site's front end returns a
    bare ~750-byte page reading "The specified URL cannot be found." in place
    of the results. It holds no table and no message, so parse_results() gave
    zero records and the verdict read "not_on_register" — a false clear.
    """
    soup = _soup(html)
    if soup.select_one("table.govuk-table"):
        return True
    text = soup.get_text(" ", strip=True)
    return bool(re.search(r"returned\s+[\d,]+\s+records?|didn.?t find (any )?results"
                          r"|did not find (any )?results", text, re.IGNORECASE))


def names_the_search(html: "str | BeautifulSoup", search_term: str) -> bool:
    """True when the "We didn't find any results for 'X'" answer is about this
    search: X is `search_term` (spaces and capitals aside)."""
    def plain(text: str) -> str:
        return " ".join(text.split()).casefold()
    return f"results for '{plain(search_term)}'" in plain(_soup(html).get_text(" ", strip=True))


def parse_total_records(html: "str | BeautifulSoup") -> Optional[int]:
    """The register's own count — "Your search returned 148 records." — or
    None when the page doesn't say (zero results, layout change)."""
    m = re.search(r"returned\s+([\d,]+)\s+records?", _soup(html).get_text(" "),
                  re.IGNORECASE)
    return int(m.group(1).replace(",", "")) if m else None


def _row_to_record(headers: list[str], cells, cell_text: list[str], detail_url: str) -> EiirRecord:
    """Map a results-table row to an EiirRecord using header names when available."""
    record = EiirRecord(detail_url=detail_url)

    if headers and len(headers) == len(cell_text):
        for header, value in zip(headers, cell_text):
            _assign_by_header(record, header, value)
    else:
        # Header-less fallback: best-effort positional mapping.
        if cell_text:
            record.name = cell_text[0]
        if len(cell_text) > 1:
            record.insolvency_type = cell_text[1]
        if len(cell_text) > 2:
            record.court = cell_text[2]
        if len(cell_text) > 3:
            record.case_number = cell_text[3]
        if len(cell_text) > 4:
            record.date_of_order = cell_text[4]
        if len(cell_text) > 5:
            record.status = cell_text[5]

    return record


def _assign_by_header(record: EiirRecord, header: str, value: str) -> None:
    h = header.lower()
    # ⚠️ "BIRTH DATE" IS NOT AN ORDER DATE. The live results table's columns
    # are Name | Birth date | Trading details | Postcode, and the generic
    # "date" rule below used to file the person's DOB as `date_of_order` —
    # which CAT's drafter then showed as an IVA's order date. It must be
    # checked before "date". Normalised to ISO like the detail page's DOB, so
    # the verdict can match on it even if a detail page fails to load. A
    # non-date ("No Date of Birth Found") is left blank, as on the detail page.
    if "birth" in h:
        record.date_of_birth = normalise_dob(value) or ""
    elif "name" in h:
        record.name = value
    elif "type" in h:
        record.insolvency_type = value
    elif "court" in h:
        record.court = value
    elif "case" in h or "number" in h:
        record.case_number = value
    elif "date" in h:
        record.date_of_order = value
    elif "status" in h:
        record.status = value


def parse_detail(html: str) -> dict:
    """
    Parse an EIIR detail page into a dict of field name -> value.
    Tries dl.govuk-summary-list dt/dd pairs first, falls back to plain
    key/value tables, and finally to a "Label: value" line scan so we
    capture whatever the live page is actually rendering.
    """
    soup = BeautifulSoup(html, "html.parser")
    fields: dict[str, str] = {}

    for dl in soup.select("dl.govuk-summary-list, dl"):
        dts = dl.find_all("dt")
        dds = dl.find_all("dd")
        for dt, dd in zip(dts, dds):
            key = dt.get_text(" ", strip=True)
            value = dd.get_text(" ", strip=True)
            if key:
                fields[key] = value

    if not fields:
        for row in soup.select("table tr"):
            row_cells = row.find_all(["th", "td"])
            if len(row_cells) >= 2:
                key = row_cells[0].get_text(" ", strip=True)
                value = row_cells[1].get_text(" ", strip=True)
                if key:
                    fields[key] = value

    if not fields:
        body_text = soup.get_text("\n", strip=True)
        for line in body_text.splitlines():
            m = re.match(r"^([A-Za-z][A-Za-z /()'’-]{2,60})\s*[:\-]\s*(.+)$", line)
            if m:
                key, value = m.group(1).strip(), m.group(2).strip()
                if key and value and key not in fields:
                    fields[key] = value

    return fields


#: Detail-page labels that carry the order date: "Order date" on bankruptcies
#: and DROs, "Arrangement date" on IVAs. "Notification date" (IVAs) is when the
#: register was told, not the order — never this.
_ORDER_DATE_LABELS = ("order date", "arrangement date", "date of order")


def extract_key_fields(detail_fields: dict) -> dict:
    """
    Reduce a raw detail-page dict to the canonical fields the matcher needs.
    Returns: {dob: str|None (ISO), insolvency_type: str, court: str,
              case_number: str, date_of_order: str, status: str,
              last_known_address: str, insolvency_practitioner: str}.

    ⚠️ MATCH LABELS, NOT LOOSE SUBSTRINGS. The live case page (Nov 2026) has,
    per type:

      Bankruptcy: ... Last known address | Case name | Type | Court | Number |
                  Year | Order date | Status | Case description | <IS office:
                  Insolvency Service office, Contact, Address, Postcode, ...>
      DRO:        as bankruptcy, without Court
      IVA:        ... Last known address | Case name | Type | Arrangement date |
                  Status | Notification date | Main insolvency practitioner |
                  Firm | Address | Telephone | <IS office: ... Address ...>

    The old substring rules let a LATER label overwrite an earlier one:
      * any "address" -> last_known_address, so the person's address was
        replaced by the IP firm's / Insolvency Service office's ("The
        Insolvency Service, Met Office, Fitzroy Road, Exeter");
      * any "case" -> case_number, so it held "Case name" ("Jane Doe -
        Individual Voluntary Arrangement") or, on bankruptcies, the whole
        "Case description" paragraph that follows "Number".
    The register gives IVAs no case number, so theirs stays "" (CAT shows
    "Not stated") rather than borrowing the case name.
    """
    out = {
        "dob": None,
        "insolvency_type": "",
        "court": "",
        "case_number": "",
        "date_of_order": "",
        "status": "",
        "last_known_address": "",
        "insolvency_practitioner": "",
    }
    for key, value in detail_fields.items():
        k = " ".join(key.lower().split())
        if "birth" in k:
            out["dob"] = normalise_dob(value)
        elif k == "last known address":
            out["last_known_address"] = value
        elif k in ("type", "insolvency type", "case type"):
            out["insolvency_type"] = value
        elif k in ("number", "case number", "court number"):  # before "court"
            out["case_number"] = value
        elif "court" in k:
            out["court"] = value
        elif k in _ORDER_DATE_LABELS:
            out["date_of_order"] = value
        elif k == "status":
            out["status"] = value
        elif "practitioner" in k or "trustee" in k or "supervisor" in k:
            out["insolvency_practitioner"] = value
    return out


def parse_no_results_message(html: str) -> Optional[str]:
    """Return the user-facing 'no results' message if present, else None."""
    soup = BeautifulSoup(html, "html.parser")

    # The live site's actual zero-result wording is a plain paragraph reading
    # "We didn't find any results for 'X'. Try searching again." — not an
    # error/notification component, so none of the selectors below ever
    # matched it, and the regex below didn't recognise the phrasing either.
    # Without this, a genuine "nobody by this name is on the register"
    # result fell through with no error message, and parse_results()'s
    # anchor-fallback (before its own fix) fabricated records out of
    # unrelated navigation links instead.
    for p in soup.select(".govuk-body"):
        text = p.get_text(" ", strip=True)
        if re.search(r"didn.?t find (any )?results|did not find (any )?results", text, re.IGNORECASE):
            return text

    for selector in [
        ".govuk-error-summary",
        ".govuk-error-message",
        ".govuk-notification-banner",
        ".govuk-inset-text",
    ]:
        el = soup.select_one(selector)
        if el:
            text = el.get_text(" ", strip=True)
            if text:
                return text

    m = re.search(
        r"(no\s+(matches|results|records)\s+found|no\s+entries"
        r"|didn.?t find (any )?results|did not find (any )?results)",
        html, re.IGNORECASE,
    )
    return m.group(0) if m else None
