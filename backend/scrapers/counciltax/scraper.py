import logging
import os
import re
import time
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright

from .models import CouncilTaxQuery, CouncilTaxResult, PropertyRecord
from .parser import is_temporary_problem, parse_council_tax_results
from ..common.browser import get_browser_args
from ..common.adblock import ad_block_args, ad_blocking_enabled
from ..common.env_settings import IntSetting, env_int
from ..common.naming import evidence_name
from ..common.cleanup import close_quietly_on_error
from ..common.debug_artifacts import debug_artifacts_enabled
from app.core.s3 import upload_screenshot_to_s3_sync

logger = logging.getLogger(__name__)

SEARCH_URL = "https://www.mycounciltax.org.uk/content/index"
RESULTS_URL = "https://www.mycounciltax.org.uk/results"

#: 1 (default): open the results by their own address, and do without the old
#: Google "+1" button the page otherwise waits ~2s for (5s -> 2.5s live, Dec
#: 2026). 0: the search form and the whole page, as before.
FAST = IntSetting("COUNCIL_TAX_FAST", default=1, minimum=0, maximum=1)
_BUTTON_HOSTS = ("apis.google.com", "accounts.google.com")

#: Not "no properties": the site gave no answer.
NO_ANSWER = "The council tax website could not give details for this postcode — try again later."

#: Pause before asking again when the site reports a temporary problem.
RETRY_PAUSE_SECONDS = 2

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.mycounciltax.org.uk/content/index",
    "Origin": "https://www.mycounciltax.org.uk",
    "Content-Type": "application/x-www-form-urlencoded",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9",
}


class CouncilTaxScraper:
    def __init__(self, config=None, headless: bool = None):
        import os
        from dotenv import load_dotenv
        load_dotenv()
        self.config = config
        if headless is None:
            self.headless = True
        else:
            self.headless = headless

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def lookup(self, postcode: str) -> CouncilTaxResult:
        """Alias for search() — called by counciltax_main.py"""
        query = CouncilTaxQuery(postcode=postcode)
        return self.search(query)

    def lookup(self, postcode: str) -> CouncilTaxResult:
        """Entry point for the council tax scraper."""
        logger.info("Looking up council tax for a postcode")  # RR4: never the postcode
        
        try:
            # Use Playwright to handle JS-rendered pages
            html, screenshot_url = self._fetch_council_tax_html(postcode, headless=True)

            from .parser import parse_properties, parse_error_message, incomplete_rows_message
            properties = parse_properties(html, postcode)

            if not properties:
                error_msg = (NO_ANSWER if is_temporary_problem(html)
                             else parse_error_message(html))
                logger.warning(f"No properties found. Page message: {error_msg}")
                return CouncilTaxResult(
                    postcode=postcode,
                    scraped_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    properties=[],
                    screenshot_url=screenshot_url,
                    error=error_msg or "No properties found for this postcode",
                )

            return CouncilTaxResult(
                postcode=postcode,
                scraped_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                properties=properties,
                screenshot_url=screenshot_url,
                error=incomplete_rows_message(properties),
            )

        except Exception as e:
            logger.error(f"Council tax search failed: {e}", exc_info=True)
            return CouncilTaxResult(
                postcode=postcode,
                scraped_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                properties=[],
                screenshot_url=None,
                error=str(e),
            )

    def _fetch_council_tax_html(self, postcode: str, headless: bool = True) -> tuple[str, Optional[str]]:
        """Use Playwright to submit the council tax form and return (HTML, screenshot_url)."""
        fast = env_int(FAST) == 1
        with sync_playwright() as p:
            # Use common browser arguments for stability
            browser = p.chromium.launch(
                headless=headless,
                args=get_browser_args() + ad_block_args(_BUTTON_HOSTS if fast else ())
            )
            # A failure opening the context or page closes the browser and
            # raises the same error as before (Stage 11f).
            try:
                context = browser.new_context(
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/122.0.0.0 Safari/537.36"
                    )
                )
                page = context.new_page()
            except BaseException:
                close_quietly_on_error(browser, "browser", logger)
                raise

            try:
                if not (fast and self._open_results(page, postcode)):
                    self._search_by_form(page, postcode)
                elif not ad_blocking_enabled():
                    self._dismiss_cookie_consent(page)

                # The site could not get its data: ask once more.
                if is_temporary_problem(page.content()):
                    logger.warning("Council tax: the site reports a temporary problem — trying once more")
                    time.sleep(RETRY_PAUSE_SECONDS)
                    try:
                        page.reload(wait_until="domcontentloaded", timeout=15000)
                    except Exception as e:
                        logger.warning("Council tax: second try failed (%s)", type(e).__name__)

                # Step 4: Results. The short wait is a safety margin only; a
                # postcode with no properties has no table at all.
                try:
                    page.wait_for_selector("table tr td", timeout=2000)
                    logger.info("Results table found")
                except Exception:
                    logger.warning("No results table on the page — parsing anyway")
                # Styles and images, for the screenshot.
                try:
                    page.wait_for_load_state("load", timeout=10000)
                except Exception:
                    logger.warning("Page 'load' event slow; continuing")

                html = page.content()

                # Save debug HTML (SCRAPER_DEBUG_ARTIFACTS, default on)
                if debug_artifacts_enabled():
                    os.makedirs("debug", exist_ok=True)
                    with open("debug/counciltax_last.html", "w", encoding="utf-8") as f:
                        f.write(html)

                    logger.info(f"Saved results HTML to debug/counciltax_last.html")
                
                # Screenshot capture
                import time as _time
                _ss_name = evidence_name("counciltax", ".png")

                screenshot_url = None
                try:
                    screenshot_bytes = page.screenshot(full_page=True)
                    screenshot_url = upload_screenshot_to_s3_sync(screenshot_bytes, _ss_name)
                    logger.info("Screenshot uploaded to S3: %s", screenshot_url)
                except Exception as e:
                    logger.warning(f"Failed to capture screenshot: {e}")
 
                return html, screenshot_url

            except Exception as e:
                # Save whatever we have for debugging (SCRAPER_DEBUG_ARTIFACTS, default on)
                if debug_artifacts_enabled():
                    try:
                        html = page.content()
                        os.makedirs("debug", exist_ok=True)
                        with open("debug/counciltax_last.html", "w", encoding="utf-8") as f:
                            f.write(html)
                    except Exception:
                        pass
                raise RuntimeError(f"Council tax fetch failed: {e}") from e

            finally:
                close_quietly_on_error(browser, "browser", logger)

    @staticmethod
    def _open_results(page, postcode: str) -> bool:
        """Open the results page by its own address (what the form's GET asks
        for). False when it shows neither properties nor the site's "temporary
        problem": the caller then uses the form. Never raises."""
        try:
            page.goto(f"{RESULTS_URL}?{urlencode({'postcode': postcode, 'search': 'Search'})}",
                      wait_until="domcontentloaded", timeout=10000)
            html = page.content()
            if parse_council_tax_results(html) or is_temporary_problem(html):
                return True
            reason = f"{len(html)} bytes"
        except Exception as e:                        # its text holds the postcode (RR4)
            reason = type(e).__name__
        logger.warning("Council tax: results address gave no results (%s) — using the search form", reason)
        return False

    def _search_by_form(self, page, postcode: str) -> None:
        """Fill in the search form; `page` is then on the results page."""
        # Step 1: Navigate to the search page with retry and longer timeout
        logger.info(f"Navigating to {SEARCH_URL}")
        
        max_retries = 2
        for attempt in range(max_retries + 1):
            try:
                # Using 'commit' is faster and more robust against slow sub-resources
                page.goto(SEARCH_URL, wait_until="commit", timeout=45000)
                # Now wait for the actual input element to be ready
                page.wait_for_selector("input[name='postcode']", timeout=30000)
                break
            except Exception as e:
                if attempt == max_retries:
                    logger.error(f"Navigation to {SEARCH_URL} failed after {max_retries + 1} attempts")
                    raise
                logger.warning(f"Navigation attempt {attempt + 1} failed: {e}. Retrying in 2s...")
                time.sleep(2)

        self._dismiss_cookie_consent(page)

        # Step 2: Fill postcode input
        logger.info("Filling postcode")  # RR4: never the postcode
        page.fill("input[name='postcode']", postcode)

        # Step 3: Click the Search button
        logger.info("Submitting form")
        # The form is a plain GET and the results page arrives complete
        # (table or no table), so its own navigation is the thing to
        # wait for -- not the adverts going quiet.
        with page.expect_navigation(wait_until="domcontentloaded", timeout=45000):
            # Use JavaScript-based click to bypass pointer-event blocking from any remaining overlays
            page.eval_on_selector(
                "input[name='search'], input[type='submit'], button[type='submit']",
                "el => el.click()"
            )

    @staticmethod
    def _dismiss_cookie_consent(page) -> None:
        """Dismiss the cookie consent box if there is one."""
        try:
            if page.locator(".fc-consent-root").is_visible(timeout=3000):
                logger.info("Cookie consent banner detected")
                # Try clicking the accept button first
                accept_btn = page.locator(".fc-cta-consent")
                if accept_btn.is_visible(timeout=2000):
                    accept_btn.click()
                    logger.info("Clicked cookie consent accept button")
                else:
                    # Fallback: remove the overlay elements directly
                    page.evaluate("""() => {
                        const elements = document.querySelectorAll('.fc-consent-root, .fc-dialog-overlay');
                        elements.forEach(el => el.remove());
                        document.body.style.overflow = 'auto';
                    }""")
                    logger.info("Removed cookie consent overlays via JS fallback")
        except Exception as e:
            logger.debug(f"Cookie consent dismissal skipped or failed: {e}")
