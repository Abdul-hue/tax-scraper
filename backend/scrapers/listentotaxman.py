"""
Scraper/listentotaxman.py
─────────────────────────────────────────────────────────────────────────────
Production-grade Playwright scraper for https://www.listentotaxman.com

Uses Microsoft Playwright instead of Selenium — ships its own bundled
Chromium browser so Windows AppLocker / WDAC policies cannot block it.

Setup (one-time)
----------------
    pip install playwright beautifulsoup4 lxml
    python -m playwright install chromium

Usage
-----
    from Scraper import ListenToTaxmanScraper, ScrapeConfig

    config = ScrapeConfig(
        salary         = 2200,
        salary_period  = "month",
        tax_year       = "2025/26",
        region         = "UK",
        pension_amount = 0,   # no pension by default
        pension_type   = "£",
    )

    with ListenToTaxmanScraper() as scraper:
        result = scraper.scrape(config, screenshot=True, save_json=True)
        print(result.to_json())
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional

from bs4 import BeautifulSoup
from playwright.sync_api import Page, TimeoutError as PWTimeout, sync_playwright
from .common.browser import get_browser_args
from .common.adblock import ad_block_args
from .common.naming import evidence_name
from app.core.s3 import upload_screenshot_to_s3_sync

logger = logging.getLogger(__name__)

# ── literal types (mirrors every dropdown on the form) ────────────────────────
SalaryPeriod   = Literal["year", "month", "4weeks", "2weeks", "week", "day", "hour"]
PensionType    = Literal["£", "%"]
PensionRelief  = Literal["RAS", "Salary Sacrifice"]
StudentLoan    = Literal["No", "Plan 1", "Plan 2", "Plan 4", "Plan 5", "Postgraduate", "Scottish"]
AgeGroup       = Literal["under 65", "65-74", "75 and over", "female 60 - 65"]
Region         = Literal["UK", "Scotland", "England", "Wales", "Northern Ireland"]
NILetter       = Literal["A", "B", "C", "D", "E", "F", "G", "H", "J", "K", "L", "M", "N", "S", "V", "X", "Z"]

# The site's own <option value="..."> for the salary-period dropdown ('time').
# Not an arbitrary code — each value IS the number of pay periods per year
# for that frequency (1 annual, 12 monthly, 13 four-weekly, 26 fortnightly,
# 52 weekly, 260 daily, 1950 hourly), so it doubles as the periods-per-year
# multiplier _verify_gross_pay_reconciles uses to sanity-check the parsed
# result — one constant, not two dicts that could drift apart.
SALARY_PERIOD_MAP = {
    "year":   "1",
    "month":  "12",
    "4weeks": "13",
    "2weeks": "26",
    "week":   "52",
    "day":    "260",
    "hour":   "1950",
}


# ── input model ───────────────────────────────────────────────────────────────
@dataclass
class ScrapeConfig:
    """
    One field per form input visible on listentotaxman.com.
    Defaults mirror the site's own default values.
    """
    salary:          int           = 2200
    salary_period:   SalaryPeriod  = "month"
    tax_year:        str           = "2025/26"
    region:          Region        = "UK"
    age:             AgeGroup      = "under 65"
    ni_letter:       NILetter      = "A"
    student_loan:    StudentLoan   = "No"
    pension_amount:  float         = 0
    pension_type:    PensionType   = "£"
    pension_relief:  PensionRelief = "RAS"
    rental_income:   float         = 0
    rental_expenses: float         = 0
    allowances:      float         = 0
    tax_code:        str           = ""
    married:         bool          = False
    blind:           bool          = False
    no_ni:           bool          = False


# ── payslip row ───────────────────────────────────────────────────────────────
@dataclass
class PayslipRow:
    """One data row from the 'Your Payslip Wage' results table."""
    label:   str
    percent: str = ""
    yearly:  str = ""
    monthly: str = ""
    weekly:  str = ""


# ── result ────────────────────────────────────────────────────────────────────
@dataclass
class TaxResult:
    """
    Full scrape result — always returned.
    Check .success before consuming .payslip / .summary.
    Call .to_dict() or .to_json() to send as a backend API response.
    """
    config:          dict
    scraped_at:      str
    url:             str
    payslip:         list[dict]    = field(default_factory=list)
    summary:         dict          = field(default_factory=dict)
    screenshot_url:  Optional[str] = None
    error:           Optional[str] = None

    @property
    def success(self) -> bool:
        return self.error is None and bool(self.payslip)

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=False)


# ── scraper ───────────────────────────────────────────────────────────────────
class ListenToTaxmanScraper:
    """
    Playwright-based scraper for listentotaxman.com.

    Fills every form field dynamically, submits the form, waits for the
    payslip table to render, parses every row, and optionally saves a
    full-page screenshot and JSON file.

    Parameters
    ----------
    headless    : Run browser without a visible window (default True).
    output_dir  : Folder for screenshots and JSON output files.
    timeout_ms  : Max milliseconds to wait for page elements (default 20s).
    retry_limit : How many times to retry on transient failure (default 2).
    slow_mo_ms  : Milliseconds between Playwright actions — useful for
                  debugging; set to 0 in production (default 0).
    """

    URL = "https://www.listentotaxman.com"

    def __init__(
        self,
        headless:    bool       = None,
        output_dir:  str | Path = "output",
        timeout_ms:  int        = 20_000,
        retry_limit: int        = 2,
        slow_mo_ms:  int        = 0,
    ):
        import os
        from dotenv import load_dotenv
        load_dotenv()
        
        if headless is None:
            env_val = os.getenv("HEADLESS", "True").lower()
            headless = (env_val == "true")
        
        self.output_dir  = Path(output_dir)
        self.timeout_ms  = timeout_ms
        self.retry_limit = retry_limit
        self.slow_mo_ms  = slow_mo_ms
        self.output_dir.mkdir(parents=True, exist_ok=True)

        # Playwright context — kept open for the lifetime of this object.
        # A failure part-way through must close what was already opened:
        # the caller's `with` never reaches __exit__ when the constructor
        # raises, and a Playwright left running would also break the next
        # job on the same browser-executor thread.
        self._pw       = None
        self._browser  = None
        self._context  = None
        self._page     = None
        self._pw       = sync_playwright().start()
        try:
            self._browser  = self._pw.chromium.launch(
                headless = headless,
                slow_mo  = slow_mo_ms,
                args     = get_browser_args() + ad_block_args(),
            )
            logger.info("ListenToTaxmanScraper ready (headless=%s)", headless)
            self._context  = self._browser.new_context(
                viewport       = {"width": 1440, "height": 900},
                user_agent     = (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
            )
            self._page: Page = self._context.new_page()
        except BaseException:
            self.close()
            raise
        # Set by _wait_for_form — may point to an iframe if form is embedded
        self._active_frame = self._page
        self._salary_selector = 'input[name="salary"]'
        logger.info("ListenToTaxmanScraper ready (headless=%s)", headless)

    # ── public API ────────────────────────────────────────────────────────────
    def scrape(
        self,
        config:     ScrapeConfig = None,
        screenshot: bool         = False,
        save_json:  bool         = False,
    ) -> TaxResult:
        """
        Navigate to the site, fill every input field from `config`,
        submit the form, parse the payslip table, and return a TaxResult.

        Parameters
        ----------
        config     : All form values. Uses ScrapeConfig defaults if None.
        screenshot : Save a full-page PNG to output/.
        save_json  : Write result to output/taxman_<salary>_<stamp>.json.
        """
        if config is None:
            config = ScrapeConfig()

        result = TaxResult(
            config     = asdict(config),
            scraped_at = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
            url        = self.URL,
        )

        for attempt in range(1, self.retry_limit + 2):
            try:
                logger.info("Loading %s (attempt %d)", self.URL, attempt)
                self._page.goto(self.URL, wait_until="domcontentloaded",
                                timeout=40_000)
                # Dismiss popups FIRST so their click handlers can't change
                # the page after we've already confirmed the form is ready.
                self._dismiss_popups()
                # Then wait for the form — now in its final stable state,
                # and with iframe detection in case the site embeds it.
                self._wait_for_form()

                # ── fill every form field ─────────────────────────────────────
                self._fill_form(config)

                # ── submit ────────────────────────────────────────────────────
                self._submit()

                # ── parse ─────────────────────────────────────────────────────
                # Get HTML from the active frame (main page or iframe)
                html           = self._active_frame.content() if hasattr(self._active_frame, "content") else self._page.content()
                soup           = BeautifulSoup(html, "lxml")
                rows           = self._parse_payslip(soup)
                result.payslip = [asdict(r) for r in rows]
                result.summary = self._build_summary(rows)

                # VERIFICATION: the parsed Gross Pay must reconcile with the
                # submitted salary — catches a stale/never-updated page that
                # `_submit()`'s own wait only warns about. Skipped when the
                # payslip table is already empty; the "parsed as empty"
                # check further down covers that case with its own message.
                if result.payslip:
                    self._verify_gross_pay_reconciles(config, result.summary)
                    self._verify_required_rows(config, result.summary)

                # VERIFICATION: Check rental profit vs income
                if config.rental_expenses and config.rental_income:
                    gross = result.summary.get("Gross Rental income", {})
                    net   = result.summary.get("Net Rental profit",   {})
                    # RR4: amounts are personal financial data -- presence only.
                    logger.info(
                        "RENT CHECK: gross_yearly read=%s net_yearly read=%s "
                        "(expenses given, should reduce net)",
                        bool(gross.get("yearly")), bool(net.get("yearly")),
                    )

                # ── screenshot after real values confirmed ─────────────────────
                if screenshot:
                    import time as _time
                    _ss_name = evidence_name("taxman", ".png")

                    try:
                        # 1. Try selector-based dismissal first
                        self._dismiss_popups()
                        self._page.wait_for_timeout(800)

                        # 2. Nuclear JS cleanup: remove any remaining
                        #    fixed/absolute high-z-index overlay elements
                        #    (consent popups are always fixed + z-index >1000).
                        #    Safe to do here — data is already parsed.
                        removed = self._page.evaluate("""
                            () => {
                                const removed = [];
                                // The site's "Sign in to save" side panel: taking the
                                // screenshot makes it slide across the form.
                                const side = document.getElementById('user-panel');
                                if (side) { side.remove(); removed.push('DIV#user-panel'); }
                                document.querySelectorAll('*').forEach(el => {
                                    const st = window.getComputedStyle(el);
                                    const z  = parseInt(st.zIndex || '0', 10);
                                    if (st.position === 'fixed' && z > 999 &&
                                        el.offsetWidth > 200 && el.offsetHeight > 100) {
                                        removed.push(el.tagName + (el.id ? '#' + el.id : ''));
                                        el.remove();
                                    }
                                });
                                return removed;
                            }
                        """)
                        if removed:
                            logger.info("Pre-screenshot: removed overlay elements: %s", removed)
                        self._page.wait_for_timeout(300)

                        screenshot_bytes = self._page.screenshot(full_page=True)
                        result.screenshot_url = upload_screenshot_to_s3_sync(screenshot_bytes, _ss_name)
                        logger.info("Screenshot uploaded to S3: %s", result.screenshot_url)
                    except Exception as e:
                        logger.warning(f"Failed to capture screenshot: {e}")
                        result.screenshot_url = None

                if not result.payslip:
                    raise ValueError(
                        "Payslip table parsed as empty — "
                        "page structure may have changed."
                    )

                logger.info(
                    "Scraped %d payslip rows (salary period %s)",  # RR4: never the salary
                    len(rows), config.salary_period,
                )
                break  # success

            except (PWTimeout, ValueError, Exception) as exc:
                logger.warning("Attempt %d failed: %s", attempt, exc)
                if attempt > self.retry_limit:
                    result.error = str(exc)
                    logger.error("All attempts exhausted: %s", exc)
                else:
                    import time; time.sleep(2 ** attempt)

        # Always save payslip to JSON after a successful scrape
        if result.payslip:
            self._save_json(result, config.salary)
        elif save_json:
            # Save full result (including error) when requested
            self._save_json(result, config.salary)

        return result

    # ── form filling ──────────────────────────────────────────────────────────
    def _dismiss_popups(self) -> None:
        """
        Dismiss cookie/GDPR banners.

        Only targets elements scoped inside known consent containers or with
        consent-specific IDs/classes.  Broad text-based selectors are used
        only when scoped to modal/overlay wrappers so they cannot match the
        calculator's own UI buttons.

        Each selector is checked with a non-waiting `query_selector` first —
        the previous version called `page.click(sel, timeout=1_000)`
        unconditionally for every one of the ~25 selectors below with no
        `break` on success, so on a page where the popup never appears (or
        was already dismissed — the common case for the second call, made
        again right before the screenshot) it burned ~25 x up to 1s = ~26s
        waiting on elements that were never there, TWICE per scrape. That
        was confirmed (direct timing, 2026-08-19) to account for ~52s of a
        ~63-70s scrape and was the actual cause of tax-verification calls
        timing out upstream in case-assessment-tool.
        """
        selectors = [
            # OneTrust / Cookiebot (most common on UK sites)
            '#onetrust-accept-btn-handler',
            '#accept-recommended-btn-handler',
            '#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll',
            '[id*="onetrust"] button[class*="accept"]',
            '[id*="onetrust"] button[class*="Allow"]',
            # Sourcepoint CMP — used by listentotaxman.com
            '.sp_choice_type_11',
            '[class*="sp-"] button[title="Consent"]',
            '[class*="message-button"]:has-text("Consent")',
            '[class*="message-button"]:has-text("Accept")',
            'button[data-choice-type="ACCEPT_ALL"]',
            # Generic consent containers — scoped so we only click INSIDE them
            '[id*="cookie"] button[class*="accept"]',
            '[id*="cookie"] button[class*="agree"]',
            '[class*="cookie-banner"] button',
            '[class*="cookie-consent"] button',
            '[id*="consent"] button[class*="accept"]',
            '[class*="gdpr"] button',
            '.cc-accept',
            '.cc-btn.cc-allow',
            # Modal/overlay-scoped "Consent"/"Accept" buttons
            '[class*="modal"] button:has-text("Consent")',
            '[class*="overlay"] button:has-text("Consent")',
            '[class*="dialog"] button:has-text("Consent")',
            '[class*="message"] button:has-text("Consent")',
            '[class*="popup"] button:has-text("Consent")',
            '[id*="cookie"] button:has-text("Accept")',
            '[id*="consent"] button:has-text("Accept")',
        ]
        dismissed = False
        for sel in selectors:
            try:
                el = self._page.query_selector(sel)
                if not el:
                    continue
                el.click(timeout=1_000)
                logger.debug("Dismissed popup: %s", sel)
                dismissed = True
                break
            except Exception:
                continue
        # Brief pause for any post-consent JS to settle — only needed when
        # we actually dismissed something.
        if dismissed:
            self._page.wait_for_timeout(800)

    def _wait_for_form(self) -> None:
        """
        Wait until the calculator form is interactive.

        Checks the main page first, then all iframes — the site occasionally
        embeds the calculator inside a widget iframe after consent popups fire.
        """
        page = self._page
        page.wait_for_load_state("domcontentloaded", timeout=self.timeout_ms)

        salary_sels = ['input[name="ingr"]', '#ingr']

        # 1. Main page
        for sel in salary_sels:
            try:
                page.wait_for_selector(sel, state="visible", timeout=5_000)
                self._active_frame = page
                logger.info("Form ready — %s (main page)", sel)
                return
            except Exception:
                continue

        # 2. Any iframe on the page
        logger.info("Salary field not in main page — checking %d frames", len(page.frames))
        for frame in page.frames:
            if frame == page.main_frame:
                continue
            for sel in salary_sels:
                try:
                    frame.wait_for_selector(sel, state="visible", timeout=3_000)
                    self._active_frame = frame
                    logger.info("Form ready — %s (iframe: %s)", sel, frame.url)
                    return
                except Exception:
                    continue

        # Dump all inputs for debugging
        found = page.eval_on_selector_all(
            "input, select",
            "els => els.map(e => e.name + '|' + e.id + '|' + e.type)"
        )
        raise TimeoutError(f"Form not found in main page or any iframe. Inputs: {found}")


    def _fill_form(self, cfg: ScrapeConfig) -> None:
        """
        Fill every visible input on the form using ScrapeConfig values.

        Field names discovered via debug_page.py inspection:
          yr                    → tax year dropdown
          region                → income tax region dropdown
          married               → married checkbox
          blind                 → blind checkbox
          exNI                  → I pay no NI checkbox
          NI                    → NI letter dropdown
          plan                  → student loan dropdown
          age                   → age dropdown
          rent                  → rental income input
          add                   → allowances / deductions input
          code                  → tax code input
          #is_pension_percent   → pension type select (£ / %)
          pension               → pension amount input
          #is_pension_relief    → pension relief select (Net / RAS)
          ingr                  → salary amount input
          time                  → salary period dropdown
        """
        f = self._active_frame
        # RR4: amounts are personal financial data -- whether each was given only.
        logger.info("FILL_FORM CONFIG: rental_income given=%s rental_expenses given=%s",
                    bool(cfg.rental_income), bool(cfg.rental_expenses))
        logger.debug("Filling form with: %s", cfg)

        # 1. Tax year
        logger.info("Filling tax year...")
        self._select(f, ['select[name="yr"]', '#yr'], cfg.tax_year)

        # 2. Region
        logger.info("Filling region...")
        self._select(f, ['select[name="region"]', '#region'], cfg.region)

        # 3. Checkboxes
        logger.info("Filling married checkbox...")
        self._checkbox(f, ['input[name="married"]', '#married'], cfg.married)
        logger.info("Filling blind checkbox...")
        self._checkbox(f, ['input[name="blind"]',   '#blind'],   cfg.blind)
        logger.info("Filling exNI checkbox...")
        self._checkbox(f, ['input[name="exNI"]',    '#exNI'],    cfg.no_ni)

        # 4. NI Letter
        logger.info("Filling NI letter...")
        self._select(f, ['#niLetter', 'select[name="niLetter"]'], cfg.ni_letter)

        # 5. Student loan
        logger.info("Filling student loan...")
        self._select(f, ['select[name="plan"]', '#plan'], cfg.student_loan)

        # 6. Age
        logger.info("Filling age...")
        age_map = {
            "under 65":       "0",
            "65-74":          "1",
            "75 and over":    "2",
            "female 60 - 65": "3",
        }
        self._select(f, ['select[name="age"]', '#age'], age_map.get(cfg.age, "0"))

        # 7. Rental income
        if cfg.rental_income:
            rent_sel = 'input[name="rent"]'

            # 1. Click the field to focus it
            f.click(rent_sel)
            f.wait_for_timeout(300)

            # 2. Click 3 times to select all, then type the value
            for _ in range(3):
                f.click(rent_sel)
                f.wait_for_timeout(100)
            f.type(rent_sel, str(int(cfg.rental_income)), delay=50)
            f.wait_for_timeout(300)

            # 3. Press Tab to trigger blur naturally — this is what
            #    the site's JS is listening for
            f.press(rent_sel, 'Tab')
            f.wait_for_timeout(1000)  # give JS time to reveal the field

            # 4. Fire JS events as backup
            f.evaluate("""
                () => {
                    const el = document.querySelector('input[name="rent"]');
                    if (el) {
                        el.dispatchEvent(new Event('input',  {bubbles:true}));
                        el.dispatchEvent(new Event('change', {bubbles:true}));
                        el.dispatchEvent(new Event('blur',   {bubbles:true}));
                        el.dispatchEvent(new KeyboardEvent('keyup',
                            {bubbles:true}));
                    }
                }
            """)
            f.wait_for_timeout(1000)
            
            # After firing blur on rent field: debug check
            try:
                is_visible = f.is_visible('#rent_expenses')
                is_hidden  = f.is_hidden('#rent_expenses')
                el_exists  = f.query_selector('#rent_expenses') is not None
                logger.info(
                    "rent_expenses: exists=%s visible=%s hidden=%s",
                    el_exists, is_visible, is_hidden
                )
            except Exception as e:
                logger.warning("rent_expenses debug check failed: %s", e)

            # 5. Now wait for and fill rent_expenses
            try:
                f.wait_for_selector(
                    '#rent_expenses',
                    state='visible',
                    timeout=5_000
                )
                logger.info("rent_expenses field is now visible")

                # Click it, click 3 times to select all, type the value
                f.click('#rent_expenses')
                f.wait_for_timeout(200)
                for _ in range(3):
                    f.click('#rent_expenses')
                    f.wait_for_timeout(100)
                f.type(
                    '#rent_expenses',
                    str(int(cfg.rental_expenses)),
                    delay=50
                )
                f.press('#rent_expenses', 'Tab')
                f.wait_for_timeout(500)

                # Verify the value was set
                actual = f.input_value('#rent_expenses')
                logger.info(
                    "rent_expenses filled: field has a value=%s",  # RR4: never the amount
                    bool(actual)
                )

            except Exception as e:
                logger.warning(
                    "rent_expenses still not visible after Tab: %s", e
                )

                # LAST RESORT: force-set the value via JS and fire all events
                f.evaluate(f"""
                    () => {{
                        const el = document.querySelector('#rent_expenses');
                        if (el) {{
                            el.value = '{int(cfg.rental_expenses)}';
                            el.dispatchEvent(new Event('input',
                                {{bubbles:true}}));
                            el.dispatchEvent(new Event('change',
                                {{bubbles:true}}));
                            el.dispatchEvent(new Event('blur',
                                {{bubbles:true}}));
                            el.dispatchEvent(new KeyboardEvent('keyup',
                                {{bubbles:true}}));
                            // Also try removing hidden/disabled attributes
                            el.removeAttribute('hidden');
                            el.removeAttribute('disabled');
                            el.style.display = 'block';
                            el.style.visibility = 'visible';
                            console.log('Force-set rent_expenses to',
                                el.value);
                        }} else {{
                            console.log('rent_expenses element not found');
                        }}
                    }}
                """)
                f.wait_for_timeout(500)
                try:
                    actual = f.input_value('#rent_expenses')
                    logger.info(
                        "rent_expenses force-set: field has a value=%s", bool(actual)  # RR4
                    )
                except Exception:
                    pass

        # 8. Allowances / deductions
        self._fill_and_trigger(f, ['input[name="add"]', '#add'],
                   str(int(cfg.allowances)) if cfg.allowances else "0")

        # 9. Tax code (optional)
        if cfg.tax_code:
            self._fill_and_trigger(f, ['input[name="code"]', '#code'], cfg.tax_code)

        # 10. Pension type (£ / %)
        # Map frontend pension_type symbol to site's actual option value
        pension_type_map = {"£": "n", "%": "y"}
        pension_type_val = pension_type_map.get(cfg.pension_type, "n")
        self._select(
            f,
            ['#is_pension_percent', 'select[id="is_pension_percent"]',
             'select[name="is_pension_percent"]'],
            pension_type_val
        )
        # Read-back assertion
        selected_pension_type = f.eval_on_selector(
            '#is_pension_percent',
            'el => el.value'
        )
        logger.info("pension-type selected value: %s", selected_pension_type)

        # 11. Pension amount
        self._fill_and_trigger(f, ['input[name="pension"]', '#pension'], str(cfg.pension_amount))

        # 12. Pension relief (RAS / Salary Sacrifice)
        pension_relief_map = {
            "RAS":              "relief_at_source",
            "Net":              "relief_at_source",  # fallback for old data
            "Salary Sacrifice": "salary_sacrifice",
        }
        self._select(
            f,
            ['#pension_type', 'select[name="pension_type"]'],
            pension_relief_map.get(cfg.pension_relief, "relief_at_source")
        )

        # 13. Salary amount
        self._fill_and_trigger(f, ['input[name="ingr"]', '#ingr'], str(cfg.salary))

        # 14. Salary period
        self._select(
            f,
            ['select[name="time"]', '#time'],
            SALARY_PERIOD_MAP.get(cfg.salary_period, "12")
        )

        # Read-back verification for all three dropdowns
        for sel, label in [
            ('#is_pension_percent', 'pension_type'),
            ('#pension_type',       'pension_relief'),
            ('#time',               'salary_period'),
        ]:
            try:
                val = f.eval_on_selector(sel, 'el => el.value')
                logger.info("READ-BACK %s = '%s'", label, val)
            except Exception as e:
                logger.warning("READ-BACK failed for %s: %s", label, e)

        logger.debug("Form filled successfully.")

    def _submit(self) -> None:
        """
        Click Calculate My Wage and confirm the results actually updated
        by checking that Gross Pay changes from £0 to a real value.
        """
        f = self._active_frame

        # Click via JS — most reliable across headless/headful modes.  The
        # site renders the submit button disabled until the form is valid.  In
        # headless mode the .click() call on a disabled element merely scrolls
        # it into view, so we proactively remove the attribute before firing the
        # event.
        clicked = f.evaluate("""
            () => {
                const btns = Array.from(document.querySelectorAll('button, input[type=submit]'));
                const btn  = btns.find(b =>
                    b.textContent.trim().includes('Calculate My Wage') ||
                    b.value === 'Calculate My Wage'
                );
                if (btn) {
                    btn.disabled = false;
                    btn.removeAttribute('disabled');
                    btn.scrollIntoView();
                    btn.click();
                    return true;
                }
                return false;
            }
        """)

        if not clicked:
            # Fallback: Playwright locator.  Make sure the button is enabled first
            try:
                f.evaluate("() => { const b = document.querySelector('#calculate'); if(b){ b.disabled=false; b.removeAttribute('disabled'); }}")
            except Exception:
                pass
            try:
                btn = f.locator("button", has_text="Calculate My Wage")
                btn.scroll_into_view_if_needed(timeout=3_000)
                btn.click(timeout=5_000, force=True)
                clicked = True
                logger.info("Submitted via Playwright locator")
            except Exception as e:
                logger.debug("Locator click failed: %s", e)

        if not clicked:
            raise TimeoutError("Could not click Calculate My Wage button")

        logger.info("Button clicked — waiting for results to update...")

        # Wait for the result values to change from £0 to real figures
        try:
            f.wait_for_function("""
                () => {
                    const row = document.querySelector('#row-gross-pay');
                    if (!row) return false;
                    const cells = Array.from(row.querySelectorAll('td'));
                    return cells.some(td => {
                        const t = td.textContent.trim();
                        return /^£(?!0(\\.00)?$)/.test(t);
                    });
                }
            """, timeout=15_000)
            logger.info("Results updated — Gross Pay confirmed non-zero")
        except Exception as e:
            logger.warning("Payslip values may not have updated or timed out: %s", e)


    # ── form element helpers ─────────────────────────────────────────────────
    def _select(self, frame, selectors: list, value: str) -> None:
        """
        Select a dropdown option — tries Playwright select_option first
        (label, value, partial text), then falls back to direct JS DOM
        manipulation so the option is set even if the element is behind
        an overlay or not yet "visible".
        """
        escaped_value = value.replace("'", "\\'")
        for selector in selectors:
            escaped_sel = selector.replace("'", "\\'")
            # ── Playwright path (preferred) ───────────────────────────────
            try:
                frame.wait_for_selector(selector, timeout=2_000)
                opts = frame.eval_on_selector_all(
                    f"{selector} option",
                    "els => els.map(e => ({text: e.textContent.trim(), val: e.value}))"
                )
                logger.debug("Options in %s: %s", selector, opts)

                match = next((o for o in opts if o['text'] == value), None)
                if match:
                    frame.select_option(selector, label=match['text'], timeout=2_000)
                    logger.debug("Selected by label '%s' in %s", value, selector)
                    return

                match = next((o for o in opts if o['val'] == value), None)
                if match:
                    frame.select_option(selector, value=match['val'], timeout=2_000)
                    logger.debug("Selected by value '%s' in %s", value, selector)
                    return

                match = next(
                    (o for o in opts
                     if value.lower() in o['text'].lower()
                     or value.lower() in o['val'].lower()),
                    None
                )
                if match:
                    frame.select_option(selector, value=match['val'], timeout=2_000)
                    logger.debug("Partial-matched '%s' -> '%s' in %s",
                                 value, match['text'], selector)
                    return
            except Exception:
                pass

            # ── JS fallback (works even when element is behind overlay) ───
            try:
                ok = frame.evaluate(f"""
                    () => {{
                        const el = document.querySelector('{escaped_sel}');
                        if (!el || el.tagName !== 'SELECT') return false;
                        const opts = Array.from(el.options);
                        const v = '{escaped_value}'.toLowerCase();
                        const opt = opts.find(o =>
                            o.text.trim() === '{escaped_value}' ||
                            o.value === '{escaped_value}' ||
                            o.text.trim().toLowerCase().includes(v) ||
                            o.value.toLowerCase().includes(v)
                        );
                        if (!opt) return false;
                        el.value = opt.value;
                        el.dispatchEvent(new Event('change', {{bubbles: true}}));
                        el.dispatchEvent(new Event('input',  {{bubbles: true}}));
                        return true;
                    }}
                """)
                if ok:
                    logger.debug("JS-selected '%s' in %s", value, selector)
                    return
            except Exception:
                pass

        logger.warning("Could not select '%s' — no selector matched", value)

    def _fill(self, frame, selectors: list, value: str) -> None:
        """Clear and type into the first matching input.

        Tries Playwright fill first (respects visibility); falls back to direct
        JS value assignment so the field is set even if covered by an overlay.
        """
        escaped_value = value.replace("'", "\\'")
        for selector in selectors:
            # Playwright fill (preferred — triggers native browser events)
            try:
                frame.wait_for_selector(selector, timeout=2_000)
                frame.fill(selector, "")
                frame.fill(selector, value)
                logger.debug("Filled %s = '%s'", selector, value)
                return
            except Exception:
                pass
            # JS fallback — works even when element is behind an overlay
            try:
                escaped_sel = selector.replace("'", "\\'")
                ok = frame.evaluate(f"""
                    () => {{
                        const el = document.querySelector('{escaped_sel}');
                        if (!el) return false;
                        el.value = '';
                        el.value = '{escaped_value}';
                        el.dispatchEvent(new Event('input',  {{bubbles: true}}));
                        el.dispatchEvent(new Event('change', {{bubbles: true}}));
                        el.dispatchEvent(new Event('blur',   {{bubbles: true}}));
                        return true;
                    }}
                """)
                if ok:
                    logger.debug("JS-filled %s = '%s'", selector, value)
                    return
            except Exception:
                pass
        logger.warning("Could not fill %s — no selector matched", selectors[0] if selectors else "a field")  # RR4: never the value

    def _fill_and_trigger(self, frame, selectors: list, value: str) -> None:
        """Fill a field and dispatch input/change/blur events to trigger dynamic behavior."""
        self._fill(frame, selectors, value)
        for selector in selectors:
            try:
                # Escape single quotes in selector to avoid syntax errors
                escaped_selector = selector.replace("'", "\\'")
                frame.evaluate(f"""
                    () => {{
                        const el = document.querySelector('{escaped_selector}');
                        if (el) {{
                            el.dispatchEvent(new Event('input', {{ bubbles: true }}));
                            el.dispatchEvent(new Event('change', {{ bubbles: true }}));
                            el.dispatchEvent(new Event('blur', {{ bubbles: true }}));
                        }}
                    }}
                """)
                logger.debug("Triggered events on %s", selector)
                return
            except Exception:
                continue

    def _checkbox(self, frame, selectors: list, desired: bool) -> None:
        """Tick or un-tick the first matching checkbox.

        Falls back to JS checked-property assignment when element is not
        visible (e.g. hidden behind an overlay or not yet rendered).
        """
        # The form is complete by now, so a box that is not in it needs no
        # un-ticking (the site dropped "I pay no NI", which cost 4 s a search).
        if not desired and not any(frame.query_selector(s) for s in selectors):
            logger.debug("Checkbox not on the form, nothing to un-tick: %s", selectors)
            return
        desired_js = 'true' if desired else 'false'
        for selector in selectors:
            escaped_sel = selector.replace("'", "\\'")
            # Playwright path
            try:
                frame.wait_for_selector(selector, timeout=2_000)
                if frame.is_checked(selector) != desired:
                    frame.click(selector)
                logger.debug("Checkbox %s set to %s", selector, desired)
                return
            except Exception:
                pass
            # JS fallback
            try:
                ok = frame.evaluate(f"""
                    () => {{
                        const el = document.querySelector('{escaped_sel}');
                        if (!el) return false;
                        if (el.checked !== {desired_js}) {{
                            el.checked = {desired_js};
                            el.dispatchEvent(new Event('change', {{bubbles: true}}));
                            el.dispatchEvent(new Event('click',  {{bubbles: true}}));
                        }}
                        return true;
                    }}
                """)
                if ok:
                    logger.debug("JS-checkbox %s set to %s", selector, desired)
                    return
            except Exception:
                pass
        logger.warning("None of the checkbox selectors worked: %s", selectors)

    # ── payslip parser ────────────────────────────────────────────────────────
    def _parse_payslip(self, soup: BeautifulSoup) -> list[PayslipRow]:
        """
        Parse the 'Your Payslip Wage' results table.

        Columns: Label | % | Yearly | Monthly | Weekly

        Falls back to searching known row labels if no table is found.
        """
        rows: list[PayslipRow] = []

        # Find the table that contains the payslip data
        target = None
        for tbl in soup.find_all("table"):
            txt = tbl.get_text()
            if "Net Wage" in txt or "Gross Pay" in txt:
                target = tbl
                break

        if not target:
            logger.warning("Payslip table not found — using div fallback")
            return self._parse_payslip_fallback(soup)

        for tr in target.find_all("tr"):
            cells = tr.find_all(["td", "th"])
            if len(cells) < 2:
                continue
            texts = [c.get_text(" ", strip=True) for c in cells]
            label = texts[0]
            if not label:
                continue
            rows.append(PayslipRow(
                label   = label,
                percent = texts[1] if len(texts) > 1 else "",
                yearly  = texts[2] if len(texts) > 2 else "",
                monthly = texts[3] if len(texts) > 3 else "",
                weekly  = texts[4] if len(texts) > 4 else "",
            ))

        logger.debug("Parsed %d rows from payslip table", len(rows))
        return rows

    def _parse_payslip_fallback(self, soup: BeautifulSoup) -> list[PayslipRow]:
        """Fallback: extract known row labels from non-table markup."""
        LABELS = [
            "Gross Pay", "Tax free allowance", "Total taxable",
            "Total Tax Due", "20% rate", "40% rate", "45% rate",
            "Student Loan", "National Insurance", "Pension [you]",
            "Total Deductions", "Net Wage", "Employers NI",
            "Net change from 2024",
        ]
        rows: list[PayslipRow] = []
        for label in LABELS:
            el = soup.find(string=lambda t, lbl=label: t and lbl in t)
            if el:
                parent = el.find_parent()
                sibs   = parent.find_next_siblings() if parent else []
                vals   = [s.get_text(" ", strip=True) for s in sibs[:4]]
                rows.append(PayslipRow(
                    label   = label,
                    percent = vals[0] if len(vals) > 0 else "",
                    yearly  = vals[1] if len(vals) > 1 else "",
                    monthly = vals[2] if len(vals) > 2 else "",
                    weekly  = vals[3] if len(vals) > 3 else "",
                ))
        return rows

    def _build_summary(self, rows: list[PayslipRow]) -> dict:
        """
        Flat dict for quick lookups in backend code.
        e.g. result.summary["Net Wage"]["monthly"] → "£1,873.45"
        """
        return {
            row.label: {
                "percent": row.percent,
                "yearly":  row.yearly,
                "monthly": row.monthly,
                "weekly":  row.weekly,
            }
            for row in rows if row.label
        }

    # ── result verification ──────────────────────────────────────────────────
    @staticmethod
    def _parse_money(text) -> Optional[float]:
        """Parse a printed money string ('£26,364.00') into a float, or
        None when it isn't a parseable number (blank cell, dash, ...)."""
        if not text:
            return None
        cleaned = str(text).replace('£', '').replace(',', '').strip()
        if not cleaned:
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None

    @staticmethod
    def _verify_gross_pay_reconciles(cfg: ScrapeConfig, summary: dict) -> None:
        """
        Cross-check the parsed 'Gross Pay' row against the salary actually
        submitted — the one check that catches a false "success".

        Deliberately a @staticmethod, like `_parse_money`: it touches no
        browser/page state at all, only `cfg` and the already-parsed
        `summary` dict — which means it (and its unit tests) never need a
        live Playwright browser or the real site to run.

        `_submit()`'s own wait-for-nonzero-Gross-Pay check only WARNS on a
        timeout rather than failing (see `_submit`), so a page that never
        actually re-rendered for THIS submission — a slow load, a JS hiccup,
        a calculator that shows its own default figures before the form is
        touched — could still leave a non-empty payslip table for
        `_parse_payslip` to read as if it were real. `TaxResult.success`
        only checks `bool(self.payslip)`, so a non-empty-but-STALE table
        would otherwise be reported as a confident, silently wrong answer.

        Gross pay carries no tax adjustment — it is exactly
        `salary × periods-per-year` (see SALARY_PERIOD_MAP) with nothing
        else affecting it — so this needs no live page access to verify;
        it is pure arithmetic over data already parsed. Any real mismatch
        beyond a small rounding allowance can only mean the page never
        updated for what was actually submitted.

        Raises ValueError on a mismatch — caught by `scrape()`'s existing
        per-attempt retry loop, exactly like every other validity check
        there (e.g. "Payslip table parsed as empty").
        """
        gross_row = summary.get("Gross Pay") or {}
        actual = ListenToTaxmanScraper._parse_money(gross_row.get("yearly", ""))
        if actual is None:
            raise ValueError(
                "Could not find/parse a 'Gross Pay' row in the results — "
                "page structure may have changed."
            )

        periods_per_year = int(SALARY_PERIOD_MAP.get(cfg.salary_period, "12"))
        expected = float(cfg.salary) * periods_per_year

        # Rounding allowance, not a real tolerance for error: gross has no
        # tax adjustment, so this only needs to absorb the site's own
        # display rounding, never a genuine discrepancy.
        tolerance = max(1.0, abs(expected) * 0.005)
        if abs(actual - expected) > tolerance:
            raise ValueError(
                f"Gross Pay did not reconcile with the submitted salary — "
                f"submitted {cfg.salary} per {cfg.salary_period} (expected "
                f"annual £{expected:,.2f}) but the page showed £{actual:,.2f} "
                f"yearly. The results most likely never updated for this "
                f"submission."
            )

    #: Batch 3 (§C.15.9, 3a-6(i)): rows a complete payslip must have. National
    #: Insurance is not required when the caller asked for no NI.
    REQUIRED_ROWS = ("Total Tax Due", "National Insurance", "Net Wage")

    @staticmethod
    def _verify_required_rows(cfg: ScrapeConfig, summary: dict) -> None:
        """Raise ValueError (retried by `scrape()`'s loop, like the Gross Pay
        check) when a required payslip row is missing. Labels are matched
        case-insensitively, by containment, as printed in the table's first
        column. Pure: no page access."""
        labels = [str(k).lower() for k in summary]
        required = [r for r in ListenToTaxmanScraper.REQUIRED_ROWS
                    if not (r == "National Insurance" and cfg.no_ni)]
        missing = [r for r in required if not any(r.lower() in lbl for lbl in labels)]
        if missing:
            raise ValueError(
                f"Payslip is missing the {', '.join(missing)} row(s); "
                f"page structure may have changed."
            )

    # ── screenshot ────────────────────────────────────────────────────────────
    def _take_screenshot(self, salary: int | str) -> str:
        """
        Capture the full page and upload to S3.
        Returns the public screenshot URL.
        """
        name = evidence_name(f"taxman_{salary}", ".png")
        screenshot_bytes = self._page.screenshot(full_page=True)
        screenshot_url = upload_screenshot_to_s3_sync(screenshot_bytes, name)
        logger.info("Screenshot uploaded to S3 → %s", screenshot_url)
        return screenshot_url

    # ── JSON ──────────────────────────────────────────────────────────────────
    def _save_json(self, result: TaxResult, salary: int | str) -> Path:
        """Save payroll (payslip) data to output/taxman_<salary>_<stamp>.json.

        The unique stamp (Q28) stops two jobs with the same salary from
        overwriting each other's file. The file is not returned to callers."""
        path = self.output_dir / evidence_name(f"taxman_{salary}", ".json")
        payload = {"payslip": result.payslip}
        path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        logger.info("JSON saved → %s", path.resolve())
        return path

    # ── lifecycle ─────────────────────────────────────────────────────────────
    def close(self) -> None:
        """Shut down the browser and Playwright instance cleanly.

        Closes whatever is open, in reverse order. A failure to close the
        browser is logged and Playwright is still stopped; close errors are
        never raised over the caller's own error."""
        browser, pw = getattr(self, "_browser", None), getattr(self, "_pw", None)
        self._browser = self._pw = None
        ok = True
        if browser is not None:
            try:
                browser.close()
            except Exception as exc:
                ok = False
                logger.warning("Error during close: %s", exc)
        if pw is not None:
            try:
                pw.stop()
            except Exception as exc:
                ok = False
                logger.warning("Error during close: %s", exc)
        if ok and browser is not None:
            logger.info("Browser closed.")

    def __enter__(self) -> "ListenToTaxmanScraper":
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"ListenToTaxmanScraper(output_dir={str(self.output_dir)!r})"