"""
Rightmove instant valuation ("How much is my house worth?") scraper.

Flow, as a user does it on https://www.rightmove.co.uk/house-value.html:
  1. type the postcode into #postcodeInput and press "Find Address"
  2. pick the address from #addressSelect (each option's value is a
     /house-prices/details/<uuid> URL)
  3. answer the "Are you the homeowner?" questionnaire if it is shown
  4. read the "Rightmove estimate" card and the "Property sale history" table

Notes learned the hard way:
  * Do NOT override the browser's user-agent. Rightmove's CDN (Fastly) returns
    403 "Error 54113" when the UA claims a different Chrome version from the
    real browser (e.g. a random fake_useragent string).
  * The OneTrust cookie banner intercepts every click; it is removed via JS
    and blocked from re-injecting, same as the Nationwide scraper.
"""
from __future__ import annotations

import asyncio
import logging
import os
import random
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple, Sequence

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from ..common.atomic import atomic_write_json
from ..common.browser import get_browser_args
from ..common.adblock import ad_block_args
from ..common.cleanup import close_quietly_on_error
from ..common.naming import evidence_name
from .models import RightmoveResult
from .parser import extract_postcode, match_address, parse_estimate, parse_sale_history

logger = logging.getLogger(__name__)

TARGET_URL = "https://www.rightmove.co.uk/house-value.html"
DEBUG_DIR = Path(__file__).resolve().parents[2] / "output" / "rightmove"
# Logged-in Rightmove cookies. The estimate is only shown to signed-in users;
# create this file with `python -m scrapers.rightmove.login`. Contains auth
# cookies: lives under output/ (gitignored), never commit it.
SESSION_FILE = Path(os.getenv("RIGHTMOVE_SESSION_FILE") or DEBUG_DIR / "session.json")
_LOGIN_WALL_MARK = "Sign in or create an account to get an instant valuation"
# Rightmove's "are you a robot" puzzle. Only a person may solve it: when it
# shows, automatic sign-in stops and hands over to a person.
_CAPTCHA_MARKS = ("Security Verification", "so we know you are not a robot", "Start verification")


_CAPTCHA_FRAME_HINTS = ("captcha", "arkoselabs", "funcaptcha", "challenge")


def _captcha_shown(page) -> bool:
    """True if the robot check is showing, on the page or inside an embedded frame."""
    for frame in page.frames:
        if frame is not page.main_frame and any(h in (frame.url or "").lower() for h in _CAPTCHA_FRAME_HINTS):
            return True
        try:
            text = frame.evaluate("() => document.body ? document.body.innerText : ''")
        except PlaywrightError:
            continue
        if any(m in text for m in _CAPTCHA_MARKS):
            return True
    return False

# Playwright's sync API must not run on the FastAPI event loop (see the
# comment in scrapers/nationwide/scraper.py), so every scrape gets a worker.
_executor = ThreadPoolExecutor(max_workers=2)

_QUESTIONNAIRE_MARK = "Are you the homeowner?"
# Answers that reveal nothing about the person asking and opt out of emails
_QUESTIONNAIRE_ANSWERS = [
    ("Are you the homeowner?", "No"),
    ("Why are you interested in this property?", "Prefer not to say"),
    ("Get monthly email updates?", "No"),
]


class RightmoveBlockedError(Exception):
    """Rightmove refused or the proxy failed; worth retrying on another route."""


class LoginRequiredError(Exception):
    """Rightmove asked to sign in before showing the estimate."""


class AddressNotFoundError(Exception):
    """The postcode lookup worked but the address is not in Rightmove's list."""

    def __init__(self, message: str, candidates: Optional[List[str]] = None):
        super().__init__(message)
        self.candidates = candidates or []


def load_proxies(proxy_file: Optional[str]) -> List[dict]:
    """Read `host:port:user:password` lines into Playwright proxy dicts."""
    if not proxy_file or not Path(proxy_file).exists():
        return []
    proxies = []
    for line_no, line in enumerate(Path(proxy_file).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if len(parts) != 4:
            logger.warning("Skipping invalid proxy line %d: expected host:port:user:password", line_no)
            continue
        host, port, user, password = parts
        proxies.append({
            "server": f"http://{host}:{port}",
            "username": user,
            "password": password,
            "label": f"{host}:{port}",
        })
    return proxies


# ── Page helpers (JS run inside the page) ─────────────────────────────────────

_CLEAR_COOKIE_BANNER_JS = """() => {
    const accept = document.getElementById('onetrust-accept-btn-handler');
    if (accept) accept.click();
    const sdk = document.getElementById('onetrust-consent-sdk');
    if (sdk) sdk.remove();
    document.querySelectorAll('.onetrust-pc-dark-filter').forEach(el => el.remove());
    if (!window.__rmBannerBlocked) {
        window.__rmBannerBlocked = true;
        const orig = Element.prototype.appendChild;
        Element.prototype.appendChild = function (child) {
            if (child && (child.id === 'onetrust-consent-sdk' ||
                (child.classList && child.classList.contains('onetrust-pc-dark-filter')))) return child;
            return orig.call(this, child);
        };
    }
}"""

# Pick the radio labelled `answer` inside the group that asks `question`.
# The group is the innermost element containing both the question text and radios.
_ANSWER_RADIO_JS = """([question, answer]) => {
    const norm = s => (s || '').replace(/\\s+/g, ' ').trim().toLowerCase();
    const holders = [...document.querySelectorAll('fieldset, [role=radiogroup], form, section, div')]
        .filter(el => el.textContent.includes(question) && el.querySelector('input[type=radio]'));
    const group = holders.find(el => !holders.some(o => o !== el && el.contains(o)));
    if (!group) return 'no-group';
    for (const input of group.querySelectorAll('input[type=radio]')) {
        const label = input.closest('label') ||
            (input.id && document.querySelector(`label[for="${CSS.escape(input.id)}"]`));
        const text = norm(label ? label.textContent : input.parentElement.textContent);
        if (text === norm(answer)) {
            if (!input.checked) (label || input).click();
            return input.checked ? 'ok' : 'clicked';
        }
    }
    return 'no-answer';
}"""

# Locate the questionnaire's submit button: the innermost element holding all
# its questions, then its submit button (or its last button with text, i.e.
# the big CTA). Returns the element itself rather than clicking it: Rightmove
# ignores a JS-dispatched `.click()` here (no `isTrusted` pointer event), so
# the caller clicks it for real through Playwright instead.
_FIND_QUESTIONNAIRE_SUBMIT_JS = """(questions) => {
    const holders = [...document.querySelectorAll('form, section, div')]
        .filter(el => questions.every(q => el.textContent.includes(q)) && el.querySelector('button'));
    const box = holders.find(el => !holders.some(o => o !== el && el.contains(o)));
    if (!box) return null;
    return box.querySelector('button[type=submit]') ||
        [...box.querySelectorAll('button')].filter(b => b.textContent.trim()).pop() || null;
}"""

_BANNER_JS = """(text) => {
    let d = document.getElementById('__rm_scraper_banner');
    if (!d) {
        d = document.createElement('div');
        d.id = '__rm_scraper_banner';
        d.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483647;padding:12px 16px;' +
            'background:#ffd54f;color:#000;font:600 15px sans-serif;text-align:center;pointer-events:none';
        document.body.appendChild(d);
    }
    d.textContent = text;
}"""
_SIGN_IN_PANEL_TEXT = (
    "Scraper: sign in to Rightmove in the panel on the right (solve the security check first if one "
    "appears). The valuation is then read automatically, the login is saved and this window closes."
)
_LOGIN_PAGE_TEXT = (
    "Scraper: your email and password are filled in for you. If Rightmove shows a security check, "
    "solve it. Once you are signed in the login is saved and the scraper carries on by itself."
)

# Rightmove's sign-in page (same form as the sign-in panel)
LOGIN_URL = "https://www.rightmove.co.uk/login.html"
_EMAIL_INPUT = "#rma-email-input"
_EMAIL_SUBMIT = "#rma-emailSubmit"
_PASSWORD_INPUT = "input[type=password]:visible"
# The header keeps both buttons in the DOM and toggles which is visible,
# rather than changing one button's text: "Sign in" when signed out,
# "My Rightmove" when signed in.
_HEADER_ACCOUNT = "[data-monitor-testid=desktop-nav-sign-in-button]"
_HEADER_SIGNED_IN = "[data-monitor-testid=desktop-nav-my-rightmove-button]"

# From a form field, walk up to the nearest container with a usable
# Continue / Sign in / Log in / Next button and return it (the sign-in panel's
# own button, not the questionnaire's Continue behind it). The caller clicks
# it for real through Playwright: Rightmove ignores a JS-dispatched `.click()`
# here (no `isTrusted` pointer event).
_FIND_NEAREST_BUTTON_JS = """(selector) => {
    const field = [...document.querySelectorAll(selector)].find(e => e.offsetParent !== null);
    if (!field) return null;
    const wanted = /^(continue|sign in|log in|login|next|submit)$/i;
    for (let el = field.parentElement; el; el = el.parentElement) {
        const btn = [...el.querySelectorAll('button, input[type=submit]')]
            .find(b => !b.disabled && wanted.test((b.textContent || b.value || '').trim()));
        if (btn) return btn;
    }
    return null;
}"""

_EXPAND_HISTORY_JS = """() => {
    let n = 0;
    document.querySelectorAll('button, a').forEach(el => {
        if (el.textContent.trim().toLowerCase() === 'show more') { el.click(); n++; }
    });
    return n;
}"""


class RightmoveScraper:
    def __init__(
        self,
        headless: bool = True,
        proxy_file: Optional[str] = None,
        max_proxy_attempts: int = 3,
        allow_direct_fallback: bool = True,
        browser_channel: Optional[str] = None,
        take_screenshot: bool = True,
        interactive_login: bool = False,
        login_wait_s: int = 180,
        email: Optional[str] = None,
        password: Optional[str] = None,
    ):
        """
        email/password: Rightmove account the scraper signs in with when asked.
            The login is saved to SESSION_FILE and reused by every later search,
            so it only signs in again when Rightmove logs the session out.
        interactive_login: if automatic sign-in is not possible, open a visible
            browser so a person can sign in. Only for machines with a screen.
        """
        self.headless = headless
        self.email = email or None
        self.password = password or None
        self.interactive_login = interactive_login
        self.login_wait_s = login_wait_s
        self.proxies = load_proxies(proxy_file)
        self.max_proxy_attempts = max_proxy_attempts
        self.allow_direct_fallback = allow_direct_fallback
        self.browser_channel = browser_channel
        self.take_screenshot = take_screenshot
        logger.info(
            "RightmoveScraper: %d proxies loaded, direct fallback=%s, headless=%s",
            len(self.proxies), allow_direct_fallback, headless,
        )

    # ── Public API ───────────────────────────────────────────────────────────

    async def scrape(self, address: str, postcode: str = "") -> RightmoveResult:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(_executor, self.scrape_sync, address, postcode)

    async def find_addresses(self, postcode: str) -> List[dict]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(_executor, self.find_addresses_sync, postcode)

    def scrape_sync(self, address: str, postcode: str = "") -> RightmoveResult:
        postcode = extract_postcode(postcode) or extract_postcode(address)
        result = RightmoveResult(
            scraped_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            query_address=address,
            postcode=postcode,
        )
        if not postcode:
            result.error = "No valid UK postcode found. Include it in the address or pass it separately."
            return result

        try:
            self._with_retries(lambda page, proxy: self._valuation_flow(page, address, postcode, result, proxy))
        except AddressNotFoundError as e:
            result.error = str(e)
            result.candidates = e.candidates
        except LoginRequiredError as e:
            result.error = str(e)
            if self.interactive_login:
                self._interactive_login_scrape(address, postcode, result)
        except Exception as e:
            logger.error("Rightmove scrape failed: %s", e, exc_info=True)
            result.error = str(e)
        return result

    def _interactive_login_scrape(self, address: str, postcode: str, result: RightmoveResult):
        """Sign in on Rightmove's sign-in page in a visible browser (a person
        solves any security check), then run the valuation in that same window."""
        logger.info("Rightmove: sign-in needed; opening a visible browser for up to %ds", self.login_wait_s)
        result.error = None

        def flow(page, proxy):
            if not self.assisted_login(page, self.login_wait_s):
                raise LoginRequiredError(
                    f"Rightmove sign-in was not completed within {self.login_wait_s // 60} minutes. "
                    "Search again and finish signing in in the window, or run "
                    "`python -m scrapers.rightmove.login`."
                )
            self._valuation_flow(page, address, postcode, result, proxy, wait_for_login=True)

        try:
            self._run_in_browser(None, flow, headless=False)
        except LoginRequiredError as e:
            result.error = str(e)
            return
        except Exception as e:
            logger.error("Rightmove interactive sign-in run failed: %s", e, exc_info=True)
            result.error = f"Sign-in window failed: {e}"
            return
        if not result.estimate and not result.error:
            result.error = "Rightmove still did not show an estimate after signing in."

    def find_addresses_sync(self, postcode: str) -> List[dict]:
        """Addresses Rightmove lists for a postcode: [{"address", "details_url"}]."""
        pc = extract_postcode(postcode)
        if not pc:
            raise ValueError(f"Not a valid UK postcode: {postcode!r}")
        # Only the address list is read here, so adverts are not needed. The
        # estimate search (signed in) loads its pages as before.
        options = self._with_retries(lambda page, proxy: self._lookup_postcode(page, pc),
                                     extra_args=ad_block_args())
        return [{"address": text, "details_url": url} for url, text in options]

    # ── Retry / browser plumbing ─────────────────────────────────────────────

    def _routes(self) -> List[Optional[dict]]:
        """Proxies to try in order, then None (direct) if allowed."""
        routes: List[Optional[dict]] = random.sample(self.proxies, min(self.max_proxy_attempts, len(self.proxies)))
        if self.allow_direct_fallback or not routes:
            routes.append(None)
        return routes

    def _with_retries(self, flow, extra_args: Sequence[str] = ()):
        last_error: Optional[Exception] = None
        for proxy in self._routes():
            label = proxy["label"] if proxy else "direct"
            try:
                logger.info("Rightmove: trying route %s", label)
                return self._run_in_browser(proxy, flow, extra_args=extra_args)
            except (RightmoveBlockedError, PlaywrightTimeoutError) as e:
                last_error = e
                logger.warning("Rightmove: route %s failed: %s", label, e)
                time.sleep(random.uniform(2, 5))
        raise RightmoveBlockedError(f"Rightmove blocked or unreachable on every route tried. Last error: {last_error}")

    def _launch(self, p, proxy: Optional[dict], headless: Optional[bool] = None,
                extra_args: Sequence[str] = ()):
        headless = self.headless if headless is None else headless
        args = get_browser_args() + list(extra_args)
        if headless:
            # Explicit so installed Chrome (the local-machine fallback) never opens a window
            args.append("--headless=new")
        else:
            # A person uses this window: fit it to their screen (the shared args
            # force 1920x1080, which pushes pop-up buttons off a laptop screen)
            args = [a for a in args if not a.startswith("--window-size")] + ["--start-maximized"]
        kwargs = {"headless": headless, "args": args}
        if proxy:
            kwargs["proxy"] = {k: proxy[k] for k in ("server", "username", "password")}
        if self.browser_channel:
            return p.chromium.launch(channel=self.browser_channel, **kwargs)
        try:
            return p.chromium.launch(**kwargs)
        except PlaywrightError as e:
            # Dev machines without `playwright install chromium`: use installed Chrome
            if "Executable doesn't exist" not in str(e):
                raise
            logger.info("Bundled Chromium missing; falling back to installed Chrome")
            return p.chromium.launch(channel="chrome", **kwargs)

    def new_context(self, browser, headless: bool):
        """Browser context with the saved login. A visible window sizes the page
        to the window (no fixed viewport) so everything fits on screen."""
        # No user_agent override: see module docstring.
        size = {"viewport": {"width": 1366, "height": 900}} if headless else {"no_viewport": True}
        return browser.new_context(
            locale="en-GB",
            timezone_id="Europe/London",
            storage_state=str(SESSION_FILE) if SESSION_FILE.exists() else None,
            **size,
        )

    def _run_in_browser(self, proxy: Optional[dict], flow, headless: Optional[bool] = None,
                        extra_args: Sequence[str] = ()):
        headless = self.headless if headless is None else headless
        with sync_playwright() as p:
            browser = self._launch(p, proxy, headless=headless, extra_args=extra_args)
            # On a failure, a close error is logged and the original error
            # carries on: its type decides whether _with_retries tries the next
            # route (Stage 11f). Closed in `except`, not `finally`, because the
            # sign-in run calls this from inside scrape_sync's `except` block.
            # After a success the browser is closed as before (an error raised).
            try:
                context = self.new_context(browser, headless)
                page = context.new_page()
                try:
                    from playwright_stealth import Stealth
                    Stealth().apply_stealth_sync(page)
                except ImportError:
                    pass
                outcome = flow(page, proxy)
            except BaseException:
                close_quietly_on_error(browser, "browser", logger)
                raise
            browser.close()
            return outcome

    def _goto(self, page, url: str, referer: Optional[str] = None, banner_wait_ms: int = 5000):
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=45000, referer=referer)
        except PlaywrightError as e:
            raise RightmoveBlockedError(f"Navigation to {url} failed: {str(e)[:200]}")
        if resp is not None and resp.status in (403, 429):
            raise RightmoveBlockedError(f"HTTP {resp.status} from {url}")
        title = (page.title() or "").lower()
        if "403" in title or "forbidden" in title or "access denied" in title:
            raise RightmoveBlockedError(f"Blocked page served for {url}: {page.title()}")
        self._clear_cookie_banner(page, banner_wait_ms)

    def _clear_cookie_banner(self, page, wait_ms: int = 5000):
        """``wait_ms=0``: do not wait for the banner; the script below removes
        one that is there and stops a later one from being added."""
        if wait_ms:
            try:
                page.wait_for_selector("#onetrust-accept-btn-handler", timeout=wait_ms)
            except PlaywrightTimeoutError:
                pass
        try:
            page.evaluate(_CLEAR_COOKIE_BANNER_JS)
        except PlaywrightError:
            pass

    # ── Steps ────────────────────────────────────────────────────────────────

    def _lookup_postcode(self, page, postcode: str) -> List[Tuple[str, str]]:
        """Steps 1-2: return [(details_url, address_text)] for the postcode."""
        self._goto(page, TARGET_URL, banner_wait_ms=0)
        page.wait_for_selector("#postcodeInput", timeout=20000)
        try:
            page.wait_for_load_state("load", timeout=20000)
        except PlaywrightTimeoutError:
            pass
        # Text typed before React hydrates is dropped and the button stays
        # disabled, so retype until the form accepts it.
        enabled_js = "() => { const b = document.querySelector('button[name=submitSearchButton]'); return !!b && !b.disabled; }"
        for attempt in range(4):
            page.fill("#postcodeInput", "")
            page.type("#postcodeInput", postcode, delay=60)
            try:
                page.wait_for_function(enabled_js, timeout=4000)
                break
            except PlaywrightTimeoutError:
                logger.info("Rightmove: postcode not accepted yet (attempt %d); retyping", attempt + 1)
        else:
            raise RightmoveBlockedError("Rightmove's postcode form never became usable")
        page.eval_on_selector("button[name=submitSearchButton]", "b => b.click()")
        try:
            page.wait_for_selector('#addressSelect option[value*="/house-prices/details/"]', state="attached", timeout=20000)
        except PlaywrightTimeoutError:
            raise AddressNotFoundError(f"Rightmove found no addresses for postcode {postcode}.")
        options = page.eval_on_selector_all(
            "#addressSelect option",
            "os => os.filter(o => o.value).map(o => [o.value, o.textContent.replace(/\\s+/g, ' ').trim()])",
        )
        logger.info("Rightmove: %d addresses for the postcode", len(options))  # RR4: never the postcode
        return [tuple(o) for o in options]

    def _valuation_flow(self, page, address: str, postcode: str, result: RightmoveResult, proxy,
                        wait_for_login: bool = False):
        options = self._lookup_postcode(page, postcode)
        idx = match_address(address, [text for _, text in options])
        if idx is None:
            raise AddressNotFoundError(
                f"'{address}' is not in Rightmove's address list for {postcode}. "
                f"Pick one of the {len(options)} candidates and search again with that exact address.",
                candidates=[text for _, text in options],
            )
        url, text = options[idx]
        result.matched_address, result.details_url = text, url
        result.proxy_used = proxy["label"] if proxy else None
        logger.info("Rightmove: matched address %d of %d", idx + 1, len(options))  # RR4: never the address

        self._open_details(page, url)
        body = self._reveal_estimate(page, wait_for_login=wait_for_login)
        if page.evaluate(_EXPAND_HISTORY_JS):
            page.wait_for_timeout(800)
            body = page.inner_text("body")

        for key, value in parse_estimate(body).items():
            setattr(result, key, value)
        result.sale_history = [r.__dict__ for r in parse_sale_history(body)]

        if self.take_screenshot:
            result.screenshot_url = self._screenshot(page, postcode)
        if result.estimate:
            # An estimate means we are signed in: save the login (first time) or
            # keep it fresh (Rightmove rotates its session cookies)
            try:
                SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
                # Atomic (Stage 11b): a job loading the session never reads a
                # half-written file. Same bytes as storage_state(path=...).
                atomic_write_json(SESSION_FILE, page.context.storage_state())
            except Exception as e:
                logger.warning("Rightmove: could not refresh saved session: %s", e)
        if not result.estimate:
            result.debug_html_path = self._save_debug(page, postcode)
            result.error = (
                "Rightmove did not show an estimate for this property "
                "(it may be a new build, commercial, or have no sale history)."
            )

    def _open_details(self, page, url: str):
        """Step 2b: choose the address the way a user does; navigate directly if that does nothing."""
        page.select_option("#addressSelect", value=url)
        try:
            page.wait_for_url(re.compile(r"/house-prices/details/"), timeout=15000)
            page.wait_for_load_state("domcontentloaded")
            self._clear_cookie_banner(page)
        except PlaywrightTimeoutError:
            logger.info("Rightmove: selecting the address did not navigate; opening it directly")
            self._goto(page, url, referer=TARGET_URL)

    def _reveal_estimate(self, page, timeout_s: int = 45, wait_for_login: bool = False) -> str:
        """
        Step 3: answer the questionnaire if shown, until the estimate card appears.
        If Rightmove asks to sign in: raise LoginRequiredError, or with
        wait_for_login (visible browser) wait for the person to sign in.
        """
        deadline = time.monotonic() + (self.login_wait_s if wait_for_login else timeout_s)
        answered = False
        login_seen = False
        reanswered = False
        auto_login_tried = False
        body = ""
        while time.monotonic() < deadline:
            try:
                body = page.inner_text("body")
            except PlaywrightError:
                body = ""  # page mid-navigation
            if parse_estimate(body):
                return body
            login_wall = _LOGIN_WALL_MARK in body and (answered or _QUESTIONNAIRE_MARK not in body)
            # Automatic sign-in only in the hidden run; in the visible window a
            # person signs in (typing for them is what sets off the robot check)
            if login_wall and self.email and self.password and not auto_login_tried and not wait_for_login:
                auto_login_tried = True
                login_seen = True
                outcome = self._auto_login(page)
                logger.info("Rightmove automatic sign-in: %s", outcome)
                if outcome == "captcha":
                    self._save_debug(page, "captcha")
                    raise LoginRequiredError(
                        "Rightmove showed a 'not a robot' security check during sign-in, which only a "
                        "person can complete. Run the search from your own computer and sign in in the "
                        "window that opens (or run `python -m scrapers.rightmove.login`); the login is "
                        "then saved and reused."
                    )
                # Give the sign-in and the page refresh time to finish
                deadline = max(deadline, time.monotonic() + 40)
                page.wait_for_timeout(1500)
                continue
            if login_wall and auto_login_tried and not wait_for_login and time.monotonic() < deadline - 15:
                # Sign-in submitted; the panel can take a moment to close
                page.wait_for_timeout(1000)
                continue
            if login_wall and not wait_for_login:
                if auto_login_tried:
                    self._save_debug(page, "auto_login_failed")
                    raise LoginRequiredError(
                        "Automatic Rightmove sign-in did not work. Check RIGHTMOVE_EMAIL and "
                        "RIGHTMOVE_PASSWORD in .env; if Rightmove asked for a verification code, "
                        "sign in once by hand with `python -m scrapers.rightmove.login`."
                    )
                self._save_debug(page, "login_wall")
                raise LoginRequiredError(
                    ("Rightmove asked to sign in again: the saved login has expired. "
                     if SESSION_FILE.exists() else
                     "Rightmove only shows the estimate to signed-in users. ")
                    + "Run it from your own computer to get a sign-in window, or run "
                    "`python -m scrapers.rightmove.login` in the backend folder."
                )
            if login_wall and wait_for_login:
                if not login_seen:
                    logger.info("Rightmove: waiting for sign-in in the browser window")
                login_seen = True
                try:
                    page.evaluate(_BANNER_JS, _SIGN_IN_PANEL_TEXT)  # idempotent
                except PlaywrightError:
                    pass
            # Answer the questions the first time they show, and once more after
            # the person has signed in (the sign-in panel closes back onto them).
            first_time = not answered
            after_sign_in = login_seen and not reanswered and _LOGIN_WALL_MARK not in body
            if _QUESTIONNAIRE_MARK in body and (first_time or after_sign_in):
                if after_sign_in:
                    reanswered = True
                    page.wait_for_timeout(2000)  # let the page settle after sign-in
                for question, answer in _QUESTIONNAIRE_ANSWERS:
                    outcome = page.evaluate(_ANSWER_RADIO_JS, [question, answer])
                    logger.info("Rightmove questionnaire: %r -> %r: %s", question, answer, outcome)
                    page.wait_for_timeout(300)
                submit_btn = page.evaluate_handle(
                    _FIND_QUESTIONNAIRE_SUBMIT_JS, [q for q, _ in _QUESTIONNAIRE_ANSWERS]
                ).as_element()
                if submit_btn:
                    submit_btn.click()
                    logger.info("Rightmove questionnaire submit: clicked %r", submit_btn.inner_text())
                else:
                    logger.warning("Rightmove questionnaire submit: button not found")
                answered = True
            page.wait_for_timeout(1000)
        return body

    # ── Sign-in with a person present ────────────────────────────────────────

    def is_signed_in(self, page) -> bool:
        """Header shows "My Rightmove" instead of "Sign in" (both buttons stay in the
        DOM; only their visibility toggles, so visibility is what's checked, not
        text). Fallback: left the sign-in form."""
        try:
            if page.is_visible(_HEADER_SIGNED_IN):
                return True
            if page.is_visible(_HEADER_ACCOUNT):
                return False
            return ("login" not in page.url.lower()
                    and not page.is_visible(_EMAIL_INPUT) and not page.is_visible(_PASSWORD_INPUT))
        except PlaywrightError:
            return False  # page mid-navigation

    def save_session(self, page) -> None:
        SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
        # Atomic (Stage 11b); same bytes as storage_state(path=...).
        atomic_write_json(SESSION_FILE, page.context.storage_state())
        logger.info("Rightmove: login saved to %s", SESSION_FILE)

    def assisted_login(self, page, timeout_s: int) -> bool:
        """
        In a visible window: open Rightmove's sign-in page, fill the email and
        press Continue, fill the password when its box appears, and wait for the
        person to complete any security check. Returns True once signed in (and
        saves the login). Never solves or skips a security check itself.
        """
        self._goto(page, LOGIN_URL)
        try:
            page.wait_for_selector(_EMAIL_INPUT, timeout=15000)
        except PlaywrightTimeoutError:
            pass  # already signed in, or the page changed: checked below
        if self.is_signed_in(page):
            self.save_session(page)
            return True

        email_sent = password_sent = False
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                page.evaluate(_BANNER_JS, _LOGIN_PAGE_TEXT)
                if self.email and not email_sent and page.is_visible(_EMAIL_INPUT):
                    if not page.input_value(_EMAIL_INPUT):
                        page.fill(_EMAIL_INPUT, self.email)
                    page.click(_EMAIL_SUBMIT)
                    email_sent = True
                    logger.info("Rightmove sign-in: email entered, Continue pressed")
                if self.password and not password_sent and page.is_visible(_PASSWORD_INPUT):
                    if not page.input_value(_PASSWORD_INPUT):
                        page.fill(_PASSWORD_INPUT, self.password)
                    page.press(_PASSWORD_INPUT, "Enter")
                    password_sent = True
                    logger.info("Rightmove sign-in: password entered and submitted")
            except PlaywrightError:
                pass  # page navigating between steps
            if self.is_signed_in(page):
                page.wait_for_timeout(1500)  # let the login cookies settle
                self.save_session(page)
                return True
            page.wait_for_timeout(1000)
        logger.warning("Rightmove: sign-in not completed within %ds", timeout_s)
        return False

    def _auto_login(self, page) -> str:
        """
        Fill Rightmove's sign-in panel: email -> Continue -> password -> submit.
        Returns a short outcome for the log. Never logs the password.
        """
        # :visible so a hidden email box elsewhere on the page (newsletter etc.) is skipped
        email_sel = ", ".join(f"{s}:visible" for s in (
            "input[type=email]", "input[autocomplete=email]", "input[autocomplete=username]",
            "input[name*=email i]", "input[id*=email i]",
        ))
        password_sel = "input[type=password]:visible"
        try:
            page.wait_for_selector(email_sel, timeout=10000)
            page.fill(email_sel, self.email)
            page.press(email_sel, "Enter")
            # Wait for the password box; stop at once if the robot check appears.
            # Halfway, click the panel's Continue in case Enter did not submit.
            clicked_continue = False
            deadline = time.monotonic() + 20
            while True:
                if _captcha_shown(page):
                    return "captcha"
                if page.is_visible(password_sel):
                    break
                if time.monotonic() > deadline:
                    return "form not as expected (no password box after the email)"
                if not clicked_continue and time.monotonic() > deadline - 14:
                    clicked_continue = True
                    btn = page.evaluate_handle(
                        _FIND_NEAREST_BUTTON_JS, "input[type=email], input[name*=email i], input[id*=email i]"
                    ).as_element()
                    if btn:
                        btn.click()
                    logger.info("Rightmove sign-in: email Continue -> %s", "clicked" if btn else "no-button")
                page.wait_for_timeout(500)

            page.fill(password_sel, self.password)
            page.press(password_sel, "Enter")
            page.wait_for_timeout(1500)
            if _captcha_shown(page):
                return "captcha"
            if page.is_visible(password_sel):
                btn = page.evaluate_handle(_FIND_NEAREST_BUTTON_JS, "input[type=password]").as_element()
                if btn:
                    btn.click()
                logger.info("Rightmove sign-in: password submit -> %s", "clicked" if btn else "no-button")
            return "submitted for " + self.email.split("@")[0][:2] + "***@" + self.email.split("@")[-1]
        except PlaywrightTimeoutError as e:
            return f"form not as expected ({str(e).splitlines()[0][:120]})"

    # ── Evidence ─────────────────────────────────────────────────────────────

    def _screenshot(self, page, postcode: str) -> Optional[str]:
        try:
            from app.core.s3 import upload_screenshot_to_s3_sync
            name = evidence_name(f"rightmove_{postcode.replace(' ', '')}", ".png")
            return upload_screenshot_to_s3_sync(page.screenshot(full_page=True), name)
        except Exception as e:
            logger.warning("Rightmove screenshot failed (non-fatal): %s", e)
            return None

    def _save_debug(self, page, postcode: str) -> Optional[str]:
        """Keep the page so the parser can be fixed if Rightmove changes its layout."""
        try:
            DEBUG_DIR.mkdir(parents=True, exist_ok=True)
            # One unique stem per save (Stage 2 helper): jobs in the same second
            # never overwrite or mix each other's .html/.txt/.png.
            stem = DEBUG_DIR / evidence_name(postcode.replace(' ', ''), "")
            stem.with_suffix(".html").write_text(page.content(), encoding="utf-8")
            stem.with_suffix(".txt").write_text(page.inner_text("body"), encoding="utf-8")
            page.screenshot(path=str(stem.with_suffix(".png")), full_page=True)
            # RR4: the file name holds the postcode -- the folder only.
            logger.warning("Rightmove: no estimate parsed; page saved to %s", DEBUG_DIR)
            return str(stem.with_suffix(".html"))
        except Exception as e:
            logger.warning("Rightmove debug save failed: %s", e)
            return None
