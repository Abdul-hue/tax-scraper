"""Stop-signal integration tests (guide Part C, Phase 1 step 1; section 2.10, H1;
the Linux part of the M4 gate).

What the Linux tests prove, against a real Uvicorn process (127.0.0.1 only,
no scraper, browser, network client or ``.env``):

1. ``--workers 2`` (the production shape): a request waiting for a held browser
   slot gets the busy "Service restarting" result within about a second of
   SIGTERM to the Uvicorn master, and the master and both workers exit. Without
   the hook the request would keep waiting for its 60 s queue timeout, because
   Uvicorn drains in-flight requests before the lifespan shutdown runs (P25).
2. One server process with the hook installed: the first SIGINT releases the
   waiting request at once while a plain in-flight request keeps the graceful
   drain going, and the second SIGINT still reaches Uvicorn and takes its
   force-exit path (the application shutdown is skipped). Uvicorn's own
   double-SIGINT behaviour is preserved by the wrapper. (The ``--workers``
   master never forwards SIGINT; it sends SIGTERM to each worker. A double
   SIGINT therefore only means something to a single server process.)
   Known limitation (Linux verification, 2026-12-25; Uvicorn 0.54, Python
   3.12.3): the second SIGINT does NOT end the process at once while a request
   is still open. After a forced exit Uvicorn still awaits asyncio's
   ``Server.wait_closed()``, which since Python 3.12.1 waits for every open
   connection, so the process ends when that request ends. The same happens
   with plain Uvicorn and no project code. SIGTERM (test 1) is unaffected.

Both are skipped off Linux: Windows has no SIGTERM delivery to a Uvicorn worker
(the master uses CTRL_BREAK), and a console break can reach the test runner
(see the Stage 4 status block). They are NOT verified until they have passed on
Linux (WSL2, guide Q6/Q6a).

``StopSignalAppSmokeTest`` runs everywhere: it starts the same app under real
Uvicorn and checks the wiring the Linux tests rely on (hook installed over
Uvicorn's handler, busy result on timeout, a job runs once the slot is free),
so a mistake in the app or the helpers shows up on Windows too.

The test holds the single browser slot from outside the server by locking
``browser_slot_0.lock`` itself: the pools are cross-process file locks, so
this is exactly what another worker holding the slot looks like.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from app.core.concurrency import MSG_STOPPING, REASON_STOPPING, REASON_TIMEOUT
from scrapers.common import locks

BACKEND = Path(__file__).resolve().parents[1]
APP = "tests._stop_signal_app:app"
ON_LINUX = sys.platform.startswith("linux")
LINUX_ONLY = "Linux stop-signal integration (H1, M4 gate) - pending Linux verification"

STARTUP_TIMEOUT_S = 120
STOP_RESPONSE_BUDGET_S = 3.0      # guide: "within ~1 s"; margin for the master's 0.5 s poll
EXIT_TIMEOUT_S = 20
SLOW_S = 12                       # the in-flight request in the double-SIGINT test


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get_json(url: str, timeout: float) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, {}


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class _Request(threading.Thread):
    """One GET in a background thread; records the answer and when it came."""

    def __init__(self, url: str, timeout: float) -> None:
        super().__init__(daemon=True)
        self.url, self.timeout = url, timeout
        self.status: int | None = None
        self.body: dict | None = None
        self.error: BaseException | None = None
        self.done_at: float | None = None

    def run(self) -> None:
        try:
            self.status, self.body = _get_json(self.url, self.timeout)
        except BaseException as exc:        # connection reset on force exit, etc.
            self.error = exc
        finally:
            self.done_at = time.monotonic()


class _Server:
    """``python -m uvicorn tests._stop_signal_app:app`` on a free localhost port,
    in its own session / process group, with settings from the environment."""

    def __init__(self, case: unittest.TestCase, lock_dir: Path, log_path: Path,
                 workers: int | None, queue_timeout_s: float) -> None:
        self.case = case
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.log_path = log_path
        self.workers = workers
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1",
                   SCRAPER_LOCK_DIR=str(lock_dir),
                   SCRAPER_BROWSER_MAX_GLOBAL="1",
                   SCRAPER_BROWSER_QUEUE_TIMEOUT=str(queue_timeout_s),
                   SCRAPER_STATS_LOG_SECONDS="0",
                   SCRAPER_SHUTDOWN_GRACE_SECONDS="2")
        cmd = [sys.executable, "-m", "uvicorn", APP, "--host", "127.0.0.1",
               "--port", str(self.port)]
        if workers:
            cmd += ["--workers", str(workers)]
        # Windows: own hidden console and taskkill, never a console break (Stage 4
        # status block). Linux: own session, so signals go only where we send them.
        kwargs = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
                  if os.name == "nt" else {"start_new_session": True})
        self._out = open(log_path, "wb")
        self.proc = subprocess.Popen(cmd, cwd=BACKEND, stdout=self._out,
                                     stderr=subprocess.STDOUT, env=env, **kwargs)
        case.addCleanup(self.kill)

    def log(self) -> str:
        return self.log_path.read_text(encoding="utf-8", errors="replace")

    def wait_ready(self) -> dict:
        deadline = time.monotonic() + STARTUP_TIMEOUT_S
        ready: dict | None = None
        while ready is None:
            self.case.assertIsNone(self.proc.poll(), "uvicorn exited during startup:\n" + self.log())
            try:
                status, body = _get_json(f"{self.base}/ready", timeout=2)
                if status == 200:
                    ready = body
            except OSError:
                pass
            if ready is None:
                self.case.assertLess(time.monotonic(), deadline, "uvicorn did not start:\n" + self.log())
                time.sleep(0.3)
        want = self.workers or 1
        while self.log().count("Application startup complete") < want:
            self.case.assertLess(time.monotonic(), deadline,
                                 f"{want} worker(s) did not finish startup:\n" + self.log())
            time.sleep(0.3)
        return ready

    def worker_pids(self) -> list[int]:
        return [int(p) for p in re.findall(r"Started server process \[(\d+)\]", self.log())]

    def kill(self) -> None:
        """Cleanup only: stop whatever is still running, never leave a process."""
        pids = self.worker_pids()
        if self.proc.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)], capture_output=True)
            else:
                with contextlib.suppress(OSError):
                    os.killpg(self.proc.pid, signal.SIGKILL)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=10)
        for pid in pids:
            if _pid_alive(pid):
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
                else:
                    with contextlib.suppress(OSError):
                        os.kill(pid, signal.SIGKILL)
        self._out.close()


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.lock_dir = self.tmp / "locks"
        self.lock_dir.mkdir()

    def hold_browser_slot(self) -> int:
        """Lock the only browser slot from this process (capacity 1)."""
        fd = locks.try_lock_path(self.lock_dir / "browser_slot_0.lock")
        self.assertIsNotNone(fd, "could not take the browser slot")
        self.addCleanup(self._release, fd)
        return fd

    @staticmethod
    def _release(fd: int) -> None:
        with contextlib.suppress(OSError):
            locks.unlock_and_close(fd)

    def assert_no_hook_warning(self, server: _Server) -> None:
        self.assertNotIn("stop-signal hook not installed", server.log())


class StopSignalAppSmokeTest(_Case):
    """All platforms: the test app under real Uvicorn behaves as the Linux tests
    assume. No signal is sent; the server is killed in cleanup."""

    def test_hook_installed_busy_on_timeout_and_job_runs_when_free(self):
        server = _Server(self, self.lock_dir, self.tmp / "uvicorn.log", workers=None,
                         queue_timeout_s=1.0)
        ready = server.wait_ready()
        self.assertIn("SIGTERM", ready["hooked"], server.log())
        self.assertIn("SIGINT", ready["hooked"], server.log())
        self.assert_no_hook_warning(server)

        fd = self.hold_browser_slot()
        status, body = _get_json(f"{server.base}/wait", timeout=30)
        self.assertEqual(status, 200)
        self.assertEqual(body["reason"], REASON_TIMEOUT, body)
        self.assertGreaterEqual(body["waited_s"], 0.9, body)

        self._release(fd)
        status, body = _get_json(f"{server.base}/wait", timeout=30)
        self.assertEqual((status, body), (200, {"error": None, "ran": True}))


@unittest.skipUnless(ON_LINUX, LINUX_ONLY)
class StopSignalLinuxTest(_Case):

    def test_sigterm_to_master_releases_waiter_and_exits_two_workers(self):
        server = _Server(self, self.lock_dir, self.tmp / "uvicorn.log", workers=2,
                         queue_timeout_s=60.0)
        server.wait_ready()
        self.assert_no_hook_warning(server)
        workers = server.worker_pids()
        self.assertEqual(len(workers), 2, server.log())

        self.hold_browser_slot()
        waiter = _Request(f"{server.base}/wait", timeout=60)
        waiter.start()
        time.sleep(2.0)
        self.assertTrue(waiter.is_alive(), "the request should be waiting for the held slot")

        sent = time.monotonic()
        os.kill(server.proc.pid, signal.SIGTERM)
        waiter.join(STOP_RESPONSE_BUDGET_S + 5)
        self.assertFalse(waiter.is_alive(), "no answer after SIGTERM:\n" + server.log())
        self.assertIsNone(waiter.error, f"{waiter.error!r}\n{server.log()}")
        latency = waiter.done_at - sent
        self.assertLess(latency, STOP_RESPONSE_BUDGET_S,
                        f"busy answer took {latency:.2f}s after SIGTERM")
        self.assertEqual(waiter.status, 200)
        self.assertEqual(waiter.body["reason"], REASON_STOPPING, waiter.body)
        self.assertEqual(waiter.body["error"], MSG_STOPPING)

        server.proc.wait(timeout=EXIT_TIMEOUT_S)
        deadline = time.monotonic() + 10
        while any(_pid_alive(p) for p in workers) and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertFalse(any(_pid_alive(p) for p in workers), "a worker outlived the master")
        self.assertIn("Received SIGTERM", server.log())
        self.assert_no_hook_warning(server)

    def test_double_sigint_still_force_exits_single_process(self):
        """Both SIGINTs reach Uvicorn through the hook; the second takes the
        force-exit path (application shutdown skipped). Known limitation (module
        docstring, point 2): the process then waits for the open /slow request
        and exits when it ends, not at the second SIGINT."""
        server = _Server(self, self.lock_dir, self.tmp / "uvicorn.log", workers=None,
                         queue_timeout_s=60.0)
        ready = server.wait_ready()
        self.assertIn("SIGINT", ready["hooked"], server.log())

        self.hold_browser_slot()
        waiter = _Request(f"{server.base}/wait", timeout=60)
        slow = _Request(f"{server.base}/slow?seconds={SLOW_S}", timeout=SLOW_S + 30)
        waiter.start()
        slow.start()
        time.sleep(2.0)
        self.assertTrue(waiter.is_alive() and slow.is_alive())

        # First SIGINT: delivered through the hook (the waiter is released) and
        # handled by Uvicorn (its graceful shutdown starts draining /slow).
        sent = time.monotonic()
        os.kill(server.proc.pid, signal.SIGINT)
        waiter.join(STOP_RESPONSE_BUDGET_S + 5)
        self.assertFalse(waiter.is_alive(), "no answer after the first SIGINT:\n" + server.log())
        self.assertLess(waiter.done_at - sent, STOP_RESPONSE_BUDGET_S)
        self.assertEqual(waiter.body["reason"], REASON_STOPPING, waiter.body)

        time.sleep(2.0)
        self.assertIsNone(server.proc.poll(), "graceful shutdown should still be draining /slow")
        log = server.log()
        self.assertIn("Shutting down", log)
        self.assertIn("Waiting for connections to close", log)

        # Second SIGINT: Uvicorn's force-exit path. Limitation: with /slow still
        # open the process does not end at once (asyncio Server.wait_closed).
        os.kill(server.proc.pid, signal.SIGINT)
        time.sleep(1.0)
        self.assertIsNone(server.proc.poll(),
                          "the process ended at once after the second SIGINT: the recorded "
                          "Uvicorn/Python limitation no longer holds; update this test and the guide")
        self.assertTrue(slow.is_alive(), "/slow should still be open")

        server.proc.wait(timeout=EXIT_TIMEOUT_S)        # bounded; cleanup kills on timeout
        exited = time.monotonic()
        slow.join(10)
        self.assertFalse(slow.is_alive())
        self.assertIsNone(slow.error, repr(slow.error))
        self.assertEqual((slow.status, slow.body), (200, {"slept": float(SLOW_S)}))
        self.assertGreaterEqual(exited, slow.done_at - 0.5, "the process ended before /slow was answered")
        self.assertLess(exited - slow.done_at, 5.0, "the process did not end promptly after /slow")

        log = server.log()
        self.assertIn("Waiting for application startup.", log)     # lifespan lines are logged
        self.assertNotIn("Waiting for application shutdown.", log,
                         "the second SIGINT did not take Uvicorn's force-exit path:\n" + log)


if __name__ == "__main__":
    unittest.main()
