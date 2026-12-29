from scrapers.nationwide.models import NationwideQuery
from scrapers.nationwide.scraper import NationwideScraper
from scrapers.parkers.scraper import ParkersScraper
from scrapers.parkers.models import ParkersConfig
from scrapers.listentotaxman import ListenToTaxmanScraper, ScrapeConfig as TaxScrapeConfig
import asyncio
import threading
import uuid
import logging
import json
import os
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
from app.core import cache_shadow, concurrency
from app.core.concurrency import CapacityBusy, busy_message, run_api_job, run_browser_job
from app.core.redaction import redact, redact_fields
from scrapers.common import locks
from scrapers.common.atomic import atomic_write_json

load_dotenv()

logger = logging.getLogger(__name__)


# ── Capacity control (performance guide Part C, Phase 2; section 2.6) ─────────
# Every route below runs its work through run_browser_job / run_api_job. When
# no capacity is free in time, the waiting room is full, the worker is stopping
# or capacity control is unavailable, they raise CapacityBusy, and ONLY that is
# caught: the route then returns its existing error-shaped result with the busy
# text in `error` (HTTP 200, as for every scraper result). Any other exception
# propagates exactly as before. Pools are read from the module at call time,
# because concurrency.start() creates them.

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _busy_warning(route: str, exc: CapacityBusy) -> None:
    logger.warning("%s refused: %s capacity busy (%s, waited %.1fs)",
                   route, exc.kind, exc.reason, exc.waited_s)

# ── IDU background session keeper ─────────────────────────────────────────────
# Started once at module-import time so the session is always warm.
# No human intervention ever required.
def _start_idu_keeper():
    try:
        from scrapers.idu.session_keeper import start_session_keeper
        _u = os.getenv("IDU_USERNAME", "")
        _p = os.getenv("IDU_PASSWORD", "")
        if _u and _p:
            # Disabled: do not auto-start IDU session keeper on startup.
            # start_session_keeper(username=_u, password=_p)
            pass
        else:
            logger.warning(
                "IDU_USERNAME / IDU_PASSWORD not set in .env — "
                "session keeper not started. Set them to enable full automation."
            )
    except Exception as exc:
        logger.warning("Could not start IDU session keeper: %s", exc)

# Run in a short-lived thread so it doesn't block module import
threading.Thread(target=_start_idu_keeper, daemon=True, name="IDUKeeperStarter").start()
# ──────────────────────────────────────────────────────────────────────────────

# Global session storage for IDU OTP flow
# active_idu_sessions remains in-memory because it holds live Playwright/Browser objects 
# which cannot be serialized to disk. However, active_idu_results is now file-based.
active_idu_sessions = {}  # session_id -> IDUScraper instance


# ── IDU Threading Lock ───────────────────────────────────────────────────────
# Used to ensure only one thread at a time performs core IDU browser operations.
# Playwright's sync_api is strictly bound to the thread that created it.
# We no longer use a singleton IDUScraper object; instead, we create a fresh 
# instance per request, which is 100% thread-safe.
_idu_operation_lock = threading.Lock()

def _run_idu_task(user: str, pwd: str, task_fn):
    """
    Safely execute an IDU task in a dedicated Playwright instance.
    The instance loads the shared session file maintained by the background keeper.
    """
    from scrapers.idu.scraper import IDUScraper
    import os
    from dotenv import load_dotenv
    load_dotenv()
    
    username = user or os.getenv("IDU_USERNAME", "")
    password = pwd or os.getenv("IDU_PASSWORD", "")

    # We use a lock mainly to prevent two threads from trying to 
    # update the session file simultaneously if it ever expires.
    with _idu_operation_lock:
        scraper = IDUScraper(username=username, password=password, headless=None)
        try:
            return task_fn(scraper)
        finally:
            scraper.close()


# ── /idu/start result files (performance guide Phase 3; sections 2.10, 2.11) ──
# One JSON file per session, shared by both workers (a poll may reach either).
#
# Every write goes through _write_idu_result. Under the file's striped
# cross-process lock it re-reads the file and refuses to
#   - create a file that already exists ("create" mode: the first write),
#   - update a missing file (never recreate one that cleanup removed, L4),
#   - overwrite a terminal status: the first `complete`/`error` wins, so a
#     shutdown error never replaces a completed result, and a late completion
#     never replaces the error the caller was already given.
# Writes are atomic (temporary file, then replace), so a poll, which reads
# without the lock, never sees a partial file. Each write stores the writing
# worker in `_owner` (a reserved key); the poll removes it before answering, so
# the poll's keys are exactly as before. Not durable: results do not survive a
# container recreation (Q27, decided "no").
SESSION_RESULT_DIR = Path("backend/output/sessions/results")
SESSION_RESULT_DIR.mkdir(parents=True, exist_ok=True)

IDU_RESULT_TERMINAL = ("complete", "error")
IDU_RESULT_OWNER_KEY = "_owner"
IDU_RESULT_LOCK_TIMEOUT_S = 10.0
IDU_CLEANUP_INTERVAL_S = 60.0          # cleanup at most this often per worker (L5)

_idu_start_tasks: set = set()           # this worker's pending /idu/start tasks (waiting + running, Q5b)
_idu_start_sessions: dict = {}          # task -> session id, for shutdown step 3
_idu_cleanup_last: float | None = None  # time.monotonic() of the last cleanup started


def _get_result_path(session_id: str) -> Path:
    return SESSION_RESULT_DIR / f"{session_id}.json"


def _read_result_file(path: Path):
    """The parsed file, or None when it does not exist. A replace in progress
    can refuse the open for a moment on Windows: retried briefly."""
    for attempt in range(3):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None
        except PermissionError:
            if attempt == 2:
                raise
            time.sleep(0.01)


def _write_idu_result_locked(path: Path, data: dict, mode: str) -> bool:
    """The guarded write itself; the caller holds the file's path lock."""
    current = _read_result_file(path)
    status = data.get("status")
    if mode == "create":
        if current is not None:
            refused = "the file already exists"
        else:
            refused = None
    elif current is None:
        refused = "the file no longer exists; it is not recreated"
    elif isinstance(current, dict) and current.get("status") in IDU_RESULT_TERMINAL:
        refused = f"it is already {current.get('status')}"
    else:
        refused = None
    if refused:
        logger.warning("IDU result %s: %s write refused (%s)", path.stem, status, refused)
        return False
    payload = dict(data)
    payload[IDU_RESULT_OWNER_KEY] = concurrency.owner_record()
    atomic_write_json(path, payload, ensure_ascii=False, indent=2)
    return True


def _write_idu_result(session_id: str, data: dict, mode: str = "update") -> bool:
    """Guarded write of one /idu/start result (see above). Runs in a thread,
    never on the event loop. Returns True if written. Never raises."""
    path = _get_result_path(session_id)
    s = concurrency.settings()
    try:
        if s is None:
            raise RuntimeError("capacity control not started")
        with locks.path_lock(s.lock_dir, path, timeout_s=IDU_RESULT_LOCK_TIMEOUT_S):
            return _write_idu_result_locked(path, data, mode)
    except Exception as exc:
        logger.error("IDU result %s: %s write failed (%s)", session_id, data.get("status"),
                     type(exc).__name__)
        return False


async def _in_file_thread(fn, *args):
    """Run ``fn(*args)`` on concurrency.FILE_EXECUTOR (guide 2.11, L5), or on
    asyncio's thread pool if that executor is not available."""
    loop = asyncio.get_running_loop()
    future = None
    if concurrency.FILE_EXECUTOR is not None:
        try:
            future = loop.run_in_executor(concurrency.FILE_EXECUTOR, fn, *args)
        except RuntimeError:            # shut down
            future = None
    if future is None:
        return await asyncio.to_thread(fn, *args)
    return await future


def _load_idu_result(session_id: str) -> dict:
    return _read_result_file(_get_result_path(session_id))


def _cleanup_one_locked(path: Path, retention_s: float, orphan_s: float) -> None:
    try:
        age = time.time() - path.stat().st_mtime
    except FileNotFoundError:
        return
    try:
        data = _read_result_file(path)
    except ValueError:                  # not JSON: only a partial file from an older build
        data = []
    if data is None:
        return
    if not isinstance(data, dict) or data.get("status") in IDU_RESULT_TERMINAL:
        # Terminal: kept for the retention period after its terminal write.
        if age > retention_s:
            path.unlink(missing_ok=True)
            logger.info("Cleaned up expired session result: %s", path.name)
        return
    # Not terminal: never deleted, whatever its age (its job may be queued or
    # running in either worker). An orphan -- its worker provably gone, or (when
    # that cannot be told) older than IDU_RESULT_ORPHAN_SECONDS -- becomes the
    # restarting error, so a poll stops (M6).
    alive = concurrency.owner_alive(data.get(IDU_RESULT_OWNER_KEY))
    if alive is None:
        alive = age <= orphan_s
    if not alive:
        if _write_idu_result_locked(path, {"status": "error", "message": concurrency.MSG_STOPPING},
                                    "update"):
            logger.warning("IDU result %s: its worker is gone; marked as restarting", path.stem)


def _cleanup_old_sessions() -> None:
    """Safe result cleanup (guide 2.11, P21). Runs in a thread. Never raises."""
    s = concurrency.settings()
    if s is None:
        return
    try:
        paths = list(SESSION_RESULT_DIR.glob("*.json"))
    except OSError:
        return
    for path in paths:
        try:
            with locks.path_lock(s.lock_dir, path, timeout_s=IDU_RESULT_LOCK_TIMEOUT_S):
                _cleanup_one_locked(path, s.idu_result_retention_seconds,
                                    s.idu_result_orphan_seconds)
        except Exception as exc:
            logger.warning("IDU result cleanup: %s skipped (%s)", path.name, type(exc).__name__)


def _maybe_cleanup_sessions() -> None:
    """Start a cleanup on FILE_EXECUTOR at most once per IDU_CLEANUP_INTERVAL_S
    per worker. Never waits for it: a poll or start is never held up (L5)."""
    global _idu_cleanup_last
    executor = concurrency.FILE_EXECUTOR
    if executor is None:
        return
    now = time.monotonic()
    if _idu_cleanup_last is not None and now - _idu_cleanup_last < IDU_CLEANUP_INTERVAL_S:
        return
    _idu_cleanup_last = now
    try:
        executor.submit(_cleanup_old_sessions)
    except RuntimeError:                # shut down
        pass

async def run_tax_scraper(
    salary: int,
    salary_period: str = "month",
    tax_year: str = "2025/26",
    region: str = "UK",
    age: str = "under 65",
    ni_letter: str = "A",
    student_loan: str = "No",
    pension_amount: float = 0,
    pension_type: str = "£",
    pension_relief: str = "RAS",
    rental_income: float = 0,
    rental_expenses: float = 0,
    allowances: float = 0,
    tax_code: str = "",
    married: bool = False,
    blind: bool = False,
    no_ni: bool = False,
):
    """
    Service function to bootstrap the tax scraping process.
    """
    from dotenv import load_dotenv
    load_dotenv()

    config = TaxScrapeConfig(
        salary=salary,
        salary_period=salary_period,
        tax_year=tax_year,
        region=region,
        age=age,
        ni_letter=ni_letter,
        student_loan=student_loan,
        pension_amount=pension_amount,
        pension_type=pension_type,
        pension_relief=pension_relief,
        rental_income=rental_income,
        rental_expenses=rental_expenses,
        allowances=allowances,
        tax_code=tax_code,
        married=married,
        blind=blind,
        no_ni=no_ni,
    )

    def _run_sync():
        headless_mode = os.getenv("HEADLESS", "true").lower() == "true"
        logger.info(f"run_tax_scraper: headless_mode from env = {headless_mode}")
        with ListenToTaxmanScraper(headless=headless_mode) as scraper:
            return scraper.scrape(config, screenshot=True)

    try:
        result = await run_browser_job("taxman", _run_sync)
    except CapacityBusy as exc:
        _busy_warning("taxman", exc)
        from scrapers.listentotaxman import TaxResult, ListenToTaxmanScraper as _Taxman
        return TaxResult(config=asdict(config), scraped_at=_now(), url=_Taxman.URL,
                         error=busy_message(exc)).to_dict()
    return result.to_dict() if hasattr(result, 'to_dict') else result


async def run_counciltax_scraper(postcode: str):
    """
    Service function to bootstrap the council tax scraping process.
    """
    from scrapers.counciltax.scraper import CouncilTaxScraper

    def _run_sync():
        with CouncilTaxScraper() as scraper:
            return scraper.lookup(postcode)

    # Q29 shadow measurement (off unless SCRAPER_CACHE_SHADOW is on): job-line
    # fields only; the result is returned exactly as before.
    shadow = cache_shadow.log_fields_for("counciltax", postcode, cache_shadow.counciltax_data)
    try:
        result = await run_browser_job("counciltax", _run_sync, log_fields=shadow)
    except CapacityBusy as exc:
        _busy_warning("counciltax", exc)
        from scrapers.counciltax.models import CouncilTaxResult
        return CouncilTaxResult(postcode=postcode, scraped_at=_now(),
                                error=busy_message(exc)).to_dict()
    return result.to_dict() if hasattr(result, 'to_dict') else result


async def run_parkers_scraper(plate: str):
    """
    Service function to bootstrap the Parkers scraping process.
    """
    from pathlib import Path
    from dotenv import load_dotenv
    load_dotenv()

    def _run_sync():
        headless_mode = os.getenv("HEADLESS", "true").lower() == "true"
        logger.info(f"run_parkers_scraper: headless_mode from env = {headless_mode}")
        proxy_file_env = os.getenv("PROXY_FILE_PATH", "webshare_100_proxies.txt")
        # Try to resolve proxy file path from project root first
        proxy_file_path = Path(__file__).parent.parent.parent / proxy_file_env
        if not proxy_file_path.exists():
            # If not found in project root, try relative to current working directory
            proxy_file_path = Path(proxy_file_env)
        logger.info(f"run_parkers_scraper: using proxy file = {proxy_file_path.absolute()}")
        scraper = ParkersScraper(headless=headless_mode, proxy_file=str(proxy_file_path))
        return scraper.valuate_by_reg(plate)

    # At most one Parkers job container-wide (H4): its jobs share one Chromium
    # profile. The Parkers limiter is taken before the global browser slot.
    try:
        result = await run_browser_job("parkers", _run_sync, extra_pool=concurrency.PARKERS_SLOTS)
    except CapacityBusy as exc:
        _busy_warning("parkers", exc)
        from scrapers.parkers.models import ParkersResult
        return ParkersResult(error=busy_message(exc)).to_dict()
    return result.to_dict() if hasattr(result, 'to_dict') else result


async def run_mouseprice_scraper(postcode: str):
    """
    Service function to bootstrap the MousePrice scraping process.
    """
    import asyncio
    from scrapers import mouseprice_cache
    from scrapers.mouseprice_scraper import MousePriceScraper
    from pathlib import Path
    from dotenv import load_dotenv
    load_dotenv()

    saved = await _in_file_thread(mouseprice_cache.read, postcode)
    if saved is not None:
        return saved

    def _run_sync():
        # Another request may have fetched this postcode while this one queued.
        saved = mouseprice_cache.read(postcode)
        if saved is not None:
            return saved
        headless_mode = os.getenv("HEADLESS", "true").lower() == "true"
        logger.info(f"run_mouseprice_scraper: headless_mode from env = {headless_mode}")
        proxy_file_env = os.getenv("PROXY_FILE_PATH", "webshare_100_proxies.txt")
        proxy_file_path = Path(__file__).parent.parent.parent / proxy_file_env
        if not proxy_file_path.exists():
            proxy_file_path = Path(proxy_file_env)
        logger.info(f"run_mouseprice_scraper: using proxy file = {proxy_file_path.absolute()}")
        scraper = MousePriceScraper(proxy_file=str(proxy_file_path), headless=headless_mode)
        result = scraper.scrape_postcode(postcode)
        mouseprice_cache.write(postcode, result)
        return result

    # The whole job holds one browser slot: it launches Chromium in up to three
    # places, one after another, between plain HTTP requests. One search at a
    # time (MOUSEPRICE_MAX_GLOBAL): the site's proof-of-work check keeps about
    # two CPUs busy, so several at once fail each other and slow every scraper.
    try:
        result = await run_browser_job("mouseprice", _run_sync, extra_pool=concurrency.MOUSEPRICE_SLOTS)
    except CapacityBusy as exc:
        _busy_warning("mouseprice", exc)
        msg = busy_message(exc)
        # The keys scrape_postcode returns on failure.
        return {"postcode": postcode, "error": msg, "parse_success": False,
                "status": "error", "message": msg, "traceback": ""}
    return result


async def run_nationwide_scraper(
    region: str = "Greater London",
    postcode: str = "",
    property_value: int = 0,
    from_year: int = 0,
    from_quarter: int = 1,
    to_year: int = 0,
    to_quarter: int = 1,
) -> dict:
    """
    Service function to bootstrap the Nationwide HPI scraping process.
    """
    query = NationwideQuery(
        region=region,
        postcode=postcode,
        property_value=property_value,
        from_year=from_year,
        from_quarter=from_quarter,
        to_year=to_year,
        to_quarter=to_quarter,
    )

    headless_mode = os.getenv("HEADLESS", "true").lower() == "true"
    async with NationwideScraper(headless=headless_mode) as scraper:
        # scraper.scrape() only hands _sync_scrape to the scraper's own thread
        # pool; calling _sync_scrape through run_browser_job puts the same work
        # under a browser slot instead (guide PR5).
        try:
            result = await run_browser_job("nationwide", scraper._sync_scrape, query)
        except CapacityBusy as exc:
            _busy_warning("nationwide", exc)
            from scrapers.nationwide.models import NationwideResult
            return NationwideResult(scraped_at=_now(), error=busy_message(exc)).to_dict()

    return result.to_dict() if hasattr(result, 'to_dict') else result


def _rightmove_scraper():
    from scrapers.rightmove.scraper import RightmoveScraper

    proxy_file_env = os.getenv("PROXY_FILE_PATH", "webshare_100_proxies.txt")
    proxy_file_path = Path(__file__).parent.parent.parent / proxy_file_env
    if not proxy_file_path.exists():
        proxy_file_path = Path(proxy_file_env)
    return RightmoveScraper(
        # Always headless unless RIGHTMOVE_HEADLESS=false; ignores the global HEADLESS
        headless=os.getenv("RIGHTMOVE_HEADLESS", "true").lower() == "true",
        proxy_file=str(proxy_file_path),
        max_proxy_attempts=int(os.getenv("RIGHTMOVE_PROXY_ATTEMPTS", "3")),
        allow_direct_fallback=os.getenv("RIGHTMOVE_DIRECT_FALLBACK", "true").lower() == "true",
        browser_channel=os.getenv("RIGHTMOVE_BROWSER_CHANNEL") or None,
        # Pop up a visible browser to sign in when Rightmove asks. Default on for
        # Windows (local dev, has a screen), off elsewhere (Linux server/Docker).
        interactive_login=os.getenv(
            "RIGHTMOVE_INTERACTIVE_LOGIN", "true" if os.name == "nt" else "false"
        ).lower() == "true",
        # Account to sign in with automatically; the login is then saved and reused
        email=os.getenv("RIGHTMOVE_EMAIL", ""),
        password=os.getenv("RIGHTMOVE_PASSWORD", ""),
    )


async def run_rightmove_scraper(address: str, postcode: str = "") -> dict:
    """Rightmove instant valuation + sale history for one address."""
    # scrape() only hands scrape_sync to the scraper's own thread pool; calling
    # scrape_sync through run_browser_job puts the same work under a browser
    # slot instead (guide PR5). The scraper's files are not changed.
    scraper = _rightmove_scraper()
    try:
        result = await run_browser_job("rightmove", scraper.scrape_sync, address, postcode)
    except CapacityBusy as exc:
        _busy_warning("rightmove", exc)
        from scrapers.rightmove.models import RightmoveResult
        return RightmoveResult(scraped_at=_now(), query_address=address, postcode=postcode,
                               error=busy_message(exc)).to_dict()
    return result.to_dict()


async def run_rightmove_addresses(postcode: str) -> dict:
    """The addresses Rightmove lists for a postcode, so the user can pick one."""
    try:
        scraper = _rightmove_scraper()
        shadow = cache_shadow.log_fields_for("rightmove_addresses", postcode,
                                             cache_shadow.address_list_data)   # Q29; off by default
        addresses = await run_browser_job("rightmove_addresses", scraper.find_addresses_sync, postcode,
                                          log_fields=shadow)
        return {"postcode": postcode, "addresses": addresses, "error": None}
    except CapacityBusy as exc:
        _busy_warning("rightmove_addresses", exc)
        return {"postcode": postcode, "addresses": [], "error": busy_message(exc)}
    except Exception as e:
        # RR4: the message quotes the postcode (it is returned, not logged).
        logger.error("Rightmove address lookup failed: %s", type(e).__name__)
        return {"postcode": postcode, "addresses": [], "error": str(e)}


async def run_propertydata_valuation(address: str = "", postcode: str = "", uprn: str = "") -> dict:
    """PropertyData estimate and sale history for one address (API, no browser)."""
    from scrapers.propertydata import value_property
    from scrapers.propertydata.evidence import render_evidence
    from scrapers.propertydata.models import PropertyValuation

    # 1. The valuation: an API job under the PropertyData provider pool.
    try:
        result = await run_api_job("propertydata_api", value_property,
                                   address=address, postcode=postcode, uprn=uprn,
                                   provider_pool=concurrency.PROPERTYDATA_SLOTS)
    except CapacityBusy as exc:
        _busy_warning("propertydata", exc)
        return PropertyValuation(error=busy_message(exc)).to_dict()

    # 2. The evidence image: a browser job, started only after the API slot is
    # released. Evidence is optional, as before: render_evidence returns None
    # when it fails, and a busy browser slot is treated the same way (the
    # valuation is kept, screenshot_url stays null, `error` is not set).
    if result.success or result.nearby_sales:
        s = concurrency.settings()
        try:
            result.screenshot_url = await run_browser_job(
                "propertydata_evidence", render_evidence, result,
                queue_timeout_s=s.propertydata_evidence_queue_timeout if s is not None else None)
        except CapacityBusy as exc:
            _busy_warning("propertydata evidence (valuation kept, no evidence image)", exc)
            result.screenshot_url = None
    return result.to_dict()


async def run_lps_scraper(
    search_type: str = "postcode",
    postcode: str = "",
    property_number: str = "",
    adv_property_number: str = "",
    street: str = "",
    town: str = "",
    district_council: str = "",
    property_id: str = "",
    max_pages: int = 3,
    fetch_details: bool = True,
) -> dict:
    from scrapers.lps.scraper import LpsScraper
    from scrapers.lps.models import LpsQuery

    query = LpsQuery(
        search_type=search_type,
        postcode=postcode,
        property_number=property_number,
        adv_property_number=adv_property_number,
        street=street,
        town=town,
        district_council=district_council,
        property_id=property_id,
        max_pages=max_pages,
    )

    try:
        scraper = LpsScraper()
        result = await run_browser_job("lps", scraper.scrape, query)
        return result.to_dict() if hasattr(result, 'to_dict') else result
    except CapacityBusy as exc:
        _busy_warning("lps", exc)
        return {"error": busy_message(exc), "results": []}
    except Exception as e:
        # Assuming 'logger' is available or imported elsewhere, otherwise use print
        return {"error": str(e), "results": []}


async def run_landregistry_scraper(
    customer_reference: str,
    username: str = None,
    password: str = None,
    title_number: str = "",
    flat: str = "",
    house: str = "",
    street: str = "",
    town: str = "",
    postcode: str = "",
    order_register: bool = True,
    order_title_plan: bool = True,
):
    """
    Service function to bootstrap the Land Registry scraping process.
    """
    from scrapers.landregistry.models import LandRegistryQuery
    from scrapers.landregistry.scraper import LandRegistryScraper
    from pathlib import Path
    from dotenv import load_dotenv
    import asyncio
    load_dotenv()

    query = LandRegistryQuery(
        username=username,
        password=password,
        customer_reference=customer_reference,
        title_number=title_number,
        flat=flat,
        house=house,
        street=street,
        town=town,
        postcode=postcode,
        order_register=order_register,
        order_title_plan=order_title_plan,
    )

    try:
        print("[LR-SERVICE] Starting LandRegistryScraper...", flush=True)
        headless_mode = os.getenv("HEADLESS", "true").lower() == "true"
        logger.info(f"run_landregistry_scraper: headless_mode from env = {headless_mode}")

        # Where the credentials come from -- never the values, nor their length.
        print(
            f"[LR-SERVICE] Credentials source: username={'request' if username else 'env'}, "
            f"password={'request' if password else 'env'}",
            flush=True,
        )

        scraper = LandRegistryScraper(headless=headless_mode)
        # One HMLR account: at most LR_PORTAL_MAX_GLOBAL (1) portal sessions
        # container-wide, so a second login never displaces the first
        # (pkmsdisplace). The LR limiter is taken before the global browser slot,
        # and both stay held until the browser work itself ends.
        result = await run_browser_job("lr_portal", scraper.scrape, query,
                                       extra_pool=concurrency.LR_PORTAL_SLOTS)
        print("[LR-SERVICE] Scraper completed successfully!", flush=True)
        result = result.to_dict() if hasattr(result, 'to_dict') else result
        # The scraper puts exception text into `error`: no credential in it.
        return redact_fields(result, username, password)
    except CapacityBusy as exc:
        _busy_warning("lr_portal", exc)
        # Its existing error shape, with an empty traceback (nothing went wrong).
        return {"error": busy_message(exc), "traceback": "", "register_data": {},
                "title_plan_data": {}}
    except Exception as e:
        import traceback
        # Exception text and traceback are logged and returned: credentials
        # masked in both (keys unchanged). G1 (Batch 5 follow-up): logged only
        # through the logger, never print(), so the request's inputs are masked
        # in the line too (RR4, app/core/log_privacy.py).
        error = redact(str(e), username, password)
        tb = redact(traceback.format_exc(), username, password)
        logger.error("Land Registry scraper service error: %s\n%s", error, tb)

        return {
            "error": error,
            "traceback": tb,
            "register_data": {},
            "title_plan_data": {}
        }


def _lr_bg_busy(customer_reference: str, exc: CapacityBusy) -> dict:
    """The Business Gateway busy reply (user decision Q26, 2026-12-24):
    `code` "unreachable" with `stage` "", which CAT reads as "nothing was sent
    to HMLR, nothing bought" (guide C.13). Nothing is written to the stored
    result, so a later /landregistry/result or poll is not misled."""
    from scrapers.landregistry_bg import service as bg_service
    res = bg_service._empty_result(customer_reference or "")
    res["stage"] = ""
    return bg_service._fail(res, "unreachable", busy_message(exc))


async def run_landregistry_bg(**kwargs) -> dict:
    """Land Registry via Business Gateway (official SOAP API) instead of the browser portal."""
    from scrapers.landregistry_bg import service as bg_service
    try:
        return await run_api_job("lr_bg_order", lambda: bg_service.order(**kwargs),
                                 provider_pool=concurrency.LR_BG_SLOTS)
    except CapacityBusy as exc:
        _busy_warning("lr_bg_order", exc)
        return _lr_bg_busy(kwargs.get("customer_reference", ""), exc)


async def run_landregistry_bg_poll(**kwargs) -> dict:
    """Collect a queued Business Gateway response using its original message ID."""
    from scrapers.landregistry_bg import service as bg_service
    try:
        return await run_api_job("lr_bg_poll", lambda: bg_service.poll(**kwargs),
                                 provider_pool=concurrency.LR_BG_SLOTS)
    except CapacityBusy as exc:
        _busy_warning("lr_bg_poll", exc)
        return _lr_bg_busy(kwargs.get("customer_reference", ""), exc)


async def run_eiir_scraper(
    forename: str,
    surname: str,
    dob: str = "",
    follow_details: bool = True,
) -> dict:
    """
    Service function to run the UK Individual Insolvency Register (EIIR) scraper.
    When dob is provided the result includes an in_iva verdict.
    """
    arrival = time.monotonic()
    from scrapers.eiir.scraper import EiirScraper
    from scrapers.eiir.models import EiirQuery
    from scrapers.eiir import turns

    query = EiirQuery(
        forename=forename,
        surname=surname,
        dob=dob,
        follow_details=follow_details,
    )

    def _run_sync():
        headless_mode = os.getenv("HEADLESS", "true").lower() == "true"
        with EiirScraper(headless=headless_mode) as scraper:
            return scraper.search(query, arrival=arrival)

    # CAT gives EIIR 60 s. First the search's turn at the register, holding no
    # browser (`turns.py`), then at most EIIR_QUEUE_TIMEOUT for a slot. A wait
    # over 10 s is taken off its page budget (TOTAL_TIME_BUDGET_SECONDS).
    # The job line also carries truncated / pages_read; each try has its own.
    async def _run_once():
        s = concurrency.settings()
        left = max(1, round(arrival + turns.LAST_START_SECONDS - time.monotonic()))
        return await run_browser_job(
            "eiir", _run_sync, arrival=arrival,
            queue_timeout_s=min(s.eiir_queue_timeout, left) if s is not None else None,
            log_fields=_eiir_log_fields)

    try:
        result = await turns.search(_run_once, arrival, concurrency.is_stopping, _in_file_thread)
    except CapacityBusy as exc:
        _busy_warning("eiir", exc)
        from scrapers.eiir.models import EiirResult
        from scrapers.eiir.parser import normalise_dob
        # The existing error shape: never a verdict.
        return EiirResult(search_term=f"{forename} {surname}".strip(), forename=forename,
                          surname=surname, dob=(normalise_dob(dob) if dob else None) or dob,
                          scraped_at=_now(), error=busy_message(exc)).to_dict()
    return result.to_dict()


def _eiir_log_fields(result) -> dict:
    """EIIR's extra job-line fields: counts and flags only, no names."""
    return {"truncated": bool(getattr(result, "truncated", False)),
            "pages_read": int(getattr(result, "pages_read", 0) or 0)}


async def run_child_maintenance_scraper(
    role: str,
    multiple_receiving_parents: bool,
    benefits: list[str],
    income: float,
    income_frequency: str,
    add_parent_names: bool,
    paying_parent_name: str,
    receiving_parent_name: str,
    child_name: str,
    other_children_in_home,  # str ("None","1","2","3 or more") or int
    receiving_parents: list[dict],
    headless: bool = True
):
    """
    Service function to bootstrap the GOV.UK child maintenance scraper.

    Accepts the new frontend payload shape where each receiving parent has:
        { children_count: int, children_names: [str, ...], overnight_stays: str }
    Also supports the legacy shape: { children: [{name, overnight_stays}, ...] }
    """
    from scrapers.child_maintenance.models import (
        ChildMaintenanceQuery,
        ReceivingParent,
        ChildOvernightStay,
    )
    from scrapers.child_maintenance.scraper import ChildMaintenanceScraper

    parsed_receiving_parents = []
    for parent in receiving_parents or []:
        children: list[ChildOvernightStay] = []

        # ── NEW shape: { children_count, children_names, overnight_stays } ──
        if "children_count" in parent or "children_names" in parent:
            count = max(1, int(parent.get("children_count") or 1))
            names: list[str] = list(parent.get("children_names") or [])
            # Pad with placeholders if names list is shorter than count
            while len(names) < count:
                names.append(f"Child {len(names) + 1}")
            # Use parent-level overnight_stays for every child
            overnight = parent.get("overnight_stays", "never") or "never"
            for j, name in enumerate(names[:count]):
                clean_name = name.strip()
                if not clean_name and j == 0 and child_name:
                    clean_name = child_name.strip()
                if not clean_name:
                    clean_name = f"Child {j + 1}"
                    
                children.append(
                    ChildOvernightStay(
                        name=clean_name,
                        overnight_stays=overnight,
                    )
                )

        # ── LEGACY shape: { children: [{name, overnight_stays}, ...] } ──
        else:
            for child in parent.get("children", []):
                children.append(
                    ChildOvernightStay(
                        name=child.get("name", ""),
                        overnight_stays=child.get("overnight_stays", "never"),
                    )
                )

        # Ensure at least one child entry
        if not children:
            children.append(ChildOvernightStay(name="Child 1", overnight_stays="never"))

        parsed_receiving_parents.append(ReceivingParent(children=children))

    query = ChildMaintenanceQuery(
        role=role,
        multiple_receiving_parents=multiple_receiving_parents,
        benefits=benefits or [],
        income=float(income or 0),
        income_frequency=income_frequency,
        add_parent_names=add_parent_names,
        paying_parent_name=paying_parent_name,
        receiving_parent_name=receiving_parent_name,
        child_name=child_name,
        other_children_in_home=other_children_in_home,  # passed as-is; scraper normalises
        receiving_parents=parsed_receiving_parents,
    )

    def _run_sync():
        with ChildMaintenanceScraper(headless=headless) as scraper:
            return scraper.scrape(query)

    try:
        result = await run_browser_job("child_maintenance", _run_sync)
    except CapacityBusy as exc:
        _busy_warning("child_maintenance", exc)
        from scrapers.child_maintenance.models import ChildMaintenanceResult
        return ChildMaintenanceResult(error=busy_message(exc)).to_dict()
    return result.to_dict() if hasattr(result, "to_dict") else result


async def run_idu_scraper_start(
    forename: str,
    surname: str,
    username: str = None,
    password: str = None,
    dd: str = "",
    mm: str = "",
    yyyy: str = "",
    gender: str = "",
    middlename: str = "",
    reference: str = "",
    house: str = "",
    street: str = "",
    town: str = "",
    postcode: str = "",
    email: str = "",
    email2: str = "",
    mobile: str = "",
    mobile2: str = "",
    landline: str = "",
    landline2: str = "",
):
    """
    Step 1: Start IDU scraper in background, wait for OTP.
    """
    from scrapers.idu.checks import problem as idu_problem
    from scrapers.idu.models import IDUConfig

    session_id = str(uuid.uuid4())
    
    config = IDUConfig(
        forename=forename,
        surname=surname,
        dd=dd,
        mm=mm,
        yyyy=yyyy,
        gender=gender,
        middlename=middlename,
        reference=reference,
        house=house,
        street=street,
        town=town,
        postcode=postcode,
        email=email,
        email2=email2,
        mobile=mobile,
        mobile2=mobile2,
        landline=landline,
        landline2=landline2,
    )

    response = {"session_id": session_id, "status": "processing"}
    refused = idu_problem(config)

    # Phase 3 (guide Stage 8 step 3). Cleanup first, before any admission and
    # never on the event loop. Then `processing` is written BEFORE replying, so
    # an immediate poll answers `processing`, not "Session not found".
    _maybe_cleanup_sessions()
    if not await _in_file_thread(_write_idu_result, session_id, {"status": "processing"}, "create"):
        # Logged by the writer. No job is started; a poll answers "Session not found".
        return response
    if refused:
        # As for a busy worker below: the poll gives the error, no job is started.
        await _in_file_thread(_write_idu_result, session_id,
                              {"status": "error", "message": refused}, "update")
        return response

    s = concurrency.settings()
    limit = (s.idu_start_max_pending_per_worker if s is not None
             else concurrency.SETTING_SPECS["IDU_START_MAX_PENDING_PER_WORKER"].default)
    if len(_idu_start_tasks) >= limit:
        # Pending = waiting + running in this worker (Q5b). Full: the reply is
        # unchanged, the poll gives the busy error, and no task is created.
        busy = CapacityBusy("idu_start", concurrency.REASON_WAITING_ROOM_FULL, 0.0,
                            job_kind="browser")
        _busy_warning("idu_start", busy)
        await _in_file_thread(_write_idu_result, session_id,
                              {"status": "error", "message": busy_message(busy)}, "update")
        return response

    # An asyncio task (no thread per request), kept in a set so it is not
    # garbage-collected; the done-callback removes it. Duplicates are allowed (Q10).
    task = asyncio.get_running_loop().create_task(
        _idu_start_task(session_id, username, password, config))
    _idu_start_tasks.add(task)
    _idu_start_sessions[task] = session_id
    task.add_done_callback(_idu_start_task_done)
    return response


def _idu_start_job(sid, user, pwd, conf) -> dict:
    """The /idu/start job, in its browser thread. It writes its own result
    (`complete` or its error), so the result is written even if the task that
    awaits it is gone (shutdown). Returns only whether it failed, for the job line."""
    try:
        def _logic(scraper):
            # Attach OTP sync for Step 1-2 flow
            scraper.otp_event = threading.Event()
            scraper.otp_value = {"code": ""}
            scraper.session_id = sid
            active_idu_sessions[sid] = scraper
            # The browser will load the background-keeper's session file automatically
            return scraper.search(conf, screenshot=True)

        result = _run_idu_task(user, pwd, _logic)

        data = {
            "status": "complete",
            # The scraper puts exception text into `error`: no credential in it.
            "result": redact_fields(
                result.to_dict() if hasattr(result, 'to_dict') else result, user, pwd)
        }
    except Exception as e:
        data = {
            "status": "error",
            "message": redact(str(e), user, pwd)
        }
    finally:
        if sid in active_idu_sessions:
            del active_idu_sessions[sid]
    _write_idu_result(sid, data, "update")
    return {"error": data["status"] == "error"}


async def _idu_start_task(sid, user, pwd, conf) -> None:
    """Admission and the job for one /idu/start session (option A: the
    container-wide IDU slot, then a global browser slot). Writes the error
    itself only for failures before the job ran."""
    s = concurrency.settings()
    try:
        await run_browser_job("idu_browser_async", _idu_start_job, sid, user, pwd, conf,
                              queue_timeout_s=s.idu_queue_timeout if s is not None else None,
                              extra_pool=concurrency.IDU_BROWSER_SLOTS)
    except CapacityBusy as exc:
        # Includes the stop signal reaching a waiting task (H1): "Service restarting".
        _busy_warning("idu_start", exc)
        await _in_file_thread(_write_idu_result, sid,
                              {"status": "error", "message": busy_message(exc)}, "update")
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        # Not the job's own failure (the job writes that): something failed
        # around it. Reported as before (redacted text); logged by the done-callback.
        await _in_file_thread(_write_idu_result, sid,
                              {"status": "error", "message": redact(str(exc), user, pwd)}, "update")
        raise


def _idu_start_task_done(task) -> None:
    """Remove the task from the set; log an unexpected exception once
    (session id and job name only, no search details)."""
    _idu_start_tasks.discard(task)
    sid = _idu_start_sessions.pop(task, None)
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.error("IDU start %s: job idu_browser_async failed unexpectedly (%s)",
                     sid, type(exc).__name__)


async def idu_start_shutdown_step() -> None:
    """Shutdown step 3 (guide 2.10), called by concurrency.shutdown() after the
    grace period: every /idu/start session of this worker still pending gets
    "Service restarting" through the guarded writer (refused if its job already
    wrote a result), then its task is cancelled. A job thread still running
    keeps its slot; its later completion write is refused."""
    pending = [(task, _idu_start_sessions.get(task)) for task in list(_idu_start_tasks)
               if not task.done()]
    for task, sid in pending:
        if sid is not None:
            await _in_file_thread(_write_idu_result, sid,
                                  {"status": "error", "message": concurrency.MSG_STOPPING}, "update")
        task.cancel()
    if pending:
        await asyncio.gather(*(task for task, _sid in pending), return_exceptions=True)


async def run_idu_scraper_submit_otp(session_id: str, otp: str):
    """
    Step 2: Submit OTP to unblock the background scraper.
    """
    return {"status": "error", "message": "Manual OTP submission is deprecated. The system is fully automated via email."}


async def run_idu_scraper_get_result(session_id: str):
    """
    Step 3: Poll for IDU result.
    """
    _maybe_cleanup_sessions()           # at most once a minute, never waited for
    result = _load_idu_result(session_id)
    if not result:
        return {"status": "error", "message": "Session not found"}
    if isinstance(result, dict):
        result.pop(IDU_RESULT_OWNER_KEY, None)   # internal; the reply keys are unchanged
    return result


async def run_idu_scraper(
    forename: str,
    surname: str,
    username: str = None,
    password: str = None,
    dd: str = "",
    mm: str = "",
    yyyy: str = "",
    gender: str = "",
    middlename: str = "",
    reference: str = "",
    house: str = "",
    street: str = "",
    town: str = "",
    postcode: str = "",
    email: str = "",
    email2: str = "",
    mobile: str = "",
    mobile2: str = "",
    landline: str = "",
    landline2: str = "",
):
    """
    Service function to bootstrap the IDU (Tracesmart) scraping process.
    """
    from scrapers.idu.checks import problem as idu_problem
    from scrapers.idu.models import IDUConfig

    arrival = time.monotonic()
    config = IDUConfig(
        forename=forename,
        surname=surname,
        dd=dd,
        mm=mm,
        yyyy=yyyy,
        gender=gender,
        middlename=middlename,
        reference=reference,
        house=house,
        street=street,
        town=town,
        postcode=postcode,
        email=email,
        email2=email2,
        mobile=mobile,
        mobile2=mobile2,
        landline=landline,
        landline2=landline2,
    )

    refused = idu_problem(config)
    if refused:
        logger.warning("%s", refused)       # names the field, never its value
        return {"status": "error", "error": refused, "traceback": ""}

    try:
        def _run_idu_sync(user, pwd, conf):
            try:
                def _safe_task(s):
                    res = s.search(conf)
                    # If res is already a dict (e.g. error or No Match), don't call to_dict()
                    if hasattr(res, 'to_dict'):
                        res = res.to_dict()
                    # The scraper puts exception text into `error`: no credential in it.
                    return redact_fields(res, user, pwd)
                return _run_idu_task(user, pwd, _safe_task)
            except Exception as e:
                import traceback
                # Logged and returned: credentials masked in both (keys unchanged).
                error = redact(str(e), user, pwd)
                tb = redact(traceback.format_exc(), user, pwd)
                logger.error("IDU Internal Sync Error: %s\n%s", error, tb)
                return {"status": "error", "error": error, "traceback": tb}

        # Phase 3, option A (Q1): the container-wide IDU slot first, then a
        # global browser slot, both within IDU_QUEUE_TIMEOUT (Q4, 60 s) from
        # arrival. `_run_idu_task` and `_idu_operation_lock` stay as an inner net.
        s = concurrency.settings()
        return await run_browser_job(
            "idu_browser", _run_idu_sync, username, password, config, arrival=arrival,
            queue_timeout_s=s.idu_queue_timeout if s is not None else None,
            extra_pool=concurrency.IDU_BROWSER_SLOTS)
    except CapacityBusy as exc:
        _busy_warning("idu", exc)
        return {"status": "error", "error": busy_message(exc), "traceback": ""}
    except Exception as outer_e:
        import traceback
        return {"status": "error", "error": redact(str(outer_e), username, password),
                "traceback": redact(traceback.format_exc(), username, password)}


# ── IDU method: browser scraper or API ────────────────────────────────────────
# `/scrapers/idu` takes `method=scraper|api`, as `/scrapers/landregistry` takes
# `method=portal|gateway`. With no `method` -- how CAT calls it -- the server's
# IDU_DEFAULT_METHOD decides, and that defaults to "scraper": CAT keeps the
# browser scraper until IDU_DEFAULT_METHOD=api is set on purpose on the server.
IDU_METHODS = ("scraper", "api")


def resolve_idu_method(method: str = "") -> str:
    """The IDU method for a request: `method` if given (ValueError if it is not
    one of IDU_METHODS), else IDU_DEFAULT_METHOD, else "scraper". A wrong
    IDU_DEFAULT_METHOD is logged and the scraper used, so a typo on the server
    never changes what CAT gets."""
    chosen = (method or "").strip().lower()
    if chosen:
        if chosen not in IDU_METHODS:
            raise ValueError(f"method must be one of {', '.join(IDU_METHODS)} (got {method!r})")
        return chosen
    default = os.getenv("IDU_DEFAULT_METHOD", "").strip().lower() or "scraper"
    if default not in IDU_METHODS:
        logger.error("IDU_DEFAULT_METHOD=%r is not one of %s; using the scraper",
                     default, ", ".join(IDU_METHODS))
        return "scraper"
    return default


async def run_idu_api_search(**fields) -> dict:
    """IDU search over the provider's API (scrapers/idu_api) -- no browser, no
    TraceSmart login, and none of the scraper's locks. `fields` are IDUConfig's."""
    from scrapers.idu.models import IDUConfig
    from scrapers.idu_api import search

    known = IDUConfig.__dataclass_fields__
    config = IDUConfig(**{k: ("" if v is None else v) for k, v in fields.items() if k in known})
    try:
        return await run_api_job("idu_api", search, config,
                                 provider_pool=concurrency.IDU_API_SLOTS)
    except CapacityBusy as exc:
        _busy_warning("idu_api", exc)
        return _idu_api_busy(config, exc)


def _idu_api_busy(config, exc: CapacityBusy) -> dict:
    """The IDU API busy reply (user decision Q26, 2026-12-24): the API's own
    failure answer with `code` "busy". CAT reads only `status` / `error`
    (guide C.13), and the busy text contains none of CAT's permanent-failure
    phrases, so CAT retries it."""
    from scrapers.idu.models import IDUResult
    from scrapers.idu_api.service import _answer
    return _answer(IDUResult(config=dict(config.__dict__),
                             scraped_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                             error=busy_message(exc)), "busy")

