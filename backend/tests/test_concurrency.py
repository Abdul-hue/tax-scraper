"""Stage 5: concurrency module (app/core/concurrency.py) and lock primitives
(scrapers/common/locks.py). Built and tested, not wired.

Everything is local: temp lock directories, dummy jobs (time.sleep, events),
fake signal handlers, fake /proc readers and spawned helper processes. No
network, browser, mailbox, paid API or live scraper is used.

Linux-only paths (fcntl.flock, the /proc generation-key triple, SIGKILL crash
release, the Uvicorn stop-signal integration test) are skipped on Windows and
remain to be verified on Linux (guide Stage 5 acceptance, M4).
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import multiprocessing as mp
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent
for p in (str(BACKEND), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.core import concurrency as c  # noqa: E402
from scrapers.common import locks  # noqa: E402
from tools import job_stats  # noqa: E402

import _concurrency_child as child  # noqa: E402

IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")
SPAWN = mp.get_context("spawn")
CROSS_POOLS = ("browser", "lr_portal", "idu_browser", "parkers", "mouseprice", "idu_api", "propertydata", "lr_bg")


def run(coro):
    return asyncio.run(coro)


async def until(predicate, timeout=5.0, step=0.01):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(step)
    return predicate()


def wait_until(predicate, timeout=5.0, step=0.01):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(step)
    return predicate()


class Gate:
    """A job that blocks until opened (always opened in tearDown)."""

    def __init__(self):
        self.event = threading.Event()
        self.started = threading.Event()
        self.runs = 0

    def job(self, value="done"):
        self.runs += 1
        self.started.set()
        self.event.wait(20)
        return value

    def open(self):
        self.event.set()


def fresh_stop_state():
    """Clear the worker's stop flag. Pools read it, and it stays set after
    any shutdown() (correct in production), so a test that ran start() and
    shutdown() earlier in the same process must not leak it into pool tests."""
    c._state.stopping = False
    c._state.stop_logged = False


class LockDirCase(unittest.TestCase):
    """Temp lock dir; module state reset after each test."""

    def setUp(self):
        fresh_stop_state()
        self.tmp = Path(tempfile.mkdtemp(prefix="conc_"))
        self.lock_dir = self.tmp / "locks"
        self.gates: list[Gate] = []

    def tearDown(self):
        for gate in self.gates:
            gate.open()
        for name in ("BROWSER_EXECUTOR", "API_EXECUTOR"):
            ex = getattr(c, name)
            if ex is not None:
                ex.shutdown(wait=True, cancel_futures=True)
        c._state.stats_task = None
        c._remove_stop_hook()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def gate(self):
        g = Gate()
        self.gates.append(g)
        return g

    def overrides(self, **kw):
        base = {"SCRAPER_LOCK_DIR": str(self.lock_dir), "SCRAPER_STATS_LOG_SECONDS": 0}
        base.update({k: str(v) for k, v in kw.items()})
        return base

    async def start(self, **kw):
        with self.assertLogs("app.core.concurrency", level="INFO"):
            await c.start(environ={}, overrides=self.overrides(**kw))

    def free_file_slots(self, pool: c.FileSlotPool) -> int:
        """Slots a fresh pool on the same files can take right now."""
        probe = c.FileSlotPool(pool.name, pool.capacity, pool.lock_dir)
        taken = []
        while True:
            slot = probe.try_acquire()
            if slot is None:
                break
            taken.append(slot)
        for slot in taken:
            slot.release()
        return len(taken)


# ---------------------------------------------------------------------------
# Lock primitives and pools
# ---------------------------------------------------------------------------

class FileSlotPoolTests(LockDirCase):
    def setUp(self):
        super().setUp()
        self.lock_dir.mkdir(parents=True)

    def test_capacity_n_then_none_then_release_frees_and_is_idempotent(self):
        pool = c.FileSlotPool("browser", 3, self.lock_dir)
        slots = [pool.try_acquire() for _ in range(3)]
        self.assertTrue(all(slots))
        self.assertEqual(sorted(s.index for s in slots), [0, 1, 2])
        self.assertIsNone(pool.try_acquire())
        self.assertEqual(pool.held, 3)
        slots[1].release()
        slots[1].release()                       # idempotent
        self.assertEqual(pool.held, 2)
        again = pool.try_acquire()
        self.assertEqual(again.index, slots[1].index)
        self.assertIsNone(pool.try_acquire())
        for s in (slots[0], slots[2], again):
            s.release()
        self.assertEqual(pool.held, 0)
        self.assertEqual(self.free_file_slots(pool), 3)

    def test_same_process_two_handles_exclude_each_other(self):
        pool = c.FileSlotPool("browser", 1, self.lock_dir)
        other = c.FileSlotPool("browser", 1, self.lock_dir)
        first = pool.try_acquire()
        self.assertIsNotNone(first)
        self.assertIsNone(pool.try_acquire())
        self.assertIsNone(other.try_acquire())   # per handle / open file description, not per process
        first.release()
        second = other.try_acquire()
        self.assertIsNotNone(second)
        second.release()

    def test_releasing_one_slot_does_not_release_another(self):
        pool = c.FileSlotPool("browser", 2, self.lock_dir)
        a, b = pool.try_acquire(), pool.try_acquire()
        a.release()
        fd = locks.try_lock_path(pool.slot_path(b.index))
        self.assertIsNone(fd, "the other slot must still be locked")
        fd = locks.try_lock_path(pool.slot_path(a.index))
        self.assertIsNotNone(fd)
        locks.unlock_and_close(fd)
        b.release()

    def test_release_is_thread_safe(self):
        pool = c.FileSlotPool("browser", 1, self.lock_dir)
        slot = pool.try_acquire()
        calls = []
        original = pool._release_slot
        pool._release_slot = lambda s: (calls.append(1), original(s))
        barrier = threading.Barrier(16)

        def hit():
            barrier.wait()
            slot.release()

        threads = [threading.Thread(target=hit) for _ in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(calls), 1)
        self.assertEqual(pool.held, 0)

    def test_slot_fd_is_not_inheritable(self):
        pool = c.FileSlotPool("browser", 1, self.lock_dir)
        slot = pool.try_acquire()
        try:
            self.assertIs(os.get_inheritable(slot._fd), False)
        finally:
            slot.release()

    def test_child_process_does_not_keep_the_slot(self):
        pool = c.FileSlotPool("browser", 1, self.lock_dir)
        slot = pool.try_acquire()
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, close_fds=False)
        try:
            slot.release()
            other = c.FileSlotPool("browser", 1, self.lock_dir).try_acquire()
            self.assertIsNotNone(other, "a child started while the slot was held kept it")
            other.release()
        finally:
            proc.kill()
            proc.wait(10)

    @unittest.skipUnless(IS_WINDOWS, "msvcrt file-position behaviour")
    def test_windows_lock_and_unlock_after_moving_the_file_position(self):
        path = self.lock_dir / "pos.lock"
        fd = locks.open_lock_file(path)
        try:
            os.lseek(fd, 7, os.SEEK_SET)
            self.assertTrue(locks.try_lock(fd))       # locks byte 0, not byte 7
            self.assertIsNone(locks.try_lock_path(path))
            os.lseek(fd, 3, os.SEEK_SET)
            locks.unlock(fd)                           # unlocks byte 0 again
            other = locks.try_lock_path(path)
            self.assertIsNotNone(other)
            locks.unlock_and_close(other)
        finally:
            os.close(fd)
        pool = c.FileSlotPool("browser", 1, self.lock_dir)
        slot = pool.try_acquire()
        os.lseek(slot._fd, 5, os.SEEK_SET)
        slot.release()
        self.assertEqual(self.free_file_slots(pool), 1)

    @unittest.skipUnless(IS_LINUX, "fcntl.flock path (Linux) - pending Linux verification")
    def test_linux_uses_flock_not_lockf(self):  # pragma: no cover - Linux only
        import fcntl
        with mock.patch.object(fcntl, "lockf", side_effect=AssertionError("lockf used")), \
                mock.patch.object(fcntl, "fcntl", side_effect=AssertionError("fcntl used")):
            pool = c.FileSlotPool("browser", 1, self.lock_dir)
            slot = pool.try_acquire()
            self.assertIsNotNone(slot)
            slot.release()

    def test_unexpected_oserror_means_unavailable_not_acquired(self):
        pool = c.FileSlotPool("browser", 2, self.lock_dir)
        with mock.patch.object(locks, "try_lock", side_effect=OSError(5, "I/O error")):
            with self.assertLogs("app.core.concurrency", level="WARNING") as logs:
                self.assertIsNone(pool.try_acquire())
        self.assertEqual(pool.held, 0)
        self.assertIn("unavailable", logs.output[0])
        self.assertEqual(self.free_file_slots(pool), 2)   # every fd was closed

    def test_lock_files_stay_empty_and_are_never_deleted(self):
        pool = c.FileSlotPool("browser", 2, self.lock_dir)
        for _ in range(20):
            s = pool.try_acquire()
            s.release()
        for i in range(2):
            self.assertTrue(pool.slot_path(i).exists())
            self.assertEqual(pool.slot_path(i).stat().st_size, 0)

    def test_creating_a_pool_touches_no_file(self):
        c.FileSlotPool("browser", 4, self.lock_dir / "absent")
        self.assertFalse((self.lock_dir / "absent").exists())


class LocalSlotPoolTests(unittest.TestCase):
    def setUp(self):
        fresh_stop_state()

    def test_capacity_release_idempotent(self):
        pool = c.LocalSlotPool("api", 2)
        a, b = pool.try_acquire(), pool.try_acquire()
        self.assertIsNone(pool.try_acquire())
        self.assertEqual(pool.free_count(), 0)
        a.release()
        a.release()
        self.assertEqual(pool.free_count(), 1)
        b.release()
        self.assertEqual(pool.free_count(), 2)
        self.assertEqual(pool.held, 0)

    def test_release_from_many_threads_after_the_loop_closed(self):
        pool = c.LocalSlotPool("api", 50)

        async def take():
            return [await pool.acquire(1) for _ in range(50)]

        slots = run(take())                       # loop closed now
        threads = [threading.Thread(target=s.release) for s in slots for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(pool.free_count(), 50)


class BoundedWaitTests(LockDirCase):
    def setUp(self):
        super().setUp()
        self.lock_dir.mkdir(parents=True)

    def test_acquire_times_out_after_about_the_timeout(self):
        for pool in (c.FileSlotPool("browser", 1, self.lock_dir), c.LocalSlotPool("api", 1)):
            with self.subTest(pool=type(pool).__name__):
                held = pool.try_acquire()
                t0 = time.monotonic()
                with self.assertRaises(c.CapacityBusy) as ctx:
                    run(pool.acquire(0.5))
                elapsed = time.monotonic() - t0
                self.assertEqual(ctx.exception.reason, "timeout")
                self.assertGreaterEqual(elapsed, 0.45)
                self.assertLess(elapsed, 2.0)
                self.assertEqual(pool.waiting, 0)
                held.release()

    def test_acquire_succeeds_when_a_slot_is_released_mid_wait(self):
        for pool in (c.FileSlotPool("browser", 1, self.lock_dir), c.LocalSlotPool("api", 1)):
            with self.subTest(pool=type(pool).__name__):
                held = pool.try_acquire()
                threading.Timer(0.3, held.release).start()

                async def go():
                    return await pool.acquire(10)

                t0 = time.monotonic()
                slot = run(go())
                elapsed = time.monotonic() - t0
                self.assertGreaterEqual(elapsed, 0.25)
                self.assertLess(elapsed, 9.0)
                slot.release()
                self.assertEqual(pool.held, 0)

    def test_unusable_pool_refuses_at_once(self):
        pool = c.FileSlotPool("browser", 2, self.lock_dir)
        with self.assertLogs("app.core.concurrency", level="ERROR"):
            pool.mark_unusable("test")
        self.assertIsNone(pool.try_acquire())
        t0 = time.monotonic()
        with self.assertRaises(c.CapacityBusy) as ctx:
            run(pool.acquire(5))
        self.assertEqual(ctx.exception.reason, "lock_dir_unusable")
        self.assertLess(time.monotonic() - t0, 1.0)


# ---------------------------------------------------------------------------
# Jobs: admission, execution, release
# ---------------------------------------------------------------------------

class JobTests(LockDirCase):
    def test_peak_running_never_exceeds_capacity(self):
        n = 3
        lock = threading.Lock()
        state = {"now": 0, "peak": 0}

        def job():
            with lock:
                state["now"] += 1
                state["peak"] = max(state["peak"], state["now"])
            time.sleep(0.1)
            with lock:
                state["now"] -= 1
            return "ok"

        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=n, SCRAPER_BROWSER_MAX_WAITING_PER_WORKER=64)
            return await asyncio.gather(*[c.run_browser_job("peak", job, queue_timeout_s=30)
                                          for _ in range(3 * n)])

        results = run(go())
        self.assertEqual(results, ["ok"] * (3 * n))
        self.assertLessEqual(state["peak"], n)
        self.assertEqual(state["peak"], n)
        self.assertEqual(c.BROWSER_SLOTS.held, 0)

    def test_api_jobs_use_the_api_executor_and_permits(self):
        names = []

        async def go():
            await self.start(SCRAPER_API_MAX_PER_WORKER=2)
            return await asyncio.gather(*[c.run_api_job("api", lambda: names.append(
                threading.current_thread().name) or 1) for _ in range(6)])

        self.assertEqual(run(go()), [1] * 6)
        self.assertTrue(all(n.startswith("api") for n in names))
        self.assertEqual(c.API_PERMITS.free_count(), 2)

    def test_browser_jobs_run_on_browser_threads(self):
        async def go():
            await self.start()
            return await c.run_browser_job("b", lambda: threading.current_thread().name)

        self.assertTrue(run(go()).startswith("browser"))

    def test_result_and_args_pass_through_unchanged(self):
        sentinel = object()

        async def go():
            await self.start()
            a = await c.run_browser_job("b", lambda x, y=None: (x, y), sentinel, y=5)
            b = await c.run_api_job("a", lambda: sentinel)
            return a, b

        a, b = run(go())
        self.assertIs(a[0], sentinel)
        self.assertEqual(a[1], 5)
        self.assertIs(b, sentinel)

    def test_job_exception_passes_through_unchanged_and_releases(self):
        for runner in ("browser", "api"):
            with self.subTest(runner=runner):
                err = ValueError("x")

                def boom():
                    raise err

                async def go():
                    await self.start(IDU_API_MAX_GLOBAL=1, LR_PORTAL_MAX_GLOBAL=1)
                    if runner == "browser":
                        return await c.run_browser_job("b", boom, extra_pool=c.LR_PORTAL_SLOTS)
                    return await c.run_api_job("a", boom, provider_pool=c.IDU_API_SLOTS)

                with self.assertRaises(ValueError) as ctx:
                    run(go())
                self.assertIs(ctx.exception, err)
                self.assertEqual(c.BROWSER_SLOTS.held + c.LR_PORTAL_SLOTS.held + c.IDU_API_SLOTS.held, 0)
                self.assertEqual(c.API_PERMITS.free_count(), c.API_PERMITS.capacity)
                self.assertEqual(c.running_jobs(), 0)

    def test_job_raising_base_exceptions_pass_through(self):
        import concurrent.futures as cf
        for exc in (KeyError("k"), TimeoutError("t"), cf.CancelledError("job's own")):
            with self.subTest(exc=type(exc).__name__):
                def boom(e=exc):
                    raise e

                async def go():
                    await self.start()
                    return await c.run_browser_job("b", boom)

                with self.assertRaises(BaseException) as ctx:
                    run(go())
                self.assertIs(ctx.exception, exc)
                self.assertEqual(c.BROWSER_SLOTS.held, 0)

    def test_queue_timeout_defaults_come_from_settings(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1, SCRAPER_BROWSER_QUEUE_TIMEOUT="0.4")
            gate = self.gate()
            holder = asyncio.ensure_future(c.run_browser_job("hold", gate.job))
            await until(lambda: c.BROWSER_SLOTS.held == 1)
            t0 = time.monotonic()
            try:
                await c.run_browser_job("waiter", lambda: None)
            except c.CapacityBusy as exc:
                elapsed = time.monotonic() - t0
                gate.open()
                await holder
                return exc, elapsed

        exc, elapsed = run(go())
        self.assertEqual((exc.reason, exc.job_kind), ("timeout", "browser"))
        self.assertGreaterEqual(elapsed, 0.35)
        self.assertLess(elapsed, 2.0)
        self.assertEqual(c.busy_message(exc),
                         "Service busy: no capacity became free within 0.4s. Please retry.")

    def test_not_started_is_busy_stopping(self):
        saved = (c.BROWSER_SLOTS, c.API_PERMITS, c._state.settings)
        c.BROWSER_SLOTS = c.API_PERMITS = None
        c._state.settings = None
        try:
            with self.assertLogs("app.core.concurrency", level="WARNING"):
                with self.assertRaises(c.CapacityBusy) as ctx:
                    run(c.run_browser_job("b", lambda: None))
            self.assertEqual(ctx.exception.reason, "stopping")
            with self.assertRaises(c.CapacityBusy):
                run(c.run_api_job("a", lambda: None))
        finally:
            c.BROWSER_SLOTS, c.API_PERMITS, c._state.settings = saved


class LimiterOrderTests(LockDirCase):
    def test_waiting_idu_job_holds_no_global_slot(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=2, IDU_BROWSER_MAX_GLOBAL=1)
            gate = self.gate()
            first = asyncio.ensure_future(c.run_browser_job("idu", gate.job, extra_pool=c.IDU_BROWSER_SLOTS))
            await until(lambda: gate.started.is_set())
            second = asyncio.ensure_future(c.run_browser_job("idu", lambda: "2nd", queue_timeout_s=10,
                                                             extra_pool=c.IDU_BROWSER_SLOTS))
            await until(lambda: c.IDU_BROWSER_SLOTS.waiting == 1)
            held_while_waiting = c.BROWSER_SLOTS.held
            other = await c.run_browser_job("taxman", lambda: "other ran", queue_timeout_s=1)
            gate.open()
            return held_while_waiting, other, await first, await second

        held, other, first, second = run(go())
        self.assertEqual(held, 1)                  # only the running IDU job
        self.assertEqual(other, "other ran")       # a non-IDU job was not blocked
        self.assertEqual((first, second), ("done", "2nd"))
        self.assertEqual(c.BROWSER_SLOTS.held + c.IDU_BROWSER_SLOTS.held, 0)

    def test_local_pool_limiter_option_b(self):
        async def go():
            await self.start(IDU_BROWSER_MAX_PER_WORKER=1)
            gate = self.gate()
            first = asyncio.ensure_future(c.run_browser_job("idu", gate.job, local_pool=c.IDU_BROWSER_LOCAL_SLOTS))
            await until(lambda: gate.started.is_set())
            try:
                await c.run_browser_job("idu", lambda: None, queue_timeout_s=0.3,
                                        local_pool=c.IDU_BROWSER_LOCAL_SLOTS)
            except c.CapacityBusy as exc:
                gate.open()
                await first
                return exc

        exc = run(go())
        self.assertEqual((exc.kind, exc.reason), ("idu_browser_local", "timeout"))

    def test_waiting_provider_job_holds_no_api_permit(self):
        async def go():
            await self.start(SCRAPER_API_MAX_PER_WORKER=2, IDU_API_MAX_GLOBAL=1)
            gate = self.gate()
            first = asyncio.ensure_future(c.run_api_job("idu_api", gate.job, provider_pool=c.IDU_API_SLOTS))
            await until(lambda: gate.started.is_set())
            second = asyncio.ensure_future(c.run_api_job("idu_api", lambda: "2nd", queue_timeout_s=10,
                                                         provider_pool=c.IDU_API_SLOTS))
            await until(lambda: c.IDU_API_SLOTS.waiting == 1)
            free_permits = c.API_PERMITS.free_count()
            other = await c.run_api_job("propertydata", lambda: "other ran", queue_timeout_s=1,
                                        provider_pool=c.PROPERTYDATA_SLOTS)
            gate.open()
            return free_permits, other, await first, await second

        free, other, first, second = run(go())
        self.assertEqual(free, 1)
        self.assertEqual(other, "other ran")
        self.assertEqual((first, second), ("done", "2nd"))

    def test_api_jobs_never_wait_behind_browser_jobs(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1)
            gate = self.gate()
            holder = asyncio.ensure_future(c.run_browser_job("b", gate.job))
            await until(lambda: gate.started.is_set())
            t0 = time.monotonic()
            out = await c.run_api_job("a", lambda: "api ran")
            elapsed = time.monotonic() - t0
            gate.open()
            await holder
            return out, elapsed

        out, elapsed = run(go())
        self.assertEqual(out, "api ran")
        self.assertLess(elapsed, 2.0)                           # the browser job holds its slot for 20 s

    def test_one_deadline_covers_limiter_and_global_slot(self):
        """Waiting on the limiter uses up the same budget as the global slot."""
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1, LR_PORTAL_MAX_GLOBAL=1)
            g1, g2 = self.gate(), self.gate()
            lr = c.FileSlotPool("lr_portal", 1, self.lock_dir).try_acquire()   # limiter held elsewhere
            threading.Timer(0.5, lr.release).start()
            blocker = asyncio.ensure_future(c.run_browser_job("b", g1.job))    # global slot held
            await until(lambda: g1.started.is_set())
            t0 = time.monotonic()
            try:
                await c.run_browser_job("lr", g2.job, queue_timeout_s=1.0, extra_pool=c.LR_PORTAL_SLOTS)
            except c.CapacityBusy as exc:
                elapsed = time.monotonic() - t0
                g1.open()
                await blocker
                return exc, elapsed

        exc, elapsed = run(go())
        self.assertEqual((exc.kind, exc.reason), ("browser", "timeout"))
        self.assertGreaterEqual(elapsed, 0.95)
        self.assertLess(elapsed, 1.6)              # one 1 s budget, not 1 s + 1 s
        self.assertEqual(c.LR_PORTAL_SLOTS.held, 0)


class WaitingRoomTests(LockDirCase):
    def test_k_plus_3_requests_three_rejected_at_once(self):
        k = 2

        async def attempt():
            t0 = time.monotonic()
            try:
                await c.run_browser_job("w", lambda: None, queue_timeout_s=3.0)
                return "ok", time.monotonic() - t0
            except c.CapacityBusy as exc:
                return exc.reason, time.monotonic() - t0

        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1, SCRAPER_BROWSER_MAX_WAITING_PER_WORKER=k)
            gate = self.gate()
            holder = asyncio.ensure_future(c.run_browser_job("hold", gate.job))
            await until(lambda: gate.started.is_set())
            out = await asyncio.gather(*[attempt() for _ in range(k + 3)])
            room_after = c._state.rooms["browser"].count
            gate.open()
            await holder
            return out, room_after

        out, room_after = run(go())
        full = [t for r, t in out if r == "waiting_room_full"]
        timed = [t for r, t in out if r == "timeout"]
        self.assertEqual(len(full), 3)
        self.assertEqual(len(timed), k)
        self.assertTrue(all(t < 1.0 for t in full), full)      # immediate, not after the 3 s wait
        self.assertTrue(all(t >= 2.9 for t in timed), timed)
        self.assertEqual(room_after, 0)
        self.assertEqual(c.BROWSER_SLOTS.waiting, 0)

    def test_api_waiting_room(self):
        async def go():
            await self.start(SCRAPER_API_MAX_PER_WORKER=1, SCRAPER_API_MAX_WAITING_PER_WORKER=1)
            gate = self.gate()
            holder = asyncio.ensure_future(c.run_api_job("hold", gate.job))
            await until(lambda: gate.started.is_set())
            waiter = asyncio.ensure_future(c.run_api_job("w", lambda: "w", queue_timeout_s=5))
            await until(lambda: c._state.rooms["api"].count == 1)
            try:
                await c.run_api_job("x", lambda: None, queue_timeout_s=5)
            except c.CapacityBusy as exc:
                gate.open()
                return exc, await waiter, await holder

        exc, w, h = run(go())
        self.assertEqual((exc.reason, exc.job_kind), ("waiting_room_full", "api"))
        self.assertEqual(c.busy_message(exc),
                         "Service busy: too many requests are already waiting. Please retry.")
        self.assertEqual((w, h), ("w", "done"))
        self.assertEqual(c._state.rooms["api"].count, 0)

    def test_max_waiting_zero(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1, SCRAPER_BROWSER_MAX_WAITING_PER_WORKER=0)
            free_result = await c.run_browser_job("free", lambda: "ran")   # a free slot: admitted
            gate = self.gate()
            holder = asyncio.ensure_future(c.run_browser_job("hold", gate.job))
            await until(lambda: gate.started.is_set())
            t0 = time.monotonic()
            try:
                await c.run_browser_job("x", lambda: None, queue_timeout_s=5)
            except c.CapacityBusy as exc:
                elapsed = time.monotonic() - t0
                gate.open()
                await holder
                return free_result, exc, elapsed

        free_result, exc, elapsed = run(go())
        self.assertEqual(free_result, "ran")
        self.assertEqual(exc.reason, "waiting_room_full")
        self.assertLess(elapsed, 1.0)                           # immediate, not after 5 s

    def test_full_room_never_keeps_a_limiter_slot(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1, SCRAPER_BROWSER_MAX_WAITING_PER_WORKER=0,
                             LR_PORTAL_MAX_GLOBAL=1)
            gate = self.gate()
            holder = asyncio.ensure_future(c.run_browser_job("hold", gate.job))
            await until(lambda: gate.started.is_set())
            with self.assertRaises(c.CapacityBusy):
                await c.run_browser_job("lr", lambda: None, extra_pool=c.LR_PORTAL_SLOTS)
            lr_held = c.LR_PORTAL_SLOTS.held
            gate.open()
            await holder
            return lr_held

        self.assertEqual(run(go()), 0)


class CancellationTests(LockDirCase):
    def test_cancel_while_waiting(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1, LR_PORTAL_MAX_GLOBAL=1)
            gate = self.gate()
            holder = asyncio.ensure_future(c.run_browser_job("hold", gate.job))
            await until(lambda: gate.started.is_set())
            waiter = asyncio.ensure_future(c.run_browser_job("w", lambda: "never", queue_timeout_s=30,
                                                             extra_pool=c.LR_PORTAL_SLOTS))
            await until(lambda: c.BROWSER_SLOTS.waiting == 1)
            waiter.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await waiter
            snapshot = (c._state.rooms["browser"].count, c.BROWSER_SLOTS.waiting,
                        c.BROWSER_SLOTS.held, c.LR_PORTAL_SLOTS.held)
            gate.open()
            await holder
            return snapshot

        room, waiting, held, lr_held = run(go())
        self.assertEqual((room, waiting, held, lr_held), (0, 0, 1, 0))
        self.assertEqual(c.BROWSER_SLOTS.held, 0)
        self.assertEqual(self.free_file_slots(c.BROWSER_SLOTS), 1)

    def test_cancel_between_admission_and_submit_leaks_nothing(self):
        ran = []

        async def go():
            await self.start(LR_PORTAL_MAX_GLOBAL=1)
            with mock.patch.object(c, "_after_admission", side_effect=asyncio.CancelledError):
                with self.assertRaises(asyncio.CancelledError):
                    await c.run_browser_job("lr", lambda: ran.append(1), extra_pool=c.LR_PORTAL_SLOTS)

        run(go())
        self.assertEqual(ran, [])
        self.assertEqual((c.BROWSER_SLOTS.held, c.LR_PORTAL_SLOTS.held), (0, 0))
        self.assertEqual(c._state.rooms["browser"].count, 0)
        self.assertEqual(c.running_jobs(), 0)
        self.assertEqual(self.free_file_slots(c.LR_PORTAL_SLOTS), 1)

    def test_cancel_while_running_keeps_slot_until_job_ends(self):
        releases = []
        original = c.FileSlotPool._release_slot

        def counting(pool, slot):
            releases.append(pool.name)
            return original(pool, slot)

        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1)
            gate = self.gate()
            with self.assertLogs("app.job_timing", level="INFO") as logs:
                task = asyncio.ensure_future(c.run_browser_job("long", gate.job))
                await until(lambda: gate.started.is_set())
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                await asyncio.sleep(0.3)
                held_after_cancel = c.BROWSER_SLOTS.held
                free_after_cancel = self.free_file_slots(c.BROWSER_SLOTS)
                gate.open()
                await until(lambda: c.BROWSER_SLOTS.held == 0)
                await until(lambda: any("cancelled_while_running" in m for m in logs.output))
            return held_after_cancel, free_after_cancel, logs.output

        with mock.patch.object(c.FileSlotPool, "_release_slot", counting):
            held, free, output = run(go())
        self.assertEqual(held, 1)
        self.assertEqual(free, 0)
        self.assertEqual(releases, ["browser"])               # exactly once
        self.assertEqual(self.free_file_slots(c.BROWSER_SLOTS), 1)
        line = [m for m in output if "cancelled_while_running" in m][0]
        self.assertIn("job=long kind=browser", line)
        self.assertRegex(line, r"run_ms=\d+ total_ms=\d+ outcome=cancelled_while_running slot=0")

    def test_job_that_raises_releases_and_reaches_caller(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1)
            with self.assertRaises(RuntimeError):
                await c.run_browser_job("r", lambda: (_ for _ in ()).throw(RuntimeError("job")))
            return c.BROWSER_SLOTS.held

        self.assertEqual(run(go()), 0)

    def test_stress_random_cancellations_and_timeouts(self):
        rnd = random.Random(1234)
        outcomes = {"ok": 0, "busy": 0, "cancelled": 0}

        def job():
            time.sleep(rnd.uniform(0, 0.003))
            return "ok"

        async def one(i):
            if i % 2:
                coro = c.run_browser_job("s", job, queue_timeout_s=rnd.uniform(0, 0.03),
                                         extra_pool=c.LR_PORTAL_SLOTS if i % 3 == 0 else None)
            else:
                coro = c.run_api_job("s", job, queue_timeout_s=rnd.uniform(0, 0.03),
                                     provider_pool=c.IDU_API_SLOTS if i % 4 == 0 else None)
            task = asyncio.ensure_future(coro)
            if rnd.random() < 0.4:
                await asyncio.sleep(rnd.uniform(0, 0.01))
                task.cancel()
            try:
                await task
                outcomes["ok"] += 1
            except c.CapacityBusy:
                outcomes["busy"] += 1
            except asyncio.CancelledError:
                outcomes["cancelled"] += 1

        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=2, SCRAPER_API_MAX_PER_WORKER=2,
                             LR_PORTAL_MAX_GLOBAL=2, IDU_API_MAX_GLOBAL=2,
                             SCRAPER_BROWSER_MAX_WAITING_PER_WORKER=256,
                             SCRAPER_API_MAX_WAITING_PER_WORKER=256)
            for batch in range(20):
                await asyncio.gather(*[one(batch * 25 + i) for i in range(25)])
            await until(lambda: c.running_jobs() == 0, timeout=10)

        run(go())
        self.assertEqual(sum(outcomes.values()), 500)
        self.assertGreater(outcomes["ok"], 0)
        self.assertGreater(outcomes["cancelled"], 0)
        for pool in (c.BROWSER_SLOTS, c.LR_PORTAL_SLOTS, c.IDU_API_SLOTS):
            self.assertEqual(pool.held, 0, pool.name)
            self.assertEqual(pool.waiting, 0, pool.name)
            self.assertEqual(self.free_file_slots(pool), 2, pool.name)
        self.assertEqual(c.API_PERMITS.free_count(), 2)
        self.assertEqual(c.API_PERMITS.held, 0)
        self.assertEqual(c._state.rooms["browser"].count + c._state.rooms["api"].count, 0)


class ReleaseRobustnessTests(LockDirCase):
    def test_release_all_continues_after_a_failing_release(self):
        released = []

        class Fake:
            def __init__(self, name, fail=False):
                self.pool_name = name
                self.fail = fail

            def release(self):
                released.append(self.pool_name)
                if self.fail:
                    raise OSError("release failed")

        with self.assertLogs("app.core.concurrency", level="ERROR") as logs:
            c._release_all([Fake("limiter"), Fake("global", fail=True)])
        self.assertEqual(released, ["global", "limiter"])     # reverse order, both attempted
        self.assertIn("releasing a global slot failed", logs.output[0])

    def test_done_callback_with_a_failing_release_still_frees_the_other_slot(self):
        """Either slot's release may fail; the other is still released and the
        error is logged (catches both a wrong order and a missing try)."""
        for failing in ("browser", "lr_portal"):
            with self.subTest(failing=failing):
                async def go():
                    await self.start(LR_PORTAL_MAX_GLOBAL=1, SCRAPER_BROWSER_MAX_GLOBAL=1)
                    bad = c.BROWSER_SLOTS if failing == "browser" else c.LR_PORTAL_SLOTS
                    real_release = bad._release_slot

                    def release_then_fail(slot):
                        real_release(slot)               # no fd left open by the test itself
                        raise RuntimeError("boom")

                    with mock.patch.object(bad, "_release_slot", side_effect=release_then_fail):
                        with self.assertLogs("app.core.concurrency", level="ERROR") as logs:
                            out = await c.run_browser_job("lr", lambda: "ran", extra_pool=c.LR_PORTAL_SLOTS)
                            await until(lambda: c.LR_PORTAL_SLOTS.held + c.BROWSER_SLOTS.held == 0, timeout=2)
                    return out, logs.output

                out, output = run(go())
                self.assertEqual(out, "ran")
                self.assertEqual((c.BROWSER_SLOTS.held, c.LR_PORTAL_SLOTS.held), (0, 0))
                self.assertEqual(self.free_file_slots(c.LR_PORTAL_SLOTS), 1)
                self.assertEqual(self.free_file_slots(c.BROWSER_SLOTS), 1)
                self.assertTrue(any(f"releasing a {failing} slot failed" in m for m in output))
                self.assertEqual(c.running_jobs(), 0)


class SubmitFailureTests(LockDirCase):
    def test_runtime_error_from_submit_becomes_stopping(self):
        async def go():
            await self.start(LR_PORTAL_MAX_GLOBAL=1)
            with mock.patch.object(c.BROWSER_EXECUTOR, "submit",
                                   side_effect=RuntimeError("cannot schedule new futures after shutdown")):
                with self.assertRaises(c.CapacityBusy) as ctx:
                    await c.run_browser_job("b", lambda: None, extra_pool=c.LR_PORTAL_SLOTS)
            return ctx.exception

        exc = run(go())
        self.assertEqual(exc.reason, "stopping")
        self.assertEqual(c.busy_message(exc), "Service restarting. Please retry.")
        self.assertEqual((c.BROWSER_SLOTS.held, c.LR_PORTAL_SLOTS.held), (0, 0))
        self.assertEqual(c._state.rooms["browser"].count, 0)
        self.assertEqual(c.running_jobs(), 0)

    def test_other_submit_errors_are_reraised_unchanged(self):
        err = TypeError("bad")

        async def go():
            await self.start()
            with mock.patch.object(c.API_EXECUTOR, "submit", side_effect=err):
                with self.assertRaises(TypeError) as ctx:
                    await c.run_api_job("a", lambda: None, provider_pool=c.IDU_API_SLOTS)
            return ctx.exception

        self.assertIs(run(go()), err)
        self.assertEqual(c.API_PERMITS.free_count(), c.API_PERMITS.capacity)
        self.assertEqual(c.IDU_API_SLOTS.held, 0)
        self.assertEqual(c._state.rooms["api"].count, 0)
        self.assertEqual(c.running_jobs(), 0)

    def test_shut_down_executor_gives_stopping(self):
        async def go():
            await self.start()
            c.BROWSER_EXECUTOR.shutdown(wait=False)
            with self.assertRaises(c.CapacityBusy) as ctx:
                await c.run_browser_job("b", lambda: None)
            return ctx.exception

        self.assertEqual(run(go()).reason, "stopping")
        self.assertEqual(c.BROWSER_SLOTS.held, 0)


class ShutdownTests(LockDirCase):
    def test_shutdown_stops_waiters_waits_grace_and_returns(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1)
            gate = self.gate()
            running = asyncio.ensure_future(c.run_browser_job("long", gate.job))
            await until(lambda: gate.started.is_set())
            waiter = asyncio.ensure_future(c.run_browser_job("w", lambda: None, queue_timeout_s=30))
            await until(lambda: c.BROWSER_SLOTS.waiting == 1)
            t0 = time.monotonic()
            await c.shutdown(0.6)
            shutdown_s = time.monotonic() - t0
            with self.assertRaises(c.CapacityBusy) as w:
                await waiter
            with self.assertRaises(c.CapacityBusy) as new:
                await c.run_browser_job("new", lambda: None)
            with self.assertRaises(RuntimeError):
                c.BROWSER_EXECUTOR.submit(lambda: None)
            held = c.BROWSER_SLOTS.held
            gate.open()
            await running
            return shutdown_s, w.exception, new.exception, held

        shutdown_s, waiter_exc, new_exc, held = run(go())
        self.assertGreaterEqual(shutdown_s, 0.55)
        self.assertLess(shutdown_s, 0.6 + 0.5)
        self.assertEqual((waiter_exc.reason, new_exc.reason), ("stopping", "stopping"))
        self.assertEqual(held, 1)                 # still running: slot kept
        self.assertEqual(c.BROWSER_SLOTS.held, 0)
        self.assertTrue(c.is_stopping())

    def test_shutdown_returns_as_soon_as_jobs_finish(self):
        async def go():
            await self.start()
            job = asyncio.ensure_future(c.run_browser_job("short", time.sleep, 0.3))
            await until(lambda: c.running_jobs() == 1)
            t0 = time.monotonic()
            await c.shutdown(5)
            elapsed = time.monotonic() - t0
            await job
            return elapsed

        self.assertLess(run(go()), 1.5)

    def test_shutdown_cancels_queued_futures_and_releases(self):
        """cancel_futures=True: a job submitted but not started is cancelled
        and its slots are released by the done-callback."""
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=2)
            gate = self.gate()
            # Occupy the single executor thread directly, then submit a job that queues.
            c.BROWSER_EXECUTOR._max_workers = 1
            blocker = c.BROWSER_EXECUTOR.submit(gate.job)
            queued = asyncio.ensure_future(c.run_browser_job("queued", lambda: "x"))
            await until(lambda: c.running_jobs() == 1)
            await c.shutdown(0.2)
            with self.assertRaises(asyncio.CancelledError):
                await queued
            gate.open()
            blocker.result(5)

        run(go())
        self.assertEqual(c.BROWSER_SLOTS.held, 0)
        self.assertEqual(c.running_jobs(), 0)


# ---------------------------------------------------------------------------
# Startup: lock dir, lock files, settings, configuration record
# ---------------------------------------------------------------------------

class StartupTests(LockDirCase):
    def test_lock_files_created_empty_and_existing_ones_untouched(self):
        self.lock_dir.mkdir(parents=True)
        existing = self.lock_dir / "browser_slot_0.lock"
        existing.write_bytes(b"keep")           # not a real lock file state; proves no truncation
        stamp = existing.stat().st_mtime_ns

        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=3)

        run(go())
        self.assertEqual(existing.read_bytes(), b"keep")
        self.assertEqual(existing.stat().st_mtime_ns, stamp)
        for pool in [getattr(c, attr) for attr, _n, _f in c.CROSS_PROCESS_POOLS]:
            for path in pool.lock_paths():
                self.assertTrue(path.exists(), path.name)
                if path != existing:
                    self.assertEqual(path.stat().st_size, 0, path.name)
        for i in range(locks.STRIPE_COUNT):
            self.assertEqual((self.lock_dir / f"file_lock_{i}.lock").stat().st_size, 0)
        self.assertEqual((self.lock_dir / "pool_config.lock").stat().st_size, 0)
        self.assertTrue((self.lock_dir / "pool_config.json").exists())

    def test_executors_are_created_by_start_not_import(self):
        code = ("import threading, app.core.concurrency as c; "
                "print(c.BROWSER_EXECUTOR is None, c.API_EXECUTOR is None, c.BROWSER_SLOTS is None, "
                "threading.active_count())")
        out = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(BACKEND)!r}); {code}"],
                             capture_output=True, text=True, timeout=60, cwd=str(BACKEND))
        self.assertEqual(out.stdout.split(), ["True", "True", "True", "1"], out.stderr)

        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=3, SCRAPER_API_MAX_PER_WORKER=5)

        run(go())
        self.assertEqual(c.BROWSER_EXECUTOR._max_workers, 3)
        self.assertEqual(c.API_EXECUTOR._max_workers, 5)
        self.assertEqual(c.BROWSER_EXECUTOR._thread_name_prefix, "browser")
        self.assertEqual(c.API_EXECUTOR._thread_name_prefix, "api")
        self.assertEqual(c.PARKERS_SLOTS.capacity, 1)

    def test_unusable_lock_dir_fails_closed_and_app_still_starts(self):
        self.tmp.mkdir(exist_ok=True)
        blocker = self.tmp / "not_a_dir"
        blocker.write_text("x")
        bad_dir = blocker / "locks"

        async def go():
            with self.assertLogs("app.core.concurrency", level="ERROR") as logs:
                await c.start(environ={}, overrides={"SCRAPER_LOCK_DIR": str(bad_dir),
                                                     "SCRAPER_STATS_LOG_SECONDS": "0"})
            t0 = time.monotonic()
            with self.assertRaises(c.CapacityBusy) as b:
                await c.run_browser_job("b", lambda: "must not run")
            fast = time.monotonic() - t0
            with self.assertRaises(c.CapacityBusy) as p:
                await c.run_api_job("a", lambda: None, provider_pool=c.IDU_API_SLOTS)
            plain_api = await c.run_api_job("a", lambda: "per-worker API still works")
            return logs.output, b.exception, fast, p.exception, plain_api

        output, b, fast, p, plain = run(go())
        self.assertTrue(any("lock directory unusable" in m for m in output))
        self.assertEqual((b.reason, b.kind), ("lock_dir_unusable", "browser"))
        self.assertLess(fast, 2.0)                              # not after the 60 s default wait
        self.assertEqual(c.busy_message(b),
                         "Service busy: capacity control is unavailable on this server. Please retry later.")
        self.assertEqual(p.reason, "lock_dir_unusable")
        self.assertEqual(plain, "per-worker API still works")
        self.assertEqual(sorted(x.name for x in c._all_pools() if not x.usable), sorted(CROSS_POOLS))

    def test_one_unusable_pool_does_not_affect_others(self):
        real = locks.create_lock_file

        def flaky(path):
            if Path(path).name.startswith("parkers_slot_"):
                raise PermissionError(13, "denied")
            return real(path)

        async def go():
            with mock.patch.object(locks, "create_lock_file", side_effect=flaky):
                with self.assertLogs("app.core.concurrency", level="ERROR"):
                    await c.start(environ={}, overrides=self.overrides())
            with self.assertRaises(c.CapacityBusy) as ctx:
                await c.run_browser_job("parkers", lambda: None, extra_pool=c.PARKERS_SLOTS)
            return ctx.exception, await c.run_browser_job("other", lambda: "ok")

        exc, other = run(go())
        self.assertEqual((exc.kind, exc.reason), ("parkers", "lock_dir_unusable"))
        self.assertEqual(other, "ok")

    @unittest.skipUnless(IS_WINDOWS, "Windows mandatory byte-range locks")
    def test_second_process_starts_while_slot_0_is_held(self):
        self.lock_dir.mkdir(parents=True)
        fd = locks.try_lock_path(self.lock_dir / "browser_slot_0.lock")
        self.assertIsNotNone(fd)
        try:
            queue = SPAWN.Queue()
            go = SPAWN.Event()
            go.set()
            proc = SPAWN.Process(target=child.start_and_probe,
                                 args=(str(self.lock_dir), {"SCRAPER_BROWSER_MAX_GLOBAL": "2"}, go, queue))
            proc.start()
            out = queue.get(timeout=90)
            proc.join(30)
        finally:
            locks.unlock_and_close(fd)
        self.assertEqual(out["unusable"], [])
        self.assertEqual((out["browser"], out["api"], out["provider"]), ("ran", "ran", "ran"))
        self.assertEqual((self.lock_dir / "browser_slot_0.lock").stat().st_size, 0)


class SettingsTests(unittest.TestCase):
    def test_defaults(self):
        s = c.load_settings({})
        expected = {
            "SCRAPER_BROWSER_MAX_GLOBAL": 4, "SCRAPER_BROWSER_QUEUE_TIMEOUT": 60, "EIIR_QUEUE_TIMEOUT": 20,
            "SCRAPER_API_MAX_PER_WORKER": 4, "SCRAPER_API_QUEUE_TIMEOUT": 30, "IDU_BROWSER_MAX_GLOBAL": 1,
            "IDU_BROWSER_MAX_PER_WORKER": 1, "IDU_QUEUE_TIMEOUT": 60, "LR_PORTAL_MAX_GLOBAL": 1,
            "PARKERS_MAX_GLOBAL": 1, "MOUSEPRICE_MAX_GLOBAL": 1, "PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT": 10, "IDU_API_MAX_GLOBAL": 8,
            "PROPERTYDATA_MAX_GLOBAL": 8, "LR_BG_MAX_GLOBAL": 8, "IDU_RESULT_RETENTION_SECONDS": 3600,
            "IDU_RESULT_ORPHAN_SECONDS": 1800, "SCRAPER_STATS_LOG_SECONDS": 60,
            "SCRAPER_BROWSER_MAX_WAITING_PER_WORKER": 8, "SCRAPER_API_MAX_WAITING_PER_WORKER": 16,
            "IDU_START_MAX_PENDING_PER_WORKER": 4, "SCRAPER_JOB_WARN_SECONDS": 180,
            "SCRAPER_SHUTDOWN_GRACE_SECONDS": 8,
        }
        self.assertEqual(set(expected), set(c.SETTING_SPECS))
        for env, value in expected.items():
            self.assertEqual(getattr(s, c._FIELD_FOR_ENV[env]), value, env)
        self.assertEqual(s.lock_dir, BACKEND / "output" / "locks")

    def test_every_invalid_value_logs_one_error_and_uses_the_default(self):
        for spec in c.SETTING_SPECS.values():
            bad = ["abc", "-1", str(int(spec.maximum) + 1), "inf", "nan"]
            if not spec.zero_ok:
                bad.append("0")
            if spec.integer:
                bad.append("2.5")
            for raw in bad:
                with self.subTest(var=spec.env, raw=raw):
                    with self.assertLogs("app.core.concurrency", level="ERROR") as logs:
                        s = c.load_settings({spec.env: raw})
                    self.assertEqual(len(logs.records), 1)
                    self.assertIn(spec.env, logs.output[0])
                    self.assertIn(repr(raw), logs.output[0])
                    self.assertIn(f"default {spec.default:g}", logs.output[0])
                    self.assertEqual(getattr(s, c._FIELD_FOR_ENV[spec.env]), spec.default)

    def test_valid_values_are_used(self):
        for spec in c.SETTING_SPECS.values():
            for raw in {str(int(spec.minimum) or 1), str(int(spec.maximum))}:
                if raw == "0" and not spec.zero_ok:
                    continue
                with self.subTest(var=spec.env, raw=raw):
                    s = c.load_settings({spec.env: raw})
                    self.assertEqual(getattr(s, c._FIELD_FOR_ENV[spec.env]), float(raw))

    def test_zero_only_where_documented(self):
        zero_ok = {s.env for s in c.SETTING_SPECS.values() if s.zero_ok}
        self.assertEqual(zero_ok, {"SCRAPER_STATS_LOG_SECONDS", "SCRAPER_BROWSER_MAX_WAITING_PER_WORKER",
                                   "SCRAPER_API_MAX_WAITING_PER_WORKER"})
        s = c.load_settings({e: "0" for e in zero_ok})
        self.assertEqual((s.stats_log_seconds, s.browser_max_waiting_per_worker,
                          s.api_max_waiting_per_worker), (0, 0, 0))

    def test_parkers_is_one_and_only_one(self):
        with self.assertLogs("app.core.concurrency", level="ERROR"):
            self.assertEqual(c.load_settings({"PARKERS_MAX_GLOBAL": "2"}).parkers_max_global, 1)

    def test_nothing_can_be_unlimited(self):
        for spec in c.SETTING_SPECS.values():
            self.assertTrue(spec.maximum < float("inf"))
            self.assertGreater(spec.default, 0 if not spec.zero_ok else -1)
            self.assertLessEqual(spec.default, spec.maximum)
            self.assertGreaterEqual(spec.default, spec.minimum)

    def test_env_example_documents_every_setting(self):
        import re
        text = (BACKEND / ".env.example").read_text(encoding="utf-8")
        for spec in c.SETTING_SPECS.values():
            with self.subTest(var=spec.env):
                m = re.search(rf"^# {spec.env}=(\S+)\s+#\s*>?(\d+)\.\.(\d+)", text, re.M)
                self.assertIsNotNone(m)
                self.assertEqual(float(m.group(1)), spec.default)
                self.assertEqual(float(m.group(3)), spec.maximum)
        self.assertIn("# SCRAPER_LOCK_DIR=output/locks", text)

    def test_decimal_timeouts_accepted(self):
        s = c.load_settings({"SCRAPER_BROWSER_QUEUE_TIMEOUT": "7.5"})
        self.assertEqual(s.browser_queue_timeout, 7.5)

    def test_rejected_value_is_shortened_and_has_no_raw_newline(self):
        with self.assertLogs("app.core.concurrency", level="ERROR") as logs:
            c.load_settings({"SCRAPER_BROWSER_MAX_GLOBAL": "x\n" * 100})
        self.assertNotIn("\n", logs.records[0].getMessage())
        self.assertLess(len(logs.records[0].getMessage()), 300)

    def test_lock_dir_resolution(self):
        self.assertEqual(c.resolve_lock_dir("rel/locks"), BACKEND / "rel" / "locks")
        absolute = Path(tempfile.gettempdir()) / "abs_locks"
        self.assertEqual(c.resolve_lock_dir(str(absolute)), absolute)
        self.assertEqual(c.resolve_lock_dir("  "), BACKEND / "output" / "locks")

    def test_start_with_bad_settings_still_starts(self):
        tmp = Path(tempfile.mkdtemp(prefix="conc_set_"))
        try:
            async def go():
                with self.assertLogs("app.core.concurrency", level="ERROR") as logs:
                    await c.start(environ={"SCRAPER_BROWSER_MAX_GLOBAL": "-3", "SCRAPER_API_MAX_PER_WORKER": "lots",
                                           "SCRAPER_STATS_LOG_SECONDS": "0", "SCRAPER_LOCK_DIR": str(tmp)})
                out = await c.run_browser_job("b", lambda: "ok")
                await c.shutdown(1)
                return logs.output, out

            output, out = run(go())
            self.assertEqual(out, "ok")
            self.assertEqual(c.BROWSER_SLOTS.capacity, 4)
            self.assertEqual(c.API_PERMITS.capacity, 4)
            self.assertEqual(sum("Configuration error" in m for m in output), 2)
        finally:
            c._remove_stop_hook()
            shutil.rmtree(tmp, ignore_errors=True)


class ConfigurationRecordTests(LockDirCase):
    LINUX_KEY = {"master_pid": 7, "master_start": 1000, "boot_id": "boot-a"}

    def record(self):
        return json.loads((self.lock_dir / "pool_config.json").read_text(encoding="utf-8"))

    def test_record_contents(self):
        async def go():
            with mock.patch.object(c, "generation_key", return_value=self.LINUX_KEY):
                await self.start(SCRAPER_BROWSER_MAX_GLOBAL=3)

        run(go())
        rec = self.record()
        self.assertEqual(rec["generation"], self.LINUX_KEY)
        self.assertEqual(rec["pools"], {"browser": 3, "lr_portal": 1, "idu_browser": 1, "parkers": 1, "mouseprice": 1,
                                        "idu_api": 8, "propertydata": 8, "lr_bg": 8})
        self.assertEqual(rec["lock_dir"], str(self.lock_dir))
        self.assertEqual(rec["per_worker"]["api_max_per_worker"], 4)

    def test_same_generation_mismatch_refuses_only_that_pool(self):
        async def go():
            with mock.patch.object(c, "generation_key", return_value=self.LINUX_KEY):
                await self.start(SCRAPER_BROWSER_MAX_GLOBAL=3)
                with self.assertLogs("app.core.concurrency", level="WARNING") as logs:
                    await c.start(environ={}, overrides=self.overrides(SCRAPER_BROWSER_MAX_GLOBAL=2,
                                                                       SCRAPER_API_MAX_PER_WORKER=3))
            with self.assertRaises(c.CapacityBusy) as ctx:
                await c.run_browser_job("b", lambda: None)
            api = await c.run_api_job("a", lambda: "api ok", provider_pool=c.PROPERTYDATA_SLOTS)
            lr = c.LR_PORTAL_SLOTS.usable
            return logs.output, ctx.exception, api, lr

        output, exc, api, lr_usable = run(go())
        self.assertEqual(exc.reason, "lock_dir_unusable")
        self.assertEqual(api, "api ok")
        self.assertTrue(lr_usable)
        errors = [m for m in output if m.startswith("ERROR") and "Configuration mismatch" in m]
        self.assertEqual(len(errors), 1)
        self.assertIn("pool browser", errors[0])
        self.assertIn("this worker has 2", errors[0])
        self.assertIn("record has 3", errors[0])
        self.assertTrue(any(m.startswith("WARNING") and "api_max_per_worker" in m for m in output))
        self.assertEqual(self.record()["pools"]["browser"], 3)     # never rewritten by the mismatch

    def test_old_generation_is_replaced_not_compared(self):
        """Redeploy: same master PID, new start time (or new boot id)."""
        for old in ({**self.LINUX_KEY, "master_start": 999}, {**self.LINUX_KEY, "boot_id": "boot-b"}):
            with self.subTest(old=old):
                self.lock_dir.mkdir(parents=True, exist_ok=True)
                (self.lock_dir / "pool_config.json").write_text(json.dumps(
                    {"version": 1, "generation": old, "pools": {"browser": 9}}), encoding="utf-8")

                async def go():
                    with mock.patch.object(c, "generation_key", return_value=self.LINUX_KEY):
                        await self.start(SCRAPER_BROWSER_MAX_GLOBAL=2)

                run(go())
                self.assertTrue(c.BROWSER_SLOTS.usable)
                self.assertEqual(self.record()["pools"]["browser"], 2)
                self.assertEqual(self.record()["generation"], self.LINUX_KEY)

    def test_unparsable_or_keyless_record_is_replaced(self):
        for content in ("{not json", json.dumps({"pools": {"browser": 9}}), "[]"):
            with self.subTest(content=content[:12]):
                self.lock_dir.mkdir(parents=True, exist_ok=True)
                (self.lock_dir / "pool_config.json").write_text(content, encoding="utf-8")

                async def go():
                    with mock.patch.object(c, "generation_key", return_value=self.LINUX_KEY):
                        await self.start()

                run(go())
                self.assertTrue(all(p.usable for p in c._all_pools()))
                self.assertEqual(self.record()["generation"], self.LINUX_KEY)

    def test_unknown_generation_on_windows_overwrites(self):
        async def go():
            with mock.patch.object(c, "generation_key", return_value=None):
                await self.start(SCRAPER_BROWSER_MAX_GLOBAL=3)
                await self.start(SCRAPER_BROWSER_MAX_GLOBAL=2)

        run(go())
        self.assertTrue(c.BROWSER_SLOTS.usable)
        self.assertEqual(self.record()["pools"]["browser"], 2)

    def test_failing_replace_leaves_no_partial_record_and_fails_closed(self):
        from scrapers.common import atomic

        async def go():
            with mock.patch.object(atomic.os, "replace", side_effect=OSError("disk")), \
                    mock.patch.object(c, "generation_key", return_value=self.LINUX_KEY):
                with self.assertLogs("app.core.concurrency", level="ERROR") as logs:
                    await c.start(environ={}, overrides=self.overrides())
            return logs.output, await c.run_api_job("a", lambda: "plain api ok")

        output, plain = run(go())
        self.assertFalse((self.lock_dir / "pool_config.json").exists())
        self.assertEqual([n for n in os.listdir(self.lock_dir) if n.endswith(".tmp")], [])
        self.assertTrue(any("configuration record not writable" in m for m in output))
        self.assertEqual(sorted(p.name for p in c._all_pools() if not p.usable), sorted(CROSS_POOLS))
        self.assertEqual(plain, "plain api ok")

    def test_record_lock_timeout_fails_closed(self):
        self.lock_dir.mkdir(parents=True)
        fd = locks.try_lock_path(self.lock_dir / "pool_config.lock")
        try:
            async def go():
                with mock.patch.object(c, "RECORD_LOCK_TIMEOUT_S", 0.3):
                    with self.assertLogs("app.core.concurrency", level="ERROR") as logs:
                        t0 = time.monotonic()
                        await c.start(environ={}, overrides=self.overrides())
                        elapsed = time.monotonic() - t0
                with self.assertRaises(c.CapacityBusy):
                    await c.run_browser_job("b", lambda: None)
                return logs.output, elapsed, await c.run_api_job("a", lambda: "plain api ok")

            output, elapsed, plain = run(go())
        finally:
            locks.unlock_and_close(fd)
        self.assertLess(elapsed, 2.0)
        self.assertTrue(any("not acquired within 0.3s" in m for m in output))
        self.assertEqual(sorted(p.name for p in c._all_pools() if not p.usable), sorted(CROSS_POOLS))
        self.assertEqual(plain, "plain api ok")

    def test_record_lock_wait_does_not_block_the_loop(self):
        self.lock_dir.mkdir(parents=True)
        fd = locks.try_lock_path(self.lock_dir / "pool_config.lock")
        threading.Timer(0.4, locks.unlock_and_close, args=(fd,)).start()
        ticks = []

        async def ticker():
            while True:
                ticks.append(time.monotonic())
                await asyncio.sleep(0.02)

        async def go():
            t = asyncio.ensure_future(ticker())
            await self.start()
            t.cancel()

        run(go())
        self.assertTrue(all(p.usable for p in c._all_pools()))
        self.assertGreater(len(ticks), 10)

    def test_linux_proc_unreadable_fails_closed(self):
        def unreadable(path):
            raise PermissionError(13, "denied")

        real_key = c.generation_key

        async def go():
            # The Linux branch with an unreadable /proc (no global sys.platform patch).
            with mock.patch.object(c, "generation_key",
                                   lambda: real_key(platform="linux", read_text=unreadable)):
                with self.assertLogs("app.core.concurrency", level="ERROR") as logs:
                    await c.start(environ={}, overrides=self.overrides())
            return logs.output

        output = run(go())
        self.assertTrue(any("generation key unavailable on Linux" in m for m in output))
        self.assertEqual(sorted(p.name for p in c._all_pools() if not p.usable), sorted(CROSS_POOLS))
        self.assertFalse((self.lock_dir / "pool_config.json").exists())

    def test_two_processes_same_settings_one_record_both_work(self):
        results = self._two_processes({}, {})
        self.assertEqual([r["unusable"] for r in results], [[], []])
        for r in results:
            self.assertEqual((r["browser"], r["api"], r["provider"]), ("ran", "ran", "ran"))
        self.assertEqual(self.record()["pools"]["browser"], 4)
        self.assertEqual([n for n in os.listdir(self.lock_dir) if n.startswith("pool_config")],
                         ["pool_config.json", "pool_config.lock"])
        self.assertEqual([n for n in os.listdir(self.lock_dir) if n.endswith(".tmp")], [])

    def test_two_processes_different_browser_max_one_refuses_browser_only(self):
        results = self._two_processes({"SCRAPER_BROWSER_MAX_GLOBAL": "2"}, {"SCRAPER_BROWSER_MAX_GLOBAL": "3"})
        recorded = self.record()["pools"]["browser"]
        self.assertIn(recorded, (2, 3))
        refusing = [r for r in results if r["unusable"]]
        working = [r for r in results if not r["unusable"]]
        self.assertEqual(len(refusing), 1)
        self.assertEqual(len(working), 1)
        self.assertEqual(refusing[0]["unusable"], ["browser"])
        self.assertEqual(refusing[0]["browser"], "busy:lock_dir_unusable:browser")
        self.assertEqual((refusing[0]["api"], refusing[0]["provider"]), ("ran", "ran"))
        self.assertEqual((working[0]["browser"], working[0]["api"], working[0]["provider"]), ("ran", "ran", "ran"))

    def _two_processes(self, first: dict, second: dict) -> list[dict]:
        self.lock_dir.mkdir(parents=True)
        queue, go = SPAWN.Queue(), SPAWN.Event()
        procs = [SPAWN.Process(target=child.start_and_probe, args=(str(self.lock_dir), o, go, queue))
                 for o in (first, second)]
        for proc in procs:
            proc.start()
        time.sleep(0.5)
        go.set()
        try:
            return [queue.get(timeout=120) for _ in procs]
        finally:
            for proc in procs:
                proc.join(30)
                if proc.is_alive():
                    proc.kill()


class GenerationKeyTests(unittest.TestCase):
    STAT = "1234 (uvi corn) (x)) S 1 1234 1234 0 -1 4194560 100 0 0 0 5 6 0 0 20 0 3 0 987654 1000 200"

    def test_proc_stat_parsed_after_the_last_paren(self):
        self.assertEqual(c.parse_proc_stat_starttime(self.STAT), 987654)
        self.assertEqual(c.parse_proc_stat_starttime("9 (a) S " + " ".join(str(i) for i in range(4, 30))), 22)

    def test_linux_triple_with_fake_proc(self):
        files = {"/proc/1234/stat": self.STAT, "/proc/sys/kernel/random/boot_id": "abc-boot\n"}
        key = c.generation_key(platform="linux", ppid=1234, read_text=files.__getitem__)
        self.assertEqual(key, {"master_pid": 1234, "master_start": 987654, "boot_id": "abc-boot"})

    def test_same_pid_new_start_or_boot_gives_a_new_key(self):
        base = {"/proc/1234/stat": self.STAT, "/proc/sys/kernel/random/boot_id": "boot-1"}
        restarted = dict(base, **{"/proc/1234/stat": self.STAT.replace("987654", "987999")})
        rebooted = dict(base, **{"/proc/sys/kernel/random/boot_id": "boot-2"})
        keys = [c.generation_key(platform="linux", ppid=1234, read_text=f.__getitem__)
                for f in (base, restarted, rebooted)]
        self.assertEqual(len({json.dumps(k, sort_keys=True) for k in keys}), 3)

    def test_linux_unreadable_proc_raises(self):
        def missing(path):
            raise FileNotFoundError(path)

        with self.assertRaises(c.GenerationKeyError):
            c.generation_key(platform="linux", ppid=1, read_text=missing)
        with self.assertRaises(c.GenerationKeyError):
            c.generation_key(platform="linux", ppid=1, read_text={"/proc/1/stat": "garbage"}.__getitem__)
        files = {"/proc/1/stat": self.STAT, "/proc/sys/kernel/random/boot_id": "  \n"}
        with self.assertRaises(c.GenerationKeyError):
            c.generation_key(platform="linux", ppid=1, read_text=files.__getitem__)

    def test_unknown_platform_or_unreadable_windows_key_is_none_with_warning(self):
        with self.assertLogs("app.core.concurrency", level="WARNING"):
            self.assertIsNone(c.generation_key(platform="darwin", ppid=1))
        with mock.patch.object(c, "windows_process_creation_time", side_effect=c.GenerationKeyError("x")):
            with self.assertLogs("app.core.concurrency", level="WARNING"):
                self.assertIsNone(c.generation_key(platform="win32", ppid=1))

    def test_spawned_children_of_one_parent_agree_and_a_new_parent_differs(self):
        queue = SPAWN.Queue()
        procs = [SPAWN.Process(target=child.generation_key, args=(queue,)) for _ in range(2)]
        procs.append(SPAWN.Process(target=child.generation_key_of_grandchild, args=(queue,)))
        for proc in procs:
            proc.start()
        try:
            got = [queue.get(timeout=120) for _ in procs]
        finally:
            for proc in procs:
                proc.join(60)
        siblings = [g for g in got if "parent_pid" not in g]
        nested = [g for g in got if "parent_pid" in g][0]
        self.assertEqual(len(siblings), 2)
        self.assertIsNotNone(siblings[0])
        self.assertEqual(siblings[0], siblings[1])
        self.assertEqual(siblings[0]["master_pid"], os.getpid())
        self.assertNotEqual(nested["key"], siblings[0])
        self.assertEqual(nested["key"]["master_pid"], nested["parent_pid"])

    @unittest.skipUnless(IS_LINUX, "real /proc - pending Linux verification")
    def test_real_linux_key(self):  # pragma: no cover - Linux only
        key = c.generation_key()
        self.assertEqual(key["master_pid"], os.getppid())
        self.assertTrue(key["boot_id"])


class StripeTests(unittest.TestCase):
    def test_stripe_is_crc32_of_the_absolute_path(self):
        for path in ("a.json", "/x/y/z.json", "C:/data/result.json", "ünïcode.json"):
            expected = zlib.crc32(os.fsencode(os.path.abspath(path))) % 16
            self.assertEqual(locks.stripe_index(path), expected)

    def test_recorded_fixed_index(self):
        # Recorded values: guard against a switch to the salted hash().
        # crc32(b"C:\\x\\y.json") = 0x4cc55042 -> 2; crc32(b"/app/output/x.json")
        # = 0x2f6b03b0 -> 0 (the Linux value was 15, a recording error; corrected
        # in the Linux verification, 2026-12-25).
        if IS_WINDOWS:
            self.assertEqual(zlib.crc32(b"C:\\x\\y.json") % 16, 2)
            self.assertEqual(locks.stripe_index(r"C:\x\y.json"), 2)
        else:
            self.assertEqual(zlib.crc32(b"/app/output/x.json") % 16, 0)
            self.assertEqual(locks.stripe_index("/app/output/x.json"), 0)

    def test_stripe_lock_path(self):
        p = locks.stripe_lock_path("/locks", "target.json")
        self.assertRegex(p.name, r"^file_lock_\d{1,2}\.lock$")

    def test_spawned_processes_compute_the_same_stripe(self):
        target = os.path.join(tempfile.gettempdir(), "stage5_stripe_target.json")
        queue = SPAWN.Queue()
        procs = [SPAWN.Process(target=child.stripe, args=(target, queue)) for _ in range(2)]
        for proc in procs:
            proc.start()
        got = [queue.get(timeout=120) for _ in procs]
        for proc in procs:
            proc.join(30)
        self.assertEqual(got, [locks.stripe_index(target)] * 2)

    def test_path_lock_excludes_threads_and_times_out(self):
        lock_dir = Path(tempfile.mkdtemp(prefix="stripe_"))
        try:
            target = lock_dir / "t.json"
            inside = []
            with locks.path_lock(lock_dir, target):
                def other():
                    try:
                        with locks.path_lock(lock_dir, target, timeout_s=0.2):
                            inside.append("entered")
                    except TimeoutError:
                        inside.append("timeout")
                t = threading.Thread(target=other)
                t.start()
                t.join()
            self.assertEqual(inside, ["timeout"])
            with locks.path_lock(lock_dir, target, timeout_s=0.2):
                pass
            self.assertEqual(locks.stripe_lock_path(lock_dir, target).stat().st_size, 0)
        finally:
            shutil.rmtree(lock_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Stop-signal hook (H1)
# ---------------------------------------------------------------------------

class FakeServer:
    """Mimics Uvicorn: the handler is the bound method ``handle_exit``."""

    def __init__(self):
        self.calls = []
        self.result = "uvicorn-result"
        self.error = None

    def handle_exit(self, sig, frame):
        self.calls.append((sig, frame))
        if self.error is not None:
            raise self.error
        return self.result


class StopHookTests(LockDirCase):
    def setUp(self):
        super().setUp()
        self.saved = {sig: signal.getsignal(sig) for sig in c._hook_signals()}

    def tearDown(self):
        try:
            for sig, handler in self.saved.items():
                if handler is not None:
                    signal.signal(sig, handler)
        finally:
            super().tearDown()

    def install_fake(self):
        server = FakeServer()
        for sig in c._hook_signals():
            signal.signal(sig, server.handle_exit)
        return server

    def test_wrapper_calls_previous_handler_once_and_sets_stopping(self):
        server = self.install_fake()
        run(self.start())
        frame = object()
        for sig in c._hook_signals():
            with self.subTest(sig=sig):
                c._state.stopping = False
                server.calls.clear()
                wrapper = signal.getsignal(sig)
                self.assertTrue(getattr(wrapper, "_scraper_stop_hook", False))
                self.assertEqual(wrapper.__wrapped__, server.handle_exit)
                self.assertEqual(wrapper(sig, frame), "uvicorn-result")
                self.assertEqual(server.calls, [(sig, frame)])
                self.assertTrue(c.is_stopping())
        err = KeyError("from uvicorn")
        server.error = err
        with self.assertRaises(KeyError) as ctx:
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
        self.assertIs(ctx.exception, err)

    def test_request_stop_only_sets_a_flag(self):
        with mock.patch.object(c.logger, "info") as info, mock.patch.object(c.logger, "warning") as warn:
            c._state.stopping = False
            c.request_stop()
            c.request_stop()
        self.assertTrue(c.is_stopping())
        info.assert_not_called()
        warn.assert_not_called()

    def test_not_installed_over_other_handlers(self):
        def handle_exit(sig, frame):   # right name, but not a bound method
            return None

        class Other:
            def on_signal(self, sig, frame):
                return None

        cases = {"SIG_DFL": signal.SIG_DFL, "SIG_IGN": signal.SIG_IGN, "None": None,
                 "plain function": handle_exit, "other method": Other().on_signal}
        for label, handler in cases.items():
            with self.subTest(handler=label):
                with mock.patch.object(c.signal, "getsignal", return_value=handler), \
                        mock.patch.object(c.signal, "signal") as set_signal:
                    with self.assertLogs("app.core.concurrency", level="WARNING") as logs:
                        c._install_stop_hook()
                set_signal.assert_not_called()
                warnings = [m for m in logs.output if "stop-signal hook not installed" in m]
                self.assertEqual(len(warnings), len(c._hook_signals()))
                self.assertEqual(c._state.hooks, {})

    def test_not_installed_off_the_main_thread(self):
        server = FakeServer()
        out = {}

        def in_thread():
            with mock.patch.object(c.signal, "signal") as set_signal:
                with mock.patch.object(c.signal, "getsignal", return_value=server.handle_exit):
                    with self.assertLogs("app.core.concurrency", level="WARNING") as logs:
                        asyncio.run(c.start(environ={}, overrides=self.overrides()))
                out["called"] = set_signal.called
                out["logs"] = logs.output

        t = threading.Thread(target=in_thread)
        t.start()
        t.join(30)
        self.assertFalse(out["called"])
        self.assertTrue(any("not on the main thread" in m for m in out["logs"]))

    def test_second_start_does_not_double_wrap_and_shutdown_restores(self):
        server = self.install_fake()
        run(self.start())
        first = signal.getsignal(signal.SIGTERM)
        run(self.start())
        self.assertIs(signal.getsignal(signal.SIGTERM), first)
        first(signal.SIGTERM, None)
        self.assertEqual(len(server.calls), 1)    # one wrapper, one call

        async def stop():
            await c.shutdown(0.1)

        run(stop())
        for sig in c._hook_signals():
            self.assertEqual(signal.getsignal(sig), server.handle_exit)

    def test_shutdown_leaves_a_replaced_handler_alone(self):
        self.install_fake()
        run(self.start())

        def someone_else(sig, frame):
            return None

        signal.signal(signal.SIGTERM, someone_else)

        async def stop():
            await c.shutdown(0.1)

        run(stop())
        self.assertIs(signal.getsignal(signal.SIGTERM), someone_else)

    def test_signal_releases_three_waiters_within_one_second(self):
        server = self.install_fake()

        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1)
            gate = self.gate()
            holder = asyncio.ensure_future(c.run_browser_job("hold", gate.job))
            await until(lambda: gate.started.is_set())
            waiters = [asyncio.ensure_future(c.run_browser_job("w", lambda: None, queue_timeout_s=30))
                       for _ in range(3)]
            await until(lambda: c._state.rooms["browser"].count == 3)
            t0 = time.monotonic()
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)   # what Uvicorn's signal would do
            results = await asyncio.gather(*waiters, return_exceptions=True)
            elapsed = time.monotonic() - t0
            room = c._state.rooms["browser"].count
            gate.open()
            await holder
            return results, elapsed, room

        results, elapsed, room = run(go())
        self.assertEqual([r.reason for r in results], ["stopping"] * 3)
        self.assertLess(elapsed, 1.0)
        self.assertEqual(room, 0)
        self.assertEqual(c.BROWSER_SLOTS.waiting, 0)
        self.assertEqual(server.calls, [(signal.SIGTERM, None)])

    def test_slot_taken_as_stopping_is_seen_is_given_back(self):
        """A slot acquired in the iteration that sees ``stopping`` is released."""
        self.lock_dir.mkdir(parents=True)
        pool = c.FileSlotPool("browser", 1, self.lock_dir)
        real = pool.try_acquire

        def take_then_stop():
            slot = real()
            c.request_stop()
            return slot

        pool.try_acquire = take_then_stop
        c._state.stopping = False
        with self.assertRaises(c.CapacityBusy) as ctx:
            run(pool.acquire(5))
        self.assertEqual(ctx.exception.reason, "stopping")
        self.assertEqual(pool.held, 0)
        c._state.stopping = False


# ---------------------------------------------------------------------------
# Logs: job lines, warning, stats line
# ---------------------------------------------------------------------------

class LoggingTests(LockDirCase):
    SENTINEL = "SW1A 1AA JOHN SMITH AB123456C"

    def test_job_lines_match_the_stage4_format_and_parse(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1, SCRAPER_BROWSER_MAX_WAITING_PER_WORKER=0)
            with self.assertLogs("app.job_timing", level="INFO") as logs:
                await c.run_browser_job("eiir", lambda q: {"ok": q}, self.SENTINEL)
                await c.run_api_job("idu_api", lambda q: {"error": "nope"}, self.SENTINEL)
                with self.assertRaises(ValueError):
                    await c.run_api_job("lr_bg", lambda: (_ for _ in ()).throw(ValueError(self.SENTINEL)))
                gate = self.gate()
                holder = asyncio.ensure_future(c.run_browser_job("hold", gate.job))
                await until(lambda: gate.started.is_set())
                with self.assertRaises(c.CapacityBusy):
                    await c.run_browser_job("busy_job", lambda: None)
                gate.open()
                await holder
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1)
            with self.assertLogs("app.job_timing", level="INFO") as logs2:
                gate2 = self.gate()
                holder2 = asyncio.ensure_future(c.run_browser_job("hold", gate2.job))
                await until(lambda: gate2.started.is_set())
                with self.assertRaises(c.CapacityBusy):
                    await c.run_browser_job("slow_queue", lambda: None, queue_timeout_s=0.3)
                gate2.open()
                await holder2
            return logs.output + logs2.output

        output = run(go())
        records, messages = [], []
        for line in output:
            self.assertNotIn(self.SENTINEL, line)
            self.assertNotIn("SW1A", line)
            message = line.split(":", 2)[2]
            messages.append(message)
            rec = job_stats.parse_line(message)
            self.assertIsInstance(rec, dict, message)
            records.append(rec)
        by_job = {}
        for rec in records:
            self.assertEqual(rec["type"], "job")
            by_job.setdefault(rec["group"].split(" ", 1)[1], []).append(rec)
        self.assertEqual(by_job["eiir"][0]["outcome"], "ok")
        self.assertEqual(by_job["eiir"][0]["kind"], "browser")
        self.assertEqual(by_job["idu_api"][0]["outcome"], "error")
        self.assertEqual(by_job["idu_api"][0]["kind"], "api")
        self.assertEqual(by_job["lr_bg"][0]["outcome"], "error")
        self.assertEqual(by_job["busy_job"][0]["outcome"], "busy")
        self.assertEqual(by_job["slow_queue"][0]["outcome"], "timeout")
        self.assertNotIn("run_ms", by_job["busy_job"][0]["metrics"])
        self.assertIn("queue_wait_ms", by_job["slow_queue"][0]["metrics"])
        full = [m for m in output if "job=eiir" in m][0].split(":", 2)[2]
        self.assertRegex(full, r"^job=eiir kind=browser queue_wait_ms=\d+ run_ms=\d+ total_ms=\d+ "
                               r"outcome=ok slot=0$")
        summary = job_stats.summarise(messages)
        self.assertEqual(summary["malformed"], 0)
        self.assertIn("job eiir", job_stats.format_report(summary))

    def test_arrival_is_counted_in_total(self):
        async def go():
            await self.start()
            with self.assertLogs("app.job_timing", level="INFO") as logs:
                await c.run_browser_job("j", lambda: None, arrival=time.monotonic() - 2.0)
            return logs.output[0]

        line = run(go())
        total = int(line.split("total_ms=")[1].split()[0])
        self.assertGreaterEqual(total, 2000)

    def test_long_job_warning_once_without_killing(self):
        async def go():
            await self.start(SCRAPER_JOB_WARN_SECONDS=1)
            with self.assertLogs("app.core.concurrency", level="WARNING") as logs:
                out = await c.run_browser_job("slowjob", time.sleep, 1.4)
                await asyncio.sleep(0.1)
            return out, logs.output

        out, output = run(go())
        self.assertIsNone(out)                         # completed normally
        warnings = [m for m in output if "slowjob" in m]
        self.assertEqual(len(warnings), 1)
        self.assertRegex(warnings[0], r"more than 1s \(slot \d\); it keeps its slot")

    def test_stats_line_interval_content_and_shutdown(self):
        async def go():
            with self.assertLogs("app.core.concurrency", level="INFO") as logs:
                await c.start(environ={}, overrides=self.overrides(SCRAPER_STATS_LOG_SECONDS=1))
                task = c._state.stats_task
                await c.run_browser_job("j", lambda q: None, self.SENTINEL)
                await asyncio.sleep(1.3)
                await c.shutdown(0.5)
            return logs.output, task

        output, task = run(go())
        lines = [m for m in output if "concurrency stats" in m]
        self.assertGreaterEqual(len(lines), 1)
        for pool in CROSS_POOLS + ("api",):
            self.assertIn(f"pool_{pool}=", lines[0])
        self.assertIn("browser_running=0", lines[0])
        self.assertNotIn(" job=", lines[0])                       # not read as a job line
        self.assertIsNone(job_stats.parse_line(lines[0].split(":", 2)[2]))
        self.assertTrue(all(self.SENTINEL not in m for m in output))
        self.assertTrue(task.done())
        self.assertIsNone(c._state.stats_task)
        if IS_WINDOWS:
            self.assertNotIn("chromium=", lines[0])

    def test_stats_disabled_at_zero(self):
        run(self.start(SCRAPER_STATS_LOG_SECONDS=0))
        self.assertIsNone(c._state.stats_task)

    def test_stats_dict(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=2)
            gate = self.gate()
            job = asyncio.ensure_future(c.run_browser_job("j", gate.job))
            await until(lambda: gate.started.is_set())
            snap = c.stats()
            gate.open()
            await job
            return snap

        snap = run(go())
        self.assertEqual(snap["jobs"]["browser"]["running"], 1)
        self.assertEqual(snap["pools"]["browser"], {"capacity": 2, "held": 1, "waiting": 0, "usable": True})
        self.assertFalse(snap["stopping"])
        self.assertEqual(json.loads(json.dumps(snap)), snap)

    def test_chromium_count_reads_proc_comm(self):
        proc = self.tmp / "proc"
        for pid, comm in ((10, "chrome"), (11, "headless_shell"), (12, "python3"), (13, "chromium-browse")):
            (proc / str(pid)).mkdir(parents=True)
            (proc / str(pid) / "comm").write_text(comm + "\n")
        (proc / "self").mkdir()
        self.assertEqual(c.count_chromium_processes(str(proc), platform="linux"), 3)
        self.assertIsNone(c.count_chromium_processes(str(proc), platform="win32"))


class FailClosedTests(LockDirCase):
    """Approved decision (2026-12-24): if capacity control is unavailable, fail
    closed. No job runs uncapped; the caller gets the agreed busy exception
    (Stage 6 turns it into the route's existing error shape, HTTP 200); the
    failure is logged without request data."""

    SENTINEL = "SW1A 1AA JANE DOE QQ123456C"
    N = 10

    async def _burst(self, runner):
        """N concurrent requests; returns (exceptions, results, elapsed)."""
        t0 = time.monotonic()
        out = await asyncio.gather(*[runner() for _ in range(self.N)], return_exceptions=True)
        return out, time.monotonic() - t0

    def _check_refused(self, out, elapsed, calls, output, reasons=("lock_dir_unusable",), max_s=2.0):
        self.assertEqual(calls, [], "a job ran although capacity control was unavailable")
        self.assertTrue(all(isinstance(e, c.CapacityBusy) for e in out), out)
        self.assertLessEqual({e.reason for e in out}, set(reasons))
        self.assertLess(elapsed, max_s)
        for line in output:
            self.assertNotIn(self.SENTINEL, line)
            self.assertNotIn("SW1A", line)

    def test_every_startup_failure_refuses_every_job_without_running_it(self):
        # Each cause sets itself up on ``stack``, which is closed at the end of
        # its own subtest (patches undone, held lock released).
        def lock_dir_is_a_file(stack):
            self.tmp.mkdir(exist_ok=True)
            (self.tmp / "file").write_text("x")
            return {"SCRAPER_LOCK_DIR": str(self.tmp / "file" / "locks")}, {}

        def record_lock_held(stack):
            self.lock_dir.mkdir(parents=True, exist_ok=True)
            fd = locks.try_lock_path(self.lock_dir / "pool_config.lock")
            self.assertIsNotNone(fd)
            stack.callback(locks.unlock_and_close, fd)
            return {}, {"RECORD_LOCK_TIMEOUT_S": 0.2}

        def record_not_writable(stack):
            from scrapers.common import atomic
            stack.enter_context(mock.patch.object(atomic.os, "replace", side_effect=OSError("disk")))
            return {}, {}

        def proc_unreadable(stack):
            real = c.generation_key

            def unreadable(path):
                raise PermissionError(13, "denied")
            return {}, {"generation_key": lambda: real(platform="linux", read_text=unreadable)}

        def lock_files_unusable(stack):
            real = locks.create_lock_file

            def flaky(path):
                if "_slot_" in Path(path).name:
                    raise PermissionError(13, "denied")
                return real(path)
            stack.enter_context(mock.patch.object(locks, "create_lock_file", side_effect=flaky))
            return {}, {}

        causes = {"lock dir unusable": lock_dir_is_a_file, "record lock timeout": record_lock_held,
                  "record not writable": record_not_writable, "/proc unreadable (Linux branch)": proc_unreadable,
                  "lock files unusable": lock_files_unusable}
        for label, make in causes.items():
            with self.subTest(cause=label), contextlib.ExitStack() as cause_stack:
                env, patches = make(cause_stack)
                calls = []

                def job(q):
                    calls.append(q)
                    return "ran"

                async def go():
                    with contextlib.ExitStack() as stack:
                        for name, value in patches.items():
                            stack.enter_context(mock.patch.object(c, name, value))
                        with self.assertLogs("app.core.concurrency", level="INFO") as logs:
                            await c.start(environ={}, overrides={**self.overrides(), **env})
                            browser = await self._burst(
                                lambda: c.run_browser_job("b", job, self.SENTINEL, queue_timeout_s=30))
                            provider = await self._burst(
                                lambda: c.run_api_job("a", job, self.SENTINEL, queue_timeout_s=30,
                                                      provider_pool=c.IDU_API_SLOTS))
                            limiter = await self._burst(
                                lambda: c.run_browser_job("lr", job, self.SENTINEL, queue_timeout_s=30,
                                                          extra_pool=c.LR_PORTAL_SLOTS))
                    return browser, provider, limiter, logs.output

                browser, provider, limiter, output = run(go())
                for out, elapsed in (browser, provider, limiter):
                    self._check_refused(out, elapsed, calls, output)
                self.assertEqual(c.busy_message(browser[0][0]),
                                 "Service busy: capacity control is unavailable on this server. Please retry later.")
                self.assertTrue(any(line.startswith("ERROR") for line in output))
                c._shutdown_executors()

    def test_per_worker_api_permits_keep_working_when_file_locks_fail(self):
        """Only pools that need file locks refuse; the per-worker API permit
        pool is in-process and still bounds API jobs."""
        self.tmp.mkdir(exist_ok=True)
        (self.tmp / "file").write_text("x")
        lock = threading.Lock()
        state = {"now": 0, "peak": 0}

        def job():
            with lock:
                state["now"] += 1
                state["peak"] = max(state["peak"], state["now"])
            time.sleep(0.05)
            with lock:
                state["now"] -= 1

        async def go():
            with self.assertLogs("app.core.concurrency", level="ERROR"):
                await c.start(environ={}, overrides=self.overrides(
                    SCRAPER_LOCK_DIR=str(self.tmp / "file" / "locks"), SCRAPER_API_MAX_PER_WORKER=2))
            await asyncio.gather(*[c.run_api_job("a", job, queue_timeout_s=30) for _ in range(8)])

        run(go())
        self.assertEqual(state["peak"], 2)       # bounded, never unlimited

    def test_lock_dir_lost_after_startup_fails_closed(self):
        """The lock directory disappears while the worker runs: jobs never run
        uncapped; they wait and get the busy timeout; it recovers by itself
        when the directory is back."""
        calls = []

        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=2)
            shutil.rmtree(self.lock_dir)
            with self.assertLogs("app.core.concurrency", level="WARNING") as logs:
                out = await self._burst(lambda: c.run_browser_job(
                    "b", lambda q: calls.append(q), self.SENTINEL, queue_timeout_s=0.5))
            self.lock_dir.mkdir(parents=True)
            recovered = await c.run_browser_job("b", lambda: "ran again")
            return out, logs.output, recovered

        (out, elapsed), output, recovered = run(go())
        # 10 requests, waiting room 8: 8 wait and time out, 2 are refused at once.
        self._check_refused(out, elapsed, calls, output, reasons=("timeout", "waiting_room_full"), max_s=3.0)
        self.assertEqual(sorted(e.reason for e in out).count("timeout"), 8)
        self.assertEqual(c.busy_message(out[0]),
                         "Service busy: no capacity became free within 0.5s. Please retry.")
        warnings = [line for line in output if "unavailable" in line]
        self.assertTrue(warnings)
        self.assertTrue(all("errno" in line for line in warnings))
        self.assertEqual(recovered, "ran again")
        self.assertEqual(c.BROWSER_SLOTS.held, 0)

    def test_unexpected_lock_error_at_runtime_fails_closed(self):
        calls = []

        async def go():
            await self.start()
            with mock.patch.object(locks, "try_lock", side_effect=OSError(5, "I/O error " + self.SENTINEL)):
                with self.assertLogs("app.core.concurrency", level="WARNING") as logs:
                    out = await self._burst(lambda: c.run_browser_job(
                        "b", lambda: calls.append(1), queue_timeout_s=0.4))
            return out, logs.output

        (out, elapsed), output = run(go())
        self._check_refused(out, elapsed, calls, output, reasons=("timeout", "waiting_room_full"), max_s=3.0)
        self.assertEqual(c.BROWSER_SLOTS.held, 0)
        self.assertEqual(self.free_file_slots(c.BROWSER_SLOTS), c.BROWSER_SLOTS.capacity)


class BrowserSlotContextTests(LockDirCase):
    def test_holds_a_global_slot_inside_and_releases_after(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1)
            async with c.browser_slot("on_loop") as slot:
                inside = (c.BROWSER_SLOTS.held, slot.index, self.free_file_slots(c.BROWSER_SLOTS))
            return inside

        self.assertEqual(run(go()), (1, 0, 0))
        self.assertEqual(c.BROWSER_SLOTS.held, 0)

    def test_released_when_the_body_raises_or_is_cancelled(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1)
            with self.assertRaises(ValueError):
                async with c.browser_slot("on_loop"):
                    raise ValueError("body")
            held_after_error = c.BROWSER_SLOTS.held

            async def body():
                async with c.browser_slot("on_loop"):
                    await asyncio.sleep(10)

            task = asyncio.ensure_future(body())
            await until(lambda: c.BROWSER_SLOTS.held == 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            return held_after_error, c.BROWSER_SLOTS.held

        self.assertEqual(run(go()), (0, 0))

    def test_busy_and_stopping(self):
        async def go():
            await self.start(SCRAPER_BROWSER_MAX_GLOBAL=1)
            gate = self.gate()
            holder = asyncio.ensure_future(c.run_browser_job("hold", gate.job))
            await until(lambda: gate.started.is_set())
            with self.assertRaises(c.CapacityBusy) as timeout:
                async with c.browser_slot("x", queue_timeout_s=0.3):
                    pass
            gate.open()
            await holder
            c.request_stop()
            with self.assertRaises(c.CapacityBusy) as stopping:
                async with c.browser_slot("x"):
                    pass
            return timeout.exception.reason, stopping.exception.reason

        self.assertEqual(run(go()), ("timeout", "stopping"))


class BusyMessageTests(unittest.TestCase):
    def test_messages(self):
        self.assertEqual(c.busy_message(c.CapacityBusy("browser", "timeout", 60.2, timeout_s=60)),
                         "Service busy: no capacity became free within 60s. Please retry.")
        self.assertEqual(c.busy_message(c.CapacityBusy("idu_api", "timeout", 30, job_kind="api", timeout_s=30)),
                         "Service busy: no API capacity became free within 30s. Please retry.")
        self.assertEqual(c.busy_message(c.CapacityBusy("browser", "waiting_room_full")),
                         "Service busy: too many requests are already waiting. Please retry.")
        self.assertEqual(c.busy_message(c.CapacityBusy("api", "stopping")), "Service restarting. Please retry.")

    def test_exception_fields(self):
        exc = c.CapacityBusy("lr_portal", "timeout", 1.5, job_kind="browser", timeout_s=1.5)
        self.assertEqual((exc.kind, exc.reason, exc.waited_s), ("lr_portal", "timeout", 1.5))
        self.assertIsInstance(exc, Exception)


# ---------------------------------------------------------------------------
# Cross-process
# ---------------------------------------------------------------------------

class CrossProcessTests(LockDirCase):
    def test_two_processes_never_exceed_the_global_cap(self):
        self.lock_dir.mkdir(parents=True)
        current, peak = SPAWN.Value("i", 0), SPAWN.Value("i", 0)
        queue = SPAWN.Queue()
        capacity, jobs = 2, 12
        procs = [SPAWN.Process(target=child.run_jobs,
                               args=(str(self.lock_dir), capacity, jobs, current, peak, queue))
                 for _ in range(2)]
        for proc in procs:
            proc.start()
        try:
            done = [queue.get(timeout=180) for _ in procs]
        finally:
            for proc in procs:
                proc.join(30)
        self.assertEqual(done, [jobs, jobs])
        self.assertLessEqual(peak.value, capacity)
        self.assertEqual(peak.value, capacity)
        self.assertEqual(current.value, 0)

    def test_killed_holder_releases_its_slot(self):
        self.lock_dir.mkdir(parents=True)
        variants = ["terminate"] + (["SIGKILL"] if IS_LINUX else [])
        for how in variants:
            with self.subTest(how=how):
                ready = SPAWN.Event()
                proc = SPAWN.Process(target=child.hold_slot, args=(str(self.lock_dir), f"crash{how}", ready))
                proc.start()
                try:
                    self.assertTrue(ready.wait(90))
                    pool = c.FileSlotPool(f"crash{how}", 1, self.lock_dir)
                    self.assertIsNone(pool.try_acquire())
                    if how == "terminate":
                        proc.terminate()
                    else:  # pragma: no cover - Linux only
                        os.kill(proc.pid, signal.SIGKILL)
                    proc.join(30)
                    slot = None
                    self.assertTrue(wait_until(lambda: (slot := pool.try_acquire()) is not None
                                               and (slot.release() or True), timeout=2.0))
                finally:
                    if proc.is_alive():
                        proc.kill()
                        proc.join(10)


if __name__ == "__main__":
    unittest.main()
