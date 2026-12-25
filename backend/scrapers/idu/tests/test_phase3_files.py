"""Phase 3 (performance guide Part C): IDU state files and the four approved
feature A edits. No browser reaches TraceSmart, nothing logs in, no OTP email:
session and OTP-state files live in temporary directories, login steps are
fakes, and the one real-Chromium test never navigates.

- 3a / 11b: atomic ``save_session``, torn-read retry in ``load_session``,
  atomic ``otp_guard._write_state``, the expired session deleted only under
  the login lock (and only if it is still the file found invalid).
- 3d / 11f: ``IDUScraper.__init__`` cleans up a partial start (with the L9
  thread-reuse test); unique IDU screenshot names (Stage 2 helper).
"""
from __future__ import annotations

import ast
import contextlib
import json
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scrapers.common.atomic import atomic_write_json            # noqa: E402
from scrapers.common.naming import evidence_name                # noqa: E402
from scrapers.idu import otp_guard                              # noqa: E402
from scrapers.idu import scraper as scraper_mod                 # noqa: E402
from scrapers.idu import session as session_mod                 # noqa: E402

SCRAPER_SOURCE = Path(scraper_mod.__file__)


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="idu_p3_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)


class _FakeContext:
    """``storage_state`` / ``add_cookies`` / ``new_page`` like a BrowserContext."""

    def __init__(self, cookies: int = 2000):
        self.cookies = cookies
        self.added = []

    def storage_state(self):
        return {"cookies": [{"name": f"c{i}", "value": "x" * 40, "domain": ".example"}
                            for i in range(self.cookies)], "origins": []}

    def add_cookies(self, cookies):
        self.added.append(len(cookies))


# ── 3a: session.py ────────────────────────────────────────────────────────────
class SaveSessionTests(_Tmp):

    def test_save_is_atomic_readers_never_see_a_partial_file(self):
        path = self.tmp / "idu_session.json"
        session_mod.save_session(_FakeContext(), path)
        stop = threading.Event()
        errors = []

        def writer():
            while not stop.is_set():
                session_mod.save_session(_FakeContext(), path)

        def reader():
            while not stop.is_set():
                try:
                    with open(path, encoding="utf-8") as fh:
                        json.load(fh)
                except PermissionError:
                    pass            # Windows: the replace holds the name for a moment
                except ValueError as exc:
                    errors.append(exc)

        threads = [threading.Thread(target=writer), threading.Thread(target=reader),
                   threading.Thread(target=reader)]
        for t in threads:
            t.start()
        time.sleep(1.5)
        stop.set()
        for t in threads:
            t.join(10)
        self.assertEqual(errors, [], "a reader saw a partial session file")
        self.assertEqual(list(self.tmp.glob(".*.tmp")), [], "temporary files left behind")

    def test_save_keeps_its_saved_at_and_format(self):
        path = self.tmp / "s.json"
        session_mod.save_session(_FakeContext(cookies=1), path)
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertIn("_saved_at", data)
        self.assertEqual(len(data["cookies"]), 1)
        self.assertIn('\n  "cookies"', text)          # indent=2, as before


class TornReadTests(_Tmp):

    def test_a_partial_file_completed_meanwhile_is_read_whole(self):
        path = self.tmp / "s.json"
        whole = json.dumps({"cookies": [{"name": "a", "value": "b"}], "origins": []})
        path.write_text(whole[: len(whole) // 2], encoding="utf-8")

        def complete_it():
            time.sleep(0.1)
            path.write_text(whole, encoding="utf-8")

        t = threading.Thread(target=complete_it)
        t.start()
        ctx = _FakeContext()
        with self.assertLogs(session_mod.logger, "INFO") as logs:
            self.assertTrue(session_mod.load_session(ctx, path))
        t.join()
        self.assertEqual(ctx.added, [1])
        self.assertTrue(any("reading it again" in m for m in logs.output))

    def test_a_file_that_stays_partial_still_counts_as_unreadable(self):
        path = self.tmp / "s.json"
        path.write_text('{"cookies": [', encoding="utf-8")
        with mock.patch.object(session_mod, "TORN_READ_DELAY_S", 0.01), \
                self.assertLogs(session_mod.logger, "INFO"):
            self.assertFalse(session_mod.load_session(_FakeContext(), path))
        self.assertTrue(path.exists(), "an unreadable file is not deleted by load_session")

    def test_missing_file_is_not_retried(self):
        with mock.patch.object(session_mod.time, "sleep") as sleep:
            self.assertFalse(session_mod.load_session(_FakeContext(), self.tmp / "none.json"))
        sleep.assert_not_called()


# ── 3a: otp_guard._write_state (feature A edit 1) ─────────────────────────────
class OtpStateTests(_Tmp):

    def setUp(self):
        super().setUp()
        self.path = self.tmp / "idu_otp_state.json"
        p = mock.patch.object(otp_guard, "_OTP_STATE_PATH", self.path)
        p.start()
        self.addCleanup(p.stop)

    def test_same_content_as_before(self):
        otp_guard._write_state({"last_otp_sent_at": 123.5})
        self.assertEqual(self.path.read_text(encoding="utf-8"),
                         json.dumps({"last_otp_sent_at": 123.5}))
        self.assertEqual(otp_guard._read_state(), {"last_otp_sent_at": 123.5})

    def test_a_failed_write_leaves_the_previous_state_whole(self):
        otp_guard._write_state({"last_otp_sent_at": 1.0})
        with self.assertLogs(otp_guard.logger, "WARNING"):
            otp_guard._write_state({"bad": object()})          # not serialisable
        self.assertEqual(otp_guard._read_state(), {"last_otp_sent_at": 1.0})
        self.assertEqual(list(self.tmp.glob(".*.tmp")), [])

    def test_concurrent_readers_never_see_an_empty_state(self):
        otp_guard._write_state({"last_otp_sent_at": 1.0, "pad": "x" * 50000})
        stop = threading.Event()
        empty = []

        def writer():
            n = 0
            while not stop.is_set():
                n += 1
                otp_guard._write_state({"last_otp_sent_at": float(n), "pad": "x" * 50000})

        def reader():
            while not stop.is_set():
                if otp_guard._read_state() == {}:
                    empty.append(1)

        threads = [threading.Thread(target=writer), threading.Thread(target=reader)]
        for t in threads:
            t.start()
        time.sleep(1.0)
        stop.set()
        for t in threads:
            t.join(10)
        # Windows may refuse an open during the replace (read as {} by the
        # unchanged reader); a partial file never happens.
        if sys.platform != "win32":
            self.assertEqual(empty, [])
        self.assertNotEqual(otp_guard._read_state(), {})


# ── 3a: the expired session is deleted only under the login lock (edit 2) ───
class _Lock:
    """Stands in for ``otp_guard.idu_login_lock()``; records when it is held."""

    def __init__(self, on_enter=None):
        self.held = False
        self.entered = 0
        self.on_enter = on_enter

    def __call__(self):
        return self

    def __enter__(self):
        self.entered += 1
        self.held = True
        if self.on_enter:
            self.on_enter()
        return self

    def __exit__(self, *exc):
        self.held = False
        return False


class DeleteUnderLockTests(_Tmp):

    def _scraper(self):
        s = object.__new__(scraper_mod.IDUScraper)
        s.session_file = str(self.tmp / "idu_session.json")
        s.context = object()
        s.page = object()
        s._full_login = mock.Mock()
        s._refuse_if_login_blocked = mock.Mock()
        s._record_failed_login = mock.Mock()
        return s

    def _run(self, s, lock, *, loads, valid):
        deletes = []
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(otp_guard, "idu_login_lock", lock))
            stack.enter_context(mock.patch.object(otp_guard, "clear_login_failure"))
            stack.enter_context(mock.patch.object(scraper_mod.session_mod, "load_session",
                                                  side_effect=loads))
            validity = stack.enter_context(mock.patch.object(
                scraper_mod.session_mod, "is_session_valid", side_effect=valid))
            stack.enter_context(mock.patch.object(
                scraper_mod.session_mod, "delete_session",
                side_effect=lambda path: deletes.append(lock.held)))
            stack.enter_context(mock.patch.object(scraper_mod.session_mod, "save_session"))
            s._ensure_logged_in()
        return deletes, validity

    def test_invalid_session_is_deleted_under_the_lock_without_a_second_check(self):
        atomic_write_json(self.tmp / "idu_session.json", {"cookies": []})
        s, lock = self._scraper(), _Lock()
        deletes, validity = self._run(s, lock, loads=[True], valid=[False])
        self.assertEqual(deletes, [True], "deleted once, and only while the lock was held")
        self.assertEqual(validity.call_count, 1, "no extra validity check (no extra navigation)")
        s._full_login.assert_called_once()

    def test_a_session_saved_by_another_worker_meanwhile_is_kept_and_used(self):
        path = self.tmp / "idu_session.json"
        atomic_write_json(path, {"cookies": [], "n": 1})
        # While this run waits for the lock, "the other worker" logs in and
        # saves a fresh session (a whole-file replace).
        lock = _Lock(on_enter=lambda: atomic_write_json(path, {"cookies": [], "n": 2}))
        s = self._scraper()
        deletes, validity = self._run(s, lock, loads=[True, True], valid=[False, True])
        self.assertEqual(deletes, [], "the fresh session was deleted")
        self.assertEqual(validity.call_count, 2)
        s._full_login.assert_not_called()
        self.assertTrue(path.exists())

    def test_no_session_file_logs_in_under_the_lock_without_deleting(self):
        s, lock = self._scraper(), _Lock()
        deletes, validity = self._run(s, lock, loads=[False, False], valid=[])
        self.assertEqual(deletes, [])
        validity.assert_not_called()
        s._full_login.assert_called_once()
        self.assertEqual(lock.entered, 1)

    def test_no_delete_outside_the_lock_in_the_source(self):
        """Every delete_session call in _ensure_logged_in sits inside the
        `with otp_guard.idu_login_lock()` block."""
        tree = ast.parse(SCRAPER_SOURCE.read_text(encoding="utf-8"))
        fn = next(n for n in ast.walk(tree)
                  if isinstance(n, ast.FunctionDef) and n.name == "_ensure_logged_in")
        withs = [n for n in ast.walk(fn) if isinstance(n, ast.With)
                 and "idu_login_lock" in ast.unparse(n.items[0].context_expr)]
        self.assertEqual(len(withs), 1)
        inside = {id(n) for n in ast.walk(withs[0])}
        calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
                 and ast.unparse(n.func).endswith("delete_session")]
        self.assertTrue(calls)
        self.assertTrue(all(id(c) in inside for c in calls))

    def test_file_identity_changes_on_every_whole_file_save(self):
        path = self.tmp / "s.json"
        atomic_write_json(path, {"a": 1})
        first = scraper_mod._file_identity(path)
        atomic_write_json(path, {"a": 1})              # same content, new file
        self.assertNotEqual(scraper_mod._file_identity(path), first)
        path.unlink()
        self.assertIsNone(scraper_mod._file_identity(path))


# ── 3d: IDUScraper.__init__ cleans up a partial start (edit 3) ───────────────
class _FakePlaywright:
    def __init__(self, fail_at):
        self.fail_at = fail_at
        self.closed = []
        self.chromium = self

    # sync_playwright() -> .start() -> playwright
    def start(self):
        return self

    def stop(self):
        self.closed.append("playwright")

    def launch(self, **kw):
        if self.fail_at == "launch":
            raise RuntimeError("launch failed")
        return _FakeBrowser(self)


class _FakeBrowser:
    def __init__(self, pw):
        self.pw = pw

    def new_context(self, **kw):
        if self.pw.fail_at == "new_context":
            raise RuntimeError("new_context failed")
        return _FakeContextObj(self.pw)

    def close(self):
        self.pw.closed.append("browser")


class _FakeContextObj:
    def __init__(self, pw):
        self.pw = pw

    def new_page(self):
        if self.pw.fail_at == "new_page":
            raise RuntimeError("new_page failed")
        return mock.Mock()

    def close(self):
        self.pw.closed.append("context")


class ConstructorCleanupTests(unittest.TestCase):

    def _construct(self, fail_at):
        pw = _FakePlaywright(fail_at)
        with mock.patch.object(scraper_mod, "sync_playwright", lambda: pw), \
                mock.patch("dotenv.load_dotenv"):
            with self.assertRaises(RuntimeError):
                scraper_mod.IDUScraper(username="", password="", headless=True)
        return pw.closed

    def test_launch_failure_stops_playwright(self):
        self.assertEqual(self._construct("launch"), ["playwright"])

    def test_new_context_failure_closes_the_browser_and_stops_playwright(self):
        self.assertEqual(self._construct("new_context"), ["browser", "playwright"])

    def test_new_page_failure_closes_context_and_browser_and_stops_playwright(self):
        self.assertEqual(self._construct("new_page"), ["context", "browser", "playwright"])


def _chromium_installed() -> bool:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            return Path(p.chromium.executable_path).exists()
    except Exception:
        return False


@unittest.skipUnless(_chromium_installed(), "Playwright Chromium not installed")
class ThreadReuseTests(unittest.TestCase):
    """L9: a worker thread whose IDUScraper failed to start must be able to
    start one again (executor threads are reused). Real local Chromium,
    headless; nothing is opened but about:blank."""

    def test_same_thread_starts_again_after_a_failed_start(self):
        from playwright.sync_api._generated import Browser
        outcome = {}

        def body():
            try:
                with mock.patch("dotenv.load_dotenv"):
                    with mock.patch.object(Browser, "new_context",
                                           side_effect=RuntimeError("injected")):
                        try:
                            scraper_mod.IDUScraper(username="", password="", headless=True)
                        except RuntimeError as exc:
                            outcome["first"] = str(exc)
                    second = scraper_mod.IDUScraper(username="", password="", headless=True)
                    try:
                        outcome["page"] = second.page.url
                    finally:
                        second.close()
            except BaseException as exc:      # reported to the test thread
                outcome["error"] = repr(exc)

        t = threading.Thread(target=body)
        t.start()
        t.join(120)
        self.assertEqual(outcome.get("first"), "injected")
        self.assertNotIn("error", outcome)
        self.assertEqual(outcome.get("page"), "about:blank")


# ── 3d: unique IDU screenshot names (edit 4) ──────────────────────────────────
class ScreenshotNameTests(unittest.TestCase):

    def test_the_scraper_names_screenshots_with_the_stage2_helper(self):
        source = SCRAPER_SOURCE.read_text(encoding="utf-8")
        self.assertIn('_ss_name = evidence_name("idu", ".png")', source)
        self.assertIn('fail_ss = evidence_name(f"idu_fail_attempt_{attempt}", ".png")', source)
        self.assertNotIn('f"idu_{_ts}.png"', source)

    def test_names_are_unique_and_keep_the_old_prefix_and_timestamp(self):
        names = {evidence_name("idu", ".png") for _ in range(200)}
        self.assertEqual(len(names), 200)
        for name in names:
            self.assertRegex(name, r"^idu_\d{8}_\d{6}_[0-9a-f]{8}\.png$")
        self.assertRegex(evidence_name("idu_fail_attempt_2", ".png"),
                         r"^idu_fail_attempt_2_\d{8}_\d{6}_[0-9a-f]{8}\.png$")

    def test_consumers_still_read_the_url(self):
        """The S3 helper turns the name into the URL path; CAT takes only the
        extension from the URL (`report_files._extension`, read-only check of
        CAT `a971f3ed`) and names its copy from search_id / scraped_at."""
        from urllib.parse import quote
        name = evidence_name("idu", ".png")
        url = "https://bucket.s3.eu-west-2.amazonaws.com/" + quote(f"screenshots/{name}", safe="/")
        self.assertTrue(url.endswith(f"/screenshots/{name}"), "the name needs no escaping")
        match = re.search(r"\.([A-Za-z0-9]{2,4})(?:$|[?#])", url)
        self.assertEqual(match.group(1), "png")


if __name__ == "__main__":
    unittest.main()
