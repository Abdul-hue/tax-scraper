import json
import logging
import random
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any

import requests
from bs4 import BeautifulSoup
from fake_useragent import UserAgent
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log
)
import sys
from pathlib import Path

# Add the backend directory to sys.path so 'app' can be imported when run directly
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.append(str(backend_dir))

from app.core.s3 import upload_screenshot_to_s3_sync
from scrapers.common.naming import evidence_name
from app.core.log_privacy import url_for_log
from scrapers.common.atomic import atomic_write_json
from scrapers.common.cleanup import close_quietly_on_error
from scrapers.mouseprice_pace import Pace, TooManyRequestsError
from playwright_stealth import Stealth

# ── CONFIGURATION & LOGGING ──────────────────────────────────────────────────

logger = logging.getLogger(__name__)

# Batch 3 (§C.15.9, 3a-2).
MSG_PAGE_UNREADABLE = ("Mouseprice page could not be read: none of the sales figures were found "
                       "(the page may be a bot check)")

# Mouseprice's check page gives a visitor who completes it a pass (a cookie, 7
# days on 2026-12-28). It is kept, with the browser name it was given to, and
# used by the next searches as any returning browser would. One file for both
# workers, under output/ (a volume in the container; never in git or the image).
PASS_FILE = backend_dir / "output" / "mouseprice" / "session.json"
PASS_CHART_WAIT_MS = 3000

# Mouseprice answers HTTP 500 now and then; the same address works moments later.
SERVER_ERROR_RETRIES = 2
SERVER_ERROR_PAUSE_MS = 1500

# Mouseprice's own words for a postcode with no sales.
NO_RESULT_PHRASES = (
    "no results found for your query",
    "no results found for this location",
    "no properties found",
    "please broaden your search",
)

_CHART = re.compile(r"<svg[^>]*\bcircular-chart\b")


# ── CUSTOM EXCEPTIONS ────────────────────────────────────────────────────────

class ScraperBlockedError(Exception):
    """Raised when the scraper is blocked by Cloudflare or 403."""
    pass

class ProxyFailedError(Exception):
    """Raised when a proxy connection fails or times out."""
    pass

class ProxyAuthError(Exception):
    """Raised when ALL proxies return 407 Proxy Authentication Required."""
    pass

# ── SCRAPER CLASS ────────────────────────────────────────────────────────────

class MousePriceScraper:
    """
    Production-grade scraper for mouseprice.com.
    
    Handles proxy rotation, session warmup, human-like delays, and 
    Cloudflare bypass logic using pure requests and BeautifulSoup.
    """

    def __init__(
        self,
        proxy_file: Optional[str] = None,   # FIXED: was "webshare_proxies.txt" — now optional; proxies only loaded when explicitly provided
        output_dir: str = "scraper_output",
        request_timeout: int = 30,
        min_delay: int = 18,   # FIXED: raised from 12 — Anubis more likely to block rapid requests
        max_delay: int = 40,   # FIXED: raised from 28 — ditto
        max_retries: int = 3,  # FIXED: was 4
        headless: bool = None
    ):
        import os
        from dotenv import load_dotenv
        load_dotenv()
        if headless is None:
            env_val = os.getenv("HEADLESS", "True").lower()
            self.headless = (env_val == "true")
        else:
            self.headless = headless
        logger.info(f"MousePriceScraper initialized with headless={self.headless}")
        # Resolve paths relative to this script's directory if they are relative
        base_path = Path(__file__).parent
        # FIXED: proxy_file is now Optional[str]; only resolve path when a value is given
        if proxy_file:
            self.proxy_file: Optional[Path] = base_path / proxy_file if not Path(proxy_file).is_absolute() else Path(proxy_file)
        else:
            self.proxy_file = None  # FIXED: no proxy file — will run direct
        self.output_dir = base_path / output_dir if not Path(output_dir).is_absolute() else Path(output_dir)
        
        self.request_timeout = request_timeout
        self.min_delay = min_delay
        self.max_delay = max_delay
        self.max_retries = max_retries
        self.headless = headless
        self.base_url = "https://www.mouseprice.com"
        
        # FIXED: only load proxies if a file path was given
        self.proxy_pool = self._load_proxies() if proxy_file else []
        if not self.proxy_pool:
            logger.info("🚀 No proxies configured — running in direct (no-proxy) mode.")
        self.ua = UserAgent()
        self.pass_file: Optional[Path] = PASS_FILE
        self.pace: Optional[Pace] = Pace(PASS_FILE.parent)
        
        if not self.output_dir.exists():
            self.output_dir.mkdir(parents=True, exist_ok=True)

    # ── PROXY MANAGEMENT ──────────────────────────────────────────────────────

    def _load_proxies(self) -> List[Dict[str, str]]:
        """Parses the proxy file and returns a list of proxy dictionaries."""
        # FIXED: return [] instead of raising FileNotFoundError when no file is configured or file missing
        if not self.proxy_file or not Path(self.proxy_file).exists():
            logger.info("No proxy file found — skipping proxy loading.")
            return []

        proxies = []
        with open(self.proxy_file, "r", encoding="utf-8") as f:
            for line_no, line in enumerate(f, 1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                
                parts = line.split(":")
                if len(parts) != 4:
                    # Never log the line itself: it can hold the proxy user and password (S1).
                    logger.warning("Skipping invalid proxy line %d: expected host:port:user:password", line_no)
                    continue
                
                host, port, user, password = parts
                proxy_url = f"http://{user}:{password}@{host}:{port}"
                proxies.append({
                    "http": proxy_url,
                    "https": proxy_url,
                    "_label": f"{host}:{port}"
                })

        if not proxies:
            logger.warning(f"No valid proxies found in {self.proxy_file} — running direct.")  # FIXED: warn instead of raise
            return []
        
        logger.info(f"✅ Successfully loaded {len(proxies)} proxies from {self.proxy_file.name}")
        return proxies

    def _get_random_proxy(self) -> Dict[str, str]:
        """Returns a random proxy dictionary from the pool."""
        proxy = random.choice(self.proxy_pool)
        logger.debug(f"Selected proxy: {proxy['_label']}")
        return proxy

    # ── HEADER & SESSION MANAGEMENT ───────────────────────────────────────────

    def _get_headers(self) -> Dict[str, str]:
        """Generates realistic browser headers."""
        languages = [
            "en-GB,en;q=0.9,en-US;q=0.8",
            "en-US,en;q=0.9",
            "en-GB,en-GB;q=0.9,en;q=0.8"
        ]
        return {
            "User-Agent": self.ua.random,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": random.choice(languages),
            "Accept-Encoding": "gzip, deflate, br",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "DNT": "1"
        }

    # ── CORE FETCH LOGIC ──────────────────────────────────────────────────────

    def _is_anubis_page(self, content: str) -> bool:
        """Returns True if the page content looks like an Anubis challenge page."""
        # FIXED: replaced single-string check with multi-signal detection
        content_lower = content.lower()
        signals = [
            "anubis",
            "proof of work",
            "proof-of-work",
            "making sure you're not a bot",
            "checking your browser",
            "please wait while we verify",
            "window._anubis",
            "anubis_challenge",
        ]
        return any(s in content_lower for s in signals)

    def _wait_for_anubis_to_clear(self, page, timeout_ms: int = 60000) -> bool:
        """
        Wait for Anubis challenge to complete. Polls multiple signals.
        Returns True if real page loaded, False if timed out.
        """
        # FIXED: replaced single #anubis_challenge selector with JS multi-signal poll
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        logger.info("🛡️  Anubis detected — waiting for JS proof-of-work (up to %ds)...", timeout_ms // 1000)
        try:
            # Wait until NONE of the known Anubis signals are present in the page
            page.wait_for_function(
                """() => {
                    const html = document.documentElement.innerHTML.toLowerCase();
                    const signals = [
                        'anubis', 'proof of work', 'proof-of-work',
                        'making sure you', 'checking your browser',
                        'please wait while we verify', 'window._anubis',
                        'anubis_challenge'
                    ];
                    return !signals.some(s => html.includes(s));
                }""",
                timeout=timeout_ms
            )
            # Extra wait for the real page to settle after redirect
            page.wait_for_load_state("domcontentloaded", timeout=15000)
            logger.info("✅ Anubis challenge cleared.")
            return True
        except PlaywrightTimeoutError:
            logger.warning("⏰ Anubis did not clear within %ds.", timeout_ms // 1000)
            return False
        except Exception as e:
            logger.warning("⚠️  Anubis wait error: %s", e)
            return False

    def _has_figures(self, content: str) -> bool:
        """The postcode page itself, with its sales charts in the HTML."""
        return bool(_CHART.search(content)) and not self._is_anubis_page(content)

    def _says_no_sales(self, content: str) -> bool:
        """The page's own "no results" words, never a guess from its title."""
        text = BeautifulSoup(content, "html.parser").get_text(separator=" ", strip=True).lower()
        return any(phrase in text for phrase in NO_RESULT_PHRASES) and not self._is_anubis_page(content)

    def _is_answer(self, content: str) -> bool:
        return self._has_figures(content) or self._says_no_sales(content)

    def _goto(self, page, url: str):
        """Open ``url`` when it is our turn. A refusal (HTTP 429) is tried once
        more after the pause; a second one ends the search, because any other
        visit now would only be refused as well."""
        pace = getattr(self, "pace", None)
        for last in (False, True):
            if pace is not None:
                pace.wait_turn()
            response = page.goto(url, wait_until="domcontentloaded", timeout=self.request_timeout * 1000)
            if getattr(response, "status", None) != 429:
                return response
            if pace is not None:
                pace.refused((getattr(response, "headers", None) or {}).get("retry-after"))
            if last:
                raise TooManyRequestsError()

    @staticmethod
    def _page_only(route) -> None:
        """With a pass the figures are in the page's own HTML: its scripts,
        pictures and adverts are not asked for. They made one search count as
        seven or more visits towards Mouseprice's limit (2026-12-28)."""
        request = route.request
        if request.resource_type == "document" and request.url.startswith("https://www.mouseprice.com/"):
            route.continue_()
        else:
            route.abort()

    def _open_page(self, page, url: str) -> None:
        """Open a postcode page, trying again if Mouseprice answers with a 5xx."""
        for attempt in range(SERVER_ERROR_RETRIES + 1):
            response = self._goto(page, url)
            if response is None or response.status < 500 or attempt == SERVER_ERROR_RETRIES:
                return
            logger.info("Mouseprice answered HTTP %d; trying the page again", response.status)
            page.wait_for_timeout(SERVER_ERROR_PAUSE_MS)

    def _context_options(self, user_agent: str) -> dict:
        return dict(
            user_agent=user_agent,
            viewport={"width": 1280, "height": 900},
            locale="en-GB",
            ignore_https_errors=True,
            extra_http_headers={
                "Accept-Language": "en-GB,en;q=0.9",
                "DNT": "1",
            },
        )

    def _keep_pass(self, context, user_agent: str) -> None:
        """Keep the pass of a visit that reached an answer. Never raises."""
        pass_file = getattr(self, "pass_file", None)
        if pass_file is None:
            return
        try:
            pass_file.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(pass_file, {"user_agent": user_agent, "state": context.storage_state()})
        except Exception as e:
            logger.warning("Mouseprice: visitor pass not saved (%s)", type(e).__name__)

    def _fetch_with_pass(self, url: str) -> Optional[str]:
        """
        The page, opened with the pass of an earlier search: no homepage visit
        and no check page. None when there is no pass, it is no longer accepted,
        or the page has no answer on it -- the full visit then decides, as before.
        """
        pass_file = getattr(self, "pass_file", None)
        if pass_file is None:
            return None
        try:
            saved = json.loads(pass_file.read_text(encoding="utf-8"))
            user_agent, state = saved["user_agent"], saved["state"]
        except (OSError, ValueError, KeyError, TypeError):
            return None

        from playwright.sync_api import sync_playwright
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=self.headless)
                try:
                    context = browser.new_context(storage_state=state, **self._context_options(user_agent))
                    context.route("**/*", self._page_only)
                    page = context.new_page()
                    Stealth().apply_stealth_sync(page)
                    self._open_page(page, url)
                    content = page.content()
                    if self._has_figures(content):
                        page.wait_for_selector("svg.circular-chart", timeout=PASS_CHART_WAIT_MS)
                        content = page.content()
                except BaseException:
                    close_quietly_on_error(browser, "browser", logger)
                    raise
                browser.close()
        except TooManyRequestsError:
            raise       # a full visit now would be refused too
        except Exception as e:
            logger.warning("Mouseprice: visit with the saved pass failed (%s)", type(e).__name__)
            return None
        if self._is_answer(content):
            logger.info("Mouseprice: page read with the saved pass")
            return content
        logger.info("Mouseprice: saved pass gave no answer; making a full visit")
        return None

    def _fetch_direct_playwright(self, url: str) -> str:
        """
        Fetch a page using Playwright with NO proxy — last resort fallback.
        Warms up on the homepage first to look like a real user, then navigates
        to the target URL. Playwright runs the Anubis JS challenge automatically.
        """
        from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

        logger.info("🚀 Initiating Direct Playwright fetch (No Proxy) to bypass persistent blocks: %s", url_for_log(url))
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=self.headless)
            # Any failure after the launch closes the browser and the original
            # error carries on (Stage 11f); after a success it is closed as before.
            try:
                user_agent = self.ua.random
                context = browser.new_context(**self._context_options(user_agent))
                page = context.new_page()
                # FIXED: Apply stealth to bypass bot detection (Anubis, etc.)
                Stealth().apply_stealth_sync(page)

                # Step 1: Warm up on the homepage first (mimics a real user)
                if url != self.base_url:
                    logger.info("🏠 Warming up on homepage to mimic human behavior: %s", self.base_url)
                    try:
                        self._goto(page, self.base_url)
                        try:
                            page.wait_for_load_state("networkidle", timeout=15000)
                        except PlaywrightTimeoutError:
                            pass

                        # Handle Anubis on homepage too
                        hp_content = page.content()
                        if self._is_anubis_page(hp_content):  # FIXED: use multi-signal helper
                            self._wait_for_anubis_to_clear(page, timeout_ms=60000)  # FIXED: 60s timeout

                        # Brief human-like pause before navigating to target
                        page.wait_for_timeout(random.randint(1500, 3000))
                    except TooManyRequestsError:
                        raise
                    except Exception as warmup_err:
                        logger.warning("Homepage warmup failed (non-fatal): %s", warmup_err)

                # Step 2: Navigate to the actual target URL
                logger.info("🎯 Navigating to target property page: %s", url_for_log(url))
                self._open_page(page, url)
                # The figures are in the page's own HTML: with them there, there is
                # nothing to gain from waiting for the adverts to go quiet.
                content = page.content()
                if not self._is_answer(content) and not self._is_anubis_page(content):
                    try:
                        page.wait_for_load_state("networkidle", timeout=20000)
                    except PlaywrightTimeoutError:
                        logger.debug("Direct fetch: networkidle timeout — continuing anyway")
                    content = page.content()

                # FIXED: check for Anubis FIRST, then wait for it to clear before confirming SVGs
                if self._is_anubis_page(content):  # FIXED: use multi-signal helper
                    cleared = self._wait_for_anubis_to_clear(page, timeout_ms=60000)  # FIXED: 60s timeout
                    if cleared:  # FIXED: human-like pause after challenge clears
                        page.wait_for_timeout(random.randint(1500, 3000))
                    # (16a) No page.content() here: it was always replaced by the
                    # read below, taken after the chart wait.

                # FIXED: confirm real data SVGs are present after Anubis has cleared
                # A page that says there are no sales never gets a chart: no wait.
                if not self._says_no_sales(content):
                    try:
                        page.wait_for_selector("svg.circular-chart", timeout=20000)
                        logger.info("✅ SVG charts confirmed — real page loaded.")
                    except Exception:
                        logger.warning("⚠️  SVG charts not found — page may be partial.")
                    content = page.content()

                if self._is_answer(content):
                    self._keep_pass(context, user_agent)
            except BaseException:
                close_quietly_on_error(browser, "browser", logger)
                raise
            browser.close()
            return content


    def _do_fetch_with_proxy(self, url: str) -> str:
        """
        FIXED: Extracted from fetch_page — runs the proxy-based Playwright fetch
        with tenacity retry. Raises on exhaustion so fetch_page can fall back to direct.
        """
        from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

        proxy_auth_failures = 0

        @retry(
            stop=stop_after_attempt(self.max_retries),
            wait=wait_exponential(multiplier=1, min=5, max=30),
            retry=(
                retry_if_exception_type(ProxyFailedError) |
                retry_if_exception_type(PlaywrightTimeoutError)
            ),
            before_sleep=before_sleep_log(logger, logging.INFO),
            reraise=True
        )
        def _do_fetch():
            nonlocal proxy_auth_failures
            proxy_dict = self._get_random_proxy()

            pw_proxy: dict | None = None
            if "http" in proxy_dict:
                from urllib.parse import urlparse
                parsed = urlparse(proxy_dict["http"])
                pw_proxy = {
                    "server": f"{parsed.hostname}:{parsed.port}",
                    "username": parsed.username or "",
                    "password": parsed.password or "",
                }

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=self.headless)
                # Any failure after the launch closes the browser and the original
                # error carries on (Stage 11f); after a success it is closed as before.
                try:
                    context = browser.new_context(
                        proxy=pw_proxy,  # type: ignore
                        user_agent=self.ua.random,
                        viewport={"width": 1280, "height": 900},
                        ignore_https_errors=True
                    )
                    page = context.new_page()
                    # FIXED: Apply stealth to bypass bot detection
                    Stealth().apply_stealth_sync(page)

                    logger.info("🌐 [Proxy %s] Navigating to %s", proxy_dict['_label'], url_for_log(url))
                    try:
                        response = page.goto(
                            url, wait_until="domcontentloaded",
                            timeout=self.request_timeout * 1000
                        )
                    except Exception as nav_err:
                        err_str = str(nav_err)
                        proxy_auth_failures += 1
                        logger.warning(
                            "Proxy %s navigation failed (total failures: %d): %s",
                            proxy_dict['_label'], proxy_auth_failures, err_str[:150]
                        )
                        raise ProxyFailedError(f"Proxy nav error: {nav_err}")

                    if response and response.status == 429:
                        raise ProxyFailedError("Rate limited via proxy")
                    if response and response.status == 403:
                        raise ProxyFailedError("403 via proxy")

                    try:
                        page.wait_for_load_state("networkidle", timeout=15000)
                    except PlaywrightTimeoutError:
                        logger.debug("Networkidle timeout — continuing anyway")

                    content = page.content()

                    if self._is_anubis_page(content):
                        cleared = self._wait_for_anubis_to_clear(page, timeout_ms=60000)
                        if not cleared or self._is_anubis_page(page.content()):
                            raise ProxyFailedError("Anubis persists through proxy — rotating")

                        try:
                            page.wait_for_selector("svg.circular-chart", timeout=15000)
                        except Exception:
                            logger.warning("SVGs not found after Anubis cleared — content may be partial")

                        page.wait_for_timeout(random.randint(800, 2000))
                        content = page.content()

                    if "cf-browser-verification" in content.lower():
                        raise ProxyFailedError("Cloudflare JS challenge via proxy")

                except BaseException:
                    close_quietly_on_error(browser, "browser", logger)
                    raise
                browser.close()
                return content

        return _do_fetch()

    def fetch_page(self, url: str) -> str:
        """
        FIXED: Direct (no-proxy) mode is now the primary path.
        Proxy mode is only used when self.proxy_pool is non-empty, with direct as fallback.
        """
        content = self._fetch_with_pass(url)
        if content is not None:
            return content
        if not self.proxy_pool:
            # FIXED: No proxies configured — go direct immediately (was: try proxies first)
            logger.info("📡 Direct mode: fetching %s", url_for_log(url))
            return self._fetch_direct_playwright(url)
        else:
            # FIXED: Proxy mode — try proxies with retry, fall back to direct on total failure
            try:
                return self._do_fetch_with_proxy(url)
            except Exception as exc:
                logger.warning("⚠️  All proxies failed. Falling back to direct. Error: %s", exc)
                return self._fetch_direct_playwright(url)


    # ── PERSISTENCE ──────────────────────────────────────────────────────────────

    def save_html(self, html_content: str, label: str) -> Path:
        """Saves HTML content to the output directory."""
        filename = evidence_name(label, ".html")
        file_path = self.output_dir / filename
        
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(html_content)
        
        # RR4: the file name holds the postcode -- the folder only.
        logger.info("💾 HTML content persisted to local cache in %s", file_path.parent)
        return file_path

    def _save_screenshot(self, html_file_path: Path, label: str) -> Optional[str]:
        """
        Render the locally-saved HTML file via Playwright and upload PNG to S3.
        Uses a local file:// URL so Cloudflare is never involved.
        Returns a public S3 URL, or None on failure.
        """
        try:
            from playwright.sync_api import sync_playwright

            screenshot_name = evidence_name(f"mouseprice_{label}", ".png")

            # Render the local HTML file (no network, no Cloudflare)
            file_url = html_file_path.resolve().as_uri()

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=self.headless)
                # Closed on every path (Stage 11f); before, a failure here
                # skipped browser.close().
                try:
                    page = browser.new_page(viewport={"width": 1280, "height": 900})
                    page.goto(file_url, wait_until="domcontentloaded")
                    screenshot_bytes = page.screenshot(full_page=False)
                except BaseException:
                    close_quietly_on_error(browser, "browser", logger)
                    raise
                browser.close()

            screenshot_url = upload_screenshot_to_s3_sync(screenshot_bytes, screenshot_name)
            # RR4: the screenshot name holds the postcode -- where it went only.
            logger.info("📸 Page screenshot captured and uploaded: %s", url_for_log(screenshot_url))
            return screenshot_url

        except Exception as e:
            logger.warning(f"Screenshot failed (non-fatal): {e}")
            return None

    def _detect_no_results(self, soup: BeautifulSoup) -> tuple:
        """
        Check if the page shows a 'no results' or redirect-to-homepage condition.
        Returns (no_results: bool, reason: str).
        """
        text = soup.get_text(separator=" ", strip=True).lower()

        # Check for explicit no-results messages from Mouseprice
        for phrase in NO_RESULT_PHRASES:
            if phrase in text:
                return True, (
                    "No property sales data was found for this postcode. "
                    "This usually means it is a non-residential address (e.g. government, "
                    "royal, or commercial) with no recorded transactions, or the postcode "
                    "is too new / too rural to have sales history on Mouseprice."
                )

        # Check if we landed back on the homepage (no postcode in title)
        title = (soup.title.string or "").strip().lower() if soup.title else ""
        if "house prices" in title and "in" not in title:
            return True, (
                "The postcode page was not found — Mouseprice redirected to the homepage. "
                "Please verify the postcode is correct and in UK format (e.g. SW10 0AA)."
            )

        return False, ""


    # ── SCRAPERS ──────────────────────────────────────────────────────────────

    def scrape_homepage(self) -> Dict[str, Any]:
        """Scrapes metadata from the homepage."""
        logger.info("Scraping homepage...")
        html_content = self.fetch_page(self.base_url)
        soup = BeautifulSoup(html_content, "html.parser")
        
        title = (soup.title.string or "").strip() if soup.title else "N/A"
        desc = soup.find("meta", attrs={"name": "description"})
        meta_content = desc.get("content", "") if desc else ""
        meta_desc = "".join(meta_content).strip() if isinstance(meta_content, list) else meta_content.strip() if meta_content else ""
        
        html_file = self.save_html(html_content, "homepage")
        return {"title": title, "meta_description": meta_desc, "html_file": str(html_file)}

    # ── PARSING HELPERS ───────────────────────────────────────────────────────

    def debug_chart_svgs(self, soup: BeautifulSoup) -> None:
        """
        Print all circular-chart SVGs and their tspan contents to the logger.
        Call this when parse_success is False to diagnose selector failures.
        """
        svgs = soup.find_all("svg", class_="circular-chart")
        logger.debug(f"[debug_chart_svgs] Found {len(svgs)} .circular-chart SVG(s)")
        for i, svg in enumerate(svgs):
            text_el = svg.find("text")
            if text_el:
                tspans = [ts.get_text(strip=True) for ts in text_el.find_all("tspan")]
                logger.debug(f"  SVG[{i}] tspans: {tspans}")
            else:
                logger.debug(f"  SVG[{i}] has no <text> element")

    def parse_postcode_summary(self, soup: BeautifulSoup) -> dict:
        """
        Extract the three summary stats from the SVG circular charts.

        Strategy:
          1. Find all <svg class="circular-chart"> elements
          2. For each SVG, read all <tspan> children inside the first <text> block
          3. The second tspan is the label (e.g. "avg price", "sold", "avg psqm")
          4. The first tspan is the value
          5. Match label → assign to the correct output field

        Returns dict with keys:
          number_of_sales  (str, e.g. "5")
          average_price    (str, e.g. "£3,825,000")
          avg_psqm         (str, e.g. "£22,859")
          parse_success    (bool) - False if none of the three were found
        """
        # If this breaks, check saved HTML for changes to svg structure
        result = {
            "number_of_sales": "N/A",
            "average_price": "N/A",
            "avg_psqm": "N/A",
            "parse_success": False,
        }

        svgs = soup.find_all("svg", class_="circular-chart")
        logger.debug(f"parse_postcode_summary: found {len(svgs)} .circular-chart SVG(s)")

        for svg in svgs:
            text_el = svg.find("text")
            if not text_el:
                continue

            tspans = text_el.find_all("tspan")
            if len(tspans) < 2:
                continue

            value = tspans[0].get_text(strip=True)
            label = tspans[1].get_text(strip=True).lower()

            if label == "sold":
                result["number_of_sales"] = value
                result["parse_success"] = True
            elif label == "avg price":
                result["average_price"] = value
                result["parse_success"] = True
            elif label == "avg psqm":
                result["avg_psqm"] = value
                result["parse_success"] = True

        if not result["parse_success"]:
            import re
            market_summary = soup.find('h2', string=lambda text: text and 'market summary' in text.lower())
            if market_summary and market_summary.parent:
                logger.info("parse_postcode_summary: Found Area market summary. Parsing as an Area page.")
                text = market_summary.parent.get_text(separator=" ", strip=True)
                
                price_match = re.search(r'average price[^\£]*\s*(£[\d,]+)', text)
                if price_match:
                    result["average_price"] = price_match.group(1).rstrip(',')
                    result["parse_success"] = True
                
                psqm_match = re.search(r'average price per square metre is currently\s*(£[\d,]+)', text)
                if psqm_match:
                    result["avg_psqm"] = psqm_match.group(1).rstrip(',')
                    result["parse_success"] = True

        if not result["parse_success"]:
            logger.warning(
                "parse_postcode_summary: no data extracted — HTML structure may have changed. "
                "Check saved HTML and run debug_chart_svgs() for details."
            )
            self.debug_chart_svgs(soup)

        return result

    def scrape_postcode(self, postcode: str) -> Dict[str, Any]:
        """Scrapes property metrics for a given postcode from SVG circular charts."""
        clean_pc = postcode.strip().upper()
        # Mouseprice URL format: /house-prices/SW10+0AA/ (space → +, uppercase)
        # The summary section on this page contains the circular SVG charts.
        # /area/SW100AA/ returns HTTP 404 — do not use that format.
        encoded_pc = clean_pc.replace(" ", "+")
        url = f"{self.base_url}/house-prices/{encoded_pc}/"
        
        logger.info("🔍 Scraping a postcode summary")  # RR4: never the postcode
        try:
            html_content = self.fetch_page(url)
            soup = BeautifulSoup(html_content, "html.parser")
            file_label = clean_pc.replace(" ", "")
            html_file = self.save_html(html_content, f"postcode_{file_label}")

            # Take a screenshot of the locally-rendered page (no Cloudflare risk)
            screenshot_url = self._save_screenshot(html_file, file_label)

            # Detect no-results / redirect-to-homepage conditions
            no_results, no_results_reason = self._detect_no_results(soup)

            if no_results:
                logger.warning("⚠️  No results for the postcode: %s", no_results_reason)
                return {
                    "postcode": postcode,
                    "number_of_sales": "N/A",
                    "average_price": "N/A",
                    "avg_psqm": "N/A",
                    "parse_success": False,
                    "no_results": True,
                    "no_results_reason": no_results_reason,
                    "url": url,
                    "screenshot_url": screenshot_url,
                }

            summary = self.parse_postcode_summary(soup)

            result = {
                "postcode": postcode,
                "number_of_sales": summary["number_of_sales"],
                "average_price": summary["average_price"],
                "avg_psqm": summary["avg_psqm"],
                "parse_success": summary["parse_success"],
                "no_results": False,
                "no_results_reason": "",
                "url": url,
                "screenshot_url": screenshot_url,
            }
            # Batch 3 (Q31 item 2): a page read with none of the figures (e.g. a
            # bot check that never cleared) is an error, not a silent result.
            # Partial figures and `no_results` are unchanged (Q32-8, Q32-9).
            if not summary["parse_success"]:
                result["error"] = MSG_PAGE_UNREADABLE
            return result
        except Exception as e:
            import traceback
            err_msg = f"Error scraping postcode {postcode}: {str(e)}"
            # RR4: err_msg (returned) holds the postcode; the log line does not.
            logger.error("❌ Error scraping a postcode summary: %s\n%s", e, traceback.format_exc())
            return {
                "postcode": postcode,
                "error": str(e),
                "parse_success": False,
                "status": "error",
                "message": err_msg,
                "traceback": "",   # logged above; it names files on the server
            }

    def scrape_property_detail(self, property_url: str) -> Dict[str, Any]:
        """
        Stub for property detail scraping.
        
        Expected shape: {address: str, last_sold_price: str, ...}
        """
        return {"url": property_url, "status": "todo"}

# ── MAIN TEST BLOCK ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    # Setup logging for standalone execution
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler("mouseprice_scraper.log", encoding="utf-8"),
            logging.StreamHandler()
        ]
    )
    
    try:
        from pathlib import Path
        proxy_file_path = Path(__file__).parent.parent / "webshare_100_proxies.txt"
        scraper = MousePriceScraper(proxy_file=str(proxy_file_path), headless=False)  # headless=False for visual debugging
        
        print("\n--- Testing Homepage ---")
        hp = scraper.scrape_homepage()
        print(json.dumps(hp, indent=2))
        
        print("\n--- Testing Postcode (LN6 9XY) ---")
        pc = scraper.scrape_postcode("LN6 9XY")
        print(json.dumps(pc, indent=2))
        
    except Exception as e:
        logger.exception("Fatal error")
        print(f"\n[FATAL] {e}")
