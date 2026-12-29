import logging
import re
from typing import Optional

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


def parse_council_tax_results(html: str) -> list[dict]:
    """
    Parse council tax results from mycounciltax.org.uk.

    The results page renders a plain <table border="1"> with no CSS classes.
    Row 0 is a header row using <th> tags — skipped automatically because
    find_all("td") returns nothing for header rows.
    Data rows have 3 <td> cells: address, band, annual tax.
    """
    soup = BeautifulSoup(html, "html.parser")
    results = []

    rows = soup.select("table tr")
    for row in rows:
        cells = row.find_all("td")
        if len(cells) < 2:
            continue  # skip header row (uses <th>) and any malformed rows
        address = cells[0].get_text(strip=True)
        band = cells[1].get_text(strip=True)
        annual_tax = cells[2].get_text(strip=True) if len(cells) >= 3 else ""
        if address:
            results.append({
                "address": address,
                "band": band,
                "annual_tax": annual_tax,
            })

    logger.info(f"Parsed {len(results)} properties from council tax results table")

    if not results:
        logger.warning("No properties found — check if the results page HTML was saved correctly")

    return results


def parse_properties(html: str, postcode: str = "") -> list:
    """Parse property records from the mycounciltax.org.uk results page (backwards compatibility wrapper)."""
    from .models import PropertyRecord

    # Use new simplified parser
    raw_results = parse_council_tax_results(html)
    local_authority = extract_local_authority(html) or ""
    properties = []
    for result in raw_results:
        # Extract band (single letter A-H)
        band = result["band"].strip()[:1].upper()
        # Extract amount from annual_tax string (e.g., "£1448" -> 1448)
        amount_str = result["annual_tax"].replace("£", "").replace(",", "").strip()
        try:
            amount = float(amount_str)
        except ValueError:
            amount = 0.0
        monthly_amount = round(amount / 12, 2) if amount else 0.0
        properties.append(PropertyRecord(
            address=result["address"],
            band=band,
            annual_amount=amount,
            monthly_amount=monthly_amount,
            local_authority=local_authority,
            postcode=postcode,
        ))
    return properties

    # Strategy 4: Look for any list items or divs with "Band" keyword
    for el in soup.find_all(["li", "div", "p", "span"]):
        text = el.get_text(separator=" ", strip=True)
        band_match = re.search(r'\bBand\s*([A-H])\b', text, re.IGNORECASE)
        amount_match = re.search(r'£\s*([\d,]+(?:\.\d{2})?)', text)
        if band_match and amount_match and len(text) < 300:
            properties.append(PropertyRecord(
                address=text[:80],
                band=band_match.group(1).upper(),
                annual_amount=float(amount_match.group(1).replace(",", "")),
                postcode=postcode,
            ))

    if properties:
        seen = set()
        unique = []
        for p in properties:
            key = (p.band, p.annual_amount)
            if key not in seen:
                seen.add(key)
                unique.append(p)
        logger.debug(f"Strategy 4 (div/li scan) found {len(unique)} records")
        return unique

    logger.warning("All parse strategies failed — inspect debug/counciltax_last.html")
    return []


def incomplete_rows_message(properties: list) -> Optional[str]:
    """Batch 3 (§C.15.9, 3a-5): rows without a band or an annual amount make the
    result incomplete. Every row is kept (callers match the client's address in
    them); only this message is added. None when every row is complete."""
    short = sum(1 for p in properties
                if not str(getattr(p, "band", "") or "").strip() or not getattr(p, "annual_amount", 0))
    if not short:
        return None
    return f"Council tax results incomplete: {short} of {len(properties)} rows have no band or annual amount"


#: Shown when the site could not get the data from the Valuation Office (VOA);
#: also for a postcode that does not exist (live, Dec 2026).
_TEMPORARY_PROBLEM = "temporary problem obtaining information"


def is_temporary_problem(html: str) -> bool:
    """The site has no answer for this postcode now. Not "no properties"."""
    return _TEMPORARY_PROBLEM in " ".join(
        BeautifulSoup(html, "html.parser").get_text(" ").split()).lower()


def parse_error_message(html: str) -> Optional[str]:
    soup = BeautifulSoup(html, "html.parser")
    for selector in [".error", ".alert", ".message", "[class*='error']", "[class*='alert']"]:
        el = soup.select_one(selector)
        if el:
            text = el.get_text(strip=True)
            if text:
                return text
    m = re.search(r'(no properties|not found|invalid postcode|please enter|no results)', html, re.IGNORECASE)
    return m.group(0) if m else None


def extract_local_authority(html: str) -> Optional[str]:
    """The council name as the site gives it, e.g. "Leeds" from "There were 41
    results for your search in the Leeds billing area." None when the page names
    no area, or more than one (the rows do not say which area they belong to)."""
    soup = BeautifulSoup(html, "html.parser")
    names = set()
    for tag in soup.find_all("p"):
        text = " ".join(tag.get_text(" ", strip=True).split())
        names.update(re.findall(r"\bfor your search in the (.{1,80}?) billing area\b", text))
    return names.pop() if len(names) == 1 else None
