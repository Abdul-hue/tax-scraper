from playwright.sync_api import sync_playwright
from playwright_stealth import Stealth
from datetime import datetime, timezone
import os, random, time as _time, logging, sys
from pathlib import Path
from typing import Optional, List, Dict
from scrapers.landregistry.models import LandRegistryQuery, LandRegistryResult
from scrapers.common.browser import get_browser_args
from scrapers.common.naming import evidence_name, unique_stamp
from scrapers.common.debug_artifacts import debug_artifacts_enabled
from scrapers.landregistry.pdf_parser import parse_pdf
from app.core.s3 import upload_screenshot_to_s3_sync
from fake_useragent import UserAgent

logger = logging.getLogger(__name__)


def _lr_log(message: str, *, verbose: bool = False) -> None:
    """An LR portal progress line (Phase 5, 16e). These were ``print(..., flush=True)``
    to stdout; they now go through logging (container stderr at the default INFO),
    with the same "[LR-DEBUG]" prefix and text so existing searches still match.
    Step, URL and error lines stay at INFO; only the high-volume detail (element
    listings, per-second wait loops, launch arguments, the user agent) is DEBUG.
    No credential is ever passed here (Stage 1)."""
    logger.log(logging.DEBUG if verbose else logging.INFO, "[LR-DEBUG] %s", message)


# Batch 3 (§C.15.9). Before the fee step (step 10) nothing is ordered; after it
# the order was submitted, so every text there keeps the purchase status.
MSG_SESSION_LOST = ("Land Registry session ended before the search results (signed out, or "
                    "signed in elsewhere). Nothing was ordered.")
MSG_REGISTER_MISSING = ("The register was not available after the order was submitted. The order "
                        "may have been charged: check the HMLR portal before ordering again.")
MSG_REGISTER_UNREADABLE = ("The register was downloaded but could not be read (sections A/B not "
                           "found). The PDF is kept; the order was charged.")
MSG_TITLE_PLAN_MISSING = ("The title plan was requested but was not offered after the order; the "
                          "register is complete.")
MSG_TITLE_PLAN_NOT_OFFERED = "The title plan was requested but was not offered after the order."
MSG_TITLE_PLAN_ONLY_MISSING = ("The title plan was not available after the order was submitted. The "
                               "order may have been charged: check the HMLR portal before ordering again.")

# F7 (Batch LR-1): the search listed several titles. Step 6 used to click the
# first one and go on to the paid order; it now stops before ordering.
MSG_MULTIPLE_TITLES = ("{n} titles match this search. Nothing was ordered. Run the search again "
                       "with the title number of the correct property.")
MSG_MULTIPLE_TITLES_FOR_TITLE = ("{n} titles match this search, although a title number was given. "
                                 "Nothing was ordered. Check the title in the HMLR portal before "
                                 "ordering.")
TITLE_RESULT_LINK = "a[href*='OCS2205.do']"

BASE = "https://eservices.landregistry.gov.uk"
DOWNLOAD_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "downloads", "landregistry"))
PROFILE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "chrome_profile", "landregistry"))


class _JobBrowser:
    """The LR portal job's browser (Stage 11f, Q34a).

    Closed when the job's ``with`` block ends, on every path, before Playwright
    stops; ``close()`` is also called before a launch retry, so a browser whose
    ``new_context`` failed is not left running beside the retry's. Before this,
    the browser was never closed explicitly (only its context, on the success
    and no-results paths), so a close error here is logged, never raised: it
    must not change a job's result or error.
    """

    def __init__(self):
        self.browser = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        browser, self.browser = self.browser, None
        if browser is None:
            return
        try:
            browser.close()
        except Exception as e:
            logger.warning("Error closing the LR portal browser (%s: %s)", type(e).__name__, e)


class LandRegistryScraper:
    def __init__(self, config=None, headless: bool = None, proxy_file: Optional[str] = None):
        if headless is None:
            # Default to .env setting, fallback to True if not set
            env_val = os.getenv("HEADLESS", "True").lower()
            self.headless = (env_val == "true")
        else:
            self.headless = headless
            
        logger.info("Running land registry scraper in direct (no-proxy) mode.")

    def _cleanup_profile(self, profile_path: Path):
        """Delete the entire profile directory to ensure a fresh session and bypass sticky Cloudflare blocks."""
        import shutil
        if profile_path.exists():
            try:
                shutil.rmtree(profile_path)
                logger.info(f"Deep cleaned browser profile: {profile_path.name}")
            except Exception as e:
                logger.warning(f"Could not deep clean profile {profile_path}: {e}")

    def _wait_for_cloudflare(self, page, max_wait: int = 180):
        """Wait for Cloudflare challenge to resolve, with Turnstile handling."""
        _lr_log("Checking for Cloudflare challenge...")

        # Wait for challenge to clear
        for i in range(max_wait):
            current_title = page.title().lower()
            current_url = page.url

            # If common Cloudflare indicators are gone, we are through
            if (
                'just a moment' not in current_title and 
                '__cf_chl' not in current_url and 
                'challenge' not in current_title and
                'loading' not in current_title
            ):
                _lr_log(f"Cloudflare cleared after {i}s. Title='{page.title()}'")
                return True

            if i % 2 == 0:
                _lr_log(f"CF wait {i+1}s - title='{page.title()}', url={current_url[:80]}", verbose=True)

            # --- HUMAN INTERACTION & TURSTILE SOLVING ---
            # Random mouse movements
            if i % 3 == 0:
                page.mouse.move(
                    random.randint(100, 1800),
                    random.randint(100, 900),
                    steps=random.randint(5, 20)
                )
                if i % 6 == 0:
                    page.mouse.wheel(0, random.randint(-300, 300))

            # Try solving Turnstile every 5 seconds
            if i % 5 == 0:
                self._solve_turnstile(page)

            page.wait_for_timeout(1000)

        _lr_log(f"Cloudflare did NOT resolve after {max_wait}s!")
        return False

    def _solve_turnstile(self, page):
        """Attempt to solve Cloudflare Turnstile challenge."""
        try:
            # First, look for any Turnstile widget
            turnstile_widget = page.locator("[class*='cf-turnstile'], [data-sitekey]")
            
            if turnstile_widget.count() == 0:
                return
            
            # Locate Turnstile iframe(s)
            turnstile_iframes = page.locator("iframe[src*='challenges.cloudflare.com']")
            iframe_count = turnstile_iframes.count()
            if iframe_count == 0:
                return
                
            _lr_log(f"Found {iframe_count} Turnstile iframe(s)")
            
            # Try each iframe
            for i in range(iframe_count):
                try:
                    iframe = turnstile_iframes.nth(i)
                    frame_locator = page.frame_locator(f"iframe[src*='challenges.cloudflare.com'] >> nth={i}")
                    
                    # Try multiple selectors for the checkbox
                    checkbox_selectors = [
                        "input[type='checkbox']",
                        ".cf-turnstile-checkbox",
                        ".ctp-checkbox",
                        "[class*='checkbox']",
                        "[role='checkbox']"
                    ]
                    
                    for selector in checkbox_selectors:
                        try:
                            checkbox = frame_locator.locator(selector)
                            if checkbox.is_visible(timeout=1000):
                                _lr_log(f"Found Turnstile checkbox with selector: {selector}")
                                
                                # Hover and click like a human
                                checkbox.hover(timeout=2000)
                                page.wait_for_timeout(random.randint(300, 800))
                                checkbox.click()
                                _lr_log("Clicked Turnstile checkbox")
                                page.wait_for_timeout(random.randint(3000, 7000))
                                return
                        except Exception:
                            continue
                            
                    # If no checkbox, try waiting for the widget to auto-solve
                    _lr_log("No checkbox found, waiting for Turnstile to auto-solve...")
                    page.wait_for_timeout(random.randint(5000, 12000))
                    return
                    
                except Exception as e:
                    _lr_log(f"Error with iframe {i}: {str(e)}")
                    continue

        except Exception as e:
            _lr_log(f"Error solving Turnstile: {str(e)}")

    def scrape(self, query: LandRegistryQuery) -> LandRegistryResult:
        _lr_log(f"scrape() called. headless={self.headless}")
        # Prioritize query params, then fall back to env vars
        username = query.username
        if not username:
            username = os.getenv("LAND_REGISTRY_USERNAME", "")

        password = query.password
        if not password:
            password = os.getenv("LAND_REGISTRY_PASSWORD", "")

        # Strip whitespace just in case
        username = username.strip()
        password = password.strip()

        # Where the credentials come from -- never the values, nor their length.
        _lr_log(
            f"Credentials source: username={'query' if query.username else 'env'}, "
            f"password={'query' if query.password else 'env'}"
        )

        if not username or not password:
            raise Exception("Land Registry Username and Password are required. Set LAND_REGISTRY_USERNAME/PASSWORD in .env or provide them in the request.")

        result = LandRegistryResult(
            scraped_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        os.makedirs(DOWNLOAD_DIR, exist_ok=True)
        os.makedirs(PROFILE_DIR, exist_ok=True)

        # Generate realistic desktop Chrome user agent
        ua = UserAgent(browsers=['chrome'], os=['windows', 'macos'])
        try:
            user_agent = ua.random
            # Verify it's a desktop UA
            if 'Mobile' in user_agent or 'Android' in user_agent or 'iPhone' in user_agent:
                user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        except:
            user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        _lr_log(f"Using user agent: {user_agent}", verbose=True)

        try:
            postcode = (query.postcode or "").strip().upper()
            house_field = (query.house or "").strip()
            flat_field = (query.flat or "").strip()

            address_line_1 = ""
            if flat_field and house_field:
                address_line_1 = f"{flat_field}, {house_field}"
            elif flat_field:
                address_line_1 = flat_field
            else:
                address_line_1 = house_field

            _lr_log(f"Using fresh browser session")

            with sync_playwright() as p, _JobBrowser() as job_browser:
                # Use normal headless mode for compatibility
                headless_mode = self.headless
                
                # Base launch args
                launch_args = {
                    "headless": headless_mode,
                    "args": get_browser_args(),
                    "ignore_default_args": ["--enable-automation"],
                }

                # Use real Chrome only on Windows (Docker/Linux only has Chromium)
                if sys.platform == "win32":
                    launch_args["channel"] = "chrome"

                _lr_log(f"Launching browser. headless={headless_mode}, platform={sys.platform}")

                # Log launch args
                _lr_log(f"Launch args: {launch_args}", verbose=True)
                
                try:
                    browser = p.chromium.launch(**launch_args)
                    job_browser.browser = browser
                    context = browser.new_context(
                        accept_downloads=True,
                        user_agent=user_agent,
                        viewport={"width": 1920, "height": 1080},
                        locale="en-GB",
                        timezone_id="Europe/London",
                        device_scale_factor=1,
                        has_touch=False,
                        is_mobile=False,
                        color_scheme="light",
                        permissions=["geolocation"],  # Not used, but matches real browser
                        extra_http_headers={
                            "Accept-Language": "en-GB,en;q=0.9",
                        }
                    )
                    _lr_log(f"Browser launched successfully! Context options: {context}")
                except Exception as e:
                    _lr_log(f"Browser launch FAILED: {e}. Retrying...")
                    # Q34(a): if the launch worked and new_context failed, close
                    # that first browser before the retry launches another.
                    job_browser.close()
                    _time.sleep(2)
                    browser = p.chromium.launch(**launch_args)
                    job_browser.browser = browser
                    context = browser.new_context(
                        accept_downloads=True,
                        user_agent=user_agent,
                        viewport={"width": 1920, "height": 1080},
                        locale="en-GB",
                        timezone_id="Europe/London",
                        device_scale_factor=1,
                        has_touch=False,
                        is_mobile=False,
                        color_scheme="light",
                        permissions=["geolocation"],
                        extra_http_headers={
                            "Accept-Language": "en-GB,en;q=0.9",
                        }
                    )
                    _lr_log(f"Browser launched on retry! Context options: {context}")

                page = context.new_page()

                # Apply stealth BEFORE any navigation
                _lr_log("Applying stealth...")
                Stealth().apply_stealth_sync(page)
                _lr_log("Stealth applied successfully.")

                # STEP 1: Navigate to eservices root
                _lr_log(f"STEP 1: Navigating to {BASE}/eservices/")
                page.goto(f"{BASE}/eservices/", wait_until="networkidle", timeout=120000)
                page.wait_for_timeout(5000)
                _lr_log(f"STEP 1: Loaded. URL={page.url}, title={page.title()}")
                
                # Take screenshot of initial page
                try:
                    if debug_artifacts_enabled():      # progress screenshot (default on)
                        self._take_error_screenshot(page, "landregistry_initial_page")
                except Exception as e:
                    _lr_log(f"Could not take initial page screenshot: {e}")

                # Handle Cloudflare
                if 'just a moment' in page.title().lower() or '__cf_chl' in page.url or 'challenge' in page.title().lower():
                    resolved = self._wait_for_cloudflare(page, max_wait=180)
                    if not resolved:
                        self._take_error_screenshot(page, "landregistry_cloudflare_blocked")
                        raise Exception("Cloudflare challenge did not resolve. Try using a UK residential proxy.")

                # Human-like behaviour
                page.mouse.move(random.randint(100, 800), random.randint(100, 400))
                page.wait_for_timeout(random.randint(1000, 2000))
                page.mouse.wheel(0, random.randint(100, 300))
                page.wait_for_timeout(random.randint(500, 1500))
                _lr_log(f"STEP 1: After human sim. URL={page.url}")
                
                # Take screenshot after human sim
                try:
                    if debug_artifacts_enabled():      # progress screenshot (default on)
                        self._take_error_screenshot(page, "landregistry_after_human_sim")
                except Exception as e:
                    _lr_log(f"Could not take after human sim screenshot: {e}")

                def _do_login(pg):
                    """Perform PKMS login if the login form is currently visible."""
                    _lr_log(f"LOGIN: Checking for login form. URL={pg.url}")
                    
                    # Debug: list all forms/inputs on page
                    try:
                        all_inputs = pg.locator("input").all()
                        _lr_log(f"LOGIN: Found {len(all_inputs)} inputs on page", verbose=True)
                        for inp in all_inputs:
                            inp_id = inp.get_attribute("id")
                            inp_name = inp.get_attribute("name")
                            inp_type = inp.get_attribute("type")
                            _lr_log(f"  - Input: id={inp_id}, name={inp_name}, type={inp_type}", verbose=True)
                            
                        all_buttons = pg.locator("input[type='submit'], button").all()
                        _lr_log(f"LOGIN: Found {len(all_buttons)} buttons on page", verbose=True)
                        for btn in all_buttons:
                            btn_value = btn.get_attribute("value")
                            btn_text = btn.inner_text()
                            _lr_log(f"  - Button: value={btn_value}, text={btn_text}", verbose=True)
                    except Exception as e:
                        _lr_log(f"LOGIN: Could not list page elements: {e}")
                    
                    try:
                        pg.wait_for_selector("input#username, input[name='username']", timeout=15000)
                    except Exception as e:
                        _lr_log(f"LOGIN: No login form found: {e}. URL={pg.url}")
                        self._take_error_screenshot(pg, "landregistry_no_login_form")
                        return

                    _lr_log("LOGIN: Login form detected — typing credentials...")
                    pg.wait_for_timeout(random.randint(500, 1500))
                    
                    # Try multiple selectors for username
                    username_selectors = ["input#username", "input[name='username']"]
                    username_filled = False
                    for sel in username_selectors:
                        try:
                            if pg.locator(sel).count() > 0:
                                pg.fill(sel, "")  # Clear first
                                for char in username:
                                    pg.type(sel, char, delay=random.randint(50, 150))
                                username_filled = True
                                _lr_log(f"LOGIN: Filled username with selector: {sel}")
                                break
                        except Exception as e:
                            continue
                    if not username_filled:
                        raise Exception("Could not fill username field")
                        
                    pg.wait_for_timeout(random.randint(300, 700))
                    
                    # Try multiple selectors for password
                    password_selectors = ["input#password", "input[name='password']", "input[type='password']"]
                    password_filled = False
                    for sel in password_selectors:
                        try:
                            if pg.locator(sel).count() > 0:
                                pg.fill(sel, "")  # Clear first
                                for char in password:
                                    pg.type(sel, char, delay=random.randint(50, 150))
                                password_filled = True
                                _lr_log(f"LOGIN: Filled password with selector: {sel}")
                                break
                        except Exception as e:
                            continue
                    if not password_filled:
                        raise Exception("Could not fill password field")
                        
                    pg.wait_for_timeout(random.randint(500, 1000))
                    
                    # Try multiple selectors for sign-in button
                    signin_selectors = [
                        "input[value='Sign in']",
                        "input[type='submit']",
                        "button[type='submit']",
                        "button:has-text('Sign in')",
                        "input:has-text('Sign in')"
                    ]
                    signin_clicked = False
                    
                    # Take screenshot before clicking
                    if debug_artifacts_enabled():      # progress screenshot (default on)
                        self._take_error_screenshot(pg, "landregistry_before_login_click")
                    
                    for sel in signin_selectors:
                        try:
                            btn = pg.locator(sel)
                            if btn.count() > 0 and btn.first.is_visible(timeout=1000):
                                _lr_log(f"LOGIN: Found sign-in button with selector: {sel}")
                                btn.first.hover()
                                pg.wait_for_timeout(random.randint(200, 500))
                                _lr_log("LOGIN: Clicking Sign In...")
                                btn.first.click()
                                signin_clicked = True
                                break
                        except Exception as e:
                            continue
                    if not signin_clicked:
                        raise Exception("Could not find or click sign-in button")
                    
                    # Wait for navigation
                    pg.wait_for_timeout(10000)
                    
                    # Try to get URL/title, but don't crash if it fails
                    try:
                        current_url = pg.url
                        _lr_log(f"LOGIN: After sign in. URL={current_url}")
                    except Exception as e:
                        _lr_log(f"LOGIN: Could not get URL: {e}")
                    
                    # Take a debug screenshot to see what the page looks like
                    try:
                        if debug_artifacts_enabled():  # progress screenshot (default on)
                            _lr_log("LOGIN: Taking debug screenshot...")
                            self._take_error_screenshot(pg, "landregistry_after_login_click")
                    except Exception as e:
                        _lr_log(f"LOGIN: Could not take screenshot: {e}")

                    # Check for Cloudflare challenge after login too!
                    try:
                        _lr_log("LOGIN: Checking for Cloudflare after login...")
                        current_title = pg.title().lower()
                        current_url = pg.url
                        if 'just a moment' in current_title or '__cf_chl' in current_url or 'challenge' in current_title:
                            _lr_log("LOGIN: Cloudflare challenge detected after login!")
                            self._wait_for_cloudflare(pg, max_wait=180)
                    except Exception as e:
                        _lr_log(f"LOGIN: Cloudflare check failed: {e}")

                    # Handle "already signed in somewhere else" - simplified version
                    try:
                        _lr_log("LOGIN: Checking for pkmsdisplace link...")
                        # Check if the link exists without getting full page content
                        if pg.locator("a[href='/pkmsdisplace']").is_visible(timeout=3000):
                            _lr_log("LOGIN: Found 'already signed in' prompt — clicking pkmsdisplace")
                            pg.click("a[href='/pkmsdisplace']", timeout=5000)
                            pg.wait_for_load_state("domcontentloaded")
                            pg.wait_for_timeout(4000)
                            _lr_log(f"LOGIN: After pkmsdisplace. URL={pg.url}")
                    except Exception as e:
                        logger.warning(f"pkmsdisplace redirect failed: {e}")
                        _lr_log(f"LOGIN: pkmsdisplace failed but continuing: {e}")

                    # Verify login succeeded - with more debugging and robustness
                    _lr_log("LOGIN: Waiting for login to complete...")
                    login_success = False
                    for i in range(90):
                        try:
                            current_url = pg.url
                            current_title = pg.title().lower()
                            _lr_log(f"LOGIN: Wait {i+1}s - URL={current_url}, title={current_title}", verbose=True)
                            
                            if "pkmslogin" not in current_url and ("/eservices/" in current_url or "portal" in current_title):
                                login_success = True
                                break
                        except Exception as e:
                            _lr_log(f"LOGIN: Error checking URL/title: {e}")
                        
                        pg.wait_for_timeout(1000)

                    if not login_success:
                        _lr_log(f"LOGIN: Login failed - still on pkmslogin URL after 90s")
                        try:
                            self._take_error_screenshot(pg, "landregistry_login_failed")
                        except Exception as e:
                            _lr_log(f"LOGIN: Could not take error screenshot: {e}")
                        raise Exception("Login failed — check username and password or IP address")

                    _lr_log("LOGIN: Login successful!")

                # STEP 2: Login
                _lr_log("STEP 2: Calling _do_login()...")
                _do_login(page)
                page.wait_for_timeout(2000)
                _lr_log(f"STEP 2: Login done. URL={page.url}")
                _lr_log(f"STEP 2: Page title={page.title()}")

                # STEP 4: Navigate to Request Official Copies
                _lr_log("STEP 4: Navigating to ECOCS...")
                page.goto(
                    f"{BASE}/eservices/ECOCS_OfficialCopies/ocs/init.do?id=oc_link",
                    wait_until="domcontentloaded",
                    timeout=60000
                )
                page.wait_for_timeout(2000)
                _lr_log(f"STEP 4: ECOCS loaded. URL={page.url}")

                # Re-login if session expired mid-flight
                if "pkmslogin" in page.url or page.locator("input#username").is_visible():
                    _lr_log("STEP 4: Session expired — re-logging in")
                    _do_login(page)
                    page.goto(
                        f"{BASE}/eservices/ECOCS_OfficialCopies/ocs/init.do?id=oc_link",
                        wait_until="domcontentloaded",
                        timeout=60000
                    )
                    page.wait_for_timeout(2000)

                # Wait for OC form
                _lr_log("STEP 4: Waiting for OCForm...")
                try:
                    page.wait_for_selector("form[name='OCForm']", timeout=120000)
                    _lr_log("STEP 4: OCForm found!")
                except Exception:
                    _lr_log(f"STEP 4: OCForm NOT FOUND! URL={page.url}")
                    self._take_error_screenshot(page, "landregistry_ocform_missing")
                    raise Exception(
                        f"OCForm not found. URL: {page.url}. "
                        "ECOCS service may be down or credentials invalid."
                    )
                page.wait_for_timeout(1000)

                # STEP 5: Fill property search form
                if query.title_number:
                    page.fill("input[name='titleNumber']", query.title_number)
                if address_line_1:
                    page.fill("input[name='house']", address_line_1)
                if query.street:
                    page.fill("input[name='road']", query.street)
                if query.town:
                    page.fill("input[name='town']", query.town)
                if postcode:
                    page.fill("input[name='postcode']", postcode)
                page.fill("input[name='customerReference']", query.customer_reference)
                page.locator("input[name='btnNext']").last.click()
                page.wait_for_load_state("domcontentloaded")
                page.wait_for_timeout(2000)

                # STEP 6: Click the "Order Official Copies" link of the one title found
                try:
                    page.wait_for_selector(TITLE_RESULT_LINK, timeout=30000)
                except Exception:
                    # Q34(b): this is before the fee step (step 10), so nothing
                    # was ordered. A signed-out session is not "no title".
                    if self._session_lost(page):
                        logger.warning("Land Registry session ended before the search results")
                        self._take_error_screenshot(page, "landregistry_session_lost")
                        result.error = MSG_SESSION_LOST
                        context.close()
                        return result
                    logger.warning("No title results found for the given address/postcode")
                    self._take_error_screenshot(page, "landregistry_no_results")
                    result.error = "no_results"
                    context.close()
                    return result
                # F7: never pick one of several titles. This is before the fee
                # step (step 10), so nothing has been ordered.
                n_titles = self._count_title_results(page)
                if n_titles > 1:
                    logger.warning("Land Registry search matched %d titles; nothing ordered", n_titles)
                    template = MSG_MULTIPLE_TITLES_FOR_TITLE if query.title_number else MSG_MULTIPLE_TITLES
                    result.error = template.format(n=n_titles)
                    context.close()
                    return result
                page.locator(TITLE_RESULT_LINK).first.click()
                page.wait_for_load_state("domcontentloaded")
                page.wait_for_timeout(2000)

                # STEP 7: Extract property details
                try:
                    result.title_number = page.locator("#formSubHeader span").first.inner_text().strip()
                except:
                    pass
                try:
                    subtext = page.locator("#formSubHeader .clearBoth").inner_text()
                    for line in subtext.splitlines():
                        line = line.strip()
                        if line.startswith("Address:"):
                            result.address = line.replace("Address:", "").strip()
                        elif line.startswith("Tenure:"):
                            result.tenure = line.replace("Tenure:", "").strip()
                        elif "administered by:" in line:
                            result.administered_by = line.split("administered by:")[-1].strip()
                except:
                    pass

                # STEP 8: Select OC1
                page.check("input[value='OC1']")
                page.click("input[name='btnNext']")
                page.wait_for_load_state("domcontentloaded")
                page.wait_for_timeout(2000)

                # STEP 9: Check Register and/or Title Plan
                if query.order_register:
                    try:
                        page.check("input[name='registerChoiceTemp']")
                    except:
                        pass
                if query.order_title_plan:
                    try:
                        page.check("input[name='titlePlanChoiceTemp']")
                    except:
                        pass
                page.click("input[name='btnNext']")
                page.wait_for_load_state("domcontentloaded")
                page.wait_for_timeout(2000)

                # STEP 10: Fee confirmation → Submit
                page.wait_for_selector("input[name='btnSubmit']", timeout=30000)
                page.click("input[name='btnSubmit']")
                page.wait_for_load_state("domcontentloaded")
                page.wait_for_timeout(3000)

                # STEP 11: Get PDF hrefs
                # One stamp per job: the register and title plan share it.
                timestamp = unique_stamp(utc=True)
                title_safe = (result.title_number or "unknown").replace("/", "_")

                try:
                    reg_href = page.locator("a[href*='ImageServlet'][href*='OC1REG']").first.get_attribute("href")
                    if reg_href:
                        result.register_url = f"{BASE}{reg_href}" if reg_href.startswith("/") else reg_href
                except:
                    pass

                try:
                    tp_href = page.locator("a[href*='ImageServlet'][href*='OC1TP']").first.get_attribute("href")
                    if tp_href:
                        result.title_plan_url = f"{BASE}{tp_href}" if tp_href.startswith("/") else tp_href
                except:
                    pass

                # STEP 12: Download Register PDF
                register_dl_failed = title_plan_dl_failed = False
                if result.register_url:
                    try:
                        fname = f"{title_safe}_register_{timestamp}.pdf"
                        file_save_path = os.path.join(DOWNLOAD_DIR, fname)
                        with page.expect_download(timeout=120000) as dl:
                            page.locator("a[href*='ImageServlet'][href*='OC1REG']").first.click()
                        dl.value.save_as(file_save_path)
                        result.register_local_path = f"/api/files/landregistry/{fname}"
                        try:
                            result.register_data = parse_pdf(file_save_path, doc_type="register")
                        except Exception as e:
                            result.register_data = {"parse_error": str(e)}
                    except Exception as e:
                        register_dl_failed = True
                        result.error = f"Register PDF download error: {e}"

                # Wait a bit after register download before trying title plan
                page.wait_for_timeout(2000)

                # Download Title Plan PDF
                if result.title_plan_url:
                    try:
                        fname = f"{title_safe}_title_plan_{timestamp}.pdf"
                        file_save_path = os.path.join(DOWNLOAD_DIR, fname)
                        with page.expect_download(timeout=120000) as dl:
                            page.locator("a[href*='ImageServlet'][href*='OC1TP']").first.click()
                        dl.value.save_as(file_save_path)
                        result.title_plan_local_path = f"/api/files/landregistry/{fname}"
                        try:
                            result.title_plan_data = parse_pdf(file_save_path, doc_type="title_plan")
                        except Exception as e:
                            result.title_plan_data = {"parse_error": str(e)}
                    except Exception as e:
                        title_plan_dl_failed = True
                        existing = result.error or ""
                        result.error = (existing + " | " if existing else "") + f"Title plan PDF download error: {e}"

                # Q31 item 3: after the fee step the order was submitted, so a
                # missing or unreadable document is an error that keeps the
                # purchase status (never "nothing ordered").
                problems = self._document_problems(result, query, register_dl_failed, title_plan_dl_failed)
                if problems:
                    result.error = " | ".join(([result.error] if result.error else []) + problems)

                # Screenshot
                _ss_name = evidence_name("landregistry", ".png")
                try:
                    screenshot_bytes = page.screenshot(full_page=True)
                    result.screenshot_url = upload_screenshot_to_s3_sync(screenshot_bytes, _ss_name)
                    logger.info("Screenshot uploaded to S3: %s", result.screenshot_url)
                except Exception as e:
                    logger.warning(f"Screenshot failed: {e}")
                    result.screenshot_url = None

                result.customer_reference = query.customer_reference
                context.close()

        except Exception as e:
            # 3b-1c: keep an earlier error (e.g. a document problem after the
            # order) instead of replacing it with this later one.
            result.error = " | ".join(([result.error] if result.error else []) + [str(e)])
        return result

    @staticmethod
    def _count_title_results(page) -> int:
        """How many different titles the search results offer to order (F7).

        One link: 1, as before (its href is not read). Several links: the
        number of distinct hrefs, so a title linked twice on the page counts
        once; a link whose href cannot be read counts as a title of its own.
        Errors are not caught: they end the job before anything is ordered."""
        links = page.locator(TITLE_RESULT_LINK)
        n = links.count()
        if n <= 1:
            return n
        seen, unknown = set(), 0
        for i in range(n):
            href = (links.nth(i).get_attribute("href") or "").strip()
            if href:
                seen.add(href)
            else:
                unknown += 1
        return len(seen) + unknown

    @staticmethod
    def _session_lost(page) -> bool:
        """The portal signed this session out (another login on the account
        displaces it): the sign-in page or its "signed in elsewhere" prompt is
        showing. Never raises; unknown counts as not lost."""
        try:
            if "pkmslogin" in (page.url or ""):
                return True
            return bool(page.locator("input#username").is_visible()
                        or page.locator("a[href='/pkmsdisplace']").is_visible())
        except Exception:
            return False

    @staticmethod
    def _document_problems(result, query, register_dl_failed: bool, title_plan_dl_failed: bool) -> list:
        """What is missing or unreadable after the order was submitted (step 10).
        A download error already reported is not reported twice."""
        problems = []
        register_ok = False
        if query.order_register and not register_dl_failed:
            if not result.register_local_path:
                problems.append(MSG_REGISTER_MISSING)
            else:
                data = result.register_data or {}
                a_raw = (data.get("a_register") or {}).get("raw") if isinstance(data.get("a_register"), dict) else ""
                b_raw = (data.get("b_register") or {}).get("raw") if isinstance(data.get("b_register"), dict) else ""
                if data.get("parse_error") or not a_raw or not b_raw:
                    problems.append(MSG_REGISTER_UNREADABLE)
                else:
                    register_ok = True
        if query.order_title_plan and not title_plan_dl_failed and not result.title_plan_local_path:
            if not query.order_register:
                problems.append(MSG_TITLE_PLAN_ONLY_MISSING)
            elif register_ok:
                problems.append(MSG_TITLE_PLAN_MISSING)
            else:
                problems.append(MSG_TITLE_PLAN_NOT_OFFERED)
        return problems

    def _take_error_screenshot(self, page, name_prefix: str):
        """Save a debug screenshot when an error occurs."""
        try:
            _ss_name = evidence_name(name_prefix, ".png")
            screenshot_bytes = page.screenshot(full_page=True)
            screenshot_url = upload_screenshot_to_s3_sync(screenshot_bytes, _ss_name)
            logger.info("Error screenshot uploaded to S3: %s", screenshot_url)
        except Exception as e:
            logger.warning(f"Could not save error screenshot: {e}")