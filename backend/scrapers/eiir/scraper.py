import base64
import logging
import os
import time
from datetime import datetime, timezone
from typing import Optional

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

from .models import EiirQuery, EiirResult, EiirRecord
from .parser import (
    parse_html,
    is_results_page,
    names_the_search,
    parse_results,
    parse_next_page_url,
    parse_total_records,
    parse_detail,
    extract_key_fields,
    normalise_dob,
    is_iva,
)
from ..common.browser import get_browser_args
from ..common.naming import evidence_name
from ..common.cleanup import close_quietly_on_error
from ..common.debug_artifacts import debug_artifacts_enabled
from ..common.env_settings import IntSetting, env_int
from app.core.log_privacy import url_for_log
from app.core.s3 import upload_screenshot_to_s3_sync

logger = logging.getLogger(__name__)

SEARCH_URL = "https://www.insolvencydirect.bis.gov.uk/eiir/search"
RESULTS_URL = "https://www.insolvencydirect.bis.gov.uk/eiir/search-results/"

#: 1 (default): open the results page by its own address instead of filling in
#: the search form (4s -> about 1s live, Dec 2026). Whatever that address
#: answers other than results for this name, the form is used as before.
DIRECT_SEARCH = IntSetting("EIIR_DIRECT_SEARCH", default=1, minimum=0, maximum=1)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)

#: The register shows 10 results a page. It used to read page 1 only, so a
#: "John Smith" search (148 results) saw 10 of them and a client on page 2+
#: came back "not_on_register" — a false clear. Every page is now read, until
#: PAGE_TIME_BUDGET_SECONDS have passed since the search began; a page takes
#: ~2s live (Dec 2026). The rest of CAT's 60s API timeout (`API_TIMEOUT_EIIR`)
#: is left for the matches' case pages and closing the browser. The register
#: cannot be searched by DOB — its form has one box, the name.
PAGE_TIME_BUDGET_SECONDS = 45

#: The same limit counted from the request's arrival, so time spent waiting for
#: a free browser counts too. A wait of up to 10s leaves the full 45s above.
TOTAL_TIME_BUDGET_SECONDS = 55

#: A backstop only, should the "Next" link ever loop: 1,000 results.
MAX_RESULT_PAGES = 100

#: Pause before retrying a later results page the site answered with its error
#: page. The search itself is tried again by `turns.py`.
RETRY_PAUSE_SECONDS = 2

#: The search form normally shows in a second or two. On 2026-12-29, just after
#: four good searches, four more waited 20s each for a form that never came and
#: held every browser. After this long it is given up (`turns.py` tries again).
FORM_WAIT_SECONDS = 8

#: The site's error page, wherever it answers with it.
SITE_ERROR_TEXT = "The specified URL cannot be found"


class SearchFormError(Exception):
    """The register did not show its search form; nothing was searched.
    ``answered``: it sent its error page, rather than nothing we know."""

    def __init__(self, answered: bool) -> None:
        super().__init__("The Insolvency Register did not show its search page — re-run the search.")
        self.answered = answered


#: Case pages opened for results whose results-table DOB does NOT match the
#: client's (near hits, strangers). A result whose table DOB matches is always
#: opened — that is what the verdict reads. Near hits are opened only for a
#: one-page search (the old behaviour) or a DOB-less one: a 10-page search
#: plus 10 near-hit case pages measured 62s live (Dec 2026), over CAT's 60s.
#: A blank table DOB ("No Date of Birth Found") is a near hit too — its case
#: page says the same (checked live, Dec 2026), so it can never match.
MAX_NEAR_HIT_DETAILS = 10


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

    def search(self, query: EiirQuery, arrival: Optional[float] = None) -> EiirResult:
        """One visit to the register: when it refuses, `result.refused` says so and
        `turns.py` decides about another. `arrival`: time.monotonic() when the
        request came in (default: now)."""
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

        # RR4: never the name or date of birth.
        logger.info("Starting EIIR search (dob given=%s)", bool(target_dob))
        # From here, not from page 2: browser start-up and the search itself
        # count against CAT's 60s too.
        started = time.monotonic()
        page_deadline = started + PAGE_TIME_BUDGET_SECONDS
        # True once waiting or earlier tries used up time for reading pages.
        less_time = False
        if arrival is not None and arrival + TOTAL_TIME_BUDGET_SECONDS < page_deadline:
            page_deadline = arrival + TOTAL_TIME_BUDGET_SECONDS
            less_time = True

        # Always follow detail pages when we need a DOB-based verdict.
        follow = query.follow_details or bool(target_dob)

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=self.headless, args=get_browser_args())
                # A failure opening the context or page closes the browser and
                # gives the same error result as before (Stage 11f).
                try:
                    context = browser.new_context(
                        user_agent=USER_AGENT,
                        viewport={"width": 1440, "height": 900},
                    )
                    page = context.new_page()
                except BaseException:
                    close_quietly_on_error(browser, "browser", logger)
                    raise

                try:
                    # ⚠️ AN ERROR PAGE IS NOT "NOBODY FOUND". The site
                    # intermittently answers with "The specified URL cannot be
                    # found." (see parser.is_results_page); read as zero
                    # results it was a false "not_on_register". `turns.py`
                    # tries again, then CAT is told to re-run the search.
                    direct = env_int(DIRECT_SEARCH) == 1
                    try:
                        # Each results page is parsed once; the helpers below
                        # share this tree (16a).
                        html, soup = (self._open_results(page, search_term, page_deadline)
                                      if direct else (None, None))
                        if html is None:
                            html = self._submit_search(
                                page, search_term,
                                page_deadline - time.monotonic() if less_time or direct else None)
                            soup = parse_html(html)
                    except SearchFormError as e:          # already logged
                        result.refused = "error page" if e.answered else "no page"
                        result.error = str(e)
                        return result
                    if not is_results_page(soup):
                        logger.warning("EIIR search returned a non-results page (%d bytes)", len(html))
                        result.refused = "error page"
                        result.error = ("The Insolvency Register returned an error page instead of "
                                        "results — re-run the search.")
                        return result

                    if debug_artifacts_enabled():      # SCRAPER_DEBUG_ARTIFACTS, default on
                        os.makedirs("debug", exist_ok=True)
                        with open("debug/eiir_last.html", "w", encoding="utf-8") as f:
                            f.write(html)

                    records = parse_results(soup)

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

                    result.total_records = parse_total_records(soup)
                    records, result.pages_read, result.truncated, page_failed = (
                        self._read_further_pages(page, soup, records, page_deadline))
                    pages_unread = result.truncated
                    # Belt and braces: fewer rows than the register's own count
                    # means something was missed, however it happened.
                    if result.total_records and len(records) < result.total_records:
                        result.truncated = True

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
                    unopened = []
                    if records:
                        if follow:
                            near_hits = (MAX_NEAR_HIT_DETAILS
                                         if not target_dob or result.pages_read == 1 else 0)
                            unopened = self._enrich_with_details(
                                page, records, target_dob, near_hits,
                                retry_until=(started if arrival is None else arrival)
                                + TOTAL_TIME_BUDGET_SECONDS)
                        result.records = records

                    self._compute_verdict(result, target_dob)

                    # The client is on the register, but as what? Without its
                    # case page an IVA read "in_other_insolvency".
                    if unopened:
                        result.error = ("The Insolvency Register has a record with this name and date of "
                                        "birth, but its case page did not open — re-run the search.")
                    # A later page failed: the unread pages could hold the
                    # client, so "not on the register" can't be said. A match
                    # already found stands — the missing pages can't undo it.
                    elif page_failed and not result.matched_records:
                        result.error = (f"The Insolvency Register failed to return results page "
                                        f"{result.pages_read + 1} — re-run the search.")
                    # ⚠️ NO FALSE CLEARS. CAT does not read `truncated`, so a
                    # "not_on_register" with pages left unread is an error (the
                    # user, 2026-12-30; before, only after a long wait).
                    # ⚠️ NOT for a mere count mismatch with every page read (a
                    # person listed twice): re-running would never cure that.
                    elif not result.matched_records and (
                            (pages_unread and target_dob) or (less_time and result.truncated)):
                        result.error = ("The Insolvency Register search ran out of time before every "
                                        "results page was read — re-run the search.")
                    return result

                finally:
                    close_quietly_on_error(browser, "browser", logger)

        except Exception as e:
            logger.error("EIIR scrape failed: %s", e, exc_info=True)
            result.error = str(e)
            return result

    @staticmethod
    def _open_results(page, search_term: str, deadline: float):
        """The first results page by its own address: (HTML, parsed tree), or
        (None, None) when it did not answer with results for this name — the
        caller then uses the search form. Never raises."""
        # The site's own scheme: URL-safe base64 of the name, no padding.
        # ⚠️ A name it cannot decode is searched as gibberish and answered "We
        # didn't find any results for '&...'": a false clear if not checked.
        term = base64.urlsafe_b64encode(search_term.encode("utf-8")).decode("ascii").rstrip("=")
        wait_s = max(1, min(FORM_WAIT_SECONDS, deadline - time.monotonic()))
        try:
            response = page.goto(f"{RESULTS_URL}{term}/1/", wait_until="domcontentloaded",
                                 timeout=int(wait_s * 1000))
            html = page.content()
            soup = parse_html(html)
            if is_results_page(soup) and (parse_results(soup) or names_the_search(soup, search_term)):
                try:                                  # styles, for the screenshot
                    page.wait_for_load_state("load", timeout=5000)
                except PlaywrightTimeoutError:
                    logger.warning("EIIR results page 'load' event slow; continuing")
                return html, soup
            reason = f"HTTP {getattr(response, 'status', None)}, {len(html)} bytes"
        except Exception as e:                        # its text holds the name (RR4)
            reason = type(e).__name__
        logger.warning("EIIR: results address gave no results page (%s) — using the search form", reason)
        return None, None

    @staticmethod
    def _submit_search(page, search_term: str, limit_s: Optional[float] = None) -> str:
        """Open the search form, search `search_term`, return the page HTML.
        `limit_s`: no step waits past this many seconds from now (None: only
        the steps' own timeouts)."""
        ends = None if limit_s is None else time.monotonic() + limit_s

        def wait_ms(most: int) -> int:
            if ends is None:
                return most
            return int(max(1, min(most / 1000, ends - time.monotonic())) * 1000)

        response = page.goto(SEARCH_URL, wait_until="commit", timeout=wait_ms(45000))
        try:
            shown = page.wait_for_selector(
                f'input#searchTerm, body:has-text("{SITE_ERROR_TEXT}")',
                timeout=wait_ms(FORM_WAIT_SECONDS * 1000))
            answered = shown is not None and shown.evaluate("e => e.tagName") == "BODY"
        except PlaywrightTimeoutError:
            EiirScraper._log_unknown_page(page, response, "no search form")
            raise SearchFormError(answered=False) from None
        if answered:
            EiirScraper._log_unknown_page(page, response, "site error page")
            raise SearchFormError(answered=True)

        page.fill("input#searchTerm", search_term)
        page.click("button#searchButton")

        try:
            page.wait_for_load_state("networkidle", timeout=wait_ms(20000))
        except PlaywrightTimeoutError:
            logger.warning("Network did not go idle after search submit — continuing")
        return page.content()

    @staticmethod
    def _log_unknown_page(page, response, what: str) -> None:
        """What the register sent instead of its search form. Nothing has been
        typed yet, so the page cannot hold the client's name (RR4)."""
        try:
            title, size = page.title()[:80], len(page.content())
        except Exception as e:
            title, size = f"<unreadable: {type(e).__name__}>", -1
        logger.warning("EIIR: %s (HTTP %s, title %r, %d bytes)", what,
                       getattr(response, "status", None), title, size)

    @staticmethod
    def _capture_screenshot(page) -> Optional[str]:
        """Full-page screenshot of whatever `page` shows now, uploaded to S3.
        Returns its URL, or None if the capture or upload failed (never raises
        — a missing screenshot must not fail the search)."""
        try:
            screenshot_bytes = page.screenshot(full_page=True)
            return upload_screenshot_to_s3_sync(screenshot_bytes, evidence_name("eiir", ".png"))
        except Exception as e:
            logger.warning("EIIR screenshot upload failed: %s", e)
            return None

    @staticmethod
    def _read_further_pages(page, first_html, records: list[EiirRecord],
                            deadline: Optional[float] = None):
        """
        Follow the results' "Next" link from page 1 to the last page, adding
        each page's records (deduplicated on detail_url) — while time remains
        before `deadline` (a time.monotonic() value; None = no limit), and up
        to the MAX_RESULT_PAGES backstop.

        Returns (records, pages_read, truncated, failed). `truncated` is True
        when a next page existed but was not read — out of time, past the
        backstop, or it failed — so the caller knows the list is incomplete.
        `failed` is True only for the last: a page that would not load, or
        came back as anything but a page of results (the site's "The
        specified URL cannot be found." page), twice. Read as a results page
        it had no rows and no "Next" link, so the walk used to end there
        quietly, untruncated (live: "John Smith" stopped at page 5 of 15).

        `first_html` is page 1 as text or as its parsed tree; each later page
        is parsed once and the tree shared by the helpers (16a).
        """
        def seconds_left() -> float:
            return float("inf") if deadline is None else deadline - time.monotonic()

        seen = {r.detail_url for r in records if r.detail_url}
        pages_read = 1
        next_url = parse_next_page_url(first_html)

        while next_url and pages_read < MAX_RESULT_PAGES and seconds_left() > 0:
            html, soup, rows = None, None, []
            for attempt in (1, 2):
                if attempt == 2:
                    if seconds_left() <= RETRY_PAUSE_SECONDS:
                        break
                    time.sleep(RETRY_PAUSE_SECONDS)
                # A slow page must not run far past the deadline either.
                timeout_ms = int(max(5, min(20, seconds_left())) * 1000)
                try:
                    page.goto(next_url, wait_until="domcontentloaded", timeout=timeout_ms)
                    try:
                        page.wait_for_selector("table", timeout=min(10000, timeout_ms))
                    except PlaywrightTimeoutError:
                        pass
                    candidate = page.content()
                except Exception as e:
                    logger.warning("EIIR results page %s failed (attempt %d): %s",
                                   url_for_log(next_url), attempt, e)
                    continue
                # A page past page 1 always has rows; one without is not an answer.
                candidate_soup = parse_html(candidate)
                candidate_rows = parse_results(candidate_soup) if is_results_page(candidate_soup) else []
                if candidate_rows:
                    html, soup, rows = candidate, candidate_soup, candidate_rows
                    break
                logger.warning("EIIR results page %s came back without results (attempt %d, %d bytes)",
                               url_for_log(next_url), attempt, len(candidate))
            if html is None:
                return records, pages_read, True, True

            pages_read += 1
            for record in rows:
                if record.detail_url and record.detail_url in seen:
                    continue
                seen.add(record.detail_url)
                records.append(record)
            next_url = parse_next_page_url(soup)

        if next_url:
            logger.warning("EIIR results stopped after %d pages (%d records read, %s) — more exist",
                           pages_read, len(records),
                           "out of time" if seconds_left() <= 0 else "page backstop")
        return records, pages_read, bool(next_url), False

    def _enrich_with_details(self, page, records: list[EiirRecord],
                             target_dob: Optional[str] = None,
                             near_hit_budget: int = MAX_NEAR_HIT_DETAILS,
                             retry_until: Optional[float] = None) -> list[EiirRecord]:
        """
        For each chosen record with a detail_url, navigate to that page, parse
        it, and populate the record's structured fields. Errors on individual
        records are logged but do not abort the batch.

        Chosen: every record whose results-table DOB matches `target_dob`
        (the verdict needs its case page), plus up to `near_hit_budget`
        others, in register order.

        A matching record's page is tried twice, the second time only before
        `retry_until` (a time.monotonic() value; None = no limit). Returns the
        matching records whose page still did not open.
        """
        unopened: list[EiirRecord] = []

        def must_open(r: EiirRecord) -> bool:
            return bool(target_dob) and r.date_of_birth == target_dob

        for record in records:
            if not record.detail_url:
                continue
            if not must_open(record):
                if near_hit_budget <= 0:
                    continue
                near_hit_budget -= 1
                self._read_case_page(page, record)
                continue
            if self._read_case_page(page, record):
                continue
            left = float("inf") if retry_until is None else retry_until - time.monotonic()
            if left > RETRY_PAUSE_SECONDS + 1:
                time.sleep(RETRY_PAUSE_SECONDS)
                if self._read_case_page(page, record, left - RETRY_PAUSE_SECONDS):
                    continue
            unopened.append(record)
        return unopened

    @staticmethod
    def _read_case_page(page, record: EiirRecord, limit_s: float = float("inf")) -> bool:
        """Open the record's case page and fill the record from it. True when
        it was a case page: one with a type or a date of birth. Never raises."""
        ends = time.monotonic() + limit_s

        def wait_ms(most: int) -> int:
            return int(max(1, min(most / 1000, ends - time.monotonic())) * 1000)

        try:
            page.goto(record.detail_url, wait_until="domcontentloaded", timeout=wait_ms(20000))
            try:
                page.wait_for_selector("dl, table", timeout=wait_ms(10000))
            except PlaywrightTimeoutError:
                pass

            detail_html = page.content()
            fields = parse_detail(detail_html)
            key_fields = extract_key_fields(fields)
            record.detail_fields = fields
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
            if key_fields["insolvency_type"] or key_fields["dob"]:
                return True
            logger.warning("EIIR detail page %s is not a case page (%d bytes)",
                           url_for_log(record.detail_url), len(detail_html))
        except Exception as e:
            logger.warning("Failed to load EIIR detail page %s: %s", url_for_log(record.detail_url), e)
        return False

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
