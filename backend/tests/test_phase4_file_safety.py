"""Phase 4, checkpoint 3 (4a: Stage 11a, 11b, 11c for the non-feature scrapers).

- 11a: child maintenance deletes its own per-run browser profile after its
  browser has closed; run folders get a random suffix so two runs never share
  (or delete) one folder; nothing else in the profile directory is touched.
- 11b: LR Business Gateway stored results are written atomically with a
  unique temporary name, under the striped per-path lock shared with the IDU
  result writer, in the app and without it (command line, standalone tests:
  SCRAPER_LOCK_DIR resolved as start-up does); the write order and bytes are
  unchanged. If the lock cannot be established, nothing is written (never an
  unlocked write) and the failure is logged like any other failed store.
  PropertyData cache files are written atomically with a unique temporary name.
- 11c: the EIIR and council tax "last page" debug files are left as they are
  (documented best effort: one overwritten file each, never returned to
  callers). No deletion.

Fakes and temporary directories only: fake Playwright, no HMLR, no
PropertyData, no network. One test starts real local headless Chromium
(child-maintenance profile removal) and opens nothing but a failed navigation.

Run from backend/:
    pytest tests/test_phase4_file_safety.py -v
"""
from __future__ import annotations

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
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scrapers.common import atomic, locks  # noqa: E402
from tests import _phase4_child  # noqa: E402
from tests._fake_playwright import FakePlaywright, child_maintenance_result  # noqa: E402

URL = "https://s3.example.invalid/evidence.png"
SPAWN = mp.get_context("spawn")


def _chromium_installed() -> bool:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            return Path(p.chromium.executable_path).exists()
    except Exception:
        return False


class _Warnings(logging.Handler):
    """Collects WARNING+ messages of one logger."""
    def __init__(self, logger):
        super().__init__(logging.WARNING)
        self.logger, self.messages = logger, []
        logger.addHandler(self)

    def emit(self, record):
        self.messages.append(record.getMessage())

    def remove(self):
        self.logger.removeHandler(self)


class _TmpDir(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="phase4_files_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)


# ── 11c: debug "last page" files (documented best effort; unchanged) ────────
class DebugFileTests(_TmpDir):
    """11c decision: the EIIR and council tax "last page" debug copies keep
    their names and plain writes (best effort: concurrent jobs may overwrite
    each other's copy; it is never returned to callers). Council tax quotes the
    file name in an error message, and the existing EIIR tests (which must stay
    unchanged) stub ``open`` for this write. No deletion is added."""

    def setUp(self):
        super().setUp()
        old = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, old)
        for p in (mock.patch("dotenv.load_dotenv", return_value=False), mock.patch("time.sleep")):
            p.start()
            self.addCleanup(p.stop)

    def test_eiir_debug_copy_is_unchanged(self):
        from scrapers.eiir import scraper as m
        from scrapers.eiir.models import EiirQuery
        html = "<html><body>results page £</body></html>"
        with mock.patch.object(m, "sync_playwright", FakePlaywright(html=html)), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync", return_value=URL), \
                mock.patch.object(m, "is_results_page", return_value=True), \
                mock.patch.object(m, "parse_results", return_value=[]), \
                mock.patch.object(m, "parse_total_records", return_value=0), \
                mock.patch.object(m.EiirScraper, "_read_further_pages",
                                  staticmethod(lambda page, h, r, deadline=None: (r, 1, False, False))):
            res = m.EiirScraper().search(EiirQuery(forename="Jane", surname="Doe"))
        self.assertIsNone(res.error)
        self.assertEqual(sorted(p.name for p in (self.tmp / "debug").iterdir()), ["eiir_last.html"])
        self.assertEqual((self.tmp / "debug" / "eiir_last.html").read_text(encoding="utf-8"), html)

    def test_council_tax_debug_copy_and_its_message_are_unchanged(self):
        from scrapers.counciltax import scraper as m
        html = "<html><body>no rows</body></html>"
        with mock.patch.object(m, "sync_playwright", FakePlaywright(html=html)), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync", return_value=URL), \
                mock.patch("scrapers.counciltax.parser.parse_error_message", return_value=None):
            res = m.CouncilTaxScraper().lookup("SW1A 1AA")
        self.assertEqual(res.error, "No properties found - check debug/counciltax_last.html")
        self.assertEqual((self.tmp / "debug" / "counciltax_last.html").read_text(encoding="utf-8"), html)

        with mock.patch.object(m, "sync_playwright",
                               FakePlaywright(fail_at="goto", html="<html>failed</html>")):
            res = m.CouncilTaxScraper().lookup("SW1A 1AA")
        self.assertEqual(res.error, "Council tax fetch failed: goto failed")
        self.assertEqual(sorted(p.name for p in (self.tmp / "debug").iterdir()),
                         ["counciltax_last.html"])          # still one file, overwritten
        self.assertEqual((self.tmp / "debug" / "counciltax_last.html").read_text(encoding="utf-8"),
                         "<html>failed</html>")


# ── 11a: child-maintenance run profiles ──────────────────────────────────────
class ChildMaintenanceProfileTests(_TmpDir):

    def setUp(self):
        super().setUp()
        from scrapers.child_maintenance import scraper as m
        self.m = m
        self.profiles = self.tmp / "profiles"
        for p in (mock.patch.object(m, "PROFILE_DIR", str(self.profiles)),
                  mock.patch.object(m, "upload_screenshot_to_s3_sync", return_value=URL),
                  mock.patch("dotenv.load_dotenv", return_value=False),
                  child_maintenance_result()):      # a result paragraph (batch 3)
            p.start()
            self.addCleanup(p.stop)

    def _query(self):
        from scrapers.child_maintenance.models import (
            ChildMaintenanceQuery, ChildOvernightStay, ReceivingParent)
        return ChildMaintenanceQuery(receiving_parents=[
            ReceivingParent(children=[ChildOvernightStay(name="Child")])])

    def _run(self, pw):
        """Run one job; record the profile the browser was given and what had
        happened when the folder was deleted."""
        seen = {}
        real_launch = pw.chromium.launch_persistent_context
        real_rmtree = shutil.rmtree

        def launch(user_data_dir=None, **kw):
            seen["profile"] = Path(user_data_dir)
            seen["existed_at_launch"] = Path(user_data_dir).is_dir()
            return real_launch(user_data_dir=user_data_dir, **kw)

        def rmtree(path, *a, **kw):
            seen.setdefault("deleted", []).append(Path(path))
            seen["events_at_delete"] = list(pw.events)
            return real_rmtree(path, *a, **kw)

        pw.chromium.launch_persistent_context = launch
        with mock.patch.object(self.m, "sync_playwright", pw), \
                mock.patch.object(self.m.shutil, "rmtree", rmtree):
            out = self.m.ChildMaintenanceScraper(headless=True).scrape(self._query())
        return out, seen

    def _runs_left(self):
        return sorted(p.name for p in self.profiles.glob("run_*")) if self.profiles.exists() else []

    def test_a_successful_run_removes_its_profile_after_playwright_stopped(self):
        pw = FakePlaywright(page_url="https://cm.example.invalid/your-calculation")
        out, seen = self._run(pw)
        self.assertIsNone(out.error)
        self.assertTrue(seen["existed_at_launch"])
        self.assertEqual(seen["deleted"], [seen["profile"]])
        self.assertEqual(seen["events_at_delete"][-2:], ["close:context", "close:playwright"])
        self.assertEqual(self._runs_left(), [])

    def test_a_failed_run_also_removes_its_profile(self):
        for step in ("start", "launch_persistent_context", "new_page", "goto"):
            with self.subTest(step=step):
                pw = FakePlaywright(fail_at=step)
                out, seen = self._run(pw)
                self.assertEqual(out.error, f"{step} failed")      # unchanged error
                self.assertEqual(self._runs_left(), [])
                self.assertEqual(len(seen["deleted"]), 1)
                if step != "start":
                    self.assertIn("close:playwright", seen["events_at_delete"])

    def test_other_folders_and_older_run_profiles_are_left_alone(self):
        (self.profiles / "run_20260101_000000_000000").mkdir(parents=True)
        (self.profiles / "run_20260101_000000_000000" / "Cookies").write_text("x")
        (self.profiles / "default").mkdir()
        (self.profiles / "notes.txt").write_text("keep")
        pw = FakePlaywright(page_url="https://cm.example.invalid/your-calculation")
        self._run(pw)
        self.assertEqual(sorted(p.name for p in self.profiles.iterdir()),
                         ["default", "notes.txt", "run_20260101_000000_000000"])
        self.assertTrue((self.profiles / "run_20260101_000000_000000" / "Cookies").exists())

    def test_runs_started_in_the_same_microsecond_get_their_own_folders(self):
        fixed = datetime(2026, 12, 24, 12, 0, 0, 123456, tzinfo=timezone.utc)

        class _Frozen(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed

        profiles, lock = [], threading.Lock()
        inside = threading.Barrier(8, timeout=30)

        def job(_):
            pw = FakePlaywright(page_url="https://cm.example.invalid/your-calculation")
            real_launch = pw.chromium.launch_persistent_context

            def launch(user_data_dir=None, **kw):
                with lock:
                    profiles.append(user_data_dir)
                inside.wait()            # all 8 browsers "open" at once
                return real_launch(user_data_dir=user_data_dir, **kw)
            pw.chromium.launch_persistent_context = launch
            with mock.patch.object(self.m, "sync_playwright", pw):
                return self.m.ChildMaintenanceScraper(headless=True).scrape(self._query()).error

        with mock.patch.object(self.m, "datetime", _Frozen):
            with ThreadPoolExecutor(max_workers=8) as pool:
                errors = list(pool.map(job, range(8)))
        self.assertEqual(errors, [None] * 8)
        self.assertEqual(len(set(profiles)), 8)
        for p in profiles:
            self.assertRegex(Path(p).name, r"^run_20261224_120000_123456_[0-9a-f]{8}$")
        self.assertEqual(self._runs_left(), [])

    def test_the_guard_never_deletes_outside_the_profile_directory(self):
        outside = self.tmp / "run_elsewhere"
        outside.mkdir()
        not_a_run = self.profiles / "default"
        not_a_run.mkdir(parents=True)
        with self.assertLogs(self.m.logger, logging.ERROR):
            self.m._remove_run_profile(outside)
        with self.assertLogs(self.m.logger, logging.ERROR):
            self.m._remove_run_profile(not_a_run)
        self.assertTrue(outside.exists() and not_a_run.exists())

    def test_a_folder_that_cannot_be_removed_is_left_with_a_warning(self):
        pw = FakePlaywright(page_url="https://cm.example.invalid/your-calculation")
        with mock.patch.object(self.m.shutil, "rmtree"), \
                mock.patch.object(self.m, "sync_playwright", pw), \
                self.assertLogs(self.m.logger, logging.WARNING) as logs:
            out = self.m.ChildMaintenanceScraper(headless=True).scrape(self._query())
        self.assertIsNone(out.error)                    # the job is not failed
        self.assertTrue(any("could not be fully removed" in r for r in logs.output))
        self.assertEqual(len(self._runs_left()), 1)

    @unittest.skipUnless(_chromium_installed(), "Playwright Chromium not installed")
    def test_real_chromium_profile_is_removed_after_the_browser_closed(self):
        # A real persistent context fills the folder (and on Windows locks its
        # files until the browser exits). The first navigation is failed, so
        # no network is reached.
        from playwright.sync_api._generated import Page
        with mock.patch.object(Page, "goto", side_effect=RuntimeError("injected")):
            out = self.m.ChildMaintenanceScraper(headless=True).scrape(self._query())
        self.assertEqual(out.error, "injected")
        self.assertEqual(self._runs_left(), [])


# ── 11b: LR Business Gateway stored results ──────────────────────────────────
class LrBgStoredResultTests(_TmpDir):

    def setUp(self):
        super().setUp()
        from scrapers.landregistry_bg import service
        self.s = service
        self.results = self.tmp / "results"
        self.lock_dir = self.tmp / "locks"
        self.lock_dir.mkdir()
        p = mock.patch.object(service, "RESULTS_DIR", str(self.results))
        p.start()
        self.addCleanup(p.stop)

    def _locked(self):
        # create=True only so this file can also be run against the pre-11b code.
        return mock.patch.object(self.s, "_lock_dir", return_value=str(self.lock_dir), create=True)

    def _path(self, mid="ABC123"):
        return self.results / f"{mid}.json"

    def test_the_stored_bytes_are_unchanged(self):
        res = {"code": "ok", "address": "1 High St £", "n": [1, 2]}
        with self._locked():
            self.s._store_result("ABC123", res)
        self.assertEqual(self._path().read_text(encoding="utf-8"), json.dumps(res))
        self.assertEqual(self.s.stored_result("ABC123"), res)

    def test_no_temp_file_is_left_and_no_fixed_tmp_name_is_used(self):
        names = []
        real = atomic.temp_path_for

        def rec(path):
            t = real(path)
            names.append(t.name)
            return t
        with self._locked(), mock.patch.object(atomic, "temp_path_for", rec):
            for i in range(3):
                self.s._store_result("ABC123", {"code": "in_progress", "i": i})
        self.assertEqual(len(set(names)), 3)
        self.assertNotIn("ABC123.json.tmp", names)
        self.assertEqual([p.name for p in self.results.iterdir()], ["ABC123.json"])

    def test_a_failed_write_keeps_the_previous_result_and_is_only_logged(self):
        with self._locked():
            self.s._store_result("ABC123", {"code": "in_progress"})
            with mock.patch.object(atomic, "_replace", side_effect=OSError("disk full")), \
                    self.assertLogs(self.s.logger, logging.WARNING) as logs:
                self.s._store_result("ABC123", {"code": "ok"})        # never raises
        self.assertEqual(self.s.stored_result("ABC123"), {"code": "in_progress"})
        self.assertTrue(any("Could not store the result for ABC123" in r for r in logs.output))
        self.assertEqual([p.name for p in self.results.iterdir()], ["ABC123.json"])

    def test_the_write_holds_the_shared_striped_lock_for_its_path(self):
        held = []
        real = locks.path_lock

        def rec(lock_dir, path, timeout_s=10.0, **kw):
            held.append((lock_dir, os.path.normcase(path), timeout_s))
            return real(lock_dir, path, timeout_s=timeout_s, **kw)
        with self._locked(), mock.patch.object(self.s.locks, "path_lock", rec):
            self.s._store_result("ABC123", {"code": "ok"})
        self.assertEqual(held, [(str(self.lock_dir), os.path.normcase(str(self._path())),
                                 self.s.RESULT_LOCK_TIMEOUT_S)])
        # Shared with the IDU guarded writer: one of the 16 stripe files.
        self.assertEqual([p.name for p in self.lock_dir.iterdir()],
                         [locks.stripe_lock_path(self.lock_dir, self._path()).name])

    def test_a_writer_waits_for_a_held_lock_and_then_writes(self):
        with self._locked():
            with locks.path_lock(self.lock_dir, str(self._path())):
                t = threading.Thread(target=self.s._store_result, args=("ABC123", {"code": "ok"}))
                t.start()
                time.sleep(0.3)
                self.assertFalse(self._path().exists())        # waiting, not skipped
            t.join(10)
        self.assertEqual(self.s.stored_result("ABC123"), {"code": "ok"})

    def test_without_capacity_control_the_write_still_takes_the_shared_lock(self):
        # Command line / standalone: SCRAPER_LOCK_DIR resolved as start-up does.
        from app.core import concurrency
        held = []
        real = locks.path_lock

        def rec(lock_dir, path, timeout_s=10.0, **kw):
            held.append(lock_dir)
            return real(lock_dir, path, timeout_s=timeout_s, **kw)
        env_dir = self.tmp / "cli-locks"            # does not exist yet: created
        with mock.patch.object(concurrency._state, "settings", None), \
                mock.patch.dict(os.environ, {"SCRAPER_LOCK_DIR": str(env_dir)}), \
                mock.patch.object(self.s.locks, "path_lock", rec):
            self.s._store_result("ABC123", {"code": "ok"})
        self.assertEqual(held, [str(env_dir)])
        self.assertEqual([p.name for p in env_dir.iterdir()],
                         [locks.stripe_lock_path(env_dir, self._path()).name])
        self.assertEqual(self.s.stored_result("ABC123"), {"code": "ok"})

    def test_without_capacity_control_an_uncreatable_lock_dir_writes_nothing(self):
        from app.core import concurrency
        blocker = self.tmp / "a-file"
        blocker.write_text("x")                     # a file where the directory must go
        calls, spy = self._spy_writes()
        with spy, mock.patch.object(concurrency._state, "settings", None), \
                mock.patch.dict(os.environ, {"SCRAPER_LOCK_DIR": str(blocker / "locks")}), \
                self.assertLogs(self.s.logger, logging.WARNING) as logs:
            self.s._store_result("ABC123", {"code": "ok"})
        self.assertEqual(calls, [])
        self.assertFalse(self._path().exists())
        self.assertIn("result lock not acquired (", logs.output[0])
        self.assertNotIn(str(self.tmp), logs.output[0])

    def _spy_writes(self):
        """Patch atomic_write_json with a spy that still writes."""
        calls = []
        real = self.s.atomic_write_json

        def spy(path, data, **kw):
            calls.append(data)
            return real(path, data, **kw)
        return calls, mock.patch.object(self.s, "atomic_write_json", spy)

    def _assert_safe_log(self, messages):
        text = " ".join(messages)
        self.assertIn("Could not store the result for ABC123", text)
        # Neither the lock or results paths nor any result content.
        for secret in (str(self.tmp), "new-owner", "Flat 1"):
            self.assertNotIn(secret, text)

    def test_a_lock_not_acquired_in_time_writes_nothing(self):
        with self._locked():
            self.s._store_result("ABC123", {"code": "in_progress"})
        calls, spy = self._spy_writes()
        warnings = _Warnings(self.s.logger)
        self.addCleanup(warnings.remove)
        with self._locked(), spy, mock.patch.object(self.s, "RESULT_LOCK_TIMEOUT_S", 0.2):
            # Another writer holds the lock for this result for the whole attempt.
            with locks.path_lock(self.lock_dir, str(self._path())):
                self.s._store_result("ABC123", {"code": "ok", "owner": "new-owner",
                                                "address": "Flat 1"})      # never raises
        self.assertEqual(calls, [])                                     # no unlocked write
        self.assertEqual(self.s.stored_result("ABC123"), {"code": "in_progress"})
        self.assertEqual([p.name for p in self.results.iterdir()], ["ABC123.json"])
        self.assertTrue(any("result lock not acquired (TimeoutError); result not stored" in m
                            for m in warnings.messages), warnings.messages)
        self._assert_safe_log(warnings.messages)

    def test_an_unusable_lock_directory_writes_nothing(self):
        calls, spy = self._spy_writes()
        warnings = _Warnings(self.s.logger)
        self.addCleanup(warnings.remove)
        missing = self.tmp / "missing-lock-dir"
        with spy, mock.patch.object(self.s, "_lock_dir", return_value=str(missing)):
            self.s._store_result("ABC123", {"code": "ok", "owner": "new-owner"})
        self.assertEqual(calls, [])
        self.assertFalse(self._path().exists())
        # Nothing stored (batch 3, F10: no record reads "unknown", never "not found").
        self.assertEqual(self.s.stored_result("ABC123")["error"], self.s.MSG_NO_RECORD)
        self.assertTrue(any("result lock not acquired (" in m for m in warnings.messages),
                        warnings.messages)
        self._assert_safe_log(warnings.messages)

    def test_an_error_reading_the_lock_setting_writes_nothing(self):
        calls, spy = self._spy_writes()
        with spy, mock.patch.object(self.s, "_lock_dir", side_effect=RuntimeError("boom")), \
                self.assertLogs(self.s.logger, logging.WARNING) as logs:
            self.s._store_result("ABC123", {"code": "ok"})
        self.assertEqual(calls, [])
        self.assertFalse(self._path().exists())
        self.assertIn("result lock not acquired (RuntimeError); result not stored", logs.output[0])

    def test_a_failed_lock_never_falls_back_to_an_unlocked_write_in_order(self):
        # order(): its in_progress marker fails to lock -> nothing stored and,
        # since batch 3 F10-a, nothing sent: the busy reply (before: the order
        # still ran without its marker).
        calls, spy = self._spy_writes()
        fake_order = mock.Mock(return_value={**self.s._empty_result("REF"), "code": "ok"})
        with spy, mock.patch.object(self.s, "_lock_dir", return_value=str(self.tmp / "missing")), \
                mock.patch.object(self.s, "_order", fake_order):
            out = self.s.order("REF", title_number="AB123", message_id="ABC123")
        self.assertEqual((out["code"], out["stage"]), ("unreachable", ""))
        fake_order.assert_not_called()
        self.assertEqual(calls, [])
        self.assertFalse(self._path().exists())

    def test_the_lock_dir_comes_from_the_running_capacity_control(self):
        from app.core import concurrency
        fake = mock.Mock(lock_dir=self.lock_dir)
        with mock.patch.object(concurrency._state, "settings", fake):
            self.assertEqual(self.s._lock_dir(), str(self.lock_dir))
        # Not started: the SCRAPER_LOCK_DIR setting, resolved like start-up.
        with mock.patch.object(concurrency._state, "settings", None), \
                mock.patch.dict(os.environ, {"SCRAPER_LOCK_DIR": str(self.tmp / "x")}):
            self.assertEqual(self.s._lock_dir(), str(self.tmp / "x"))
        self.assertTrue((self.tmp / "x").is_dir())

    def test_order_keeps_its_write_order_and_never_holds_the_lock_during_the_order(self):
        written, free_during_order = [], []
        real = self.s.atomic_write_json

        def rec(path, data, **kw):
            written.append(data.get("code"))
            return real(path, data, **kw)

        def fake_order(*a, **kw):
            # Another writer can take the lock for this path while HMLR is "called".
            with locks.path_lock(self.lock_dir, str(self._path()), timeout_s=0.2):
                free_during_order.append(True)
            return {**self.s._empty_result("REF"), "code": "ok"}

        with self._locked(), mock.patch.object(self.s, "atomic_write_json", rec), \
                mock.patch.object(self.s, "_order", fake_order):
            out = self.s.order("REF", title_number="AB123", message_id="ABC123")
        self.assertEqual(written, ["in_progress", "ok"])
        self.assertEqual(free_during_order, [True])
        self.assertEqual(out["code"], "ok")
        self.assertEqual(self.s.stored_result("ABC123")["code"], "ok")

    def test_concurrent_writers_never_leave_an_unreadable_result(self):
        payloads = [{"code": "ok", "writer": w, "pad": "x" * 5000} for w in range(8)]
        warnings = _Warnings(self.s.logger)
        self.addCleanup(warnings.remove)
        with self._locked():
            self.s._store_result("ABC123", payloads[0])
            stop = threading.Event()
            bad = []

            def reader():
                while not stop.is_set():
                    got = self.s.stored_result("ABC123")
                    if got not in payloads:
                        bad.append(got.get("error", got))

            r = threading.Thread(target=reader)
            r.start()
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(lambda p: [self.s._store_result("ABC123", p) for _ in range(50)],
                              payloads))
            stop.set()
            r.join()
        # A Windows reader can meet the file mid-replace (PermissionError): that
        # is the old behaviour of stored_result on Windows, never a torn file.
        # Since batch 3 (F10-c) it reads "unknown" and logs the error type only.
        self.assertEqual([b for b in bad if b != self.s.MSG_STORED_UNREADABLE], [])
        unread = [m for m in warnings.messages if "could not be read" in m]
        self.assertEqual([m for m in unread if "(PermissionError)" not in m], [])
        # The old shared "<path>.tmp" made concurrent writes fail ("Could not
        # store the result"): a lost copy is a possible second paid order.
        self.assertEqual([m for m in warnings.messages if "Could not store" in m], [])
        self.assertIn(self.s.stored_result("ABC123"), payloads)
        self.assertEqual([p.name for p in self.results.iterdir()], ["ABC123.json"])

    def test_two_processes_writing_one_result_end_with_a_valid_file(self):
        self.results.mkdir()
        start, done = SPAWN.Event(), SPAWN.Queue()
        procs = [SPAWN.Process(target=_phase4_child.lr_bg_store_results,
                               args=(str(self.results), str(self.lock_dir), "ABC123", tag,
                                     100, start, done))
                 for tag in ("p1", "p2")]
        for p in procs:
            p.start()
        start.set()
        tags = sorted(done.get(timeout=120) for _ in procs)
        for p in procs:
            p.join(60)
        self.assertEqual(tags, ["p1", "p2"])
        self.assertEqual([p.exitcode for p in procs], [0, 0])
        final = self.s.stored_result("ABC123")
        self.assertEqual(final["code"], "ok")
        self.assertIn(final["writer"], ("p1", "p2"))
        self.assertEqual(final["i"], 99)                      # each writer's last write
        self.assertEqual([p.name for p in self.results.iterdir()], ["ABC123.json"])


# ── 11b: PropertyData cache ──────────────────────────────────────────────────
class PropertyDataCacheTests(_TmpDir):

    def _client(self, days=7):
        from scrapers.propertydata.client import PropertyDataClient
        return PropertyDataClient(api_key="test-key", cache_days=days, cache_dir=self.tmp,
                                  session=mock.Mock())

    def test_the_cached_bytes_are_unchanged(self):
        c = self._client()
        path = c._cache_file("/valuation-sale", {"postcode": "SW1A 1AA"})
        body = {"status": "success", "result": {"estimate": 500000, "note": "£"}}
        c._write_cache(path, body)
        self.assertEqual(path.read_text(encoding="utf-8"), json.dumps(body))
        self.assertEqual(c._read_cache(path), body)
        self.assertEqual([p.name for p in self.tmp.iterdir()], [path.name])

    def test_two_threads_of_one_worker_never_share_a_temp_file(self):
        c = self._client()
        path = c._cache_file("/valuation-sale", {"postcode": "SW1A 1AA"})
        bodies = [{"status": "success", "who": i, "pad": "y" * 20000} for i in range(8)]
        from scrapers.propertydata import client as m
        warnings = _Warnings(m.logger)
        self.addCleanup(warnings.remove)
        c._write_cache(path, bodies[0])
        stop, bad = threading.Event(), []

        def reader():
            while not stop.is_set():
                try:
                    got = json.loads(path.read_text(encoding="utf-8"))
                except PermissionError:
                    continue
                except ValueError:
                    bad.append("torn")
                    continue
                if got not in bodies:
                    bad.append("unknown")

        r = threading.Thread(target=reader)
        r.start()
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda b: [c._write_cache(path, b) for _ in range(25)], bodies))
        stop.set()
        r.join()
        self.assertEqual(bad, [])
        # The old pid-only temp name was shared by the threads: writes failed.
        self.assertEqual(warnings.messages, [])
        self.assertIn(c._read_cache(path), bodies)
        self.assertEqual([p.name for p in self.tmp.iterdir()], [path.name])

    def test_a_write_error_is_logged_not_raised_as_before(self):
        from scrapers.propertydata import client as m
        c = self._client()
        path = c._cache_file("/x", {"a": 1})
        with mock.patch.object(atomic, "_replace", side_effect=OSError("disk full")), \
                self.assertLogs(m.logger, logging.WARNING) as logs:
            c._write_cache(path, {"status": "success"})
        self.assertTrue(any("Could not cache PropertyData answer" in r for r in logs.output))
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_caching_off_writes_nothing(self):
        c = self._client(days=0)
        c._write_cache(c._cache_file("/x", {"a": 1}), {"status": "success"})
        self.assertEqual(list(self.tmp.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
