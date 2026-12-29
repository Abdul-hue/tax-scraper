"""Phase 2 (guide Part C): every non-IDU-browser route under capacity control.

Everything runs offline: the real app (``main.app``) with its real lifespan,
the real service functions and the real concurrency module, with every
scraper and API client replaced by a fake (``tests/_phase2_harness.py``). No
browser, network, provider, IDU login, OTP or Land Registry order.

What is checked:

- Compatibility: every route x success / error / unexpected exception equals
  the step-0 baseline captured with the unmodified code
  (``tests/fixtures/phase2_baseline.json``): same HTTP status, same body.
- Busy results (the only agreed deviation, guide 2.6): each route's existing
  error shape, HTTP 200, the exact busy text, the job never run. The two
  CAT-facing busy codes (user decision Q26): LR Business Gateway
  ``unreachable`` with ``stage`` "", IDU API ``busy``. The fail-closed text is
  the one the user approved (Q25).
- Capacity: the global browser cap, the waiting room, recovery after
  exhaustion, the Parkers and LR portal limiters, provider pools, API / browser
  isolation, caps across two processes (spawn).
- Cancellation: a cancelled request keeps its slot until the job really ends
  (Nationwide, Rightmove and the others whose call path changed).
- Lifespan start and shutdown under the app; settings validation (Q24).
- PropertyData: the valuation is an API job, the evidence a browser job with
  its own short queue timeout; busy or failed evidence keeps the valuation.
- EIIR: its own queue timeout, ``arrival`` passed, ``truncated`` and
  ``pages_read`` in its job line.
- LR portal: today's behaviour on a failed login, a portal error page and a
  session displaced mid-run, recorded with a scripted fake page.

Complete vs partial results (PR9, guide C.12; approved 2026-12-24 as the
Phase 2 test definition): Phase 2 passes every job result through unchanged
(the compatibility cases prove it), and every result Phase 2 itself creates (a
busy result) carries ``error``. The pre-existing gaps listed in C.12 are not
changed here (Phase 4 / Q31).
"""
from __future__ import annotations

import asyncio
import json
import logging
import multiprocessing as mp
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent
for p in (str(BACKEND), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

import _phase2_harness as h  # noqa: E402
import _concurrency_child as child  # noqa: E402
from app.core import concurrency as c  # noqa: E402
from tools import job_stats  # noqa: E402

MAIN = h.import_main()
from app.scrapers import service  # noqa: E402  (after main: no real .env)

BASELINE = json.loads(h.BASELINE_FILE.read_text(encoding="utf-8"))
CASES = sorted(k for k in BASELINE if not k.startswith("_"))
SPAWN = mp.get_context("spawn")

BROWSER_ROUTES = ("taxman", "counciltax", "parkers", "mouseprice", "nationwide", "rightmove",
                  "rightmove_addresses", "lps", "lr_portal", "eiir", "child_maintenance")
API_ROUTES = {"idu_api": "idu_api", "lr_bg_order": "lr_bg", "lr_bg_poll": "lr_bg",
              "propertydata": "propertydata"}
# The busy result uses the route's existing error shape (guide 2.6): for LPS and
# the LR portal that is their `except` shape, for the rest their error result.
BUSY_SHAPE_CASE = {route: f"{route}/error" for route in (*BROWSER_ROUTES, *API_ROUTES)}
BUSY_SHAPE_CASE.update(lps="lps/exception", lr_portal="lr_portal/exception")

MSG_UNUSABLE_APPROVED = ("Service busy: capacity control is unavailable on this server. "
                         "Please retry later.")      # user decision Q25, exact text
# CAT stops retrying an IDU search whose error contains one of these (guide C.13).
CAT_PERMANENT_PHRASES = ("Could not find '", "Ambiguous match for '",
                         "No house number or name was given",
                         "This case has no partner to search", "to_dict")
# CAT's set of LR codes that mean "nothing was bought" (CAT
# cases/declared/services/land_registry_order.py, read-only check, guide C.13).
CAT_NOTHING_BOUGHT_INCLUDES = "unreachable"


def browser_timeout_text(seconds: float) -> str:
    return f"Service busy: no capacity became free within {seconds:g}s. Please retry."


def api_timeout_text(seconds: float) -> str:
    return f"Service busy: no API capacity became free within {seconds:g}s. Please retry."


class _Base(unittest.TestCase):

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.lock_dir = str(self.tmp / "locks")
        h.B.reset()
        self.addCleanup(h.B.reset)
        self._held: list = []
        self.addCleanup(self.release_held)

    def release_held(self) -> None:
        for slot in self._held:
            slot.release()
        self._held.clear()

    def run_app(self, scenario, *, use_fakes: bool = True, lock_dir: str | None = None, **settings):
        """Run ``await scenario(app)`` inside the app's real lifespan, with a
        private lock directory and the harness fakes."""
        env = h.test_environment(lock_dir or self.lock_dir, **settings)

        async def go():
            with mock.patch.dict(os.environ, env):
                if use_fakes:
                    with h.fakes():
                        async with h.lifespan(MAIN.app):
                            return await scenario(MAIN.app)
                async with h.lifespan(MAIN.app):
                    return await scenario(MAIN.app)
        return asyncio.run(go())

    def hold(self, pool_name: str, capacity: int = 1) -> None:
        """Take every slot of a cross-process pool from outside the app, as
        the other Uvicorn worker would (separate handles on the same files)."""
        pool = c.FileSlotPool(pool_name, capacity, Path(self.lock_dir))
        for _ in range(capacity):
            slot = pool.try_acquire()
            self.assertIsNotNone(slot, f"could not hold {pool_name}")
            self._held.append(slot)

    def assert_busy_shape(self, route: str, body: dict) -> None:
        expected = BASELINE[BUSY_SHAPE_CASE[route]]["body"]
        self.assertEqual(set(body), set(expected), f"{route}: busy result keys")
        for key, value in body.items():
            if value is not None and expected[key] is not None:
                self.assertIs(type(value), type(expected[key]), f"{route}: type of {key}")


# ── 1. compatibility with the step-0 baseline ─────────────────────────────────
class CompatibilityTests(_Base):

    def test_every_route_matches_its_step0_baseline(self):
        """Success, error result and unexpected exception, for every route in
        scope: status and body exactly as before Phase 2 (M1)."""
        got = self.run_app(h.capture)
        self.assertEqual(sorted(got), CASES)
        for case in CASES:
            with self.subTest(case=case):
                self.assertEqual(got[case], BASELINE[case])

    def test_baseline_has_every_route_and_outcome(self):
        self.assertEqual(len(CASES), len(h.ROUTES) * len(h.OUTCOMES))
        self.assertIn("BEFORE any Phase 2 edit", BASELINE["_meta"]["captured"])

    def test_jobs_run_on_the_capacity_controlled_executors(self):
        """Proves the wiring: browser work runs on BROWSER_EXECUTOR threads,
        API work on API_EXECUTOR threads, never on the default executor or a
        scraper's own pool."""
        async def scenario(app):
            for route in h.ROUTES:
                self.assertEqual((await h.request(app, route)).status, 200, route)
            return dict(h.B.threads)
        threads = self.run_app(scenario)
        expected = {name: "browser" for name in BROWSER_ROUTES}
        expected.update({"idu_api": "api", "lr_bg_order": "api", "lr_bg_poll": "api",
                         "propertydata": "api", "propertydata_evidence": "browser"})
        for name, prefix in expected.items():
            with self.subTest(job=name):
                self.assertTrue(threads[name].startswith(prefix + "_"), threads[name])

    def test_no_route_uses_the_default_executor(self):
        """Phase 2 acceptance, completed in Phase 3: no `run_in_executor(None`
        is left in service.py (the IDU browser route moved in Phase 3)."""
        import inspect
        source = inspect.getsource(service)
        hits = [line for line in source.splitlines() if "run_in_executor(None" in line]
        self.assertEqual(hits, [])


# ── 2. busy results ───────────────────────────────────────────────────────────
class BusyResultTests(_Base):

    def test_queue_timeout_on_every_browser_route(self):
        async def scenario(app):
            self.hold("browser")
            return {route: await h.request(app, route) for route in BROWSER_ROUTES}
        got = self.run_app(scenario, SCRAPER_BROWSER_MAX_GLOBAL=1, SCRAPER_BROWSER_QUEUE_TIMEOUT=0.3,
                           EIIR_QUEUE_TIMEOUT=0.3)
        for route, resp in got.items():
            with self.subTest(route=route):
                self.assertEqual(resp.status, 200)
                body = resp.json()
                self.assert_busy_shape(route, body)
                self.assertEqual(body["error"], browser_timeout_text(0.3))
        self.assertEqual(h.B.calls, [], "a job ran although it was not admitted")

    def test_queue_timeout_on_every_api_route(self):
        async def scenario(app):
            for pool in set(API_ROUTES.values()):
                self.hold(pool)
            return {route: await h.request(app, route) for route in API_ROUTES}
        got = self.run_app(scenario, SCRAPER_API_QUEUE_TIMEOUT=0.3, IDU_API_MAX_GLOBAL=1,
                           PROPERTYDATA_MAX_GLOBAL=1, LR_BG_MAX_GLOBAL=1)
        for route, resp in got.items():
            with self.subTest(route=route):
                self.assertEqual(resp.status, 200)
                body = resp.json()
                self.assert_busy_shape(route, body)
                self.assertEqual(body["error"], api_timeout_text(0.3))
        self.assertEqual(h.B.calls, [])

    def test_every_reason_on_a_browser_route_with_each_error_shape(self):
        """timeout / waiting room full / stopping / lock dir unusable on one
        dataclass route, LPS and the LR portal (their `except` shapes)."""
        routes = ("counciltax", "lps", "lr_portal")

        async def waiting_room_full(app):
            self.hold("browser")
            return {r: await h.request(app, r) for r in routes}

        async def stopping(app):
            c.request_stop()
            return {r: await h.request(app, r) for r in routes}

        async def unusable(app):
            return {r: await h.request(app, r) for r in routes}

        lock_file = self.tmp / "not_a_directory"
        lock_file.write_text("x")
        runs = {
            "waiting_room_full": (self.run_app(waiting_room_full, SCRAPER_BROWSER_MAX_GLOBAL=1,
                                               SCRAPER_BROWSER_MAX_WAITING_PER_WORKER=0),
                                  c.MSG_WAITING_ROOM_FULL),
            "stopping": (self.run_app(stopping), c.MSG_STOPPING),
            "lock_dir_unusable": (self.run_app(unusable, lock_dir=str(lock_file)),
                                  MSG_UNUSABLE_APPROVED),
        }
        for reason, (got, text) in runs.items():
            for route, resp in got.items():
                with self.subTest(reason=reason, route=route):
                    self.assertEqual(resp.status, 200)
                    self.assert_busy_shape(route, resp.json())
                    self.assertEqual(resp.json()["error"], text)
        self.assertEqual(h.B.calls, [])

    def test_lr_portal_busy_traceback_is_empty(self):
        async def scenario(app):
            c.request_stop()
            return await h.request(app, "lr_portal")
        body = self.run_app(scenario).json()
        self.assertEqual(body, {"error": c.MSG_STOPPING, "traceback": "", "register_data": {},
                                "title_plan_data": {}})

    def test_eiir_busy_is_never_a_verdict(self):
        async def scenario(app):
            c.request_stop()
            return await h.request(app, "eiir")
        body = self.run_app(scenario).json()
        self.assertEqual(body["error"], c.MSG_STOPPING)
        self.assertEqual((body["verdict"], body["in_iva"], body["truncated"]), ("", False, False))
        self.assertEqual((body["search_term"], body["dob"]), ("Ann Example", "1980-02-01"))


class CatFacingBusyTests(_Base):
    """Regression tests for the two CAT-facing busy responses (Q26)."""

    REASONS = ("timeout", "waiting_room_full", "stopping", "lock_dir_unusable")

    def _busy(self, route: str, reason: str, query: dict | None = None):
        pool = API_ROUTES[route]
        settings = {"SCRAPER_API_QUEUE_TIMEOUT": 0.3, "IDU_API_MAX_GLOBAL": 1,
                    "LR_BG_MAX_GLOBAL": 1}
        lock_dir = None
        if reason == "waiting_room_full":
            settings["SCRAPER_API_MAX_WAITING_PER_WORKER"] = 0
        if reason == "lock_dir_unusable":
            lock_file = self.tmp / f"file_{route}"
            lock_file.write_text("x")
            lock_dir = str(lock_file)

        async def scenario(app):
            if reason in ("timeout", "waiting_room_full"):
                self.hold(pool)
            if reason == "stopping":
                c.request_stop()
            return await h.request(app, route, query=query)
        resp = self.run_app(scenario, lock_dir=lock_dir, **settings)
        self.release_held()
        return resp

    def expected_text(self, reason: str) -> str:
        return {"timeout": api_timeout_text(0.3), "waiting_room_full": c.MSG_WAITING_ROOM_FULL,
                "stopping": c.MSG_STOPPING, "lock_dir_unusable": MSG_UNUSABLE_APPROVED}[reason]

    def test_lr_business_gateway_order_and_poll_busy_is_unreachable_with_empty_stage(self):
        from scrapers.landregistry_bg import service as bg
        for route in ("lr_bg_order", "lr_bg_poll"):
            for reason in self.REASONS:
                message_id = f"phase2-busy-{route}-{reason}".replace("_", "-")
                with self.subTest(route=route, reason=reason):
                    query = {"message_id": message_id} if route == "lr_bg_order" else None
                    resp = self._busy(route, reason, query)
                    self.assertEqual(resp.status, 200)
                    body = resp.json()
                    self.assertEqual(body["code"], "unreachable")
                    self.assertEqual(body["stage"], "")
                    self.assertEqual(body["error"], self.expected_text(reason))
                    self.assertIn(body["code"], {CAT_NOTHING_BOUGHT_INCLUDES})
                    # Same keys as every Business Gateway reply; nothing offered.
                    self.assertEqual(set(body), set(BASELINE[f"{route}/success"]["body"]))
                    self.assertEqual((body["register_local_path"], body["title_number"],
                                      body["pending"], body["price"]), ("", "", None, ""))
                    self.assertEqual(body["customer_reference"], "r1")
                    # Nothing ordered, nothing stored for a later /result or poll.
                    self.assertEqual(h.B.calls, [])
                    # (batch 3, F10: a missing record reads "unknown", never "not found")
                    self.assertEqual(bg.stored_result(message_id)["error"], bg.MSG_NO_RECORD)
                    h.B.reset()

    def test_idu_api_busy_is_code_busy_and_cat_retries_it(self):
        for reason in self.REASONS:
            with self.subTest(reason=reason):
                resp = self._busy("idu_api", reason)
                self.assertEqual(resp.status, 200)
                body = resp.json()
                self.assertEqual(body["code"], "busy")
                self.assertEqual(body["source"], "idu_api")
                self.assertEqual(body["error"], self.expected_text(reason))
                self.assertEqual(body["verdict"], "")
                self.assertEqual(set(body), set(BASELINE["idu_api/error"]["body"]))
                # CAT reads a non-empty `error` as a failure and retries it
                # unless the text holds a permanent-failure phrase.
                for phrase in CAT_PERMANENT_PHRASES:
                    self.assertNotIn(phrase, body["error"])
                self.assertEqual(h.B.calls, [])
                h.B.reset()

    def test_no_busy_text_holds_a_cat_permanent_failure_phrase(self):
        texts = [c.MSG_BROWSER_TIMEOUT, c.MSG_API_TIMEOUT, c.MSG_WAITING_ROOM_FULL,
                 c.MSG_STOPPING, c.MSG_UNUSABLE]
        for text in texts:
            for phrase in CAT_PERMANENT_PHRASES:
                self.assertNotIn(phrase, text)
        self.assertEqual(c.MSG_UNUSABLE, MSG_UNUSABLE_APPROVED)


# ── 3. capacity ───────────────────────────────────────────────────────────────
class CapacityTests(_Base):

    def test_global_browser_cap_across_mixed_routes(self):
        h.B.work = lambda: time.sleep(0.2)
        routes = ["taxman", "counciltax", "lps", "child_maintenance", "nationwide", "mouseprice"]

        async def scenario(app):
            return await asyncio.gather(*[h.request(app, r) for r in routes])
        got = self.run_app(scenario, SCRAPER_BROWSER_MAX_GLOBAL=2)
        self.assertEqual([r.status for r in got], [200] * 6)
        self.assertTrue(all(r.json().get("error") in (None, "") for r in got))
        self.assertEqual(h.B.peak, 2)

    def test_waiting_room_full_then_recovery(self):
        async def scenario(app):
            self.hold("browser")
            waiter = asyncio.create_task(h.request(app, "counciltax"))
            await asyncio.sleep(0.3)                     # it is now waiting
            refused = await h.request(app, "taxman")     # room of 1 is full
            self.release_held()                          # capacity comes back
            admitted = await waiter
            after = await h.request(app, "taxman")
            return refused, admitted, after
        refused, admitted, after = self.run_app(
            scenario, SCRAPER_BROWSER_MAX_GLOBAL=1, SCRAPER_BROWSER_MAX_WAITING_PER_WORKER=1)
        self.assertEqual(refused.json()["error"], c.MSG_WAITING_ROOM_FULL)
        self.assertIsNone(admitted.json()["error"])
        self.assertEqual(admitted.json(), BASELINE["counciltax/success"]["body"])
        self.assertIsNone(after.json()["error"])

    def test_exhaustion_then_recovery(self):
        async def scenario(app):
            self.hold("browser")
            busy = await h.request(app, "lps")
            self.release_held()
            return busy, await h.request(app, "lps")
        busy, ok = self.run_app(scenario, SCRAPER_BROWSER_MAX_GLOBAL=1,
                                SCRAPER_BROWSER_QUEUE_TIMEOUT=0.3)
        self.assertEqual(busy.json()["error"], browser_timeout_text(0.3))
        self.assertEqual(ok.normalised(), BASELINE["lps/success"])

    def test_parkers_limiter_allows_one_while_other_browser_jobs_run(self):
        h.B.work = lambda: time.sleep(0.3)
        parkers_peak = {"now": 0, "max": 0}
        lock = threading.Lock()

        async def scenario(app):
            parkers = [asyncio.create_task(h.request(app, "parkers")) for _ in range(3)]
            await asyncio.sleep(0.1)
            # While one Parkers job holds the Parkers limiter, another route still runs.
            other_started = time.monotonic()
            other = await h.request(app, "counciltax")
            other_s = time.monotonic() - other_started
            return await asyncio.gather(*parkers), other, other_s

        original = h.FakeParkers.valuate_by_reg

        def tracked(self_, plate):
            with lock:
                parkers_peak["now"] += 1
                parkers_peak["max"] = max(parkers_peak["max"], parkers_peak["now"])
            try:
                return original(self_, plate)
            finally:
                with lock:
                    parkers_peak["now"] -= 1
        with mock.patch.object(h.FakeParkers, "valuate_by_reg", tracked):
            parkers, other, other_s = self.run_app(scenario, SCRAPER_BROWSER_MAX_GLOBAL=4)
        self.assertEqual([r.json()["error"] for r in parkers], [None] * 3)
        self.assertEqual(parkers_peak["max"], 1)
        self.assertIsNone(other.json()["error"])
        self.assertLess(other_s, 0.9, "a non-Parkers job waited for the Parkers limiter")

    def test_parkers_limiter_held_elsewhere_gives_parkers_busy(self):
        async def scenario(app):
            self.hold("parkers")
            return await h.request(app, "parkers"), await h.request(app, "counciltax")
        parkers, other = self.run_app(scenario, SCRAPER_BROWSER_QUEUE_TIMEOUT=0.3)
        self.assertEqual(parkers.json()["error"], browser_timeout_text(0.3))
        self.assert_busy_shape("parkers", parkers.json())
        self.assertIsNone(other.json()["error"])

    def test_lr_portal_limiter_held_elsewhere_gives_lr_busy_other_routes_run(self):
        async def scenario(app):
            self.hold("lr_portal")
            return await h.request(app, "lr_portal"), await h.request(app, "taxman")
        lr, other = self.run_app(scenario, SCRAPER_BROWSER_QUEUE_TIMEOUT=0.3)
        self.assertEqual(lr.json(), {"error": browser_timeout_text(0.3), "traceback": "",
                                     "register_data": {}, "title_plan_data": {}})
        self.assertIsNone(other.json()["error"])
        self.assertNotIn("lr_portal", h.B.calls)

    def test_full_browser_pool_does_not_delay_api_jobs(self):
        async def scenario(app):
            self.hold("browser", 4)
            started = time.monotonic()
            got = [await h.request(app, r) for r in ("idu_api", "lr_bg_order", "lr_bg_poll")]
            return got, time.monotonic() - started
        got, seconds = self.run_app(scenario, SCRAPER_BROWSER_QUEUE_TIMEOUT=60)
        for resp, case in zip(got, ("idu_api", "lr_bg_order", "lr_bg_poll")):
            self.assertEqual(resp.normalised(), BASELINE[f"{case}/success"])
        self.assertLess(seconds, 5)

    def test_full_provider_pool_does_not_use_up_api_permits(self):
        """One API permit per worker. An IDU API request waiting for its full
        provider pool holds no permit, so an LR BG order still runs."""
        async def scenario(app):
            self.hold("idu_api")
            waiting = asyncio.create_task(h.request(app, "idu_api"))
            await asyncio.sleep(0.3)
            lr = await asyncio.wait_for(h.request(app, "lr_bg_order"), 5)
            self.release_held()
            return lr, await waiting
        lr, idu = self.run_app(scenario, SCRAPER_API_MAX_PER_WORKER=1, IDU_API_MAX_GLOBAL=1,
                               SCRAPER_API_QUEUE_TIMEOUT=10)
        self.assertEqual(lr.normalised(), BASELINE["lr_bg_order/success"])
        self.assertEqual(idu.normalised(), BASELINE["idu_api/success"])


class CrossProcessTests(_Base):
    """Two processes (as two Uvicorn workers) on one lock directory."""

    def _two_processes(self, name: str, overrides: dict, routes: list) -> tuple[int, list]:
        lock_dir = str(self.tmp / name)
        current, peak = SPAWN.Value("i", 0), SPAWN.Value("i", 0)
        barrier, queue = SPAWN.Barrier(2), SPAWN.Queue()
        procs = [SPAWN.Process(target=child.phase2_route_jobs,
                               args=(lock_dir, overrides, routes, current, peak, barrier, queue))
                 for _ in range(2)]
        for proc in procs:
            proc.start()
        try:
            results = [queue.get(timeout=180) for _ in procs]
        finally:
            for proc in procs:
                proc.join(60)
                if proc.is_alive():
                    proc.kill()
        return peak.value, results

    def test_caps_hold_across_two_processes(self):
        scenarios = (
            ("browser_cap_2", {"SCRAPER_BROWSER_MAX_GLOBAL": 2}, ["taxman", "counciltax", "taxman"], 2),
            ("parkers_1", {"SCRAPER_BROWSER_MAX_GLOBAL": 4}, ["parkers", "parkers"], 1),
            ("mouseprice_1", {"SCRAPER_BROWSER_MAX_GLOBAL": 4}, ["mouseprice", "mouseprice"], 1),
            ("lr_portal_1", {"SCRAPER_BROWSER_MAX_GLOBAL": 4}, ["lr_portal", "lr_portal"], 1),
            ("idu_api_provider_2", {"IDU_API_MAX_GLOBAL": 2, "SCRAPER_API_MAX_PER_WORKER": 4},
             ["idu_api", "idu_api", "idu_api"], 2),
        )
        for name, overrides, routes, cap in scenarios:
            with self.subTest(scenario=name):
                peak, results = self._two_processes(name, overrides, routes)
                self.assertEqual(results, [["ok"] * len(routes)] * 2)
                self.assertEqual(peak, cap, f"{name}: container-wide peak")


# ── 4. cancellation ───────────────────────────────────────────────────────────
class CancellationTests(_Base):
    """A cancelled request (client gone) keeps its slot until the job really
    ends; the slot is released by the job Future's completion only."""

    CALLS = {
        "nationwide": lambda: service.run_nationwide_scraper(property_value=1),
        "rightmove": lambda: service.run_rightmove_scraper(address="1 Fake Street, LS1 1AA"),
        "rightmove_addresses": lambda: service.run_rightmove_addresses(postcode="LS1 1AA"),
        "taxman": lambda: service.run_tax_scraper(salary=30000),
        "lr_portal": lambda: service.run_landregistry_scraper(customer_reference="r1"),
        "lr_bg_order": lambda: service.run_landregistry_bg(customer_reference="r1"),
    }

    async def _wait_until(self, condition, timeout: float = 10.0) -> None:
        deadline = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > deadline:
                raise AssertionError("condition not reached")
            await asyncio.sleep(0.02)

    def test_cancelled_request_keeps_its_slot_until_the_job_ends(self):
        for name, call in self.CALLS.items():
            with self.subTest(route=name):
                h.B.reset()
                gate = h.B.holds[name] = threading.Event()

                async def scenario(app):
                    pools = [c.API_PERMITS, c.LR_BG_SLOTS] if name.startswith("lr_bg") else \
                        [c.BROWSER_SLOTS] + ([c.LR_PORTAL_SLOTS] if name == "lr_portal" else [])
                    task = asyncio.create_task(call())
                    await self._wait_until(lambda: name in h.B.calls)
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                    await asyncio.sleep(0.3)
                    held_after_cancel = [p.held for p in pools]
                    gate.set()                                   # the job ends now
                    await self._wait_until(lambda: all(p.held == 0 for p in pools))
                    return held_after_cancel
                held = self.run_app(scenario)
                self.assertEqual(held, [1] * len(held), "slot freed while the job still ran")


# ── 5. lifespan and settings ──────────────────────────────────────────────────
class LifespanTests(_Base):

    def test_startup_and_shutdown_under_the_app(self):
        seen = {}

        async def scenario(app):
            seen["settings"] = c.settings()
            seen["executors"] = (c.BROWSER_EXECUTOR, c.API_EXECUTOR)
            seen["stopping"] = c.is_stopping()
            seen["ok"] = (await h.request(app, "counciltax")).json()["error"]
            return None
        self.run_app(scenario, SCRAPER_BROWSER_MAX_GLOBAL=3)
        self.assertEqual(seen["settings"].browser_max_global, 3)
        self.assertEqual(str(seen["settings"].lock_dir), self.lock_dir)
        self.assertFalse(seen["stopping"])
        self.assertIsNone(seen["ok"])
        # After shutdown: new work refused, executors shut down.
        self.assertTrue(c.is_stopping())
        for executor in seen["executors"]:
            self.assertTrue(executor._shutdown)
        self.assertTrue((Path(self.lock_dir) / "browser_slot_0.lock").exists())

    def test_out_of_range_settings_log_an_error_and_use_defaults(self):
        """User decision Q24: an invalid value logs an ERROR and the default is
        used; PARKERS_MAX_GLOBAL is 1..1."""
        seen = {}

        async def scenario(app):
            seen["s"] = c.settings()
        with self.assertLogs("app.core.concurrency", "ERROR") as logs:
            self.run_app(scenario, PARKERS_MAX_GLOBAL=2, SCRAPER_BROWSER_MAX_GLOBAL=99,
                         IDU_API_MAX_GLOBAL=0)
        self.assertEqual((seen["s"].parkers_max_global, seen["s"].browser_max_global,
                          seen["s"].idu_api_max_global), (1, 4, 8))
        text = "\n".join(logs.output)
        for name in ("PARKERS_MAX_GLOBAL", "SCRAPER_BROWSER_MAX_GLOBAL", "IDU_API_MAX_GLOBAL"):
            self.assertIn(name, text)

    def test_provider_pools_default_to_8(self):
        seen = {}

        async def scenario(app):
            seen["pools"] = (c.IDU_API_SLOTS.capacity, c.PROPERTYDATA_SLOTS.capacity,
                             c.LR_BG_SLOTS.capacity)
        self.run_app(scenario)
        self.assertEqual(seen["pools"], (8, 8, 8))


# ── 6. PropertyData ───────────────────────────────────────────────────────────
class PropertyDataTests(_Base):

    def _expected_without_evidence(self) -> dict:
        body = dict(BASELINE["propertydata/success"]["body"])
        body["screenshot_url"] = None
        return body

    def test_busy_evidence_after_its_own_short_timeout_keeps_the_valuation(self):
        async def scenario(app):
            self.hold("browser", 4)
            started = time.monotonic()
            resp = await h.request(app, "propertydata")
            return resp, time.monotonic() - started
        resp, seconds = self.run_app(scenario, SCRAPER_BROWSER_QUEUE_TIMEOUT=60,
                                     PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT=0.3)
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.json(), self._expected_without_evidence())
        self.assertLess(seconds, 5, "the evidence step waited for the general browser timeout")
        self.assertEqual(h.B.calls, ["propertydata"])        # evidence never ran

    def test_failed_evidence_keeps_the_valuation(self):
        h.B.evidence = lambda result: None                    # render_evidence's own failure
        resp = self.run_app(lambda app: h.request(app, "propertydata"))
        self.assertEqual(resp.json(), self._expected_without_evidence())

    def test_api_slot_is_released_before_the_evidence_waits(self):
        seen = {}

        async def scenario(app):
            self.hold("browser", 4)
            task = asyncio.create_task(h.request(app, "propertydata"))
            await asyncio.sleep(0.5)                          # API step done, evidence waiting
            seen["provider_held"] = c.PROPERTYDATA_SLOTS.held
            seen["api_held"] = c.API_PERMITS.held
            seen["calls"] = list(h.B.calls)
            self.release_held()
            return await task
        resp = self.run_app(scenario, PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT=5)
        self.assertEqual(seen, {"provider_held": 0, "api_held": 0, "calls": ["propertydata"]})
        self.assertEqual(resp.normalised(), BASELINE["propertydata/success"])

    def test_api_busy_is_the_valuation_error_shape(self):
        async def scenario(app):
            c.request_stop()
            return await h.request(app, "propertydata")
        body = self.run_app(scenario).json()
        self.assert_busy_shape("propertydata", body)
        self.assertEqual((body["error"], body["success"], body["screenshot_url"]),
                         (c.MSG_STOPPING, False, None))


# ── 7. EIIR ───────────────────────────────────────────────────────────────────
class EiirTests(_Base):

    def _job_lines(self, scenario, **settings) -> tuple[list[str], object]:
        with self.assertLogs("app.job_timing", "INFO") as logs:
            result = self.run_app(scenario, **settings)
        return [r.getMessage() for r in logs.records if r.getMessage().startswith("job=eiir")], result

    def test_eiir_waits_only_its_own_queue_timeout(self):
        async def scenario(app):
            self.hold("browser", 4)
            started = time.monotonic()
            resp = await h.request(app, "eiir")
            return resp, time.monotonic() - started
        resp, seconds = self.run_app(scenario, SCRAPER_BROWSER_QUEUE_TIMEOUT=60, EIIR_QUEUE_TIMEOUT=0.3)
        self.assertEqual(resp.json()["error"], browser_timeout_text(0.3))
        self.assert_busy_shape("eiir", resp.json())
        self.assertLess(seconds, 5)

    def test_arrival_queue_timeout_and_log_fields_are_passed(self):
        seen = {}
        real = service.run_browser_job

        async def spy(name, fn, *args, **kwargs):
            seen.update(kwargs, name=name, now=time.monotonic())
            return await real(name, fn, *args, **kwargs)

        async def scenario(app):
            with mock.patch.object(service, "run_browser_job", spy):
                return await h.request(app, "eiir")
        self.run_app(scenario, EIIR_QUEUE_TIMEOUT=7)
        self.assertEqual(seen["name"], "eiir")
        self.assertEqual(seen["queue_timeout_s"], 7)
        self.assertLessEqual(seen["arrival"], seen["now"])
        self.assertIs(seen["log_fields"], service._eiir_log_fields)

    def test_a_refused_search_waits_without_a_browser_and_the_answer_is_unchanged(self):
        """`eiir/turns.py`: with one browser in all, a council tax search runs
        while the EIIR search waits to try again."""
        from scrapers.eiir import turns
        normal = self.run_app(lambda app: h.request(app, "eiir"), SCRAPER_BROWSER_MAX_GLOBAL=1).json()
        tries = []

        def refused_once(result):
            if hasattr(result, "in_iva"):
                tries.append(time.monotonic())
                result.refused = "error page" if len(tries) == 1 else ""
            return result
        h.B.success_override = refused_once

        async def scenario(app):
            eiir = asyncio.ensure_future(h.request(app, "eiir"))
            while not tries:
                self.assertFalse(eiir.done(), "the search ended before its first try")
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.1)
            other = await h.request(app, "counciltax")
            done_first = not eiir.done()
            return other, done_first, await eiir
        with mock.patch.object(turns, "REFUSED_PAUSE_SECONDS", 2):
            other, done_first, eiir = self.run_app(scenario, SCRAPER_BROWSER_MAX_GLOBAL=1)
        self.assertIsNone(other.json()["error"])
        self.assertTrue(done_first)
        self.assertEqual(len(tries), 2)
        self.assertGreater(tries[1] - tries[0], 1.8)
        self.assertEqual(eiir.json(), normal)

    def test_job_line_carries_truncated_and_pages_read(self):
        lines, _ = self._job_lines(lambda app: h.request(app, "eiir"))
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].endswith(" truncated=false pages_read=1"), lines[0])

        def truncated(result):
            result.truncated, result.pages_read = True, 7
            return result
        h.B.success_override = truncated
        lines, resp = self._job_lines(lambda app: h.request(app, "eiir"))
        self.assertTrue(lines[0].endswith(" truncated=true pages_read=7"), lines[0])
        # The response contract is unchanged (H3): truncated present, no error.
        self.assertEqual((resp.json()["truncated"], resp.json()["error"]), (True, None))
        record = job_stats.parse_line(lines[0])
        self.assertIsNot(record, job_stats.MALFORMED)
        self.assertEqual((record["group"], record["outcome"]), ("job eiir", "ok"))
        for word in ("Ann", "Example", "1980"):
            self.assertNotIn(word, lines[0])

    def test_error_and_busy_lines_never_break(self):
        h.B.outcome = "error"
        lines, _ = self._job_lines(lambda app: h.request(app, "eiir"))
        self.assertIn("outcome=error", lines[0])
        self.assertIn("truncated=false pages_read=0", lines[0])

    def test_failing_log_fields_adds_nothing_and_keeps_the_result(self):
        def broken(result):
            raise ValueError("nope")

        async def scenario(app):
            return await c.run_browser_job("probe", lambda: {"error": None}, log_fields=broken)
        with self.assertLogs("app.job_timing", "INFO") as logs:
            result = self.run_app(scenario)
        self.assertEqual(result, {"error": None})
        line = [r.getMessage() for r in logs.records if r.getMessage().startswith("job=probe")][0]
        self.assertRegex(line, r" outcome=ok slot=\d+$")


# ── 8. LR portal: login failure, error page, displacement (recorded) ──────────
LR_BASE = "https://eservices.landregistry.gov.uk"


class _NoElement(Exception):
    pass


class _FakeLRPage:
    """A scripted HMLR portal page, just enough of Playwright's sync API for
    LandRegistryScraper.scrape() to reach each failure point. ``scenario``:

    - ``login_failed``: the sign-in never leaves pkmslogin;
    - ``error_page``: logged in, but the official-copies form never appears;
    - ``displaced_after_search``: logged in and searched, then the session is
      gone (another login displaced it) and the login page is shown;
    - ``other_session``: HMLR says the account is signed in elsewhere; the
      form then never appears (to stop the run early).
    """

    def __init__(self, scenario: str) -> None:
        self.scenario = scenario
        self.url = "about:blank"
        self.logged_in = False
        self.clicked: list[str] = []
        self.mouse = types.SimpleNamespace(move=lambda *a, **k: None, wheel=lambda *a, **k: None)

    def goto(self, url, **kwargs):
        self.url = url if (self.logged_in or "ECOCS" not in url) else f"{LR_BASE}/pkmslogin.form"

    def title(self):
        return "HM Land Registry portal"

    def wait_for_timeout(self, *a, **k):
        pass

    def wait_for_load_state(self, *a, **k):
        pass

    def fill(self, *a, **k):
        pass

    def type(self, *a, **k):
        pass

    def click(self, selector, **kwargs):
        self.clicked.append(selector)

    def wait_for_selector(self, selector, **kwargs):
        present = True
        if "username" in selector:
            present = not self.logged_in
        elif "OCForm" in selector:
            present = self.scenario not in ("error_page", "other_session")
        elif "OCS2205" in selector:
            present = self.logged_in and self.scenario != "no_titles"
        if not present:
            raise _NoElement(f"no {selector}")
        return object()

    def locator(self, selector):
        return _FakeLRLocator(self, selector)


class _FakeLRLocator:
    def __init__(self, page: _FakeLRPage, selector: str) -> None:
        self.page, self.selector = page, selector

    first = property(lambda self: self)
    last = property(lambda self: self)

    def all(self):
        return []

    def count(self):
        return 1

    def is_visible(self, **kwargs):
        if "pkmsdisplace" in self.selector:
            return self.page.scenario == "other_session"
        if self.selector == "input#username":
            return not self.page.logged_in
        return True

    def hover(self):
        pass

    def click(self, **kwargs):
        page = self.page
        page.clicked.append(self.selector)
        if "Sign in" in self.selector:
            page.logged_in = page.scenario != "login_failed"
            page.url = f"{LR_BASE}/eservices/home.do" if page.logged_in else f"{LR_BASE}/pkmslogin.form"
        elif "btnNext" in self.selector and page.scenario == "displaced_after_search":
            page.logged_in = False
            page.url = f"{LR_BASE}/pkmslogin.form"


class _FakeLRPlaywright:
    def __init__(self, page: _FakeLRPage) -> None:
        context = types.SimpleNamespace(new_page=lambda: page, close=lambda: None)
        browser = types.SimpleNamespace(new_context=lambda **k: context, close=lambda: None)
        self.chromium = types.SimpleNamespace(launch=lambda **k: browser)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class LrPortalFailureBehaviourTests(_Base):
    """Recorded with the unchanged scraper (guide Stage 9). A failed login and
    a portal error page come back in the LR shape with `error` set. A session
    displaced after the search came back as `error: "no_results"` (reported in
    Phase 2, Q34(b)); since batch 3 (§C.15.9) it is its own error, and a search
    that genuinely finds no title still reads "no_results"."""

    def _scrape(self, scenario: str) -> tuple[dict, _FakeLRPage]:
        import scrapers.landregistry.scraper as lr
        page = _FakeLRPage(scenario)

        async def run(app):
            return await service.run_landregistry_scraper(
                customer_reference="r1", username="user", password="pass", title_number="T1")
        with mock.patch.object(lr, "sync_playwright", lambda: _FakeLRPlaywright(page)), \
                mock.patch.object(lr, "Stealth", lambda: types.SimpleNamespace(
                    apply_stealth_sync=lambda p: None)), \
                mock.patch.object(lr, "UserAgent", lambda **k: types.SimpleNamespace(
                    random="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/128.0")), \
                mock.patch.object(lr.LandRegistryScraper, "_take_error_screenshot",
                                  lambda *a, **k: None), \
                mock.patch.object(lr, "DOWNLOAD_DIR", str(self.tmp / "dl")), \
                mock.patch.object(lr, "PROFILE_DIR", str(self.tmp / "profile")), \
                mock.patch("sys.stdout", new=open(os.devnull, "w", encoding="utf-8")) as out:
            try:
                body = self.run_app(run, use_fakes=False)
            finally:
                out.close()
        return body, page

    def assert_lr_error_shape(self, body: dict) -> None:
        self.assertEqual(set(body), set(BASELINE["lr_portal/success"]["body"]))
        self.assertEqual((body["register_url"], body["title_plan_url"], body["register_data"]),
                         ("", "", {}))

    def test_failed_login_is_an_error_not_a_property_result(self):
        body, page = self._scrape("login_failed")
        self.assert_lr_error_shape(body)
        self.assertTrue(body["error"].startswith("Login failed"), body["error"])

    def test_portal_error_page_is_an_error(self):
        body, _ = self._scrape("error_page")
        self.assert_lr_error_shape(body)
        self.assertTrue(body["error"].startswith("OCForm not found"), body["error"])

    def test_session_displaced_after_search_is_not_read_as_no_results(self):
        import scrapers.landregistry.scraper as lr
        body, page = self._scrape("displaced_after_search")
        self.assert_lr_error_shape(body)
        # Q34(b), batch 3: before the fee step, so "Nothing was ordered" holds.
        self.assertEqual(body["error"], lr.MSG_SESSION_LOST)
        self.assertNotIn("input[name='btnSubmit']", page.clicked)

    def test_a_search_with_no_title_still_reads_no_results(self):
        body, _ = self._scrape("no_titles")
        self.assert_lr_error_shape(body)
        self.assertEqual(body["error"], "no_results")

    def test_signed_in_elsewhere_is_displaced_by_this_job(self):
        body, page = self._scrape("other_session")
        self.assertIn("a[href='/pkmsdisplace']", page.clicked)
        self.assert_lr_error_shape(body)


if __name__ == "__main__":
    unittest.main()
