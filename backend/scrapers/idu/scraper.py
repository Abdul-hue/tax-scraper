from __future__ import annotations

from typing import List, Optional
from pathlib import Path
import logging
import re
import time
from urllib.parse import urlparse, parse_qs, urljoin

from playwright.sync_api import sync_playwright, Page, BrowserContext
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from app.core.s3 import upload_screenshot_to_s3_sync

from .models import IDUConfig, IDUResult, PEPEntry
from . import session as session_mod
from . import parser as parser_mod
from ..common.browser import get_browser_args
from ..common.naming import evidence_name, unique_stamp
from .address_match import NoAddressMatchError, match_address_link
from .checks import InvalidSearchError, normal_gender
from . import otp_guard, same_person, speed, survey, trusted_device

logger = logging.getLogger(__name__)

#: Failures `IDUScraper.search` answers at once rather than retrying: the
#: same data gives the same answer, or a retry would ask for another code.
_NOT_RETRIED = (NoAddressMatchError, InvalidSearchError,
                otp_guard.LoginFailedError, otp_guard.LoginBlockedError)

#: How long the results may take after Search is pressed. Search is pressed
#: ONCE per request (a search may be billed), so a slow answer is waited for
#: instead of being asked for again: before, three presses of 15 s each.
RESULTS_TIMEOUT_MS = 45000

#: A refused one-time code is tried again only when the first try took no longer
#: than this, so the whole search still fits in the caller's 300 s.
LOGIN_RETRY_MAX_FIRST_TRY_S = 60

#: What a login shows once no code is needed: the conflict page or the dashboard.
_LOGGED_IN_PAGES = '[data-testid="accept"], #hd-logout-button, .newSearch'


class NoAddressListError(Exception):
    """TraceSmart listed no address for the postcode. Search is not pressed --
    with no address selected it does nothing -- so trying again is free."""


def _file_identity(path) -> tuple | None:
    """(inode, mtime_ns, size) of ``path``, or None if it is missing. A session
    file is only ever replaced whole (atomic ``save_session``), so a new save
    always changes this."""
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


class IDUScraper:
    """Playwright scraper for idu.tracesmart.co.uk

    Session persistence: manual MFA once, then cookies saved.
    """

    # Absolute path to the session file, relative to this module's directory
    _DEFAULT_SESSION_FILE: str = str(
        Path(__file__).parent.parent.parent / "output" / "sessions" / "idu_session.json"
    )

    #: True only between a login check that opened the search form itself and
    #: the search that fills it in.
    _form_open = False

    def __init__(
        self,
        username: str,
        password: str,
        session_file: str = None,
        headless: bool = None,
        output_dir: str = None,
        retry_limit: int = 3,
        slow_mo_ms: int = 0,
    ) -> None:
        self.username = username
        self.password = password
        self.session_file = session_file or self._DEFAULT_SESSION_FILE
        _default_output = Path(__file__).parent.parent.parent / "output"
        self.output_dir = Path(output_dir) if output_dir else _default_output
        self.retry_limit = retry_limit
        self.slow_mo_ms = slow_mo_ms
        self.otp_used = False
        import os
        from dotenv import load_dotenv
        load_dotenv()
        if headless is None:
            # Check for IDU-specific headless setting first, then global
            env_val = os.getenv("IDU_HEADLESS", os.getenv("HEADLESS", "True")).lower()
            self.headless = (env_val == "true")
        else:
            self.headless = headless

        self.browser = None
        self.context = None
        self.page = None
        self.playwright = sync_playwright().start()
        try:
            self.browser = self.playwright.chromium.launch(
                headless=self.headless,
                slow_mo=self.slow_mo_ms,
                args=get_browser_args()
            )
            self.context: BrowserContext = self.browser.new_context(
                viewport={"width": 1280, "height": 800},
                user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
                            " AppleWebKit/537.36 (KHTML, like Gecko)"
                            " Chrome/114.0.0.0 Safari/537.36"),
            )
            survey.hide(self.context)
            self.page: Page = self.context.new_page()
        except BaseException:
            # A partial start (guide 11f, L9): close what was opened and stop
            # Playwright, or the browser lives on and this worker thread can
            # never start Playwright again. `close` ignores what was not opened
            # (None.close() raises, and every step of `close` catches).
            self.close()
            raise

    def _ensure_logged_in(self) -> None:
        try:
            # ----------------------------------------------------------------
            # Try to restore a saved session first — this is the fast path
            # that avoids login + OTP on every run.
            # ----------------------------------------------------------------
            loaded = session_mod.load_session(self.context, self.session_file)
            stale_file = None
            if loaded:
                logged_in = session_mod.opens_search_form(self.page) if speed.skip_dashboard() else None
                if logged_in:
                    self._form_open = True
                    return
                if logged_in is None and session_mod.is_session_valid(self.page):
                    logger.info("Session restored from file — skipping login entirely")
                    return
                else:
                    # Session file exists but is expired/invalid. It is NOT
                    # deleted here, outside the login lock (guide 11b, Q7):
                    # another worker may have just saved a fresh session in its
                    # place. Remember which file was found invalid; it is
                    # deleted below, under the lock, only if it is still that file.
                    logger.info("Saved session is invalid or expired — re-logging in")
                    stale_file = _file_identity(self.session_file)

            # ----------------------------------------------------------------
            # Full login flow (only runs when no valid session exists).
            #
            # Wrapped in a cross-process file lock: production runs
            # `uvicorn --workers 2`, so without this, two worker processes
            # could each decide the session is missing/expired at the same
            # time and BOTH click "Send OTP" — firing multiple OTP emails
            # for the same account, which is what trips Tracesmart's
            # account lock. The lock serializes login across every worker
            # (and every process on the box), not just threads in this one.
            # ----------------------------------------------------------------
            # A recent failed login: answer now, before queueing for the lock
            # (`otp_guard.login_blocked`, 2026-11-13).
            self._refuse_if_login_blocked()
            with otp_guard.idu_login_lock():
                # Double-checked: another process may have logged in and
                # saved a fresh session while we were waiting for the lock.
                # Re-check before doing a full login of our own.
                if stale_file is not None and _file_identity(self.session_file) == stale_file:
                    # Unchanged since this run found it invalid: nobody saved a
                    # new session, so delete it (now under the lock) without a
                    # second validity check -- as fast as before this change.
                    session_mod.delete_session(self.session_file)
                elif session_mod.load_session(self.context, self.session_file):
                    if session_mod.is_session_valid(self.page):
                        logger.info(
                            "Session became valid while waiting for the login "
                            "lock (another process just logged in) — skipping login"
                        )
                        return
                    else:
                        session_mod.delete_session(self.session_file)

                # ⚠️ NO NEW LOGIN WHILE A RECENT ONE FAILED (2026-11-13), asked
                # again under the lock: the other worker may have failed while
                # this one waited. See `otp_guard.login_blocked`.
                self._refuse_if_login_blocked()
                self._code_requested = False
                self._trust_ticked = False
                trusted_device.apply(self.context, self.session_file)
                try:
                    self._login()
                except Exception as exc:
                    self._record_failed_login(exc)
                    raise
                otp_guard.clear_login_failure()
                if self._trust_ticked:
                    trusted_device.save(self.context, self.session_file)

                # ----------------------------------------------------------------
                # Save session so ALL future runs skip login entirely
                # ----------------------------------------------------------------
                session_mod.save_session(self.context, self.session_file)
                logger.info(
                    "Session saved to %s — next run will skip login and OTP",
                    self.session_file,
                )
                return

        except otp_guard.LoginBlockedError:
            raise                   # already logged once, with why (`_refuse_if_login_blocked`)
        except Exception:
            logger.exception("Error during login flow")
            raise

    def _refuse_if_login_blocked(self) -> None:
        """Raise `otp_guard.LoginBlockedError` while a recent failed login
        blocks new ones -- the search answers at once instead of asking
        TraceSmart for another one-time code."""
        blocked = otp_guard.login_blocked()
        if blocked:
            logger.warning("[Scraper] Not logging in: %s", blocked)
            raise otp_guard.LoginBlockedError(blocked)

    def _record_failed_login(self, exc: Exception) -> None:
        """A login that failed AFTER asking for a one-time code stops new
        logins for a while (`otp_guard.mark_login_failed`); one that failed
        before (the login page did not load) cost no code and is not recorded."""
        if not getattr(self, "_code_requested", False):
            return
        if isinstance(exc, otp_guard.LoginFailedError):
            reason = str(exc)
        else:
            reason = f"the login failed after a one-time code was requested ({str(exc)[:120]})"
        otp_guard.mark_login_failed(reason)

    def _code_still_wanted(self, wait_s: float = 10.0) -> bool:
        """After a code was submitted: True when TraceSmart still shows its
        "send a code" or "enter the code" page. A page that is only slow to
        move on is given ``wait_s``; a login that worked returns at once."""
        deadline = time.monotonic() + wait_s
        while True:
            shown = any(self.page.locator(f'[data-testid="{name}"]').first.is_visible()
                        for name in ("otp-code", "otp-send"))
            if not shown:
                return False
            if time.monotonic() >= deadline:
                return True
            self.page.wait_for_timeout(500)

    def _page_says(self) -> str:
        """The page's heading and any error message, for the log and the error.
        Email addresses and long numbers are masked. Never raises."""
        try:
            texts = self.page.locator(
                'h1, h2, [role="alert"], [class*="error" i]').all_inner_texts()
            text = " | ".join(dict.fromkeys(" ".join(t.split()) for t in texts if t.strip()))
            text = re.sub(r"\S+@\S+", "<email>", text)
            return re.sub(r"\d{4,}", "<number>", text)[:150]
        except Exception:
            return ""

    def _login(self) -> None:
        """`_full_login`, tried ONCE more with a fresh code when TraceSmart did
        not accept the first (2026-12-29): one refused code should not pause IDU
        for everyone. Any other failure, or a second refusal, is raised, and
        the caller starts the pause -- at most two codes per failed login.

        Not retried when the first try was already slow: the caller (CAT,
        nginx) gives up after 300 s, and the retry first waits out
        `otp_guard.OTP_MIN_INTERVAL_SECONDS` since the last code."""
        self._refused_code = None
        started = time.monotonic()
        try:
            self._full_login()
            return
        except otp_guard.CodeRefusedError:
            took = time.monotonic() - started
            if took > LOGIN_RETRY_MAX_FIRST_TRY_S:
                logger.warning("[Scraper] One-time code not accepted after %.0fs: too late to try again", took)
                raise
        logger.warning("[Scraper] One-time code not accepted: trying once more with a fresh code")
        # A half-finished login would open on the code page, not the login page.
        self.context.clear_cookies()
        self._full_login(code_timeout_s=60.0)

    def _enter_emailed_code(self, _otp_trigger_time: float, code_timeout_s: float) -> None:
        """Step 3: the code from the email, on the code page. Raises when none
        arrives or TraceSmart does not accept it."""
        from .otp_email import fetch_otp_from_email
        logger.info("OTP field detected — auto-fetching from email...")
        code = fetch_otp_from_email(
            poll_interval=5.0,
            timeout=code_timeout_s,
            since_timestamp=_otp_trigger_time,
        )
        if code and code == getattr(self, "_refused_code", None):
            raise otp_guard.LoginFailedError(
                "no new one-time code arrived, only the one IDU did not accept")
        if code:
            # ⚠️ Never the code itself in the log (2026-11-13).
            logger.info("Auto-injecting the emailed one-time code (%d digits)", len(code))
            self.page.fill('[data-testid="otp-code"]', code)
            if trusted_device.enabled():
                self._trust_ticked = trusted_device.tick(self.page)
            self.page.click('[data-testid="otp-submit"]')
            try:
                self.page.wait_for_load_state("networkidle", timeout=30000)
            except Exception:
                logger.debug("Network did not go idle after OTP submission, proceeding anyway")
        else:
            # A LoginFailedError: not retried in this search, and it pauses
            # new logins (`_record_failed_login`) -- each retry asked for
            # another code (101 on 2026-11-13).
            raise otp_guard.LoginFailedError(
                "the one-time code email was not found in the code mailbox within "
                f"{code_timeout_s:.0f} seconds (OTP not received)"
            )

        # Asking for a code again = the one just entered was not accepted.
        # Stop here: anything clicked on that page could request another code.
        if self._code_still_wanted():
            logger.error("[Scraper] One-time code not accepted. URL: %s | Page says: %s",
                         self.page.url.split("?")[0], self._page_says() or "(nothing)")
            self._refused_code = code
            raise otp_guard.CodeRefusedError(
                "IDU did not accept the one-time code and asked for a code again")

    def _full_login(self, code_timeout_s: float = 120.0) -> None:
        """Steps 1-5 of a fresh login: credentials, the one-time code from
        email, any MFA / conflict page, and the dashboard. Raises on failure;
        sets `self._code_requested` once TraceSmart has been asked for a code.
        Called only under `otp_guard.idu_login_lock()` (`_ensure_logged_in`)."""
        # Step 1 — Go to login page
        logger.info("Starting full login flow...")
        self.page.goto("https://sso.tracesmart.co.uk/login/idu", timeout=30000)
        self.page.wait_for_selector("#username", timeout=20000)
        self.page.fill("#username", self.username)
        self.page.fill("#password", self.password)
        self.page.click('input[data-testid="sign-in"]')

        # Step 2 — Handle "Send One Time Password" page
        _otp_trigger_time = time.time()  # marks when OTP was triggered
        try:
            otp_send_btn = self.page.locator('[data-testid="otp-send"]')
            # ⚠️ `wait_for`, NOT `is_visible(timeout=...)` (2026-11-13): in
            # Playwright 1.44 `is_visible` ignores its timeout and answers at
            # once, so a send page still loading read as "no button" and no
            # code was ever requested.
            try:
                # Whichever page comes first: a trusted device gets no send page.
                self.page.locator(
                    f'[data-testid="otp-send"], [data-testid="otp-code"], {_LOGGED_IN_PAGES}'
                ).locator("visible=true").first.wait_for(timeout=5000)
                send_shown = otp_send_btn.first.is_visible()
            except Exception:
                send_shown = False
            if send_shown:
                if not otp_guard.otp_send_allowed():
                    # An OTP was requested very recently — elsewhere,
                    # or by an earlier attempt in this same task's
                    # retry loop. We must NOT skip the click though:
                    # this is a freshly-loaded page that has never
                    # sent its own OTP, and Tracesmart only reveals
                    # [data-testid="otp-code"] after *this* page
                    # clicks "Send OTP" — skipping it here means the
                    # wait below times out deterministically, every
                    # time. Instead, wait out the rest of the
                    # cooldown so we still respect the same minimum
                    # spacing between real sends, then send from here.
                    wait_for = otp_guard.OTP_MIN_INTERVAL_SECONDS - otp_guard.seconds_since_last_otp()
                    if wait_for > 0:
                        logger.info(
                            "OTP cooldown active — waiting %.0fs before sending "
                            "from this page...", wait_for,
                        )
                        time.sleep(wait_for)
                logger.info("Clicking 'Send One Time Password' automatically...")
                _otp_trigger_time = time.time()
                otp_send_btn.click()
                self._code_requested = True
                otp_guard.mark_otp_sent()
                self.page.wait_for_load_state("networkidle", timeout=15000)
            else:
                logger.debug("OTP send button not found — may not be required")
        except Exception:
            logger.debug("OTP send page not shown, continuing...")

        # Step 3 — Handle OTP input (fully automated via email)
        # A trusted device (`trusted_device`) is asked for no code: it lands on
        # the conflict page or the dashboard, and goes on to Step 4.
        self.page.locator(f'[data-testid="otp-code"], {_LOGGED_IN_PAGES}').locator(
            "visible=true").first.wait_for(timeout=10000)
        if self.page.locator('[data-testid="otp-code"]').first.is_visible():
            # The code field is up: TraceSmart has sent (or is sending) a code.
            self._code_requested = True
            self._enter_emailed_code(_otp_trigger_time, code_timeout_s)
        else:
            logger.info("[Scraper] IDU asked for no one-time code")

        # Step 4 — Handle /mfa/ intermediate page (device trust / additional MFA step)
        if "/mfa/" in self.page.url or "/sso/" in self.page.url:
            logger.warning("[Scraper] Still on MFA/SSO page after OTP: %s", self.page.url)
            try:
                # RR4: the page HTML is never logged (it can hold the account's details).
                logger.warning("[Scraper] MFA page HTML: %d characters (not logged)",
                               len(self.page.content()))
                buttons = self.page.locator("button, input[type=submit]").all()
                for btn in buttons:
                    try:
                        logger.warning(
                            "[Scraper] Visible element: tag=%s text=%r visible=%s",
                            btn.evaluate("el => el.tagName"),
                            btn.inner_text() if btn.is_visible() else "(hidden)",
                            btn.is_visible(),
                        )
                    except Exception:
                        pass
            except Exception as log_err:
                logger.warning("[Scraper] Could not log MFA page details: %s", log_err)

            mfa_handled = False
            try:
                for keyword in ["Continue", "Accept", "Confirm", "Proceed"]:
                    btn = self.page.get_by_role("button", name=keyword)
                    if btn.is_visible(timeout=3000):
                        logger.info("[Scraper] Clicking MFA button: %s", keyword)
                        btn.click()
                        self.page.wait_for_load_state("networkidle", timeout=15000)
                        mfa_handled = True
                        break
                if not mfa_handled:
                    # ⚠️ NEVER CLICK A BUTTON WITHOUT KNOWING WHAT IT DOES. The
                    # first one on the page used to be clicked here; on
                    # 2026-12-29 that led to a page saying another code had
                    # been sent.
                    logger.warning("[Scraper] MFA page not recognised, nothing clicked. Page says: %s",
                                   self._page_says() or "(nothing)")
            except Exception as mfa_err:
                logger.warning("[Scraper] MFA handler error: %s", mfa_err)

            if "/mfa/" in self.page.url or "/sso/" in self.page.url:
                logger.error(
                    "[Scraper] STILL on MFA/SSO page after handler. URL: %s | Title: %s",
                    self.page.url,
                    self.page.title(),
                )

        # Step 4b — Handle conflict / concurrent-session page automatically
        try:
            # Whichever comes first: with the dashboard up there is no conflict
            # page to wait 8 s for.
            self.page.locator(_LOGGED_IN_PAGES).locator("visible=true").first.wait_for(timeout=8000)
            if not self.page.locator('[data-testid="accept"]').first.is_visible():
                raise LookupError("no conflict page")
            print("Conflict page detected — accepting automatically...")
            self.page.click('[data-testid="accept"]')
            self.page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass

        # Step 5 — Verify we are now logged in
        logger.info(f"Final login check at URL: {self.page.url}")
        try:
            try:
                self.page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                logger.debug("Network did not go idle during final login check, proceeding with indicator check")

            dashboard_indicator = self.page.locator("#hd-logout-button, .newSearch").or_(
                self.page.get_by_text("You are logged in")
            ).first
            dashboard_indicator.wait_for(state="visible", timeout=20000)
            logger.info("Dashboard detected successfully")
        except Exception as e:
            try:
                logger.error(
                    f"Dashboard detection failed. URL: {self.page.url}, "
                    f"Title: {self.page.title()}"
                )
            except Exception:
                logger.error("Dashboard detection failed. Page was already closed.")
            says = self._page_says()
            raise otp_guard.LoginFailedError(
                f"the login did not reach the TraceSmart dashboard after "
                f"{'the one-time code' if self._code_requested else 'signing in'} ({f'page says: {says[:60]}; ' if says else ''}Login failed — dashboard not detected after MFA: {str(e)[:120]})"
            )

    def _click_address_match_link(self, house: str, postcode: str, street: str = "") -> None:
        """Find and click the correct address link in IDU's #addressmatch list.

        Delegates matching to :func:`match_address_link` which uses exact then
        token-based matching with an alphanumeric-suffix rule — preventing "1"
        from matching "10", "11", "21", etc.

        IDU stores the selected address internally by link id; #house/#street/#town
        remain empty after selection — this is expected behaviour.
        """
        try:
            self.page.wait_for_selector("#addressmatch a", timeout=10000)
        except PlaywrightTimeoutError:
            raise NoAddressListError("IDU did not list any address for this postcode") from None

        links = self.page.eval_on_selector_all(
            "#addressmatch a",
            "els => els.map(e => ({text: e.textContent.trim()}))",
        )

        # The street tells apart two addresses with the same house segment
        # (FLAT 7 in two buildings at one postcode) -- see match_address_link.
        best_idx, best_link = match_address_link(house, links, street=street)
        logger.info("Address match: clicking link %d of %d", best_idx, len(links))  # RR4: never the address
        self.page.locator("#addressmatch a").nth(best_idx).click()

        self.page.wait_for_selector("#confirm-yes", timeout=10000)
        try:
            self.page.check("#confirm-yes")
        except Exception:
            self.page.click("#confirm-yes")

    def _select_gender(self, gender: str) -> None:
        """Pick the form's own option for ``gender``. One the form does not have
        is refused at once: Playwright waits 30 s for it to appear."""
        wanted = normal_gender(gender)
        if not wanted:
            return
        try:
            options = self.page.eval_on_selector_all(
                "#gender option",
                "els => els.map(e => ({value: e.value, text: (e.textContent || '').trim()}))",
            )
        except Exception:
            options = None
        if isinstance(options, list) and options:
            for option in options:
                if wanted.lower() in (option["value"].lower(), option["text"].lower()):
                    if option["value"]:
                        self.page.select_option("#gender", value=option["value"])
                    else:
                        self.page.select_option("#gender", label=option["text"])
                    return
            known = ", ".join(o["text"] for o in options if o["value"] and o["text"])
            raise InvalidSearchError(f"The gender given is not on the IDU form. Use one of: {known}")
        self.page.select_option("#gender", wanted)

    # Tags every results-page control that could produce TraceSmart's report
    # PDF (mPDF-generated server-side, titled "IDU-<search_id>") and returns a
    # description of each so the choice — and any miss — shows up in the logs.
    _PDF_CANDIDATE_JS = """
        () => {
            const els = document.querySelectorAll(
                'a, button, input[type=button], input[type=submit], input[type=image], [onclick]'
            );
            const out = [];
            els.forEach((el, i) => {
                const text = (el.innerText || el.value || el.title || el.alt || '').trim().slice(0, 80);
                const href = el.getAttribute('href') || '';
                const onclick = el.getAttribute('onclick') || '';
                const blob = [text, href, onclick, el.id, String(el.className || ''),
                              el.title || '', el.getAttribute('data-testid') || ''].join(' ').toLowerCase();
                if (/pdf|download|export|print/.test(blob)) {
                    el.setAttribute('data-idu-pdf-candidate', String(i));
                    out.push({
                        idx: String(i), tag: el.tagName.toLowerCase(), text, href, onclick,
                        id: el.id || '', mentions_pdf: /pdf/.test(blob),
                        visible: !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length),
                    });
                }
            });
            return out;
        }
    """

    @staticmethod
    def _is_pdf(body: Optional[bytes]) -> bool:
        return bool(body) and body[:5] == b"%PDF-"

    def _fetch_pdf_url(self, url: str) -> Optional[bytes]:
        """GET *url* with the logged-in context's cookies; return it only if it is a PDF."""
        try:
            resp = self.context.request.get(url, timeout=30000)
            body = resp.body()
        except Exception as e:
            logger.info("IDU PDF: GET %s failed: %s", url, e)
            return None
        if resp.ok and self._is_pdf(body):
            return body
        logger.info(
            "IDU PDF: %s is not a PDF (status=%s, content-type=%s)",
            url, resp.status, resp.headers.get("content-type"),
        )
        return None

    def _click_for_pdf(self, selector: str, wait_s: float) -> Optional[bytes]:
        """Click *selector* and collect a PDF however TraceSmart delivers it:
        a download (same tab or popup), a popup showing the PDF, or a PDF
        network response."""
        downloads, popups, pdf_responses = [], [], []

        def on_download(dl):
            downloads.append(dl)

        def on_popup(p):
            popups.append(p)
            p.on("download", on_download)

        def on_response(resp):
            try:
                if "application/pdf" in (resp.headers.get("content-type") or "").lower():
                    pdf_responses.append(resp)
            except Exception:
                pass

        self.page.on("download", on_download)
        self.context.on("page", on_popup)
        self.context.on("response", on_response)
        try:
            self.page.locator(selector).first.click(timeout=5000)
            deadline = time.time() + wait_s
            while time.time() < deadline and not (downloads or pdf_responses):
                self.page.wait_for_timeout(250)

            for resp in pdf_responses:
                try:
                    body = resp.body()
                    if self._is_pdf(body):
                        return body
                except Exception:
                    pass  # download responses often have no retrievable body
            for dl in downloads:
                try:
                    body = Path(dl.path()).read_bytes()
                    if self._is_pdf(body):
                        return body
                    logger.info("IDU PDF: a download is not a PDF")  # RR4: its name can hold the subject's name
                except Exception as e:
                    logger.info("IDU PDF: could not read download: %s", e)
            for p in popups:
                if p.url and p.url != "about:blank":
                    body = self._fetch_pdf_url(p.url)
                    if body:
                        return body
            return None
        except Exception as e:
            logger.info("IDU PDF: clicking %s failed: %s", selector, e)
            return None
        finally:
            self.page.remove_listener("download", on_download)
            self.context.remove_listener("page", on_popup)
            self.context.remove_listener("response", on_response)
            for p in popups:
                try:
                    p.close()
                except Exception:
                    pass

    def _pdf_candidates(self) -> list:
        """The page's controls that could give the report PDF, best first."""
        candidates = self.page.evaluate(self._PDF_CANDIDATE_JS)
        # RR4: counts only -- a control's text or link can hold the subject's details.
        logger.info("IDU PDF: %d candidate control(s) on results page (%d mention a PDF)",
                    len(candidates), sum(1 for c in candidates if c.get("mentions_pdf")))
        # A bare window.print() button only opens the browser print dialog.
        candidates = [
            c for c in candidates
            if c["mentions_pdf"] or "window.print" not in (c["onclick"] + c["href"]).lower()
        ]
        candidates.sort(key=lambda c: (not c["mentions_pdf"], not c["visible"]))
        return candidates

    @staticmethod
    def _real_link(href: str) -> bool:
        return bool(href) and not href.lower().startswith(("javascript:", "#", "mailto:"))

    def _report_pdf_link(self) -> str:
        """The best candidate's link, if it is one that mentions a PDF. Never raises."""
        try:
            best = next(iter(self._pdf_candidates()), None)
            href = best["href"].strip() if best and best["mentions_pdf"] else ""
        except Exception as e:
            logger.info("IDU PDF: no early look at the PDF controls (%s)", type(e).__name__)
            return ""
        return href if self._real_link(href) else ""

    def _capture_report_pdf(self, budget_s: float = 45.0) -> Optional[bytes]:
        """Return TraceSmart's own report PDF for the results page currently
        open, or None. Never raises — the screenshot remains the fallback.

        Must run after the HTML/screenshot are captured: a candidate click
        may navigate the results tab away.
        """
        try:
            candidates = self._pdf_candidates()
        except Exception as e:
            logger.warning("IDU PDF: could not scan results page for PDF controls: %s", e)
            return None

        deadline = time.time() + budget_s
        for c in candidates[:4]:
            remaining = deadline - time.time()
            if remaining <= 2:
                break
            href = c["href"].strip()
            if self._real_link(href):
                # A real link: fetch it directly rather than navigating the tab.
                body = self._fetch_pdf_url(urljoin(self.page.url, href))
            elif c["visible"]:
                body = self._click_for_pdf(
                    f'[data-idu-pdf-candidate="{c["idx"]}"]', wait_s=min(15.0, remaining)
                )
            else:
                continue
            if body:
                logger.info("IDU PDF: captured report PDF (%d bytes) via candidate %s", len(body), c.get("idx"))
                return body

        logger.warning("IDU PDF: no TraceSmart report PDF captured from results page %s", self.page.url)
        return None

    def search(self, config: IDUConfig, screenshot: bool = False) -> IDUResult:
        """Run a single search for the provided config."""
        last_exc: Optional[Exception] = None
        search_pressed = False
        for attempt in range(1, self.retry_limit + 1):
            try:
                # Ensure the page and context are still open before trying to use them
                try:
                    if self.page.is_closed():
                        raise Exception("Page closed")
                    # quick check context is alive
                    _ = self.context.pages
                except Exception:
                    logger.info("Page or context was closed, re-initializing browser stack...")
                    # safely close everything first
                    for obj, method in [
                        (self, 'page'), (self, 'context'), (self, 'browser')
                    ]:
                        try:
                            getattr(self, method).close()
                        except Exception:
                            pass
                    
                    # re-initialize fresh
                    try:
                        self.browser = self.playwright.chromium.launch(
                            headless=self.headless, 
                            slow_mo=self.slow_mo_ms,
                            args=get_browser_args()
                        )
                        self.context = self.browser.new_context(
                            viewport={"width": 1280, "height": 800},
                            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
                                        " AppleWebKit/537.36 (KHTML, like Gecko)"
                                        " Chrome/114.0.0.0 Safari/537.36"),
                        )
                        survey.hide(self.context)
                        self.page = self.context.new_page()
                        logger.info("Browser stack re-initialized successfully")
                    except Exception as reinit_err:
                        logger.error(f"Failed to re-initialize browser: {reinit_err}")
                        raise

                from scrapers.idu.session_keeper import touch_activity
                touch_activity()

                steps = speed.StepTimes()
                self._form_open = False
                self._ensure_logged_in()
                steps.done("login_check")
                if not self._form_open:
                    self.page.goto(session_mod.SEARCH_FORM_URL, timeout=20000)
                self.page.wait_for_selector("#forename", timeout=20000)
                self._form_open = False

                # fill fields
                self.page.fill("#forename", config.forename or "")
                if config.middlename:
                    self.page.fill("#middlename", config.middlename)
                if config.surname:
                    self.page.fill("#surname", config.surname)
                if config.reference:
                    self.page.fill("#reference", config.reference)
                self.page.fill("#dd", config.dd or "")
                self.page.fill("#mm", config.mm or "")
                self.page.fill("#yyyy", config.yyyy or "")
                self._select_gender(config.gender)
                # address fields — clear house/street/town before Find Address;
                # IDU returns zero results if those fields are pre-filled.
                # The house value is used only for matching the pd-addresslink list.
                self.page.fill("#house", "")
                self.page.fill("#street", "")
                self.page.fill("#town", "")
                if config.postcode:
                    self.page.fill("#postcode", config.postcode)
                # contacts
                if config.email:
                    self.page.fill("#email", config.email)
                if config.email2:
                    self.page.fill("#email2", config.email2)
                if config.mobile:
                    self.page.fill("#mobile", config.mobile)
                if config.mobile2:
                    self.page.fill("#mobile2", config.mobile2)
                if config.landline:
                    self.page.fill("#landline", config.landline)
                if config.landline2:
                    self.page.fill("#landline2", config.landline2)

                self.page.click("#addchk")
                # ⚠️ AN ADDRESS IS PICKED EVEN WITH NO HOUSE (2026-11-04). With
                # no house this used to skip the pick and submit the form with
                # NO address selected; TraceSmart never searched, and the run
                # failed 15s later as "results page did not render" -- every
                # client at a named house. The whole address is matched
                # instead (`address_match.py`), or NoAddressMatchError says so.
                try:
                    self._click_address_match_link(config.house or "", config.postcode or "",
                                                   street=config.street or "")
                except (NoAddressMatchError, NoAddressListError):
                    raise
                except Exception:
                    logger.info("No addressmatch found; continuing")

                steps.done("form")
                settler = speed.Settler(self.page)

                # Set BEFORE the click: a click that fails may still have been sent.
                search_pressed = True
                self.page.click("#inputbut")

                # Wait for results page to fully render. #result-summary-status is
                # the SAME element parse_verdict() reads for every outcome — a
                # genuine "no match" still renders it (the text inside just says
                # "No Match Found"); it only fails to appear at all when something
                # went wrong before the results page was reached — dropped/expired
                # session redirecting to login or MFA, TraceSmart being slow or
                # down, or the page layout changing. So a timeout here is never a
                # legitimate zero-result search. Raise instead of fabricating a
                # clean "No Match Found" result, so it surfaces as a real
                # `error` on the returned IDUResult instead of masking the cause
                # as an ordinary no-match. It is not retried here: Search was
                # already pressed. CAT runs a failed check again later itself.
                logger.info("Form submitted, waiting for results to render...")
                try:
                    self.page.wait_for_selector("#result-summary-status", timeout=RESULTS_TIMEOUT_MS)
                except Exception:
                    current_url = self.page.url
                    try:
                        page_title = self.page.title()
                    except Exception:
                        page_title = "<unavailable>"
                    logger.warning(
                        "Results did not render within %ds (no #result-summary-status found). "
                        "URL: %s | Title: %s — treating as a failed search attempt, not a genuine no-match.",
                        RESULTS_TIMEOUT_MS // 1000, current_url, page_title,
                    )
                    raise RuntimeError(
                        f"IDU results page did not render after search submit "
                        f"(url={current_url!r}, title={page_title!r})"
                    )
                
                steps.done("results")
                settler.watch()
                # Ensure all dynamic result sections are fully loaded
                try:
                    self.page.wait_for_load_state("networkidle", timeout=15000)
                    settler.network_was_idle()
                except Exception:
                    logger.debug("Network did not go idle after results, proceeding anyway")

                # Safety buffer for dynamic components
                settler.wait(2000, needs="#res-sanction-body")
                steps.done("results_settled")

                # ── Step 1: Set viewport large for full capture ──────────────────
                self.page.set_viewport_size({"width": 1440, "height": 900})
                early_pdf = speed.EarlyPdf(self.page, settler, self._report_pdf_link() if settler.steps else "")
                speed.open_sections(self.page, settler)

                # ── Step 2: Try "Open All" button — most reliable expansion path ─
                try:
                    open_all = self.page.locator('input[value="Open All"]').first
                    if open_all.is_visible(timeout=3000):
                        open_all.click()
                        settler.wait(2500, sections_open=True)
                        logger.info("IDU: Clicked 'Open All' — all sections expanded")
                    else:
                        raise Exception("Open All button not visible")
                except Exception as e:
                    logger.warning(f"IDU: 'Open All' not found, falling back to per-heading: {e}")

                    # ── Step 3: Fallback — click each collapsed section heading ───
                    # A section is collapsed when its .icon-collapsed span is visible.
                    # The click target is the .res-profile-heading.hide-show-trigger element.
                    try:
                        collapsed_headings = self.page.locator(
                            '.res-profile-heading.hide-show-trigger'
                        ).all()

                        opened = 0
                        for heading in collapsed_headings:
                            try:
                                collapsed_icon = heading.locator('.icon-collapsed')
                                if collapsed_icon.is_visible(timeout=500):
                                    heading.click()
                                    opened += 1
                                    if not settler.fast:
                                        self.page.wait_for_timeout(400)
                                    logger.info(
                                        "IDU: Expanded section: %s",
                                        heading.inner_text()[:40].strip()
                                    )
                            except Exception:
                                pass

                        # The limit is what the one-by-one waits added up to.
                        if opened or not settler.steps:
                            settler.wait(1500 + (400 * opened if settler.fast else 0), sections_open=True)
                    except Exception as e2:
                        logger.warning(f"IDU: Per-heading fallback expansion failed: {e2}")

                # ── Step 4: Force PEP & Sanction open using confirmed IDs ────────
                # Confirmed selectors from live page HTML:
                #   heading: #res-sanction-profile-heading
                #   body:    #res-sanction-body
                #   collapsed state: .icon-collapsed visible inside heading
                try:
                    pep_heading = self.page.locator('#res-sanction-profile-heading')
                    pep_body = self.page.locator('#res-sanction-body')

                    pep_collapsed = pep_heading.locator('.icon-collapsed')
                    if pep_collapsed.is_visible(timeout=2000):
                        pep_heading.click()
                        settler.wait(1000)
                        logger.info("IDU: PEP & Sanction section force-opened via #res-sanction-profile-heading")

                    pep_body.wait_for(state='visible', timeout=5000)
                    logger.info("IDU: PEP & Sanction body (#res-sanction-body) confirmed visible")
                except Exception as e:
                    logger.warning(f"IDU: PEP & Sanction section check failed: {e}")

                # ── Step 5: Incremental scroll to trigger all lazy-rendered content
                try:
                    self.page.evaluate("""
                        ([stepMs, distance]) => {
                            return new Promise((resolve) => {
                                let totalHeight = 0;
                                const timer = setInterval(() => {
                                    window.scrollBy(0, distance);
                                    totalHeight += distance;
                                    if (totalHeight >= document.body.scrollHeight) {
                                        clearInterval(timer);
                                        resolve();
                                    }
                                }, stepMs);
                            });
                        }
                    """, [40 if settler.fast else 100, 900 if settler.steps else 500])   # 900: one screen
                    settler.wait(1000)
                    # Scroll back to top for a clean full-page screenshot
                    self.page.evaluate("window.scrollTo(0, 0)")
                    settler.wait(500)
                    logger.info("IDU: Incremental scroll complete — all content triggered")
                except Exception as e:
                    logger.warning(f"IDU: Scroll sequence failed: {e}")

                # Capture HTML *after* all sections are expanded
                html = self.page.content()
                steps.done("sections")

                # ── Step 6: Full-page screenshot ─────────────────────────────────
                # Unique per run (Stage 2 helper): two runs in one second never
                # share an S3 key.
                _ss_name = evidence_name("idu", ".png")
                screenshot_url = None
                screenshot_bytes = None
                try:
                    screenshot_bytes = self.page.screenshot(
                        full_page=True,
                        type='png',
                    )
                    logger.info(
                        "IDU: Full-page screenshot captured (%d bytes)",
                        len(screenshot_bytes),
                    )
                except Exception as e:
                    logger.warning(
                        f"IDU: full_page screenshot failed ({e}), trying tall clip fallback"
                    )
                    try:
                        screenshot_bytes = self.page.screenshot(
                            clip={"x": 0, "y": 0, "width": 1440, "height": 20000},
                            type='png',
                        )
                    except Exception as e2:
                        logger.warning(f"IDU: Clip fallback also failed: {e2}")

                steps.done("screenshot")
                # Uploads while the page is read and the PDF fetched; waited for below.
                if screenshot_bytes:
                    screenshot_link = speed.start_upload(
                        lambda: upload_screenshot_to_s3_sync(screenshot_bytes, _ss_name))

                soup = parser_mod.BeautifulSoup(html, "lxml")

                verdict, score = parser_mod.parse_verdict(soup)
                summary_items = parser_mod.mark_clean_checks(soup, parser_mod.parse_summary_table(soup))
                date_of_search = parser_mod.parse_date_of_search(soup)
                address_detail = parser_mod.parse_address_section(soup)
                credit_active = parser_mod.parse_credit_active(soup)
                dob_ver = parser_mod.parse_dob_verification(soup)
                pep_entries, sanction_result = parser_mod.parse_pep_sanctions(soup)
                mortality = parser_mod.parse_section_by_id(soup, "res-mortality-body")
                gone_away = parser_mod.parse_section_by_id(soup, "res-goneaway-body")
                ccj = parser_mod.parse_section_by_id(soup, "res-ccj-body")
                insolvency = parser_mod.parse_section_by_id(soup, "res-insolvency-body")
                company_director = parser_mod.parse_section_by_id(soup, "res-companydirector-body")
                search_activity = parser_mod.parse_section_by_id(soup, "res-searchactivity-body")
                address_links = parser_mod.parse_address_links(soup)
                property_detail = parser_mod.parse_property(soup)

                # extract search id
                parsed = urlparse(self.page.url)
                qs = parse_qs(parsed.query)
                search_id = qs.get("id", [""])[0]

                # ── Step 7: TraceSmart's own report PDF ──────────────────────────
                pdf_url = None
                steps.done("read")
                pdf_bytes = early_pdf.take() or self._capture_report_pdf()
                steps.done("pdf")
                if pdf_bytes:
                    _pdf_name = f"IDU-{search_id}.pdf" if search_id else f"IDU-{unique_stamp()}.pdf"
                    try:
                        pdf_url = upload_screenshot_to_s3_sync(
                            pdf_bytes, _pdf_name, content_type="application/pdf"
                        )
                        logger.info("IDU: Report PDF uploaded to S3: %s", pdf_url)
                    except Exception as e:
                        logger.warning("IDU: Report PDF S3 upload failed: %s", e)
                steps.done("pdf_upload")
                if screenshot_bytes:
                    try:
                        screenshot_url = screenshot_link()
                        logger.info("IDU: Screenshot uploaded to S3: %s", screenshot_url)
                    except Exception as e:
                        logger.warning("IDU: S3 upload failed: %s", e)
                steps.done("screenshot_upload")
                same_person.check(soup, config, search_id, pdf_bytes)
                steps.done("person_check")
                steps.log()

                result = IDUResult(
                    config = (config.__dict__ if hasattr(config, "__dict__") else {}),
                    scraped_at = time.strftime("%Y-%m-%d %H:%M:%S"),
                    search_id = search_id,
                    verdict = verdict,
                    score = score,
                    date_of_search = date_of_search,
                    summary_items = summary_items,
                    address_detail = address_detail,
                    credit_active = credit_active,
                    dob_verification = dob_ver,
                    mortality = mortality,
                    gone_away = gone_away,
                    pep_entries = pep_entries,
                    sanction_result = sanction_result,
                    ccj = ccj,
                    insolvency = insolvency,
                    company_director = company_director,
                    search_activity = search_activity,
                    address_links = address_links,
                    property_detail = property_detail,
                    screenshot_url = screenshot_url,
                    pdf_url = pdf_url,
                )

                return result

            except Exception as exc:  # per-attempt
                logger.warning("Search attempt %s failed: %s", attempt, exc)
                # A paused login never opened a page: nothing to capture.
                if not isinstance(exc, otp_guard.LoginBlockedError):
                    try:
                        fail_ss = evidence_name(f"idu_fail_attempt_{attempt}", ".png")
                        fail_bytes = self.page.screenshot(full_page=True)
                        fail_url = upload_screenshot_to_s3_sync(fail_bytes, fail_ss)
                        logger.info("Captured failure screenshot to S3: %s", fail_url)
                    except Exception as ss_err:
                        logger.warning(f"Failed to capture error screenshot: {ss_err}")
                last_exc = exc
                # No address matching the case is the same on every attempt --
                # retrying only delays the advisor's error by a minute a time.
                # ⚠️ Nor a failed or paused LOGIN (2026-11-13): each retry
                # logged in again and asked TraceSmart for another one-time code.
                # Nor anything after Search was pressed: the search may have run
                # and been billed, and a retry would press it again.
                if attempt < self.retry_limit and not search_pressed and not isinstance(exc, _NOT_RETRIED):
                    backoff = 2 ** attempt
                    time.sleep(backoff)
                    continue
                else:
                    # return result with error
                    res = IDUResult(config=(config.__dict__ if hasattr(config, "__dict__") else {}), scraped_at=time.strftime("%Y-%m-%d %H:%M:%S"))
                    res.error = str(last_exc)
                    return res

        # unreachable
        res = IDUResult(config=(config.__dict__ if hasattr(config, "__dict__") else {}), scraped_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        res.error = "Exceeded retries"
        return res

    def search_batch(self, configs: List[IDUConfig], screenshot: bool = False, save_xlsx: bool = False):
        """Process batch of configs and optionally save XLSX."""
        results = []
        total = len(configs)
        for i, cfg in enumerate(configs):
            logger.info("Processing %d/%d", i+1, total)  # RR4: never the name
            res = self.search(cfg, screenshot=screenshot)
            results.append(res)
            time.sleep(2)

        if save_xlsx:
            try:
                path = self.save_results_xlsx(results)
                logger.info("Saved XLSX to %s", path)
            except Exception:
                logger.exception("Failed to save XLSX")

        return results

    def save_results_xlsx(self, results: List[IDUResult], filename: Optional[str] = None):
        """Save results to an Excel file with Summary and PEP Detail sheets."""
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Border, Side

        wb = Workbook()
        ws1 = wb.active
        ws1.title = "Summary"
        ws2 = wb.create_sheet("PEP Detail")

        headers = [
            "Reference","Forename","Surname","DOB","Postcode",
            "Verdict","Score","Date of Search",
            "Electoral Roll","Tracesmart Register","Credit Active",
            "DOB Verification","PEP Alert","Mortality","Gone Away",
            "CCJ","Insolvency","Company Director",
            "PEP Count","Sanction Result","Error",
        ]
        ws1.append(headers)
        bold = Font(bold=True)
        header_fill = PatternFill(start_color="BDD7EE", end_color="BDD7EE", fill_type="solid")
        thin = Side(border_style="thin", color="000000")
        for col in range(1, len(headers)+1):
            cell = ws1.cell(row=1, column=col)
            cell.font = bold
            cell.fill = header_fill
            cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)

        pep_headers = [
            "Reference","Forename","Surname","DOB",
            "Match Score","PEP Name","Aliases","Last Updated",
            "Addresses","Country","Position","Reason",
        ]
        ws2.append(pep_headers)
        for cell in ws2[1]:
            cell.font = bold
            cell.fill = header_fill

        # populate
        for r in results:
            cfg = r.config or {}
            # find summary item statuses by label
            def lookup(label):
                for it in r.summary_items:
                    if it.label.lower() == label.lower():
                        return it.status
                return "not_checked"

            pep_count = len(r.pep_entries or [])
            row = [
                cfg.get("reference",""), cfg.get("forename",""), cfg.get("surname",""),
                f"{cfg.get('dd','')}/{cfg.get('mm','')}/{cfg.get('yyyy','')}", cfg.get("postcode",""),
                r.verdict, r.score, r.date_of_search,
                lookup("Electoral Roll"), lookup("Tracesmart Register"), lookup("Credit Active"),
                lookup("DOB Verification"), ("alert" if pep_count>0 else "pass"),
                lookup("Mortality"), lookup("Gone Away"),
                lookup("CCJ"), lookup("Insolvency"), lookup("Company Director"),
                pep_count, r.sanction_result, r.error or "",
            ]
            ws1.append(row)

            for pep in (r.pep_entries or []):
                prow = [
                    cfg.get("reference",""), cfg.get("forename",""), cfg.get("surname",""),
                    f"{cfg.get('dd','')}/{cfg.get('mm','')}/{cfg.get('yyyy','')}",
                    pep.match_score, pep.name, ", ".join(pep.aliases), pep.last_updated,
                    ", ".join(pep.addresses), pep.country, pep.position, pep.reason,
                ]
                ws2.append(prow)

        # autofit columns (naive)
        for ws in (ws1, ws2):
            for col in ws.columns:
                maxlen = 0
                for cell in col:
                    try:
                        val = str(cell.value or "")
                        if len(val) > maxlen:
                            maxlen = len(val)
                    except Exception:
                        pass
                width = min(50, max(10, maxlen + 2))
                ws.column_dimensions[col[0].column_letter].width = width
            ws.freeze_panes = "A2"

        if not filename:
            ts = time.strftime("%Y%m%d_%H%M%S")
            filename = str(self.output_dir / f"idu_results_{ts}.xlsx")
        else:
            filename = str(self.output_dir / filename)

        self.output_dir.mkdir(parents=True, exist_ok=True)
        wb.save(filename)
        return filename

    def close(self) -> None:
        try:
            self.page.close()
        except Exception:
            pass
        try:
            self.context.close()
        except Exception:
            pass
        try:
            self.browser.close()
        except Exception:
            pass
        try:
            self.playwright.stop()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
