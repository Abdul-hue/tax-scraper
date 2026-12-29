"""Phase 4, checkpoint 2 (4b-2 "P4b-simple", Stage 11f).

Browser cleanup on failure for council tax, LPS, EIIR, Nationwide,
PropertyData evidence and child maintenance. Each scraper has its own test
class (so a failure points to one scraper), with the same checks:

- a failure at each start step (Playwright start, launch, context, page)
  closes what was already opened and gives the same error as before;
- a later failure (navigation or screenshot) closes everything and gives the
  same error as before;
- a close error after an earlier error keeps the earlier error;
- a close error after a success behaves exactly as before;
- a successful job closes everything;
- 50 failing jobs on one reused executor thread leave nothing open, and a
  successful job then runs on that thread;
- with real local headless Chromium: after a failed job, the same thread
  can start Playwright again (L9). Only about:blank is opened.

Fake Playwright (``tests/_fake_playwright.py``) everywhere else. S3 uploads,
HTTP and page parsing are mocked where a successful job needs them. Files the
scrapers write (debug HTML, profiles) go to a temporary directory. No network.

Run from backend/:
    pytest tests/test_phase4_browser_cleanup.py -v
"""
from __future__ import annotations

import contextlib
import logging
import os
import shutil
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests import _fake_playwright as fp  # noqa: E402
from tests._fake_playwright import FakePlaywright  # noqa: E402

URL = "https://s3.example.invalid/evidence.png"


def _chromium_installed() -> bool:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            return Path(p.chromium.executable_path).exists()
    except Exception:
        return False


CHROMIUM = _chromium_installed()


class _Logs(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.messages: list[str] = []

    def emit(self, record):
        self.messages.append(record.getMessage())


class _CleanupChecks:
    """Shared checks. A concrete class sets the attributes below and defines
    ``entry()``, ``patches(pw, success)``, ``seen_error(out, logs)`` and
    ``succeeded(out)``."""

    module = None                 # the scraper module (its logger is watched)
    start_steps: list[str] = []
    later_step = "goto"
    later_error = "goto failed"   # what the caller sees after `later_step` fails
    closes_kind = "browser"       # what the scraper closes itself
    success_url: str | None = None

    # ── fixture ──────────────────────────────────────────────────────────────
    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp(prefix="phase4_cleanup_"))
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        old_cwd = os.getcwd()
        os.chdir(self.tmpdir)                 # debug/*.html lands here
        self.addCleanup(os.chdir, old_cwd)
        for p in (mock.patch("dotenv.load_dotenv", return_value=False),
                  mock.patch("time.sleep")):
            p.start()
            self.addCleanup(p.stop)

    def run_job(self, pw: FakePlaywright, success: bool = False):
        logs = _Logs()
        self.module.logger.addHandler(logs)
        try:
            with contextlib.ExitStack() as stack:
                for cm in self.patches(pw, success):
                    stack.enter_context(cm)
                out = self.entry()
        finally:
            self.module.logger.removeHandler(logs)
        return out, logs.messages

    def fake(self, **kw):
        kw.setdefault("page_url", self.success_url)
        return FakePlaywright(**kw)

    def start_error(self, step):
        return f"{step} failed"

    # ── checks ───────────────────────────────────────────────────────────────
    def test_a_failure_at_each_start_step_closes_everything(self):
        for step in self.start_steps:
            with self.subTest(step=step):
                pw = self.fake(fail_at=step)
                out, logs = self.run_job(pw)
                self.assertFalse(self.succeeded(out))
                self.assertEqual(self.seen_error(out, logs), self.start_error(step))
                self.assertEqual(pw.open_objects(), [])
                closes = pw.closes()
                self.assertEqual(len(closes), len(set(closes)), closes)
                if step != "start":
                    self.assertEqual(closes[-1], "playwright")   # stopped last

    def test_a_later_failure_closes_everything(self):
        pw = self.fake(fail_at=self.later_step)
        out, logs = self.run_job(pw)
        self.assertEqual(self.seen_error(out, logs), self.later_error)
        self.assertEqual(pw.open_objects(), [])
        self.assertEqual(pw.closes(), [self.closes_kind, "playwright"])

    def test_a_close_error_after_an_earlier_error_keeps_the_earlier_error(self):
        pw = self.fake(fail_at=self.later_step, fail_close={self.closes_kind})
        out, logs = self.run_job(pw)
        self.assertEqual(self.seen_error(out, logs), self.later_error)
        self.assertIn("playwright", pw.closes())
        self.assertTrue(any(f"Error closing the {self.closes_label}" in m for m in logs), logs)

    def test_a_close_error_after_a_success_behaves_as_before(self):
        pw = self.fake(fail_close={self.closes_kind})
        out, logs = self.run_job(pw, success=True)
        self.assertEqual(self.seen_error(out, logs), f"{self.closes_kind} close failed")
        self.assertIn("playwright", pw.closes())

    def test_a_successful_job_closes_everything(self):
        pw = self.fake()
        out, _ = self.run_job(pw, success=True)
        self.assertTrue(self.succeeded(out), out)
        self.assertEqual(pw.open_objects(), [])
        self.assertEqual(pw.closes(), [self.closes_kind, "playwright"])

    def test_fifty_failures_then_a_success_on_one_thread(self):
        steps = self.start_steps + [self.later_step]
        fakes, threads = [], set()

        def job(step):
            threads.add(threading.get_ident())
            pw = self.fake(fail_at=step)
            fakes.append(pw)
            out, _ = self.run_job(pw, success=step is None)
            return self.succeeded(out)

        with ThreadPoolExecutor(max_workers=1) as pool:
            failed = [pool.submit(job, steps[i % len(steps)]).result() for i in range(50)]
            last = pool.submit(job, None).result()
        self.assertEqual(failed, [False] * 50)
        self.assertTrue(last)
        self.assertEqual(len(threads), 1)
        self.assertEqual(sum(len(pw.open_objects()) for pw in fakes), 0)

    @unittest.skipUnless(CHROMIUM, "Playwright Chromium not installed")
    def test_real_chromium_thread_starts_again_after_a_failed_job(self):
        outcome = {}

        def body():
            try:
                with contextlib.ExitStack() as stack:
                    for cm in self.real_failure_patches():
                        stack.enter_context(cm)
                    out = self.entry()
                outcome["failed"] = not self.succeeded(out)
                from playwright.sync_api import sync_playwright
                with sync_playwright() as p:          # same thread, fresh start
                    browser = p.chromium.launch(headless=True)
                    try:
                        outcome["page"] = browser.new_page().url
                    finally:
                        browser.close()
            except BaseException as exc:              # reported to the test thread
                outcome["error"] = repr(exc)

        t = threading.Thread(target=body)
        t.start()
        t.join(180)
        self.assertNotIn("error", outcome)
        self.assertTrue(outcome.get("failed"))
        self.assertEqual(outcome.get("page"), "about:blank")

    def real_failure_patches(self):
        from playwright.sync_api._generated import Browser
        return [mock.patch.object(Browser, "new_context", side_effect=RuntimeError("injected"))]

    @property
    def closes_label(self):
        return "browser context" if self.closes_kind == "context" else "browser"


def _upload_patch(module):
    return mock.patch.object(module, "upload_screenshot_to_s3_sync", return_value=URL)


# ── council tax ───────────────────────────────────────────────────────────────
class CouncilTaxCleanupTests(_CleanupChecks, unittest.TestCase):
    from scrapers.counciltax import scraper as module
    start_steps = ["start", "launch", "new_context", "new_page"]
    later_error = "Council tax fetch failed: goto failed"   # after its 3 attempts

    def entry(self):
        return self.module.CouncilTaxScraper().lookup("SW1A 1AA")

    def patches(self, pw, success):
        ps = [mock.patch.object(self.module, "sync_playwright", pw), _upload_patch(self.module)]
        if success:
            # A complete row (batch 3 checks band and annual amount, §C.15.9).
            from scrapers.counciltax.models import PropertyRecord
            ps.append(mock.patch("scrapers.counciltax.parser.parse_properties",
                                 return_value=[PropertyRecord(address="1 Test Street", band="C",
                                                              annual_amount=1800.0)]))
        return ps

    def seen_error(self, out, logs):
        return out.error

    def succeeded(self, out):
        return out.error is None and out.screenshot_url == URL

    def test_the_debug_file_stays_where_it_was(self):
        out, _ = self.run_job(self.fake(), success=True)
        self.assertTrue((self.tmpdir / "debug" / "counciltax_last.html").exists())


# ── LPS ──────────────────────────────────────────────────────────────────────
class LpsCleanupTests(_CleanupChecks, unittest.TestCase):
    from scrapers.lps import scraper as module
    start_steps = ["start", "launch", "new_context", "new_page"]

    def entry(self):
        from scrapers.lps.models import LpsQuery
        return self.module.LpsScraper(headless=True).scrape(LpsQuery(postcode="BT1 1AA"))

    @staticmethod
    def _session():
        # One property and a detail page that parses cleanly (batch 3: zero
        # results and unread details are errors, §C.15.9).
        session = mock.MagicMock()
        session.post.return_value.json.return_value = [
            {"propertyId": "1", "fullAddress": "1 Test Street", "capitalValue": "£1"}]
        session.get.return_value.text = "<html></html>"
        return session

    def patches(self, pw, success):
        return [mock.patch.object(self.module, "sync_playwright", pw),
                mock.patch.object(self.module.requests, "Session", return_value=self._session()),
                _upload_patch(self.module)]

    def real_failure_patches(self):
        return super().real_failure_patches() + [
            mock.patch.object(self.module.requests, "Session", return_value=self._session())]

    # The screenshot is optional: a browser failure never sets result.error;
    # it logs a warning and leaves screenshot_url as None (as before).
    def seen_error(self, out, logs):
        self.assertEqual(out.error, "")          # LpsResult's default: no error
        if out.screenshot_url is not None:
            return None
        prefix = "Failed to capture screenshot: "
        found = [m[len(prefix):] for m in logs if m.startswith(prefix)]
        return found[-1] if found else None

    def succeeded(self, out):
        return not out.error and out.screenshot_url == URL


# ── EIIR ─────────────────────────────────────────────────────────────────────
class EiirCleanupTests(_CleanupChecks, unittest.TestCase):
    from scrapers.eiir import scraper as module
    start_steps = ["start", "launch", "new_context", "new_page"]

    def entry(self):
        from scrapers.eiir.models import EiirQuery
        return self.module.EiirScraper().search(EiirQuery(forename="Jane", surname="Doe"))

    def patches(self, pw, success):
        m = self.module
        ps = [mock.patch.object(m, "sync_playwright", pw), _upload_patch(m)]
        if success:
            ps += [
                mock.patch.object(m.EiirScraper, "_submit_search",
                                  staticmethod(lambda page, term, limit_s=None: "<html></html>")),
                mock.patch.object(m, "is_results_page", return_value=True),
                mock.patch.object(m, "parse_results", return_value=[]),
                mock.patch.object(m, "parse_total_records", return_value=0),
                mock.patch.object(m.EiirScraper, "_read_further_pages",
                                  staticmethod(lambda page, html, records, deadline=None:
                                               (records, 1, False, False))),
            ]
        return ps

    def seen_error(self, out, logs):
        return out.error

    def succeeded(self, out):
        return out.error is None and out.screenshot_url == URL


# ── Nationwide ───────────────────────────────────────────────────────────────
class NationwideCleanupTests(_CleanupChecks, unittest.TestCase):
    from scrapers.nationwide import scraper as module
    start_steps = ["start", "launch", "new_context", "new_page"]

    def entry(self):
        from scrapers.nationwide.models import NationwideQuery
        q = NationwideQuery(property_value=100000, from_year=2020, to_year=2024)
        # service.py runs _sync_scrape on the browser executor (Phase 2).
        return self.module.NationwideScraper()._sync_scrape(q)

    def patches(self, pw, success):
        m = self.module
        ps = [mock.patch.object(m, "sync_playwright", pw), _upload_patch(m)]
        if success:
            from scrapers.nationwide.models import NationwideResult
            ps += [mock.patch.object(m, "_select_location"),
                   mock.patch.object(m, "parse_results",
                                     side_effect=lambda *a: NationwideResult(percentage_change="5%"))]
        return ps

    def seen_error(self, out, logs):
        return out.error

    def succeeded(self, out):
        return out.error is None and out.screenshot_url == URL


# ── PropertyData evidence ────────────────────────────────────────────────────
class PropertyDataEvidenceCleanupTests(_CleanupChecks, unittest.TestCase):
    from scrapers.propertydata import evidence as module
    start_steps = ["start", "launch", "new_context", "new_page"]
    later_step = "screenshot"
    later_error = "screenshot failed"

    def entry(self):
        from scrapers.propertydata.models import PropertyValuation
        return self.module.render_evidence(PropertyValuation(postcode="SW1A 1AA"))

    def patches(self, pw, success):
        # render_evidence imports both inside the function.
        return [mock.patch("playwright.sync_api.sync_playwright", pw),
                mock.patch("app.core.s3.upload_screenshot_to_s3_sync", return_value=URL),
                mock.patch.object(self.module, "LOCAL_DIR", self.tmpdir / "screenshots")]

    def start_error(self, step):
        if step == "launch":            # it tries Chromium, then Chrome, then Edge
            return ("no browser to render evidence: chromium: launch failed; "
                    "chrome: launch failed; msedge: launch failed")
        return super().start_error(step)

    def real_failure_patches(self):
        from playwright.sync_api._generated import Browser
        return [mock.patch.object(Browser, "new_page", side_effect=RuntimeError("injected"))]

    # Evidence is optional: a failure returns None and logs a warning (as before).
    def seen_error(self, out, logs):
        if out is not None:
            return None
        prefix = "PropertyData evidence screenshot failed (non-fatal): "
        found = [m[len(prefix):] for m in logs if m.startswith(prefix)]
        return found[-1] if found else None

    def succeeded(self, out):
        return out == URL


# ── child maintenance ────────────────────────────────────────────────────────
class ChildMaintenanceCleanupTests(_CleanupChecks, unittest.TestCase):
    from scrapers.child_maintenance import scraper as module
    start_steps = ["start", "launch_persistent_context", "new_page"]
    closes_kind = "context"
    # The fake page stays on the calculation page, so the flow goes straight
    # to reading the result (one result paragraph since batch 3).
    success_url = "https://child-maintenance.example.invalid/your-calculation"

    def setUp(self):
        super().setUp()
        p = mock.patch.object(self.module, "PROFILE_DIR", str(self.tmpdir / "profiles"))
        p.start()
        self.addCleanup(p.stop)

    def entry(self):
        from scrapers.child_maintenance.models import (
            ChildMaintenanceQuery, ChildOvernightStay, ReceivingParent)
        q = ChildMaintenanceQuery(receiving_parents=[
            ReceivingParent(children=[ChildOvernightStay(name="Child")])])
        return self.module.ChildMaintenanceScraper(headless=True).scrape(q)

    def patches(self, pw, success):
        return [mock.patch.object(self.module, "sync_playwright", pw),
                _upload_patch(self.module), fp.child_maintenance_result()]

    def real_failure_patches(self):
        # A persistent context opens with a page already, so fail the first
        # navigation instead (no network is reached).
        from playwright.sync_api._generated import Page
        return [mock.patch.object(Page, "goto", side_effect=RuntimeError("injected"))]

    def seen_error(self, out, logs):
        return out.error

    def succeeded(self, out):
        return out.error is None and out.screenshot_url == URL

    def test_each_run_removes_its_own_profile(self):
        # Added by checkpoint 3 (11a); detail in tests/test_phase4_file_safety.py.
        self.run_job(self.fake(), success=True)
        self.run_job(self.fake(fail_at="goto"))
        self.assertEqual(len(list((self.tmpdir / "profiles").glob("run_*"))), 0)


# ── the shared helper ─────────────────────────────────────────────────────────
class CloseHelperTests(unittest.TestCase):
    def setUp(self):
        from scrapers.common.cleanup import close_quietly_on_error
        self.close = close_quietly_on_error
        self.log = logging.getLogger("test.cleanup")

    def test_none_is_ignored(self):
        self.close(None, "browser", self.log)

    def test_a_clean_close_after_success(self):
        obj = mock.Mock()
        self.close(obj, "browser", self.log)
        obj.close.assert_called_once_with()

    def test_a_close_error_after_success_is_raised(self):
        obj = mock.Mock()
        obj.close.side_effect = RuntimeError("close failed")
        with self.assertRaisesRegex(RuntimeError, "close failed"):
            self.close(obj, "browser", self.log)

    def test_a_close_error_during_an_error_is_logged_and_the_error_kept(self):
        obj = mock.Mock()
        obj.close.side_effect = RuntimeError("close failed")
        with self.assertLogs(self.log, logging.WARNING) as logs:
            with self.assertRaisesRegex(ValueError, "original"):
                try:
                    raise ValueError("original")
                finally:
                    self.close(obj, "browser", self.log)
        self.assertIn("Error closing the browser after an earlier error", logs.output[0])
        self.assertIn("close failed", logs.output[0])

    def test_keyboard_interrupt_from_close_is_never_swallowed(self):
        obj = mock.Mock()
        obj.close.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            try:
                raise ValueError("original")
            finally:
                self.close(obj, "browser", self.log)


if __name__ == "__main__":
    unittest.main()
