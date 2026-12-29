"""The register not showing its search form, and the gap between searches
(live test of 2026-12-29: 4 searches passed, then the next 4 waited 20s each
for a form that never came and held every browser). No network, no S3.

Run from backend/:
    pytest scrapers/eiir/tests/test_search_form.py -v
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright  # noqa: E402

from scrapers.eiir import scraper as m  # noqa: E402
from scrapers.eiir.tests.test_pagination import (  # noqa: E402
    CLIENT_DOB, SITE_ERROR_PAGE, FakeRegister, _fake_playwright)
from scrapers.mouseprice_pace import Pace  # noqa: E402

FORM = ('<title>Search</title><input id="searchTerm"><button id="searchButton" '
        'onclick="document.body.innerHTML=\'<p>done</p>\'">Search</button>')


class NoFormRegister(FakeRegister):
    """The first ``missing`` visits to the search page show no form."""

    def __init__(self, missing, error_page_shown=False, **kw):
        super().__init__(**kw)
        self.missing, self.shown, self.form_visits = missing, error_page_shown, 0

    def title(self):
        return "Blocked"

    def content(self):
        return "<html></html>" if self.url == "search" else super().content()

    def wait_for_selector(self, selector, timeout=None):
        if "searchTerm" not in selector:
            return None
        self.form_visits += 1
        if self.form_visits > self.missing:
            return mock.Mock(evaluate=lambda js: "INPUT")
        if self.shown:
            return mock.Mock(evaluate=lambda js: "BODY")
        m.time.sleep(timeout / 1000)
        raise PlaywrightTimeoutError("no form")


class SearchFormTests(unittest.TestCase):
    def run_with(self, page, seconds_per_page=0):
        clock = [1000.0]
        real = page.goto

        def goto(url, **kw):
            clock[0] += seconds_per_page
            return real(url, **kw)
        page.goto = goto
        with mock.patch.object(m, "sync_playwright", _fake_playwright(page)), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync", return_value="s3://x"), \
                mock.patch.object(m.EiirScraper, "_wait_turn", return_value=False), \
                mock.patch.object(m, "debug_artifacts_enabled", return_value=False), \
                mock.patch.object(m.time, "monotonic", lambda: clock[0]), \
                mock.patch.object(m.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s)):
            out = m.EiirScraper().lookup("Jane", "Zebedee", dob=CLIENT_DOB)
        self.seconds = clock[0] - 1000
        return out

    def test_one_missing_form_is_tried_again(self):
        out = self.run_with(NoFormRegister(1, pages=1, total=10, client_on=1))
        self.assertEqual((out.error, out.verdict), (None, "currently_in_iva"))

    def test_a_form_that_never_comes_is_an_error_within_20_seconds(self):
        page = NoFormRegister(99, pages=1, total=10)
        with self.assertLogs(m.logger, "WARNING") as logs:
            out = self.run_with(page)
        self.assertEqual(page.form_visits, 2)
        self.assertLess(self.seconds, 20)
        self.assertIn("did not show its search page", out.error)
        self.assertEqual((out.verdict or "", out.records), ("", []))
        self.assertIn("title 'Blocked'", "\n".join(logs.output))
        self.assertNotIn("Zebedee", "\n".join(logs.output))

    def test_the_sites_error_page_is_tried_four_times(self):
        page = NoFormRegister(3, error_page_shown=True, pages=1, total=10, client_on=1)
        self.assertEqual(self.run_with(page).verdict, "currently_in_iva")
        page = NoFormRegister(99, error_page_shown=True, pages=1, total=10)
        self.assertIn("did not show its search page", self.run_with(page).error)
        self.assertEqual(page.form_visits, 4)

    def test_time_lost_to_a_missing_form_never_makes_a_false_clear(self):
        out = self.run_with(NoFormRegister(1, pages=40, total=400), seconds_per_page=3)
        self.assertTrue(out.truncated)
        self.assertIn("ran out of time", out.error)


class RealBrowserTests(unittest.TestCase):
    def test_form_error_page_and_unknown_page(self):
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            for body, status, outcome in ((FORM, 200, "done"), (SITE_ERROR_PAGE, 404, True),
                                          ("<title>Wait</title><p>Checking", 403, False)):
                with self.subTest(outcome=outcome):
                    page = browser.new_page()
                    page.route("**/*", lambda route: route.fulfill(      # noqa: B023 -- used in this turn only
                        status=status, content_type="text/html", body=body))
                    started = time.monotonic()
                    with mock.patch.object(m, "FORM_WAIT_SECONDS", 2):
                        if outcome == "done":
                            self.assertIn("done", m.EiirScraper._submit_search(page, "Jane Doe"))
                        else:
                            with self.assertLogs(m.logger, "WARNING") as logs, \
                                    self.assertRaises(m.SearchFormError) as caught:
                                m.EiirScraper._submit_search(page, "Jane Doe")
                            self.assertEqual(caught.exception.answered, outcome)
                            self.assertIn(f"HTTP {status}", logs.output[0])
                    if outcome is True:             # known at once, not after the wait
                        self.assertLess(time.monotonic() - started, 1.9)
                    page.close()
            browser.close()


class GapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pace = Pace(Path(tmp.name), gap=m.GAP, site="EIIR", max_wait_s=1.5)
        for patch in (mock.patch.object(m, "PACE", self.pace),
                      mock.patch.dict(os.environ, {"EIIR_GAP_SECONDS": "1"})):
            patch.start()
            self.addCleanup(patch.stop)

    def test_searches_start_a_gap_apart_and_say_that_they_waited(self):
        self.assertFalse(m.EiirScraper._wait_turn())
        started = time.monotonic()
        self.assertTrue(m.EiirScraper._wait_turn())
        self.assertGreater(time.monotonic() - started, 0.8)

    def test_a_turn_too_far_away_goes_ahead(self):
        self.pace.refused("60")
        with self.assertLogs(m.logger, "WARNING"):
            self.assertFalse(m.EiirScraper._wait_turn())

    def test_default_and_every_try_takes_a_turn(self):
        self.assertEqual((m.GAP.default, m.GAP.maximum), (2, 10))
        page = NoFormRegister(1, error_page_shown=True, pages=1, total=10)
        with mock.patch.object(m, "sync_playwright", _fake_playwright(page)), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync", return_value="s3://x"), \
                mock.patch.object(m, "debug_artifacts_enabled", return_value=False), \
                mock.patch.object(m, "SEARCH_RETRY_PAUSES", (0, 0, 0)), \
                mock.patch.object(m.EiirScraper, "_wait_turn", return_value=False) as turn:
            m.EiirScraper().lookup("Jane", "Doe", dob=CLIENT_DOB)
        self.assertEqual(turn.call_count, 2)


if __name__ == "__main__":
    unittest.main()
