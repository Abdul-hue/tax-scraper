"""The register not showing its search form, and the gap between searches
(live test of 2026-12-29: 4 searches passed, then the next 4 waited 20s each
for a form that never came and held every browser). No network, no S3.

Run from backend/:
    pytest scrapers/eiir/tests/test_search_form.py -v
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright  # noqa: E402

from app.core.concurrency import MSG_STOPPING, CapacityBusy, busy_message  # noqa: E402
from scrapers.eiir import scraper as m, turns  # noqa: E402
from scrapers.eiir.models import EiirResult  # noqa: E402
from scrapers.eiir.tests.test_pagination import (  # noqa: E402
    CLIENT_DOB, SITE_ERROR_PAGE, FakePace, FakeRegister, _fake_playwright, inline)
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
    def setUp(self):                    # the form itself, not the direct address
        patch = mock.patch.dict(os.environ, {"EIIR_DIRECT_SEARCH": "0"})
        patch.start()
        self.addCleanup(patch.stop)

    def run_with(self, page):
        with mock.patch.object(m, "sync_playwright", _fake_playwright(page)), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync", return_value="s3://x"), \
                mock.patch.object(m, "debug_artifacts_enabled", return_value=False), \
                mock.patch.object(m.time, "sleep"):
            return m.EiirScraper().lookup("Jane", "Zebedee", dob=CLIENT_DOB)

    def test_a_missing_form_is_one_visit_and_says_so(self):
        for shown, refused in ((False, "no page"), (True, "error page")):
            with self.subTest(refused=refused):
                page = NoFormRegister(99, error_page_shown=shown, pages=1, total=10)
                with self.assertLogs(m.logger, "WARNING") as logs:
                    out = self.run_with(page)
                self.assertEqual((page.form_visits, out.refused), (1, refused))
                self.assertIn("did not show its search page", out.error)
                self.assertEqual((out.verdict, out.records), ("", []))
                self.assertIn("title 'Blocked'", "\n".join(logs.output))
                self.assertNotIn("Zebedee", "\n".join(logs.output))
                self.assertNotIn("refused", out.to_dict())          # the response is unchanged

    def test_a_good_search_is_not_refused(self):
        out = self.run_with(NoFormRegister(0, pages=1, total=10, client_on=1))
        self.assertEqual((out.refused, out.error, out.verdict), ("", None, "currently_in_iva"))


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


class TurnTests(unittest.TestCase):
    """`turns.py` on a real event loop, 20 times faster than life."""
    SPEED = 20

    def setUp(self):
        self.start = time.monotonic()
        self.pace = FakePace(_LiveClock(self), gap=4)
        real_sleep, real = asyncio.sleep, time.monotonic
        clock = mock.Mock(monotonic=lambda: self.now())
        for patch in (mock.patch.object(turns, "PACE", self.pace), mock.patch.object(turns, "time", clock),
                      mock.patch.object(turns, "asyncio", mock.Mock(
                          sleep=lambda s: real_sleep(s / self.SPEED)))):
            patch.start()
            self.addCleanup(patch.stop)
        self.sleep = lambda s: real_sleep(s / self.SPEED)

    def now(self):
        return (time.monotonic() - self.start) * self.SPEED

    def together(self, count, visit):
        """`count` searches at once, at most 4 in a browser. Each answer is its
        result or CapacityBusy, with the time it took."""
        async def one(slots):
            async def once():
                async with slots:
                    return await visit()
            try:
                out = await turns.search(once, 0.0, lambda: False, inline)
            except CapacityBusy as exc:
                out = exc
            return out, self.now()

        async def go():
            slots = asyncio.Semaphore(4)
            return await asyncio.gather(*(one(slots) for _ in range(count)))
        return asyncio.run(go())

    def test_a_register_that_blocks_quick_visitors_answers_all_eight(self):
        # As on 2026-12-29: visits closer than 3s apart are refused.
        last, starts = [-99.0], []

        async def visit():
            now = self.now()
            starts.append(now)
            quick, last[0] = now - last[0] < 3, now
            await self.sleep(2.5)
            out = EiirResult()
            out.refused = "error page" if quick else ""
            return out
        got = self.together(8, visit)
        self.assertEqual([r.refused for r, _ in got], [""] * 8)
        self.assertEqual(len(starts), 8)
        self.assertLess(max(t for _, t in got), 45)

    def test_after_a_refusal_nobody_visits_during_the_pause(self):
        starts = []

        async def visit():
            starts.append(self.now())
            out = EiirResult(error="x")
            out.refused = "error page" if len(starts) == 1 else ""
            return out
        got = self.together(3, visit)
        self.assertEqual([r.refused for r, _ in got], [""] * 3)
        self.assertGreater(starts[1] - starts[0], turns.REFUSED_PAUSE_SECONDS - 0.5)

    def test_a_block_that_does_not_end_is_an_error_inside_cats_time(self):
        async def visit():
            await self.sleep(1)
            out = EiirResult(error="refused")
            out.refused = "error page"
            return out
        for out, seconds in self.together(8, visit):
            self.assertTrue(isinstance(out, CapacityBusy) or out.error == "refused")
            self.assertLess(seconds, 55)

    def test_no_page_at_all_is_tried_twice(self):
        visits = []

        async def visit():
            visits.append(1)
            out = EiirResult(error="x")
            out.refused = "no page"
            return out
        self.assertEqual(self.together(1, visit)[0][0].error, "x")
        self.assertEqual(len(visits), 2)

    def test_a_normal_search_does_not_wait_and_is_passed_on_unchanged(self):
        made = EiirResult(verdict="not_on_register")

        async def visit():
            return made
        out, seconds = self.together(1, visit)[0]
        self.assertIs(out, made)
        self.assertLess(seconds, 3)

    def test_a_search_that_raises_and_a_stopping_worker(self):
        async def broken():
            raise RuntimeError("boom")
        with self.assertRaisesRegex(RuntimeError, "boom"):
            asyncio.run(turns.search(broken, 0.0, lambda: False, inline))
        with self.assertRaises(CapacityBusy) as caught:
            asyncio.run(turns.search(broken, 0.0, lambda: True, inline))
        self.assertEqual(busy_message(caught.exception), MSG_STOPPING)

    def test_a_broken_pace_file_never_stops_a_search(self):
        self.pace.take_turn = mock.Mock(side_effect=PermissionError())
        made = EiirResult()

        async def visit():
            return made
        with self.assertLogs(turns.logger, "WARNING"):
            self.assertIs(self.together(1, visit)[0][0], made)

    def test_no_turn_in_time_is_the_usual_busy_text(self):
        self.pace.next_at = 1000.0
        out, _ = self.together(1, None)[0]
        self.assertTrue(busy_message(out).startswith("Service busy: no capacity became free within "))


class _LiveClock:
    def __init__(self, test):
        self.test = test

    def __getitem__(self, _key):
        return self.test.now()


class SettingTests(unittest.TestCase):
    def test_the_gap_and_the_real_shared_file(self):
        self.assertEqual((turns.GAP.default, turns.GAP.minimum, turns.GAP.maximum), (4, 0, 10))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"EIIR_GAP_SECONDS": "4"}):
            a, b = (Pace(Path(tmp) / "eiir", gap=turns.GAP, site="EIIR") for _ in range(2))
            self.assertEqual(a.take_turn(), 0)
            self.assertAlmostEqual(b.take_turn(), 4, delta=0.5)     # the other worker
            a.pause(12)
            self.assertAlmostEqual(b.take_turn(), 12, delta=0.5)


if __name__ == "__main__":
    unittest.main()
