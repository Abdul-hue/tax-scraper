"""Route harness for the Phase 2 tests (guide Part C, Phase 2).

Drives the real FastAPI app (``main.app``) over ASGI, lifespan included, with
every scraper / API client replaced by a fake. Nothing here launches a browser,
opens a socket or calls a provider. Not collected by pytest (no ``test_``
prefix); ``tests/test_phase2_routes.py`` and the baseline capture use it.

Each route in Phase 2's scope has three cases, captured with the UNMODIFIED
code before any Phase 2 edit (``tests/fixtures/phase2_baseline.json``):

- ``success``: the fake returns a complete result;
- ``error``: the fake returns the route's own error result;
- ``exception``: the fake raises ``RuntimeError("boom")`` (unexpected
  exception, guide M1).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable
from unittest import mock
from urllib.parse import urlencode

BACKEND = Path(__file__).resolve().parents[1]
BASELINE_FILE = Path(__file__).resolve().parent / "fixtures" / "phase2_baseline.json"
FIXED_AT = "2026-01-02T03:04:05Z"
OUTCOMES = ("success", "error", "exception")


# ── the real application, without the real .env or a root logging change ─────
def import_main():
    import dotenv
    cwd = os.getcwd()
    os.chdir(BACKEND)                # main.py creates and mounts ./static
    try:
        with mock.patch.object(dotenv, "load_dotenv", lambda *a, **k: False), \
                mock.patch.object(logging, "basicConfig", lambda *a, **k: None):
            import main
    finally:
        os.chdir(cwd)
    return main


# ── what every fake does ──────────────────────────────────────────────────────
class Behaviour:
    """Shared by every fake. ``outcome`` picks the result; ``hold`` (an Event)
    makes the fake job block until it is set; ``started`` is set when a fake
    job begins; ``calls`` records which fakes ran (thread-safe append)."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.outcome = "success"
        self.hold: threading.Event | None = None
        self.started = threading.Event()
        self.calls: list[str] = []
        self.evidence: Callable[[Any], Any] | None = None
        self.work: Callable[[], None] | None = None     # runs inside every fake job
        self.success_override: Callable[[Any], Any] | None = None
        self.holds: dict[str, threading.Event] = {}    # per fake name
        self.threads: dict[str, str] = {}              # fake name -> thread name
        self._lock = threading.Lock()
        self.running = 0
        self.peak = 0

    def run(self, name: str, success: Callable[[], Any], error: Callable[[], Any]) -> Any:
        with self._lock:
            self.calls.append(name)
            self.threads[name] = threading.current_thread().name
            self.running += 1
            self.peak = max(self.peak, self.running)
        try:
            self.started.set()
            for event in (self.hold, self.holds.get(name)):
                if event is not None and not event.wait(30):
                    raise RuntimeError("fake job was never released")
            if self.work is not None:
                self.work()
            if self.outcome == "exception":
                raise RuntimeError("boom")
            if self.outcome == "success":
                result = success()
                return self.success_override(result) if self.success_override else result
            return error()
        finally:
            with self._lock:
                self.running -= 1


B = Behaviour()


# ── fakes, one per scraper / client ───────────────────────────────────────────
class FakeTaxman:
    URL = "https://www.listentotaxman.com"

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def scrape(self, config, screenshot=False):
        from scrapers.listentotaxman import TaxResult
        base = dict(config=asdict(config), scraped_at=FIXED_AT, url=self.URL)
        return B.run("taxman",
                     lambda: TaxResult(**base,
                                       payslip=[{"label": "Gross Pay", "percent": "",
                                                 "yearly": "£30,000", "monthly": "£2,500",
                                                 "weekly": "£576.92"}],
                                       summary={"Gross Pay": {"yearly": "£30,000"}},
                                       screenshot_url="https://example.invalid/t.png"),
                     lambda: TaxResult(**base, error="fake error"))


class FakeCouncilTax:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def lookup(self, postcode):
        from scrapers.counciltax.models import CouncilTaxResult, PropertyRecord
        return B.run("counciltax",
                     lambda: CouncilTaxResult(postcode=postcode, scraped_at=FIXED_AT,
                                              properties=[PropertyRecord(address="1 Fake Street",
                                                                         band="C",
                                                                         annual_amount="£1,800",
                                                                         monthly_amount=150.0,
                                                                         postcode=postcode)]),
                     lambda: CouncilTaxResult(postcode=postcode, scraped_at=FIXED_AT,
                                              error="fake error"))


class FakeParkers:
    def __init__(self, *a, **k):
        pass

    def valuate_by_reg(self, plate):
        from scrapers.parkers.models import ParkersResult, ValuationPrices
        return B.run("parkers",
                     lambda: ParkersResult(plate=plate, config={"plate": plate}, scraped_at=FIXED_AT,
                                           reg_plate=plate, make="Fake", model="Car", year="2020",
                                           prices=ValuationPrices(private_low="£1,000",
                                                                  private_high="£1,500",
                                                                  part_exchange="£800")),
                     lambda: ParkersResult(plate=plate, error="not_found", message="fake error"))


class FakeMouseprice:
    def __init__(self, *a, **k):
        pass

    def scrape_postcode(self, postcode):
        return B.run("mouseprice",
                     lambda: {"postcode": postcode, "number_of_sales": "12",
                              "average_price": "£250,000", "avg_psqm": "£3,000",
                              "parse_success": True, "no_results": False,
                              "no_results_reason": "", "url": "https://example.invalid/m",
                              "html_file": "output/m.html", "screenshot_url": None},
                     lambda: {"postcode": postcode, "error": "fake error", "parse_success": False,
                              "status": "error", "message": "Error scraping postcode: fake error",
                              "traceback": "Traceback: fake"})


class FakeNationwide:
    """Supports today's path (``async with`` + ``await scrape``, which runs
    ``_sync_scrape`` on an executor) and Phase 2's (``_sync_scrape`` directly)."""

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def scrape(self, query):
        return await asyncio.get_running_loop().run_in_executor(None, self._sync_scrape, query)

    def _sync_scrape(self, query):
        from scrapers.nationwide.models import NationwideResult
        return B.run("nationwide",
                     lambda: NationwideResult(scraped_at=FIXED_AT, from_label="Q1 2020",
                                              from_value="£200,000", to_label="Q1 2024",
                                              to_value="£250,000", percentage_change="25%",
                                              description="fake"),
                     lambda: NationwideResult(scraped_at=FIXED_AT, error="fake error"))


class FakeRightmove:
    async def scrape(self, address, postcode=""):
        return await asyncio.get_running_loop().run_in_executor(None, self.scrape_sync, address, postcode)

    async def find_addresses(self, postcode):
        return await asyncio.get_running_loop().run_in_executor(None, self.find_addresses_sync, postcode)

    def scrape_sync(self, address, postcode=""):
        from scrapers.rightmove.models import RightmoveResult
        return B.run("rightmove",
                     lambda: RightmoveResult(scraped_at=FIXED_AT, query_address=address,
                                             postcode=postcode, estimate="£250,000",
                                             estimate_value=250000),
                     lambda: RightmoveResult(scraped_at=FIXED_AT, query_address=address,
                                             postcode=postcode, error="fake error"))

    def find_addresses_sync(self, postcode):
        def error():
            raise LookupError("fake error")
        return B.run("rightmove_addresses",
                     lambda: [{"address": "1 Fake Street", "details_url": "https://example.invalid/1"}],
                     error)


def fake_value_property(address="", postcode="", uprn=""):
    from scrapers.propertydata.models import PropertyValuation
    return B.run("propertydata",
                 lambda: PropertyValuation(scraped_at=FIXED_AT, query_address=address,
                                           postcode=postcode, estimate="£250,000",
                                           estimate_value=250000, confidence="high"),
                 lambda: PropertyValuation(scraped_at=FIXED_AT, query_address=address,
                                           error="fake error", error_code="X03"))


def fake_render_evidence(result):
    B.calls.append("propertydata_evidence")
    B.threads["propertydata_evidence"] = threading.current_thread().name
    if B.evidence is not None:
        return B.evidence(result)
    return "https://example.invalid/evidence.png"


class FakeLps:
    def __init__(self, *a, **k):
        pass

    def scrape(self, query):
        from scrapers.lps.models import LpsProperty, LpsResult
        return B.run("lps",
                     lambda: LpsResult(scraped_at=FIXED_AT, search_type=query.search_type,
                                       properties=[LpsProperty(property_id="1",
                                                               full_address="1 Fake Street",
                                                               capital_value="£100,000")],
                                       total_found=1, pages_scraped=1),
                     lambda: LpsResult(scraped_at=FIXED_AT, search_type=query.search_type,
                                       error="fake error"))


class FakeLandRegistry:
    def __init__(self, *a, **k):
        pass

    def scrape(self, query):
        from scrapers.landregistry.models import LandRegistryResult
        return B.run("lr_portal",
                     lambda: LandRegistryResult(scraped_at=FIXED_AT, title_number="T1",
                                                customer_reference=query.customer_reference,
                                                register_url="https://example.invalid/r.pdf",
                                                register_data={"A": "x"}),
                     lambda: LandRegistryResult(scraped_at=FIXED_AT,
                                                customer_reference=query.customer_reference,
                                                error="no_results"))


def _bg_result(name, customer_reference):
    from scrapers.landregistry_bg import service as bg
    def success():
        res = bg._empty_result(customer_reference)
        res.update(scraped_at=FIXED_AT, title_number="T1", code="ok",
                   register_local_path="downloads/landregistry/x.pdf")
        return res

    def error():
        res = bg._empty_result(customer_reference)
        res["scraped_at"] = FIXED_AT
        return bg._fail(res, "no_title", "fake error")
    return B.run(name, success, error)


def fake_bg_order(**kwargs):
    return _bg_result("lr_bg_order", kwargs.get("customer_reference", ""))


def fake_bg_poll(**kwargs):
    return _bg_result("lr_bg_poll", kwargs.get("customer_reference", ""))


class FakeEiir:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def search(self, query, arrival=None):
        from scrapers.eiir.models import EiirResult
        base = dict(search_term=f"{query.forename} {query.surname}".strip(), forename=query.forename,
                    surname=query.surname, dob=query.dob, scraped_at=FIXED_AT)
        return B.run("eiir",
                     lambda: EiirResult(**base, verdict="not_on_register", total_records=0,
                                        pages_read=1),
                     lambda: EiirResult(**base, error="fake error"))


class FakeChildMaintenance:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def scrape(self, query):
        from scrapers.child_maintenance.models import ChildMaintenanceResult
        return B.run("child_maintenance",
                     lambda: ChildMaintenanceResult(scraped_at=FIXED_AT, result="£10.00 a week",
                                                    reason="fake reason"),
                     lambda: ChildMaintenanceResult(scraped_at=FIXED_AT, error="fake error"))


def fake_idu_api_search(config):
    from scrapers.idu.models import IDUResult
    from scrapers.idu_api.service import _answer
    base = dict(config=dict(config.__dict__), scraped_at=FIXED_AT)
    return B.run("idu_api",
                 lambda: _answer(IDUResult(**base, verdict="PASS", search_id="S1"), "ok"),
                 lambda: _answer(IDUResult(**base, error="fake error"), "failed"))


@contextlib.contextmanager
def fakes():
    """Every scraper and client in Phase 2's scope replaced by its fake."""
    from app.scrapers import service
    import scrapers.child_maintenance.scraper as cm
    import scrapers.counciltax.scraper as ct
    import scrapers.eiir.scraper as eiir
    import scrapers.idu_api as idu_api
    import scrapers.landregistry.scraper as lr
    import scrapers.landregistry_bg.service as bg
    import scrapers.lps.scraper as lps
    import scrapers.mouseprice_scraper as mp
    import scrapers.propertydata as pd
    import scrapers.propertydata.evidence as pd_evidence
    with contextlib.ExitStack() as stack:
        for target, name, value in (
            (service, "ListenToTaxmanScraper", FakeTaxman),
            (ct, "CouncilTaxScraper", FakeCouncilTax),
            (service, "ParkersScraper", FakeParkers),
            (mp, "MousePriceScraper", FakeMouseprice),
            (service, "NationwideScraper", FakeNationwide),
            (service, "_rightmove_scraper", lambda: FakeRightmove()),
            (pd, "value_property", fake_value_property),
            (pd_evidence, "render_evidence", fake_render_evidence),
            (lps, "LpsScraper", FakeLps),
            (lr, "LandRegistryScraper", FakeLandRegistry),
            (bg, "order", fake_bg_order),
            (bg, "poll", fake_bg_poll),
            (eiir, "EiirScraper", FakeEiir),
            (cm, "ChildMaintenanceScraper", FakeChildMaintenance),
            (idu_api, "search", fake_idu_api_search),
        ):
            stack.enter_context(mock.patch.object(target, name, value))
        yield


# ── the routes in Phase 2's scope ─────────────────────────────────────────────
CHILD_BODY = {"role": "paying", "income": 500, "income_frequency": "weekly",
              "receiving_parents": [{"children_count": 1, "children_names": ["A"],
                                     "overnight_stays": "never"}]}

ROUTES: dict[str, dict] = {
    "taxman": {"method": "GET", "path": "/scrapers/taxman", "query": {"salary": 30000}},
    "counciltax": {"method": "GET", "path": "/scrapers/counciltax", "query": {"postcode": "LS1 1AA"}},
    "parkers": {"method": "GET", "path": "/scrapers/parkers", "query": {"plate": "AB12CDE"}},
    "mouseprice": {"method": "GET", "path": "/scrapers/mouseprice", "query": {"postcode": "LS1 1AA"}},
    "nationwide": {"method": "GET", "path": "/scrapers/nationwide",
                   "query": {"property_value": 200000, "from_year": 2020, "to_year": 2024}},
    "rightmove": {"method": "GET", "path": "/scrapers/rightmove",
                  "query": {"address": "1 Fake Street, LS1 1AA"}},
    "rightmove_addresses": {"method": "GET", "path": "/scrapers/rightmove/addresses",
                            "query": {"postcode": "LS1 1AA"}},
    "propertydata": {"method": "GET", "path": "/scrapers/propertydata/valuation",
                     "query": {"address": "1 Fake Street", "postcode": "LS1 1AA"}},
    "lps": {"method": "GET", "path": "/scrapers/lps", "query": {"postcode": "BT1 1AA"}},
    "lr_portal": {"method": "GET", "path": "/scrapers/landregistry",
                  "query": {"customer_reference": "r1", "title_number": "T1"}},
    "lr_bg_order": {"method": "GET", "path": "/scrapers/landregistry",
                    "query": {"customer_reference": "r1", "title_number": "T1", "method": "gateway"}},
    "lr_bg_poll": {"method": "GET", "path": "/scrapers/landregistry/poll",
                   "query": {"service": "epd", "message_id": "m1", "customer_reference": "r1"}},
    "eiir": {"method": "GET", "path": "/scrapers/eiir",
             "query": {"forename": "Ann", "surname": "Example", "dob": "01/02/1980"}},
    "child_maintenance": {"method": "POST", "path": "/scrapers/child-maintenance", "json": CHILD_BODY},
    "idu_api": {"method": "GET", "path": "/scrapers/idu",
                "query": {"forename": "Ann", "surname": "Example", "method": "api"}},
}


# ── ASGI driving ──────────────────────────────────────────────────────────────
class Response:
    def __init__(self, status: int | None, body: bytes, raised: BaseException | None) -> None:
        self.status = status
        self.body = body
        self.raised = raised

    def json(self) -> Any:
        return json.loads(self.body)

    def normalised(self) -> dict:
        """Status and body, with values that differ between runs (an LR portal
        traceback names files and line numbers) replaced by a marker."""
        try:
            body: Any = json.loads(self.body)
        except ValueError:
            body = self.body.decode("utf-8", "replace")
        if isinstance(body, dict) and isinstance(body.get("traceback"), str) and body["traceback"]:
            body = dict(body)
            tb = body["traceback"]
            body["traceback"] = ("<traceback: RuntimeError: boom>" if "RuntimeError: boom" in tb
                                 else "<traceback>")
        return {"status": self.status, "body": body}


async def request(app, route: str, *, query: dict | None = None) -> Response:
    spec = ROUTES[route]
    q = dict(spec.get("query") or {})
    q.update(query or {})
    body = json.dumps(spec["json"]).encode() if "json" in spec else b""
    headers = [(b"content-type", b"application/json")] if body else []
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": spec["method"], "scheme": "http", "path": spec["path"],
        "raw_path": spec["path"].encode(), "query_string": urlencode(q).encode(),
        "root_path": "", "headers": headers, "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8000),
    }
    finished = asyncio.Event()
    sent_body = False
    status: list[int] = []
    chunks: list[bytes] = []

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        await finished.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            status.append(message["status"])
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))
            if not message.get("more_body"):
                finished.set()

    raised = None
    try:
        await app(scope, receive, send)
    except Exception as exc:          # Starlette re-raises after sending its 500
        raised = exc
    finished.set()
    return Response(status[0] if status else None, b"".join(chunks), raised)


@contextlib.asynccontextmanager
async def lifespan(app):
    """Run the app's ASGI lifespan (startup on enter, shutdown on exit)."""
    to_app: asyncio.Queue = asyncio.Queue()
    from_app: asyncio.Queue = asyncio.Queue()
    scope = {"type": "lifespan", "asgi": {"version": "3.0"}, "state": {}}
    task = asyncio.create_task(app(scope, to_app.get, from_app.put))
    await to_app.put({"type": "lifespan.startup"})
    message = await asyncio.wait_for(from_app.get(), 30)
    if message["type"] != "lifespan.startup.complete":
        raise RuntimeError(f"lifespan startup failed: {message}")
    try:
        yield
    finally:
        await to_app.put({"type": "lifespan.shutdown"})
        message = await asyncio.wait_for(from_app.get(), 30)
        await asyncio.wait_for(task, 30)
        if message["type"] != "lifespan.shutdown.complete":
            raise RuntimeError(f"lifespan shutdown failed: {message}")


def test_environment(lock_dir: str, **overrides: Any) -> dict[str, str]:
    """Environment for a lifespan run: a private lock directory, no stats task,
    a short shutdown grace. ``overrides`` adds or replaces settings."""
    env = {"SCRAPER_LOCK_DIR": lock_dir, "SCRAPER_STATS_LOG_SECONDS": "0",
           "SCRAPER_SHUTDOWN_GRACE_SECONDS": "1"}
    env.update({k: str(v) for k, v in overrides.items()})
    return env


async def capture(app) -> dict:
    """Every route x outcome, as normalised status and body."""
    out: dict = {}
    for route in ROUTES:
        for outcome in OUTCOMES:
            B.reset()
            B.outcome = outcome
            out[f"{route}/{outcome}"] = (await request(app, route)).normalised()
    B.reset()
    return out
