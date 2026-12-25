"""Phase 4, checkpoint 1 (4b-1 "P4b-taxman", Stage 11f; and Q28).

``ListenToTaxmanScraper.__init__`` started Playwright, launched Chromium and
opened a context and page with no cleanup: a failure part-way through left
them running, because the caller's ``with`` never reaches ``__exit__`` when
the constructor raises. ``close()`` also skipped ``pw.stop()`` when closing
the browser failed. A Playwright left running on a browser-executor thread
breaks the next job on that thread (L9).

Q28: ``output/taxman_{salary}.json`` was overwritten by two jobs with the
same salary; it now carries the Stage 2 unique stamp.

Fake Playwright everywhere except one test (``ThreadReuseTests``), which
starts real local headless Chromium and opens nothing but about:blank. No
network, no S3 upload.

Run from backend/:
    pytest tests/test_phase4_taxman.py -v
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scrapers import listentotaxman as m  # noqa: E402
from tests._fake_playwright import FakePlaywright, Injected  # noqa: E402

INIT_STEPS = ["start", "launch", "new_context", "new_page"]


class _Base(unittest.TestCase):
    def setUp(self):
        p = mock.patch("dotenv.load_dotenv", return_value=False)
        p.start()
        self.addCleanup(p.stop)
        self.tmpdir = Path(tempfile.mkdtemp(prefix="phase4_taxman_"))
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)

    def _build(self, pw: FakePlaywright, **kw):
        with mock.patch.object(m, "sync_playwright", pw):
            return m.ListenToTaxmanScraper(headless=True, output_dir=self.tmpdir, **kw)


# ── the constructor cleans up a partial start ─────────────────────────────────
class ConstructorCleanupTests(_Base):

    def _fail(self, step, fail_close=()):
        pw = FakePlaywright(fail_at=step, fail_close=fail_close)
        with self.assertRaises(Injected) as cm:
            self._build(pw)
        return pw, cm.exception

    def test_start_failure_opens_nothing(self):
        pw, exc = self._fail("start")
        self.assertEqual(str(exc), "start failed")
        self.assertEqual(pw.events, [])

    def test_launch_failure_stops_playwright(self):
        pw, exc = self._fail("launch")
        self.assertEqual(str(exc), "launch failed")
        self.assertEqual(pw.closes(), ["playwright"])
        self.assertEqual(pw.open_objects(), [])

    def test_new_context_failure_closes_the_browser_then_stops_playwright(self):
        pw, exc = self._fail("new_context")
        self.assertEqual(str(exc), "new_context failed")
        self.assertEqual(pw.closes(), ["browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])

    def test_new_page_failure_closes_everything_in_reverse_order(self):
        # Closing the browser closes its context with it (as before: close()
        # never closed the context on its own).
        pw, exc = self._fail("new_page")
        self.assertEqual(str(exc), "new_page failed")
        self.assertEqual(pw.closes(), ["browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])

    def test_each_object_is_closed_exactly_once(self):
        for step in INIT_STEPS:
            with self.subTest(step=step):
                pw, _ = self._fail(step)
                closes = pw.closes()
                self.assertEqual(len(closes), len(set(closes)), closes)

    def test_a_close_error_never_replaces_the_original_error(self):
        pw, exc = self._fail("new_page", fail_close={"browser"})
        self.assertEqual(str(exc), "new_page failed")
        self.assertIn("playwright", pw.closes())     # still stopped
        self.assertEqual(pw.open_objects(), [])

    def test_a_keyboard_interrupt_also_cleans_up(self):
        class _Interrupting(FakePlaywright):
            def _maybe_fail(self, step):
                if step == "new_context":
                    raise KeyboardInterrupt
        pw = _Interrupting()
        with self.assertRaises(KeyboardInterrupt):
            self._build(pw)
        self.assertEqual(pw.closes(), ["browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])

    def test_the_constructor_still_logs_the_same_ready_messages(self):
        pw = FakePlaywright()
        with self.assertLogs(m.logger, logging.INFO) as logs:
            s = self._build(pw)
        s.close()
        ready = [r for r in logs.output if "ListenToTaxmanScraper ready" in r]
        self.assertEqual(len(ready), 2)


# ── close() and later steps ───────────────────────────────────────────────────
class CloseTests(_Base):

    def test_successful_start_then_close_closes_everything(self):
        pw = FakePlaywright()
        s = self._build(pw)
        self.assertEqual(pw.open_objects(), ["browser", "context", "page", "playwright"])
        with self.assertLogs(m.logger, logging.INFO) as logs:
            s.close()
        self.assertEqual(pw.closes(), ["browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])
        self.assertTrue(any("Browser closed." in r for r in logs.output))

    def test_close_twice_is_harmless(self):
        pw = FakePlaywright()
        s = self._build(pw)
        s.close()
        s.close()
        self.assertEqual(pw.closes(), ["browser", "playwright"])

    def test_a_browser_close_error_is_logged_and_playwright_still_stops(self):
        pw = FakePlaywright(fail_close={"browser"})
        s = self._build(pw)
        with self.assertLogs(m.logger, logging.WARNING) as logs:
            s.close()                                 # never raises
        self.assertEqual(pw.closes(), ["browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])
        self.assertTrue(any("Error during close" in r for r in logs.output))
        self.assertFalse(any("Browser closed." in r for r in logs.output))

    def test_a_playwright_stop_error_is_logged_not_raised(self):
        pw = FakePlaywright(fail_close={"playwright"})
        s = self._build(pw)
        with self.assertLogs(m.logger, logging.WARNING):
            s.close()
        self.assertEqual(pw.open_objects(), [])

    def test_a_navigation_failure_is_returned_and_the_with_block_closes_all(self):
        pw = FakePlaywright(fail_at="goto")
        with mock.patch.object(m, "sync_playwright", pw), mock.patch("time.sleep"):
            with m.ListenToTaxmanScraper(headless=True, output_dir=self.tmpdir,
                                         retry_limit=0) as s:
                result = s.scrape(m.ScrapeConfig(), screenshot=True)
        self.assertEqual(result.error, "goto failed")      # today's error result
        self.assertEqual(pw.open_objects(), [])
        self.assertEqual(list(self.tmpdir.iterdir()), [])  # no JSON on a failure

    def test_a_screenshot_failure_inside_the_with_block_closes_all(self):
        pw = FakePlaywright(fail_at="screenshot")
        with mock.patch.object(m, "sync_playwright", pw), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync") as upload:
            with self.assertRaises(Injected):
                with m.ListenToTaxmanScraper(headless=True, output_dir=self.tmpdir) as s:
                    s._take_screenshot(30000)
        upload.assert_not_called()
        self.assertEqual(pw.open_objects(), [])


# ── repeated failures on one reused executor thread ───────────────────────────
class RepeatedFailureTests(_Base):

    def test_fifty_failing_jobs_leave_nothing_open_and_the_next_job_runs(self):
        fakes: list[FakePlaywright] = []
        threads: set[int] = set()

        def job(step):
            threads.add(threading.get_ident())
            pw = FakePlaywright(fail_at=step)
            fakes.append(pw)
            with mock.patch.object(m, "sync_playwright", pw):
                try:
                    with m.ListenToTaxmanScraper(headless=True, output_dir=self.tmpdir):
                        return "ok"
                except Injected:
                    return "failed"

        with ThreadPoolExecutor(max_workers=1) as pool:
            outcomes = [pool.submit(job, INIT_STEPS[i % 4]).result() for i in range(50)]
            last = pool.submit(job, None).result()
        self.assertEqual(outcomes, ["failed"] * 50)
        self.assertEqual(last, "ok")
        self.assertEqual(len(threads), 1)
        self.assertEqual(sum(len(pw.open_objects()) for pw in fakes), 0)


# ── L9 with real Chromium ─────────────────────────────────────────────────────
def _chromium_installed() -> bool:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            return Path(p.chromium.executable_path).exists()
    except Exception:
        return False


@unittest.skipUnless(_chromium_installed(), "Playwright Chromium not installed")
class ThreadReuseTests(_Base):
    """A thread whose taxman scraper failed to start must be able to start one
    again (browser-executor threads are reused). Real local headless Chromium;
    nothing is opened but about:blank."""

    def test_same_thread_starts_again_after_a_failed_start(self):
        from playwright.sync_api._generated import Browser
        outcome = {}

        def body():
            try:
                with mock.patch.object(Browser, "new_context",
                                       side_effect=RuntimeError("injected")):
                    try:
                        m.ListenToTaxmanScraper(headless=True, output_dir=self.tmpdir)
                    except RuntimeError as exc:
                        outcome["first"] = str(exc)
                with m.ListenToTaxmanScraper(headless=True, output_dir=self.tmpdir) as s:
                    outcome["page"] = s._page.url
            except BaseException as exc:      # reported to the test thread
                outcome["error"] = repr(exc)

        t = threading.Thread(target=body)
        t.start()
        t.join(120)
        self.assertEqual(outcome.get("first"), "injected")
        self.assertNotIn("error", outcome)
        self.assertEqual(outcome.get("page"), "about:blank")


# ── Q28: unique JSON names ────────────────────────────────────────────────────
class JsonNameTests(_Base):
    NAME = re.compile(r"^taxman_30000_\d{8}_\d{6}_[0-9a-f]{8}\.json$")

    def _scraper(self):
        s = m.ListenToTaxmanScraper.__new__(m.ListenToTaxmanScraper)
        s.output_dir = self.tmpdir
        return s

    def test_two_jobs_with_the_same_salary_keep_both_files(self):
        s = self._scraper()
        a = s._save_json(m.TaxResult(config={}, scraped_at="", url="", payslip=[{"a": 1}]), 30000)
        b = s._save_json(m.TaxResult(config={}, scraped_at="", url="", payslip=[{"b": 2}]), 30000)
        self.assertNotEqual(a, b)
        for p in (a, b):
            self.assertEqual(p.parent, self.tmpdir)
            self.assertRegex(p.name, self.NAME)
        self.assertEqual(json.loads(a.read_text(encoding="utf-8")), {"payslip": [{"a": 1}]})
        self.assertEqual(json.loads(b.read_text(encoding="utf-8")), {"payslip": [{"b": 2}]})

    def test_concurrent_saves_for_one_salary_all_survive(self):
        s = self._scraper()

        def save(i):
            r = m.TaxResult(config={}, scraped_at="", url="", payslip=[{"i": i}])
            return s._save_json(r, 30000)

        with ThreadPoolExecutor(max_workers=8) as pool:
            paths = list(pool.map(save, range(40)))
        self.assertEqual(len(set(paths)), 40)
        got = sorted(json.loads(p.read_text(encoding="utf-8"))["payslip"][0]["i"] for p in paths)
        self.assertEqual(got, list(range(40)))

    def test_the_result_and_response_do_not_carry_the_json_path(self):
        # The file is written for the record only; callers never get its name.
        r = m.TaxResult(config={}, scraped_at="", url="", payslip=[{"a": 1}])
        self._scraper()._save_json(r, 30000)
        self.assertNotIn("taxman_30000", json.dumps(r.to_dict()))


if __name__ == "__main__":
    unittest.main()
