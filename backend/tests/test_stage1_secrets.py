"""Stage 1: no credentials in application logs, the Uvicorn access log or the
error responses of the LR portal, IDU sync and /idu/start routes.

Everything here uses SENTINEL credentials and fake scrapers: no browser, no
network (the subprocess test binds 127.0.0.1 only and requests a path that
does not exist), no IDU login, no paid call, and no real credential is read
or compared (`load_dotenv` is disabled and the credential env vars are set to
sentinels for every test).

Run from backend/:  python -m pytest -q tests/test_stage1_secrets.py
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock
from urllib.parse import quote, quote_plus, urlencode

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import dotenv  # noqa: E402

from app.core import redaction  # noqa: E402
from app.core.redaction import (  # noqa: E402
    StripQueryFromAccessLog, install_access_log_filter, redact, redact_fields,
)

# Import the service with load_dotenv disabled, so running this file alone
# never loads the real backend/.env into the test process.
with mock.patch.object(dotenv, "load_dotenv", lambda *a, **k: False):
    from app.scrapers import service  # noqa: E402
    from scrapers.landregistry import scraper as lr_scraper  # noqa: E402
    from scrapers.landregistry.models import LandRegistryQuery  # noqa: E402

# ── sentinels ─────────────────────────────────────────────────────────────────
REQ_USER = "SentinelReqUser7f3a"
REQ_PASS = "Sentinel Req/Pass&9k?"        # spaces and URL-special characters
ENV = {
    "LAND_REGISTRY_USERNAME": "SentinelEnvLrUser41",
    "LAND_REGISTRY_PASSWORD": "SentinelEnvLrPass82",
    "IDU_USERNAME": "SentinelEnvIduUser13",
    "IDU_PASSWORD": "SentinelEnvIduPass57",
    "OTP_EMAIL_PASS": "SentinelEnvMailPass66",
    # Not a credential: proves the old full environment dump is gone.
    "STAGE1_PROBE_VAR": "stage1-probe-value-not-a-secret",
}
SECRETS = [REQ_USER, REQ_PASS] + [v for k, v in ENV.items() if k != "STAGE1_PROBE_VAR"]


def _forms(value: str):
    return {value, value.strip(), quote(value, safe=""), quote_plus(value)}


def assert_clean(test: unittest.TestCase, text: str, where: str) -> None:
    """No sentinel credential, in any form, and no password length in `text`."""
    for secret in SECRETS:
        for form in _forms(secret):
            test.assertNotIn(form, text, f"a sentinel credential leaked into {where}")
    test.assertNotRegex(text.lower(), r"pass(word)?[ _]?(from [a-z ]+)?\(?len(gth)?",
                        f"a password length leaked into {where}")


class _Captured:
    def __init__(self):
        self.stdout = io.StringIO()
        self.records: list[str] = []

    @property
    def logs(self) -> str:
        return "\n".join(self.records)

    @property
    def everything(self) -> str:
        return self.stdout.getvalue() + "\n" + self.logs


class _ListHandler(logging.Handler):
    def __init__(self, sink: list):
        super().__init__(level=logging.DEBUG)
        self.sink = sink
        # Includes exc_info tracebacks, so a leak through `exc_info=True` shows up.
        self.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))

    def emit(self, record):
        self.sink.append(self.format(record))


@contextlib.contextmanager
def capture():
    """Stdout (prints, from any thread) and every log record at DEBUG and above."""
    cap = _Captured()
    root = logging.getLogger()
    handler = _ListHandler(cap.records)
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        with contextlib.redirect_stdout(cap.stdout):
            yield cap
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)


class _SentinelEnv(unittest.TestCase):
    """Credential env vars set to sentinels, and load_dotenv disabled, for each test."""

    def setUp(self):
        patches = [
            mock.patch.dict(os.environ, ENV),
            mock.patch.object(dotenv, "load_dotenv", lambda *a, **k: False),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)


# ── the redaction helper ──────────────────────────────────────────────────────

class RedactTests(_SentinelEnv):

    def test_request_values_in_every_form_are_masked(self):
        text = (f"user={REQ_USER} pass={REQ_PASS} stripped={REQ_PASS.strip()} "
                f"url=https://x/?p={quote(REQ_PASS, safe='')}&q={quote_plus(REQ_PASS)}")
        out = redact(text, REQ_USER, REQ_PASS)
        assert_clean(self, out, "redact() output")
        self.assertIn("user=***", out)
        self.assertIn("url=https://x/?p=***&q=***", out)

    def test_env_fallbacks_are_masked_without_being_passed(self):
        text = " ".join(v for k, v in ENV.items() if k != "STAGE1_PROBE_VAR")
        assert_clean(self, redact(text), "redact() output")

    def test_longest_value_first(self):
        # A password that contains the username is masked whole.
        self.assertEqual(redact("x SentinelU1-and-more y", "SentinelU1", "SentinelU1-and-more"), "x *** y")

    def test_short_and_empty_values_and_non_strings(self):
        self.assertEqual(redact("abc abc", "abc", "", None), "abc abc")   # under MIN_SECRET_LENGTH
        self.assertIsNone(redact(None, REQ_USER))
        self.assertEqual(redact(42, REQ_USER), 42)
        self.assertEqual(redact("", REQ_USER), "")

    def test_text_without_credentials_is_unchanged(self):
        text = "Timeout 30000ms exceeded.\nCall log:\n  - waiting for locator('#password')"
        self.assertEqual(redact(text, REQ_USER, REQ_PASS), text)

    def test_redact_fields_keeps_keys_and_other_values(self):
        result = {"error": f"bad {REQ_PASS}", "traceback": f"tb {REQ_USER}", "message": None,
                  "register_data": {"owner": REQ_USER}, "status": "error"}
        out = redact_fields(result, REQ_USER, REQ_PASS)
        self.assertEqual(set(out), set(result))
        self.assertEqual(out["error"], "bad ***")
        self.assertEqual(out["traceback"], "tb ***")
        self.assertIsNone(out["message"])
        self.assertEqual(out["status"], "error")
        self.assertIs(out["register_data"], result["register_data"])   # only text fields change
        self.assertEqual(result["error"], f"bad {REQ_PASS}")           # the input is not mutated
        self.assertEqual(redact_fields("not a dict", REQ_USER), "not a dict")


# ── the Uvicorn access-log filter (unit) ──────────────────────────────────────

ACCESS_FORMAT = '%s - "%s %s HTTP/%s" %d'     # uvicorn 0.54.0 h11_impl / httptools_impl


class AccessLogFilterUnitTests(unittest.TestCase):

    def setUp(self):
        self.logger = logging.getLogger("uvicorn.access")
        self.records: list[str] = []
        handler = _ListHandler(self.records)
        handler.setFormatter(logging.Formatter("%(message)s"))
        old_level, old_propagate = self.logger.level, self.logger.propagate
        self.logger.addHandler(handler)
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        self.addCleanup(self.logger.removeHandler, handler)
        self.addCleanup(self.logger.setLevel, old_level)
        self.addCleanup(setattr, self.logger, "propagate", old_propagate)

    def _full_path(self):
        return "/scrapers/landregistry?" + urlencode({"username": REQ_USER, "password": REQ_PASS})

    def test_the_record_shape_carries_the_query_without_the_filter(self):
        # Control: the record built as Uvicorn builds it really does leak.
        record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, ACCESS_FORMAT,
                                   ("127.0.0.1:5000", "GET", self._full_path(), "1.1", 200), None)
        self.assertIn(quote_plus(REQ_PASS), record.getMessage())

    def test_query_string_is_removed_from_the_access_line(self):
        install_access_log_filter()
        self.logger.info(ACCESS_FORMAT, "127.0.0.1:5000", "GET", self._full_path(), "1.1", 200)
        self.assertEqual(self.records, ['127.0.0.1:5000 - "GET /scrapers/landregistry HTTP/1.1" 200'])
        assert_clean(self, self.records[0], "the access line")

    def test_install_is_idempotent(self):
        install_access_log_filter()
        install_access_log_filter()
        n = sum(isinstance(f, StripQueryFromAccessLog) for f in self.logger.filters)
        self.assertEqual(n, 1)

    def test_unexpected_records_pass_through_unchanged(self):
        flt = StripQueryFromAccessLog()
        # ({...},) is how logging passes a mapping: LogRecord unwraps it to the dict.
        for args in [("a", "b", "/p?x=1"), ("a", "GET", 123, "1.1", 200), ({"path": "/p?x=1"},), None]:
            record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, "%s", args, None)
            before = record.args
            self.assertTrue(flt.filter(record))
            self.assertIs(record.args, before)
        record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, ACCESS_FORMAT,
                                   ("c", "GET", "/no-query", "1.1", 200), None)
        self.assertTrue(flt.filter(record))
        self.assertEqual(record.getMessage(), 'c - "GET /no-query HTTP/1.1" 200')


# ── LR portal: service and scraper ────────────────────────────────────────────

def _run(coro):
    return asyncio.run(coro)


def _fake_lr(behaviour):
    class FakeLandRegistryScraper:
        def __init__(self, *a, **k):
            pass

        def scrape(self, query):
            return behaviour(query)
    return FakeLandRegistryScraper


class _FakeLRResult:
    def __init__(self, error):
        self.error = error

    def to_dict(self):
        return {"error": self.error, "register_data": {}, "title_plan_data": {}, "customer_reference": "r"}


LEAKY_MESSAGE = (f"login failed for {REQ_USER} / {REQ_PASS} "
                 f"(env {ENV['LAND_REGISTRY_USERNAME']} {ENV['LAND_REGISTRY_PASSWORD']}) "
                 f"at https://portal.example/?u={quote_plus(REQ_USER)}&p={quote_plus(REQ_PASS)}")


class LandRegistryServiceTests(_SentinelEnv):

    def _call(self, fake, username=REQ_USER, password=REQ_PASS):
        from app.core import concurrency
        lock_dir = tempfile.mkdtemp()

        async def call():
            # The LR portal runs under capacity control since Phase 2: start
            # it as the app's lifespan does.
            await concurrency.start(environ={}, overrides={"SCRAPER_LOCK_DIR": lock_dir,
                                                           "SCRAPER_STATS_LOG_SECONDS": 0})
            try:
                return await service.run_landregistry_scraper(
                    customer_reference="r", username=username, password=password, title_number="T1")
            finally:
                await concurrency.shutdown(1)
        with mock.patch.object(lr_scraper, "LandRegistryScraper", fake), capture() as cap:
            out = _run(call())
        return out, cap

    def test_success_logs_only_the_source_and_masks_the_error_field(self):
        out, cap = self._call(_fake_lr(lambda q: _FakeLRResult(LEAKY_MESSAGE)))
        self.assertEqual(set(out), {"error", "register_data", "title_plan_data", "customer_reference"})
        self.assertIn("***", out["error"])
        assert_clean(self, json.dumps(out), "the LR response")
        assert_clean(self, cap.everything, "LR stdout/logs")
        self.assertIn("Credentials source: username=request, password=request", cap.stdout.getvalue())
        self.assertNotIn(ENV["STAGE1_PROBE_VAR"], cap.everything, "the environment dump is back")

    def test_a_clean_success_is_returned_unchanged(self):
        out, _ = self._call(_fake_lr(lambda q: _FakeLRResult(None)))
        self.assertEqual(out, _FakeLRResult(None).to_dict())

    def test_exception_path_keeps_keys_and_masks_error_and_traceback(self):
        def boom(q):
            raise RuntimeError(LEAKY_MESSAGE)
        out, cap = self._call(_fake_lr(boom))
        self.assertEqual(set(out), {"error", "traceback", "register_data", "title_plan_data"})
        self.assertEqual(out["register_data"], {})
        self.assertEqual(out["title_plan_data"], {})
        self.assertIn("RuntimeError", out["traceback"])
        self.assertIn("***", out["error"])
        assert_clean(self, json.dumps(out), "the LR error response")
        assert_clean(self, cap.everything, "LR stdout/logs")
        self.assertIn("Land Registry scraper service error", cap.logs)   # still logged, masked

    def test_env_fallback_is_reported_as_env_and_masked(self):
        def boom(q):
            raise RuntimeError(f"bad {ENV['LAND_REGISTRY_USERNAME']} {ENV['LAND_REGISTRY_PASSWORD']}")
        out, cap = self._call(_fake_lr(boom), username=None, password=None)
        self.assertIn("Credentials source: username=env, password=env", cap.stdout.getvalue())
        assert_clean(self, json.dumps(out), "the LR error response")
        assert_clean(self, cap.everything, "LR stdout/logs")


class LandRegistryScraperTests(_SentinelEnv):
    """`LandRegistryScraper.scrape` up to the first browser step, which is stopped."""

    def _scrape(self, query):
        class _Stop(Exception):
            pass

        def _no_browser(*a, **k):
            raise _Stop("stopped before any browser work")

        tmp = tempfile.mkdtemp()
        with mock.patch.object(lr_scraper, "UserAgent", _no_browser), \
                mock.patch.object(lr_scraper, "DOWNLOAD_DIR", tmp), \
                mock.patch.object(lr_scraper, "PROFILE_DIR", tmp), \
                mock.patch.object(lr_scraper, "sync_playwright", _no_browser), capture() as cap:
            with self.assertRaises(_Stop):
                lr_scraper.LandRegistryScraper(headless=True).scrape(query)
        return cap

    # Since Phase 5 (16e) the scraper's progress lines go through logging at
    # INFO instead of print(): the source line is looked for in the log
    # records; the sentinel checks still cover stdout and every log record.
    SOURCE_LINE = "INFO scrapers.landregistry.scraper [LR-DEBUG] Credentials source: "

    def test_request_credentials_are_never_printed(self):
        cap = self._scrape(LandRegistryQuery(username=REQ_USER, password=REQ_PASS, customer_reference="r"))
        assert_clean(self, cap.everything, "LR scraper stdout/logs")
        self.assertIn(self.SOURCE_LINE + "username=query, password=query", cap.logs)

    def test_env_credentials_are_never_printed(self):
        cap = self._scrape(LandRegistryQuery(username="", password="", customer_reference="r"))
        assert_clean(self, cap.everything, "LR scraper stdout/logs")
        self.assertIn(self.SOURCE_LINE + "username=env, password=env", cap.logs)


# ── IDU sync route and /idu/start ─────────────────────────────────────────────

IDU_LEAK = (f"Page.fill failed for {REQ_USER} with {REQ_PASS}; "
            f"env {ENV['IDU_USERNAME']} {ENV['IDU_PASSWORD']} mailbox {ENV['OTP_EMAIL_PASS']}")


class _FakeIDUResult:
    def to_dict(self):
        return {"status": "complete", "error": IDU_LEAK, "search_id": "S1"}


async def _under_concurrency(coro_fn):
    """Run ``coro_fn()`` inside a started capacity control (temp lock dir), as
    the app's lifespan does: the IDU routes run under it since Phase 3."""
    from app.core import concurrency
    await concurrency.start(environ={}, overrides={"SCRAPER_LOCK_DIR": tempfile.mkdtemp(),
                                                   "SCRAPER_STATS_LOG_SECONDS": 0})
    try:
        return await coro_fn()
    finally:
        await concurrency.shutdown(1)


class IduSyncTests(_SentinelEnv):

    def _call(self, run_task):
        with mock.patch.object(service, "_run_idu_task", run_task), capture() as cap:
            out = _run(_under_concurrency(lambda: service.run_idu_scraper(
                forename="A", surname="B", postcode="LS1 1AA", username=REQ_USER, password=REQ_PASS)))
        return out, cap

    def test_error_path_keeps_keys_and_masks_error_traceback_and_log(self):
        def boom(user, pwd, task):
            raise RuntimeError(IDU_LEAK)
        out, cap = self._call(boom)
        self.assertEqual(set(out), {"status", "error", "traceback"})
        self.assertEqual(out["status"], "error")
        self.assertIn("RuntimeError", out["traceback"])
        assert_clean(self, json.dumps(out), "the IDU sync error response")
        assert_clean(self, cap.everything, "IDU sync logs")
        self.assertIn("IDU Internal Sync Error", cap.logs)

    def test_the_scrapers_own_error_field_is_masked(self):
        class FakeScraper:
            def search(self, conf):
                return _FakeIDUResult()
        out, cap = self._call(lambda user, pwd, task: task(FakeScraper()))
        self.assertEqual(set(out), {"status", "error", "search_id"})
        self.assertEqual(out["search_id"], "S1")
        assert_clean(self, json.dumps(out), "the IDU sync response")
        assert_clean(self, cap.everything, "IDU sync logs")


class IduStartTests(_SentinelEnv):

    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp())
        p = mock.patch.object(service, "SESSION_RESULT_DIR", self.tmp)
        p.start()
        self.addCleanup(p.stop)

    def _start_and_wait(self, run_task):
        # One event loop for start and polls: since Phase 3 the job is an
        # asyncio task of the worker's loop, as in the running app.
        async def start_and_poll():
            started = await service.run_idu_scraper_start(forename="A", surname="B", postcode="LS1 1AA",
                                                          username=REQ_USER, password=REQ_PASS)
            sid = started["session_id"]
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                polled = await service.run_idu_scraper_get_result(sid)
                if polled.get("status") not in (None, "processing"):
                    break
                await asyncio.sleep(0.05)
            return started, polled

        with mock.patch.object(service, "_run_idu_task", run_task), capture() as cap:
            started, polled = _run(_under_concurrency(start_and_poll))
        self.assertEqual(started, {"session_id": started["session_id"], "status": "processing"})
        return polled, cap

    def test_error_message_is_masked(self):
        def boom(user, pwd, task):
            raise RuntimeError(IDU_LEAK)
        polled, cap = self._start_and_wait(boom)
        self.assertEqual(set(polled), {"status", "message"})
        self.assertEqual(polled["status"], "error")
        self.assertIn("***", polled["message"])
        assert_clean(self, json.dumps(polled), "the /idu/start error result")
        assert_clean(self, cap.everything, "/idu/start logs")

    def test_complete_result_error_field_is_masked(self):
        polled, cap = self._start_and_wait(lambda user, pwd, task: _FakeIDUResult())
        self.assertEqual(polled["status"], "complete")
        self.assertEqual(set(polled["result"]), {"status", "error", "search_id"})
        assert_clean(self, json.dumps(polled), "the /idu/start result")
        assert_clean(self, cap.everything, "/idu/start logs")


# ── the real Uvicorn access log under --workers 2 (PR12) ──────────────────────

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(url: str, timeout: float = 5.0) -> int:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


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


def _kill(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
    else:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


class UvicornAccessLogProcessTest(unittest.TestCase):
    """Starts `uvicorn main:app --workers 2` (as supervisord does, but on
    127.0.0.1 and a free port), sends requests with sentinel credentials to a
    path that does not exist (404: no scraper, no browser, no external call),
    and reads the processes' real output. A TestClient cannot prove this: it
    never goes through Uvicorn's HTTP protocol, so no access record exists."""

    N_REQUESTS = 8
    PATH = "/stage1-no-such-route"

    def test_access_log_never_contains_the_query_string(self):
        port = _free_port()
        log_path = Path(tempfile.mkdtemp()) / "uvicorn.log"
        # The app's lifespan (Phase 2) creates lock files: a private directory,
        # never backend/output/locks.
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1",
                   SCRAPER_LOCK_DIR=str(log_path.parent / "locks"))
        # Windows: the server gets its own (hidden) console and is stopped with
        # taskkill, never a console break. Uvicorn stops its workers with
        # os.kill(worker, CTRL_BREAK_EVENT); a worker is not a process-group
        # leader, so on a shared console that break can reach every process on
        # it, this test runner included.
        kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} \
            if os.name == "nt" else {"start_new_session": True}
        cmd = [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1",
               "--port", str(port), "--workers", "2"]
        query = urlencode({"username": REQ_USER, "password": REQ_PASS})
        base = f"http://127.0.0.1:{port}"

        with open(log_path, "wb") as out:
            proc = subprocess.Popen(cmd, cwd=BACKEND, stdout=out, stderr=subprocess.STDOUT, env=env, **kwargs)
        worker_pids: list[int] = []
        try:
            deadline = time.monotonic() + 120
            while True:
                self.assertIsNone(proc.poll(), "uvicorn exited during startup")
                try:
                    if _get(f"{base}/stage1-ready-check", timeout=2) == 404:
                        break
                except OSError:
                    pass
                self.assertLess(time.monotonic(), deadline, "uvicorn did not start in time")
                time.sleep(0.5)
            # Give the second worker time to come up too, then send the requests.
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                text = log_path.read_text(encoding="utf-8", errors="replace")
                if text.count("Application startup complete") >= 2:
                    break
                time.sleep(0.5)
            for _ in range(self.N_REQUESTS):
                self.assertEqual(_get(f"{base}{self.PATH}?{query}"), 404)
            time.sleep(1.0)   # let both workers write their lines
        finally:
            text = log_path.read_text(encoding="utf-8", errors="replace")
            worker_pids = [int(p) for p in re.findall(r"Started server process \[(\d+)\]", text)]
            if os.name == "nt":
                _kill(proc.pid)                  # taskkill /T /F: the whole tree
            else:
                proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                _kill(proc.pid)
                proc.wait(timeout=10)
            for pid in worker_pids:              # never leave a worker behind
                if _pid_alive(pid):
                    _kill(pid)

        text = log_path.read_text(encoding="utf-8", errors="replace")
        self.assertGreaterEqual(text.count("Started server process"), 2, "expected two workers")
        access_lines = [l for l in text.splitlines() if f'"GET {self.PATH} HTTP/1.1" 404' in l]
        self.assertEqual(len(access_lines), self.N_REQUESTS,
                         "every sentinel request should have one access line, path only")
        self.assertNotIn(f"{self.PATH}?", text)
        assert_clean(self, text, "the uvicorn process output")
        for pid in worker_pids:
            self.assertFalse(_pid_alive(pid), f"uvicorn worker {pid} was left running")


if __name__ == "__main__":
    unittest.main()
