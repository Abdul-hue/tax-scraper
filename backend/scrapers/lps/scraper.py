import contextvars
import logging
import requests
from concurrent.futures import ThreadPoolExecutor
from bs4 import BeautifulSoup
from datetime import datetime, timezone
from playwright.sync_api import sync_playwright
from .models import LpsQuery, LpsResult, LpsProperty, LpsPropertyDetail
from ..common.browser import get_browser_args
from ..common.naming import evidence_name
from ..common.cleanup import close_quietly_on_error
from app.core.s3 import upload_screenshot_to_s3_sync

logger = logging.getLogger(__name__)

BASE_URL = "https://valuationservices.finance-ni.gov.uk"

# Batch 3 (§C.15.9, 3a-7a).
MSG_NO_PROPERTIES = "No properties found for this search"

# Detail pages read at the same time (one search can list 30 properties).
DETAIL_WORKERS = 4

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Referer": f"{BASE_URL}/Property/Search",
    "Origin": BASE_URL,
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
}

class LpsScraper:
    def __init__(self, config=None, headless: bool = None):
        import os
        from dotenv import load_dotenv
        load_dotenv()
        if headless is None:
            self.headless = True
        else:
            self.headless = headless

    def scrape(self, query: LpsQuery) -> LpsResult:
        session = requests.Session()
        session.get(f"{BASE_URL}/Property/Search", headers=HEADERS, timeout=30)

        result = LpsResult(
            scraped_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            search_type=query.search_type,
        )
        try:
            all_properties = []
            last_page_len = 0

            for page in range(1, query.max_pages + 1):
                if query.search_type == "postcode":
                    # 1. URL Decode and Clean Postcode
                    postcode = query.postcode.strip().upper()
                    payload = {
                        "searchType": "postcode",
                        "postcode": postcode,
                        "propertyNumber": query.property_number.strip(),
                        "page": str(page),
                    }
                    endpoint = f"{BASE_URL}/Property/GetResultsByPostcode"
                else:
                    payload = {
                        "searchType": "advanced",
                        "advPropertyNumber": query.adv_property_number.strip(),
                        "street": query.street.strip(),
                        "town": query.town.strip(),
                        "districtCouncil": query.district_council.strip(),
                        "propertyId": query.property_id.strip(),
                        "page": str(page),
                    }
                    endpoint = f"{BASE_URL}/Property/GetResultsByAdvanced"

                resp = session.post(endpoint, data=payload, headers=HEADERS, timeout=30)
                resp.raise_for_status()
                data = resp.json()

                if not data:
                    break

                for item in data:
                    all_properties.append(LpsProperty(
                        property_id=str(item.get("propertyId", "")),
                        full_address=item.get("fullAddress", ""),
                        capital_value=item.get("capitalValue", "N/A"),
                        total_nav=item.get("totalNAV", ""),
                    ))

                result.pages_scraped = page
                last_page_len = len(data)

                if len(data) < 10:  # last page has fewer than 10 results
                    break

            # Stopped at max_pages on a full page: more results may exist.
            result.truncated = bool(result.pages_scraped == query.max_pages and last_page_len >= 10)

            result.properties = all_properties
            result.total_found = len(all_properties)

            # Fetch detail page for each property
            details = self._fetch_details(all_properties, session)
            result.property_details = details

            # Batch 3 (§C.15.9, 3a-7a/c, Q32-3): an empty search and unread
            # details are errors; every property read is kept.
            if not all_properties:
                result.error = MSG_NO_PROPERTIES
            else:
                failed = sum(1 for d in details if d.error)
                if failed:
                    result.error = f"Details could not be read for {failed} of {len(details)} properties"

            # Screenshot capture using Playwright
            import time as _time
            _ss_name = evidence_name("lps", ".png")

            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(
                        headless=self.headless,
                        args=get_browser_args()
                    )
                    # The browser is closed whatever fails below (Stage 11f);
                    # before, a failure skipped browser.close().
                    try:
                        context = browser.new_context(viewport={"width": 1280, "height": 1024})
                        page = context.new_page()

                        # Navigate to the search page or last results page if possible
                        # Since LPS is a multi-step search, we'll just capture the search root
                        # as a fallback if the specific result URL isn't easily reachable via GET
                        search_url = f"{BASE_URL}/Property/Search"
                        page.goto(search_url, wait_until="load", timeout=30000)

                        screenshot_bytes = page.screenshot(full_page=True)
                        result.screenshot_url = upload_screenshot_to_s3_sync(screenshot_bytes, _ss_name)
                        logger.info("Screenshot uploaded to S3: %s", result.screenshot_url)
                    finally:
                        close_quietly_on_error(browser, "browser", logger)
            except Exception as e:
                logger.warning(f"Failed to capture screenshot: {e}")
                result.screenshot_url = None

        except Exception as e:
            result.error = str(e)

        return result

    def _fetch_details(self, properties: list, session: requests.Session) -> list:
        """One detail per property, in the same order, a few at a time."""
        def one(prop):
            try:
                return self._fetch_detail(prop.property_id, session)
            except Exception as e:
                return LpsPropertyDetail(property_id=prop.property_id, error=str(e))

        if not properties:
            return []
        with ThreadPoolExecutor(max_workers=min(DETAIL_WORKERS, len(properties))) as pool:
            # Each task keeps this request's context: log lines stay masked (RR4).
            futures = [pool.submit(contextvars.copy_context().run, one, p) for p in properties]
            return [f.result() for f in futures]

    def _fetch_detail(self, property_id: str, session: requests.Session) -> LpsPropertyDetail:
        detail = LpsPropertyDetail(property_id=property_id)
        try:
            url = f"{BASE_URL}/Property/Details?propertyId={property_id}"
            resp = session.get(url, headers={**HEADERS, "Accept": "text/html"}, timeout=15)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, "html.parser")

            # Full address
            addr_tag = soup.select_one("section[aria-labelledby='address-heading'] address")
            if addr_tag:
                detail.full_address = addr_tag.get_text(" ", strip=True)

            # Key details (LPS ID, UPRN, property type)
            for row in soup.select(".govuk-summary-list__row"):
                key = row.select_one(".govuk-summary-list__key")
                val = row.select_one(".govuk-summary-list__value")
                if not key or not val:
                    continue
                k = key.get_text(strip=True).lower()
                v = val.get_text(strip=True)
                if "uprn" in k or "unique property" in k:
                    detail.uprn = v
                elif "property type" in k:
                    detail.property_type = v

            # Non-domestic information table
            for row in soup.select("section[aria-labelledby='nondomestic-info-heading'] tbody tr"):
                th = row.select_one("th")
                td = row.select_one("td")
                if not th or not td:
                    continue
                key = th.get_text(" ", strip=True).lower()
                val = td.get_text(strip=True)
                if "description" in key:
                    detail.description = val
                elif "nav) non" in key:
                    detail.nav_non_exempt = val
                elif "nav) exempt" in key:
                    detail.nav_exempt = val
                elif "ot " in key or key.startswith("ot"):
                    detail.ot_other = val
                elif "in " in key or "industrial" in key:
                    detail.in_industrial = val
                elif "sr " in key or "sports" in key:
                    detail.sr_sports = val
                elif "ft " in key or "freight" in key:
                    detail.ft_freight = val
                elif "ex " in key or "exempt" in key:
                    detail.ex_exempt = val
                elif "estimated" in key and "rate bill" in key:
                    detail.estimated_rate_bill = val

            # Valuation summaries table
            summaries = []
            for row in soup.select("section[aria-labelledby='valuation-summaries-heading'] tbody tr"):
                cells = [td.get_text(strip=True) for td in row.select("td")]
                if len(cells) >= 6:
                    summaries.append({
                        "num": cells[0],
                        "floor": cells[1],
                        "description_use": cells[2],
                        "area": cells[3],
                        "rate": cells[4],
                        "distinguishment": cells[5],
                    })
            detail.valuation_summaries = summaries

        except Exception as e:
            detail.error = str(e)

        return detail

