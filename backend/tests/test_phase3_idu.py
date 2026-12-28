"""Phase 3 (guide Part C; spec Stage 8 and 2.10 / 2.11): the IDU browser paths
under capacity control, and safe ``/idu/start`` result files.

Everything is offline: the real service functions and the real concurrency
module, with ``service._run_idu_task`` replaced by a fake (no browser, no
TraceSmart, no login, no OTP email). Result files and lock files live in
temporary directories.

Decisions in force (user, 2026-12-24): Q1 option A (one IDU browser job
container-wide), Q4 ``IDU_QUEUE_TIMEOUT`` 60 s, Q5b the ``/idu/start`` cap
counts waiting + running, Q7 session hardening, Q27 no durable results.

Linux: the two spawn-based tests (``CrossProcessTests``) also run on Windows
here; their run on Linux is pending (deferred to final testing).
"""
from __future__ import annotations

import ast
import asyncio
import contextlib
import json
import logging
import multiprocessing as mp
import os
import shutil
import sys
import tempfile
import threading
import time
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
from scrapers.common import locks  # noqa: E402

MAIN = h.import_main()
from app.scrapers import service  # noqa: E402  (after main: no real .env)

SPAWN = mp.get_context("spawn")
SERVICE_SOURCE = Path(service.__file__)


class FakeIdu:
    """Stands in for ``service._run_idu_task``. Each call waits for
    ``release`` (unless ``hold`` is off), then returns a complete result or
    raises. Counts concurrent calls."""

    def __init__(self, hold: bool = True, outcome: str = "complete"):
        self.hold = hold
        self.outcome = outcome
        self.release = threading.Event()
        self.started = threading.Event()
        self.done = threading.Event()
        self.calls = 0
        self.current = 0
        self.peak = 0
        self.lock = threading.Lock()
        self.threads = []

    def __call__(self, user, pwd, task_fn):
        with self.lock:
            self.calls += 1
            self.current += 1
            self.peak = max(self.peak, self.current)
            self.threads.append(threading.current_thread().name)
        self.started.set()
        try:
            if self.hold:
                self.release.wait(20)
            if self.outcome == "raise":
                raise RuntimeError("search failed")

            class _Scraper:
                def search(self_, conf, screenshot=False):
                    class _R:
                        def to_dict(self__):
                            return {"status": "complete", "error": None, "search_id": "S1"}
                    return _R()
            return task_fn(_Scraper())
        finally:
            with self.lock:
                self.current -= 1
            self.done.set()


class _Base(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="p3_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.results = self.tmp / "results"
        self.results.mkdir()
        self.lock_dir = self.tmp / "locks"
        for target, name, value in (
                (service, "SESSION_RESULT_DIR", self.results),
                (service, "_idu_start_tasks", set()),
                (service, "_idu_start_sessions", {}),
                (service, "_idu_cleanup_last", None)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        c._state.stopping = False
        c._state.stop_logged = False

    def run_app(self, coro_fn, fake=None, **overrides):
        """Start the module as the lifespan does, run ``coro_fn()``, shut down
        with step 3 (unless the test already did)."""
        settings = {"SCRAPER_LOCK_DIR": str(self.lock_dir), "SCRAPER_STATS_LOG_SECONDS": 0,
                    "SCRAPER_SHUTDOWN_GRACE_SECONDS": 1}
        settings.update(overrides)

        async def main():
            await c.start(environ={}, overrides=settings)
            try:
                return await coro_fn()
            finally:
                await c.shutdown(0.5, before_executors=service.idu_start_shutdown_step)
                if fake is not None:
                    fake.release.set()

        patch = mock.patch.object(service, "_run_idu_task", fake) if fake else contextlib.nullcontext()
        with patch:
            return asyncio.run(main())

    @staticmethod
    async def wait_until(condition, timeout: float = 10.0):
        deadline = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > deadline:
                raise AssertionError("condition not reached")
            await asyncio.sleep(0.02)

    def file(self, sid):
        return json.loads((self.results / f"{sid}.json").read_text(encoding="utf-8"))

    @staticmethod
    async def start():
        return await service.run_idu_scraper_start(forename="A", surname="B", postcode="LS1 1AA")

    @staticmethod
    async def poll(sid):
        return await service.run_idu_scraper_get_result(sid)

    async def poll_until_terminal(self, sid, timeout: float = 10.0):
        deadline = time.monotonic() + timeout
        while True:
            out = await self.poll(sid)
            if out.get("status") != "processing" or time.monotonic() > deadline:
                return out
            await asyncio.sleep(0.03)


# ── 3b: the sync route under option A ─────────────────────────────────────────
class SyncRouteTests(_Base):

    def test_two_requests_never_overlap_and_neither_holds_a_global_slot_while_waiting(self):
        fake = FakeIdu()

        async def body():
            first = asyncio.ensure_future(service.run_idu_scraper(forename="A", surname="B", postcode="LS1 1AA"))
            second = asyncio.ensure_future(service.run_idu_scraper(forename="C", surname="D", postcode="LS1 1AA"))
            await self.wait_until(lambda: fake.started.is_set())
            await asyncio.sleep(0.6)
            self.assertEqual(fake.calls, 1, "the second IDU job started while one ran")
            self.assertEqual(c.BROWSER_SLOTS.held, 1, "the waiting IDU job holds a global slot")
            self.assertEqual(c.IDU_BROWSER_SLOTS.held, 1)
            # EIIR-like work still gets a global browser slot (2026-11-13 incident).
            other = await c.run_browser_job("eiir_like", lambda: "ran", queue_timeout_s=1)
            self.assertEqual(other, "ran")
            fake.release.set()
            return await asyncio.gather(first, second)

        out = self.run_app(body, fake, SCRAPER_BROWSER_MAX_GLOBAL=2)
        self.assertEqual(fake.peak, 1)
        self.assertEqual([o["status"] for o in out], ["complete", "complete"])
        self.assertTrue(all(t.startswith("browser_") for t in fake.threads), fake.threads)

    def test_busy_result_has_exactly_the_existing_error_keys(self):
        for reason, overrides, prepare in (
                ("timeout", {"IDU_QUEUE_TIMEOUT": 0.3}, "hold_idu"),
                ("waiting_room_full", {"SCRAPER_BROWSER_MAX_WAITING_PER_WORKER": 1}, "fill_room"),
                ("stopping", {}, "stop"),
                ("lock_dir_unusable", {}, "unusable")):
            with self.subTest(reason=reason):
                fake = FakeIdu(hold=False)

                async def body():
                    extra = []
                    if prepare == "hold_idu":
                        extra.append(c.IDU_BROWSER_SLOTS.try_acquire())
                    elif prepare == "fill_room":
                        extra.append(c.IDU_BROWSER_SLOTS.try_acquire())
                        waiter = asyncio.ensure_future(
                            c.run_browser_job("w", lambda: None, queue_timeout_s=5,
                                              extra_pool=c.IDU_BROWSER_SLOTS))
                        await self.wait_until(lambda: c._state.rooms["browser"].count == 1)
                    elif prepare == "stop":
                        c.request_stop()
                    else:
                        c.IDU_BROWSER_SLOTS.unusable_reason = "test"
                    try:
                        return await service.run_idu_scraper(forename="A", surname="B", postcode="LS1 1AA")
                    finally:
                        for slot in extra:
                            slot.release()
                        if prepare == "fill_room":
                            await asyncio.gather(waiter, return_exceptions=True)

                out = self.run_app(body, fake, **overrides)
                self.assertEqual(set(out), {"status", "error", "traceback"})
                self.assertEqual(out["status"], "error")
                self.assertEqual(out["traceback"], "")
                expected = {"timeout": c.MSG_BROWSER_TIMEOUT.replace("{N}", "0.3"),
                            "waiting_room_full": c.MSG_WAITING_ROOM_FULL,
                            "stopping": c.MSG_STOPPING,
                            "lock_dir_unusable": c.MSG_UNUSABLE}[reason]
                self.assertEqual(out["error"], expected)
                self.assertEqual(fake.calls, 0, "the job ran although busy")

    def test_admission_uses_the_idu_limiter_queue_timeout_and_arrival(self):
        seen = {}
        real = c.run_browser_job

        async def spy(name, fn, *args, **kwargs):
            seen.update(kwargs, name=name)
            return await real(name, fn, *args, **kwargs)

        async def body():
            before = time.monotonic()
            with mock.patch.object(service, "run_browser_job", spy):
                await service.run_idu_scraper(forename="A", surname="B", postcode="LS1 1AA")
            return before, c.IDU_BROWSER_SLOTS

        before, idu_pool = self.run_app(body, FakeIdu(hold=False))
        self.assertEqual(seen["name"], "idu_browser")
        self.assertIs(seen["extra_pool"], idu_pool)
        self.assertEqual(idu_pool.capacity, 1)                  # option A
        self.assertEqual(seen["queue_timeout_s"], 60)           # Q4 default
        self.assertGreaterEqual(seen["arrival"], before)

    def test_default_idu_settings_are_the_approved_ones(self):
        s = c.load_settings({})
        self.assertEqual((s.idu_browser_max_global, s.idu_queue_timeout,
                          s.idu_start_max_pending_per_worker), (1, 60, 4))

    def test_the_route_runs_off_the_default_executor_and_no_thread_per_request(self):
        tree = ast.parse(SERVICE_SOURCE.read_text(encoding="utf-8"))
        self.assertNotIn("run_in_executor(None", SERVICE_SOURCE.read_text(encoding="utf-8"))
        functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        in_functions = {id(x) for f in functions for x in ast.walk(f)}
        thread_calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                        and ast.unparse(n.func) == "threading.Thread"]
        self.assertEqual(len(thread_calls), 1, "only the import-time keeper starter")
        self.assertNotIn(id(thread_calls[0]), in_functions)
        self.assertIn("IDUKeeperStarter", ast.unparse(thread_calls[0]))
        self.assertIn("# start_session_keeper(username=_u, password=_p)",
                      SERVICE_SOURCE.read_text(encoding="utf-8"), "keeper start stays commented out")


# ── 3c: /idu/start ────────────────────────────────────────────────────────────
class IduStartTests(_Base):

    def test_immediate_poll_is_processing_then_complete(self):
        fake = FakeIdu()

        async def body():
            started = await self.start()
            sid = started["session_id"]
            first = await self.poll(sid)                 # before the job could start
            await self.wait_until(fake.started.is_set)
            during = await self.poll(sid)
            fake.release.set()
            return started, first, during, await self.poll_until_terminal(sid)

        started, first, during, final = self.run_app(body, fake)
        self.assertEqual(set(started), {"session_id", "status"})
        self.assertEqual(started["status"], "processing")
        self.assertEqual(first, {"status": "processing"})
        self.assertEqual(during, {"status": "processing"})
        self.assertEqual(final["status"], "complete")
        self.assertEqual(set(final), {"status", "result"})
        self.assertEqual(final["result"]["search_id"], "S1")
        self.assertEqual(service.active_idu_sessions, {})

    def test_failed_search_and_busy_give_the_existing_error_shape(self):
        for case in ("raise", "busy"):
            with self.subTest(case=case):
                fake = FakeIdu(hold=False, outcome="raise" if case == "raise" else "complete")

                async def body():
                    held = c.IDU_BROWSER_SLOTS.try_acquire() if case == "busy" else None
                    try:
                        sid = (await self.start())["session_id"]
                        return await self.poll_until_terminal(sid)
                    finally:
                        if held:
                            held.release()

                out = self.run_app(body, fake, IDU_QUEUE_TIMEOUT=0.3)
                self.assertEqual(set(out), {"status", "message"})
                self.assertEqual(out["status"], "error")
                if case == "busy":
                    self.assertEqual(out["message"], c.MSG_BROWSER_TIMEOUT.replace("{N}", "0.3"))
                    self.assertEqual(fake.calls, 0)
                else:
                    self.assertEqual(out["message"], "search failed")

    def test_pending_cap_counts_waiting_and_running(self):
        fake = FakeIdu()

        async def body():
            running = (await self.start())["session_id"]
            await self.wait_until(fake.started.is_set)
            waiting = (await self.start())["session_id"]          # waits for the IDU slot
            over = await self.start()
            tasks = len(service._idu_start_tasks)
            over_poll = await self.poll(over["session_id"])
            fake.release.set()
            return (running, waiting, over, tasks, over_poll,
                    await self.poll_until_terminal(running), await self.poll_until_terminal(waiting))

        running, waiting, over, tasks, over_poll, r1, r2 = self.run_app(
            body, fake, IDU_START_MAX_PENDING_PER_WORKER=2)
        self.assertEqual(set(over), {"session_id", "status"})
        self.assertEqual(over["status"], "processing")
        self.assertEqual(tasks, 2, "a task was created beyond the cap")
        self.assertEqual(over_poll, {"status": "error", "message": c.MSG_WAITING_ROOM_FULL})
        self.assertEqual((r1["status"], r2["status"]), ("complete", "complete"))
        self.assertEqual(fake.calls, 2)

    def test_two_identical_starts_are_two_sessions_and_two_jobs(self):
        fake = FakeIdu(hold=False)

        async def body():
            a, b = await self.start(), await self.start()
            return a, b, await self.poll_until_terminal(a["session_id"]), \
                await self.poll_until_terminal(b["session_id"])

        a, b, ra, rb = self.run_app(body, fake)
        self.assertNotEqual(a["session_id"], b["session_id"])
        self.assertEqual(fake.calls, 2)
        self.assertEqual((ra["status"], rb["status"]), ("complete", "complete"))

    def test_no_thread_is_created_per_request(self):
        """Only the module's named executors start threads (browser_, files_);
        before Phase 3 each start created an unnamed `_background_worker` thread."""
        fake = FakeIdu()

        async def body():
            before = {t.ident for t in threading.enumerate()}
            sids = [(await self.start())["session_id"] for _ in range(3)]
            await self.wait_until(fake.started.is_set)
            new = [t.name for t in threading.enumerate() if t.ident not in before]
            fake.release.set()
            for sid in sids:
                await self.poll_until_terminal(sid)
            return new

        new = self.run_app(body, fake)
        self.assertTrue(all(n.startswith(("browser_", "files_")) for n in new), new)
        self.assertLessEqual(len(new), 2)

    def test_completed_tasks_leave_the_task_set(self):
        fake = FakeIdu(hold=False)

        async def body():
            sid = (await self.start())["session_id"]
            await self.poll_until_terminal(sid)
            await self.wait_until(lambda: not service._idu_start_tasks)
            return len(service._idu_start_tasks), len(service._idu_start_sessions)

        self.assertEqual(self.run_app(body, fake), (0, 0))

    def test_an_unexpected_task_failure_is_logged_once_and_reported(self):
        async def broken(*a, **k):
            raise RuntimeError("internal failure")

        async def body():
            with mock.patch.object(service, "run_browser_job", broken):
                sid = (await self.start())["session_id"]
                out = await self.poll_until_terminal(sid)
                await self.wait_until(lambda: not service._idu_start_tasks)
                return sid, out

        with self.assertLogs(service.logger, "ERROR") as logs:
            sid, out = self.run_app(body, FakeIdu(hold=False))
        self.assertEqual(out, {"status": "error", "message": "internal failure"})
        lines = [m for m in logs.output if "failed unexpectedly" in m]
        self.assertEqual(len(lines), 1)
        self.assertIn(sid, lines[0])
        self.assertIn("idu_browser_async", lines[0])
        self.assertIn("RuntimeError", lines[0])
        self.assertNotIn("internal failure", lines[0])     # only the exception type

    def test_a_cancelled_task_still_gets_its_jobs_own_result(self):
        fake = FakeIdu()

        async def body():
            sid = (await self.start())["session_id"]
            await self.wait_until(fake.started.is_set)
            task = next(iter(service._idu_start_tasks))
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            held_after_cancel = c.IDU_BROWSER_SLOTS.held
            fake.release.set()
            await self.wait_until(lambda: c.IDU_BROWSER_SLOTS.held == 0)
            return sid, held_after_cancel, await self.poll(sid)

        sid, held, out = self.run_app(body, fake)
        self.assertEqual(held, 1, "the slot was freed while the job still ran")
        self.assertEqual(out["status"], "complete")


# ── shutdown, stop signal and races (2.10 step 3, H1) ─────────────────────────
class ShutdownTests(_Base):

    def test_shutdown_marks_a_waiting_session_restarting(self):
        async def body():
            held = c.IDU_BROWSER_SLOTS.try_acquire()
            sid = (await self.start())["session_id"]
            await asyncio.sleep(0.3)                     # the task waits for admission
            await c.shutdown(0.2, before_executors=service.idu_start_shutdown_step)
            held.release()
            return sid, await self.poll(sid), len(service._idu_start_tasks)

        sid, out, tasks = self.run_app(body, FakeIdu())
        self.assertEqual(out, {"status": "error", "message": c.MSG_STOPPING})
        self.assertEqual(tasks, 0)

    def test_stop_signal_marks_a_waiting_session_without_shutdown(self):
        async def body():
            held = c.IDU_BROWSER_SLOTS.try_acquire()
            sid = (await self.start())["session_id"]
            await asyncio.sleep(0.3)
            c.request_stop()                             # what the signal hook does
            t0 = time.monotonic()
            while (await self.poll(sid))["status"] == "processing" and time.monotonic() - t0 < 2:
                await asyncio.sleep(0.02)
            elapsed = time.monotonic() - t0
            held.release()
            return await self.poll(sid), elapsed

        out, elapsed = self.run_app(body, FakeIdu())
        self.assertEqual(out, {"status": "error", "message": c.MSG_STOPPING})
        self.assertLess(elapsed, 1.0)

    def test_completed_result_is_never_replaced_by_the_shutdown_error(self):
        fake = FakeIdu(hold=False)

        async def body():
            sid = (await self.start())["session_id"]
            await self.poll_until_terminal(sid)
            await c.shutdown(0.2, before_executors=service.idu_start_shutdown_step)
            return await self.poll(sid)

        self.assertEqual(self.run_app(body, fake)["status"], "complete")

    def test_shutdown_error_first_then_the_job_finishes_keeps_the_error(self):
        fake = FakeIdu()

        async def body():
            sid = (await self.start())["session_id"]
            await self.wait_until(fake.started.is_set)
            await c.shutdown(0.2, before_executors=service.idu_start_shutdown_step)
            after_shutdown = await self.poll(sid)
            with self.assertLogs(service.logger, "WARNING") as logs:
                fake.release.set()
                await asyncio.get_running_loop().run_in_executor(None, fake.done.wait, 10)
                await asyncio.sleep(0.3)               # the job's own write happens after the fake
            return after_shutdown, await self.poll(sid), logs.output

        after, final, logs = self.run_app(body, fake)
        self.assertEqual(after, {"status": "error", "message": c.MSG_STOPPING})
        self.assertEqual(final, after)
        self.assertTrue(any("complete write refused (it is already error)" in m for m in logs), logs)

    def test_lifespan_shutdown_runs_step_3(self):
        """main.py passes the step to concurrency.shutdown()."""
        import inspect
        source = inspect.getsource(MAIN)
        self.assertIn("before_executors=idu_start_shutdown_step", source)


# ── guarded writer ────────────────────────────────────────────────────────────
class WriterTests(_Base):

    def _started(self, coro_fn):
        return self.run_app(coro_fn)

    def test_modes_first_terminal_write_wins_and_no_resurrection(self):
        async def body():
            w = service._write_idu_result
            out = {}
            out["create"] = w("s1", {"status": "processing"}, "create")
            out["create_again"] = w("s1", {"status": "processing"}, "create")
            out["complete"] = w("s1", {"status": "complete", "result": {}})
            out["error_after"] = w("s1", {"status": "error", "message": "x"})
            out["update_missing"] = w("s2", {"status": "complete", "result": {}})
            out["s2_exists"] = (self.results / "s2.json").exists()
            return out

        with self.assertLogs(service.logger, "WARNING"):
            out = self._started(body)
        self.assertEqual(out, {"create": True, "create_again": False, "complete": True,
                               "error_after": False, "update_missing": False, "s2_exists": False})
        self.assertEqual(self.file("s1")["status"], "complete")

    def test_every_write_carries_the_owner_and_the_poll_strips_it(self):
        async def body():
            w = service._write_idu_result
            replies = {}
            for sid, data in (("p", {"status": "processing"}),
                              ("c", {"status": "complete", "result": {"x": 1, "_owner": "nested"}}),
                              ("e", {"status": "error", "message": "m"})):
                w(sid, {"status": "processing"}, "create")
                if data["status"] != "processing":
                    w(sid, data)
                replies[sid] = await self.poll(sid)
            return replies

        replies = self._started(body)
        self.assertEqual(replies["p"], {"status": "processing"})
        self.assertEqual(replies["c"], {"status": "complete", "result": {"x": 1, "_owner": "nested"}})
        self.assertEqual(replies["e"], {"status": "error", "message": "m"})
        for sid in ("p", "c", "e"):
            owner = self.file(sid)["_owner"]
            self.assertEqual(set(owner), {"generation", "pid", "pid_start"})
            self.assertEqual(owner["pid"], os.getpid())

    def test_writer_refuses_when_capacity_control_was_never_started(self):
        # Never started = no settings. (After a shutdown the settings remain on
        # purpose: a job thread that ends later still reaches the guarded writer.)
        with mock.patch.object(c._state, "settings", None), \
                self.assertLogs(service.logger, "ERROR"):
            self.assertFalse(service._write_idu_result("x", {"status": "processing"}, "create"))
        self.assertFalse((self.results / "x.json").exists())

    def test_concurrent_writers_and_readers_never_see_a_partial_file(self):
        async def body():
            sids = [f"s{i}" for i in range(40)]
            for sid in sids:
                service._write_idu_result(sid, {"status": "processing"}, "create")
            stop = threading.Event()
            bad = []

            def reader():
                while not stop.is_set():
                    for sid in sids:
                        try:
                            data = service._load_idu_result(sid)
                        except ValueError as exc:
                            bad.append(repr(exc))
                            continue
                        if data is None:
                            bad.append(f"{sid} missing")

            def writer(status):
                for sid in sids:
                    service._write_idu_result(
                        sid, {"status": status, "result": {"pad": "x" * 20000}}
                        if status == "complete" else {"status": status, "message": "m"})

            readers = [threading.Thread(target=reader) for _ in range(2)]
            writers = [threading.Thread(target=writer, args=(s,)) for s in ("complete", "error")]
            for t in readers + writers:
                t.start()
            for t in writers:
                t.join(30)
            stop.set()
            for t in readers:
                t.join(30)
            return sids, bad

        logging.getLogger(service.__name__).setLevel(logging.ERROR)
        self.addCleanup(logging.getLogger(service.__name__).setLevel, logging.NOTSET)
        sids, bad = self._started(body)
        self.assertEqual(bad, [])
        for sid in sids:
            self.assertIn(self.file(sid)["status"], ("complete", "error"))

    def test_the_poll_is_not_blocked_by_a_held_file_lock(self):
        async def body():
            service._write_idu_result("s1", {"status": "processing"}, "create")
            locked, release = threading.Event(), threading.Event()

            def hold():
                with locks.path_lock(c.settings().lock_dir, service._get_result_path("s1")):
                    locked.set()
                    release.wait(5)

            t = threading.Thread(target=hold)
            t.start()
            locked.wait(5)
            t0 = time.monotonic()
            out = await self.poll("s1")
            took = time.monotonic() - t0
            await asyncio.sleep(2.0 - took)
            release.set()
            t.join(5)
            return out, took

        out, took = self._started(body)
        self.assertEqual(out, {"status": "processing"})
        self.assertLess(took, 0.2)


# ── result cleanup and orphans (2.11, M6, L4, L5) ─────────────────────────────
class CleanupTests(_Base):

    def _write(self, sid, data, age_s=0.0, owner=None):
        payload = dict(data)
        payload["_owner"] = owner if owner is not None else c.owner_record()
        path = self.results / f"{sid}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        if age_s:
            t = time.time() - age_s
            os.utime(path, (t, t))
        return path

    def _cleanup(self, alive, **overrides):
        async def body():
            with mock.patch.object(c, "owner_alive", return_value=alive):
                service._cleanup_old_sessions()
        self.run_app(body, IDU_RESULT_RETENTION_SECONDS=100, IDU_RESULT_ORPHAN_SECONDS=50,
                     **overrides)

    def test_processing_with_a_live_owner_is_never_touched_whatever_its_age(self):
        path = self._write("p", {"status": "processing"}, age_s=10 * 86400)
        self._cleanup(alive=True)
        self.assertEqual(json.loads(path.read_text())["status"], "processing")

    def test_processing_with_a_dead_owner_becomes_the_restarting_error(self):
        self._write("p", {"status": "processing"})
        with self.assertLogs(service.logger, "WARNING"):
            self._cleanup(alive=False)
        self.assertEqual(self.file("p")["status"], "error")
        self.assertEqual(self.file("p")["message"], c.MSG_STOPPING)

    def test_unknown_liveness_falls_back_to_age(self):
        young = self._write("young", {"status": "processing"}, age_s=10)
        self._write("old", {"status": "processing"}, age_s=60)
        with self.assertLogs(service.logger, "WARNING"):
            self._cleanup(alive=None)
        self.assertEqual(json.loads(young.read_text())["status"], "processing")
        self.assertEqual(self.file("old")["message"], c.MSG_STOPPING)

    def test_terminal_files_are_kept_for_the_retention_period_then_deleted(self):
        keep = self._write("keep", {"status": "complete", "result": {}}, age_s=50)
        gone = self._write("gone", {"status": "error", "message": "m"}, age_s=150)
        self._cleanup(alive=True)
        self.assertTrue(keep.exists())
        self.assertFalse(gone.exists())

    def test_late_poll_inside_retention_then_not_found_after(self):
        self._write("s", {"status": "complete", "result": {"r": 1}}, age_s=50)

        async def body():
            first = await self.poll("s")
            os.utime(self.results / "s.json", (time.time() - 150,) * 2)
            service._cleanup_old_sessions()
            return first, await self.poll("s")

        first, second = self.run_app(body, IDU_RESULT_RETENTION_SECONDS=100)
        self.assertEqual(first, {"status": "complete", "result": {"r": 1}})
        self.assertEqual(second, {"status": "error", "message": "Session not found"})

    def test_no_resurrection_after_retention(self):
        """The terminal file is removed by retention, then a slow job's
        completion arrives: refused, and the poll still says not found."""
        self._write("s", {"status": "error", "message": c.MSG_STOPPING}, age_s=150)

        async def body():
            service._cleanup_old_sessions()
            with self.assertLogs(service.logger, "WARNING"):
                wrote = service._write_idu_result("s", {"status": "complete", "result": {}})
            return wrote, await self.poll("s")

        wrote, out = self.run_app(body, IDU_RESULT_RETENTION_SECONDS=100)
        self.assertFalse(wrote)
        self.assertEqual(out, {"status": "error", "message": "Session not found"})

    def test_a_legacy_file_without_owner_and_a_partial_legacy_file(self):
        legacy = self.results / "legacy.json"
        legacy.write_text(json.dumps({"status": "processing"}), encoding="utf-8")
        partial = self.results / "partial.json"
        partial.write_text('{"status": "compl', encoding="utf-8")
        for p in (legacy, partial):
            os.utime(p, (time.time() - 150,) * 2)

        async def body():
            service._cleanup_old_sessions()

        with self.assertLogs(service.logger, "WARNING"):
            self.run_app(body, IDU_RESULT_RETENTION_SECONDS=100, IDU_RESULT_ORPHAN_SECONDS=50)
        self.assertEqual(self.file("legacy")["message"], c.MSG_STOPPING)
        self.assertFalse(partial.exists())

    def test_cleanup_while_writers_run_never_loses_an_active_file(self):
        async def body():
            sids = [f"s{i}" for i in range(30)]
            for sid in sids:
                service._write_idu_result(sid, {"status": "processing"}, "create")
            stop = threading.Event()

            def cleaner():
                while not stop.is_set():
                    service._cleanup_old_sessions()

            t = threading.Thread(target=cleaner)
            t.start()
            for sid in sids:
                service._write_idu_result(sid, {"status": "complete", "result": {}})
            stop.set()
            t.join(30)
            return sids

        sids = self.run_app(body, IDU_RESULT_RETENTION_SECONDS=3600)
        for sid in sids:
            self.assertEqual(self.file(sid)["status"], "complete")

    def test_cleanup_runs_at_most_once_a_minute_and_off_the_loop(self):
        async def body():
            spy = mock.Mock(wraps=c.FILE_EXECUTOR)
            with mock.patch.object(c, "FILE_EXECUTOR", spy):
                for _ in range(5):
                    await self.poll("none")
                await self.start()
            submitted = [call for call in spy.submit.call_args_list
                         if call.args and call.args[0] is service._cleanup_old_sessions]
            return len(submitted), c.FILE_EXECUTOR

        count, executor = self.run_app(body, FakeIdu(hold=False))
        self.assertEqual(count, 1)


class OwnerAliveTests(unittest.TestCase):
    """``concurrency.owner_alive`` with a simulated Linux ``/proc``."""

    STAT = "123 (python3 (x)) S 1 1 1 0 -1 4194560 1 0 0 0 0 0 0 0 20 0 1 0 {start} 1 1 1"

    def setUp(self):
        self.addCleanup(setattr, c._state, "generation", c._state.generation)
        c._state.generation = {"master_pid": 1, "master_start": 10, "boot_id": "b"}

    def _read(self, procs):
        def read_text(path):
            if path == "/proc/self/stat":
                return self.STAT.format(start=1)
            pid = int(path.split("/")[2])
            if pid not in procs:
                raise FileNotFoundError(path)
            return self.STAT.format(start=procs[pid])
        return read_text

    def owner(self, **kw):
        base = {"generation": dict(c._state.generation), "pid": 50, "pid_start": 777}
        base.update(kw)
        return base

    def test_cases(self):
        read = self._read({50: 777, 60: 999})
        self.assertTrue(c.owner_alive(self.owner(), "linux", read))
        self.assertFalse(c.owner_alive(self.owner(pid=70), "linux", read))          # no such PID
        self.assertFalse(c.owner_alive(self.owner(pid=60), "linux", read))          # PID reused
        self.assertFalse(c.owner_alive(self.owner(generation={"x": 1}), "linux", read))
        self.assertIsNone(c.owner_alive(None, "linux", read))
        self.assertIsNone(c.owner_alive({"pid": 50}, "linux", read))

        def no_proc(path):
            raise FileNotFoundError(path)
        self.assertIsNone(c.owner_alive(self.owner(), "linux", no_proc))
        self.assertIsNone(c.owner_alive(self.owner(), "win32", read))                # Windows dev
        self.assertFalse(c.owner_alive(self.owner(generation={"x": 1}), "win32", read))

    def test_owner_record_round_trips_through_json(self):
        rec = json.loads(json.dumps(c.owner_record()))
        self.assertEqual(rec["pid"], os.getpid())
        self.assertEqual(rec["generation"], c._state.generation)


# ── two processes (two Uvicorn workers) ───────────────────────────────────────
class CrossProcessTests(_Base):
    """Spawned processes on one lock directory and one results directory.
    Pending on Linux (deferred to final testing)."""

    def _procs(self, target, args_for, n=2, timeout=180):
        barrier, queue = SPAWN.Barrier(n), SPAWN.Queue()
        procs = [SPAWN.Process(target=target, args=(*args_for(i), barrier, queue)) for i in range(n)]
        for proc in procs:
            proc.start()
        try:
            return [queue.get(timeout=timeout) for _ in procs]
        finally:
            for proc in procs:
                proc.join(60)
                if proc.is_alive():
                    proc.kill()

    def test_option_a_one_idu_browser_job_container_wide(self):
        current, peak = SPAWN.Value("i", 0), SPAWN.Value("i", 0)
        results = self._procs(child.idu_jobs, lambda i: (
            str(self.lock_dir), str(self.results), {"SCRAPER_BROWSER_MAX_GLOBAL": 4},
            ["sync", "start", "sync"], current, peak))
        self.assertEqual(results, [["ok", "ok", "ok"]] * 2)
        self.assertEqual(peak.value, 1, "two IDU browser jobs ran at once")

    def test_overlapping_terminal_writes_leave_exactly_one_result(self):
        async def prepare():
            sids = [f"s{i}" for i in range(60)]
            for sid in sids:
                service._write_idu_result(sid, {"status": "processing"}, "create")
            return sids

        sids = self.run_app(prepare)
        wins = self._procs(child.idu_terminal_writes, lambda i: (
            str(self.lock_dir), str(self.results), sids, ("complete", "error")[i]))
        self.assertEqual(sum(wins), len(sids), "each file must take exactly one terminal write")
        for sid in sids:
            data = self.file(sid)
            self.assertIn(data["status"], ("complete", "error"))


if __name__ == "__main__":
    unittest.main()
