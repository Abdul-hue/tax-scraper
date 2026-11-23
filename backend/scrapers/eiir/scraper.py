import logging
import os
import time
from datetime import datetime, timezone
from typing import Optional

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

from .models import EiirQuery, EiirResult, EiirRecord
from .parser import (
    parse_results,
    parse_detail,
    extract_key_fields,
    normalise_dob,
    is_iva,
)
from ..common.browser import get_browser_args
from app.core.s3 import upload_screenshot_to_s3_sync

logger = logging.getLogger(__name__)

SEARCH_URL = "https://www.insolvencydirect.bis.gov.uk/eiir/search"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)


class EiirScraper:
    """
    Scraper for the UK Individual Insolvency Register.

    Drives the search form at insolvencydirect.bis.gov.uk/eiir/search with
    Playwright (the site sits behind a WAF and rejects plain HTTP clients),
    parses the result table, and optionally follows each result into its
    detail page to capture the full set of fields.
    """

    def __init__(self, config=None, headless: bool = True):
        self.config = config
        self.headless = headless

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def lookup(self, forename: str, surname: str, dob: str = "", follow_details: bool = True) -> EiirResult:
        query = EiirQuery(forename=forename, surname=surname, dob=dob, follow_details=follow_details)
        return self.search(query)

    def search(self, query: EiirQuery) -> EiirResult:
        search_term = f"{query.forename} {query.surname}".strip()
        target_dob = normalise_dob(query.dob) if query.dob else None

        result = EiirResult(
            search_term=search_term,
            forename=query.forename,
            surname=query.surname,
            dob=target_dob or query.dob,
            scraped_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

        if not search_term:
            result.error = "search_term is empty — provide a forename and/or surname"
            return result
        if query.dob and not target_dob:
            result.error = f"could not parse DOB '{query.dob}' — use DD/MM/YYYY"
            return result

        logger.info("Starting EIIR search for '%s' (dob=%s)", search_term, target_dob or "none")

        # Always follow detail pages when we need a DOB-based verdict.
        follow = query.follow_details or bool(target_dob)

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=self.headless, args=get_browser_args())
                context = browser.new_context(
                    user_agent=USER_AGENT,
                    viewport={"width": 1440, "height": 900},
                )
                page = context.new_page()

                try:
                    page.goto(SEARCH_URL, wait_until="commit", timeout=45000)
                    page.wait_for_selector("input#searchTerm", timeout=20000)

                    page.fill("input#searchTerm", search_term)
                    page.click("button#searchButton")

                    try:
                        page.wait_for_load_state("networkidle", timeout=20000)
                    except PlaywrightTimeoutError:
                        logger.warning("Network did not go idle after search submit — continuing")

                    html = page.content()

                    os.makedirs("debug", exist_ok=True)
                    with open("debug/eiir_last.html", "w", encoding="utf-8") as f:
                        f.write(html)

                    records = parse_results(html)

                    # ⚠️ SCREENSHOT THE RESULTS PAGE NOW — BEFORE ANY DETAIL
                    # PAGE IS OPENED. _enrich_with_details() navigates this
                    # same tab into every result's case page, so a screenshot
                    # taken after it captured whichever stranger happened to
                    # be the LAST row (e.g. "Matthew Robert Towler" for a
                    # "Robert Towler" search), not the results list. Since CAT
                    # began filing this image into the case vault as AML
                    # evidence (2026-10-25) that put non-clients' case pages
                    # on client files and hid the other results (AML returns,
                    # Nov 2026). The evidence AML file is the results page:
                    # every hit for the name, with the count.
                    result.screenshot_url = self._capture_screenshot(page)

                    # Zero records is a legitimate, successful outcome (nobody
                    # by this name is on the register) — NOT an error. It used
                    # to set result.error here, which made a clean "not on
                    # register" search look identical to a genuine scrape
                    # failure to callers that check `.error` (see
                    # case-assessment-backend's run_eiir(), which treated any
                    # `error` as a failed task). result.records simply stays
                    # at its default empty list; _compute_verdict below still
                    # runs and correctly resolves this to "not_on_register" /
                    # "no_dob_provided".
                    if records:
                        if follow:
                            self._enrich_with_details(page, records)
                        result.records = records

                    self._compute_verdict(result, target_dob)
                    return result

                finally:
                    browser.close()

        except Exception as e:
            logger.error("EIIR scrape failed: %s", e, exc_info=True)
            result.error = str(e)
            return result

    @staticmethod
    def _capture_screenshot(page) -> Optional[str]:
        """Full-page screenshot of whatever `page` shows now, uploaded to S3.
        Returns its URL, or None if the capture or upload failed (never raises
        — a missing screenshot must not fail the search)."""
        try:
            screenshot_bytes = page.screenshot(full_page=True)
            ts = time.strftime("%Y%m%d_%H%M%S")
            return upload_screenshot_to_s3_sync(screenshot_bytes, f"eiir_{ts}.png")
        except Exception as e:
            logger.warning("EIIR screenshot upload failed: %s", e)
            return None

    def _enrich_with_details(self, page, records: list[EiirRecord]) -> None:
        """
        For each record with a detail_url, navigate to that page, parse it,
        and populate the record's structured fields. Errors on individual
        records are logged but do not abort the batch.
        """
        for record in records:
            if not record.detail_url:
                continue
            try:
                page.goto(record.detail_url, wait_until="domcontentloaded", timeout=20000)
                try:
                    page.wait_for_selector("dl, table", timeout=10000)
                except PlaywrightTimeoutError:
                    pass

                detail_html = page.content()
                fields = parse_detail(detail_html)
                record.detail_fields = fields

                key_fields = extract_key_fields(fields)
                if key_fields["dob"]:
                    record.date_of_birth = key_fields["dob"]
                if key_fields["last_known_address"]:
                    record.last_known_address = key_fields["last_known_address"]
                if key_fields["insolvency_practitioner"]:
                    record.insolvency_practitioner = key_fields["insolvency_practitioner"]
                if key_fields["insolvency_type"] and not record.insolvency_type:
                    record.insolvency_type = key_fields["insolvency_type"]
                if key_fields["court"] and not record.court:
                    record.court = key_fields["court"]
                if key_fields["case_number"] and not record.case_number:
                    record.case_number = key_fields["case_number"]
                if key_fields["date_of_order"] and not record.date_of_order:
                    record.date_of_order = key_fields["date_of_order"]
                if key_fields["status"] and not record.status:
                    record.status = key_fields["status"]
            except Exception as e:
                logger.warning("Failed to load EIIR detail page %s: %s", record.detail_url, e)

    def _compute_verdict(self, result: EiirResult, target_dob: Optional[str]) -> None:
        """
        Populate result.matched_records, result.in_iva, result.verdict
        based on the records list and the (already-normalised) target_dob.
        """
        if not target_dob:
            result.verdict = "no_dob_provided"
            return

        matched = [r for r in result.records if r.date_of_birth and r.date_of_birth == target_dob]
        result.matched_records = matched

        if not matched:
            result.in_iva = False
            result.verdict = "not_on_register"
            return

        if any(is_iva(r.insolvency_type) for r in matched):
            result.in_iva = True
            result.verdict = "currently_in_iva"
        else:
            result.in_iva = False
            result.verdict = "in_other_insolvency"
