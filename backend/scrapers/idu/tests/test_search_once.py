"""One search per request, and no browser for a search that cannot work
(QA report of 2026-12-28), offline.

Run from backend/:
    pytest scrapers/idu/tests/test_search_once.py -v
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.core import concurrency  # noqa: E402
from app.scrapers import service  # noqa: E402
from scrapers.idu import checks, scraper as scraper_mod  # noqa: E402
from scrapers.idu.models import IDUConfig  # noqa: E402

GOOD = dict(forename="Ann", surname="Example", dd="01", mm="02", yyyy="1990", gender="Female",
            house="1", street="Test Street", postcode="LS1 1AA")
OPTIONS = [{"value": "", "text": "Select"}, {"value": "Male", "text": "Male"},
           {"value": "Female", "text": "Female"}]


class ChecksTests(unittest.TestCase):
    def test_what_worked_before_is_still_let_through(self):
        for change in ({}, {"postcode": "ls11aa"}, {"postcode": " SW1A 1AA "}, {"gender": ""},
                       {"gender": "Other"}, {"house": "", "street": ""}, {"dd": "1", "mm": "2"},
                       {"dd": "", "mm": "", "yyyy": ""}, {"dd": "29", "mm": "02", "yyyy": "2000"}):
            with self.subTest(change=change):
                self.assertIsNone(checks.problem(IDUConfig(**{**GOOD, **change})))

    def test_what_can_never_work_is_named_without_repeating_it(self):
        for change, word in (({"postcode": ""}, "postcode"), ({"postcode": None}, "postcode"),
                             ({"postcode": "LS1"}, "postcode"), ({"postcode": "Secret"}, "postcode"),
                             ({"forename": " "}, "forename"), ({"surname": None}, "surname"),
                             ({"dd": "31", "mm": "02"}, "date of birth"), ({"yyyy": ""}, "date of birth"),
                             ({"yyyy": "90"}, "date of birth"), ({"yyyy": "2999"}, "date of birth")):
            with self.subTest(change=change):
                text = checks.problem(IDUConfig(**{**GOOD, **change}))
                self.assertTrue(text.startswith("IDU search not started: "), text)
                self.assertIn(word, text)
                self.assertNotIn("Secret", text)

    def test_gender(self):
        for given, wanted in (("M", "Male"), (" female ", "Female"), ("MALE", "Male"), ("", ""), (None, ""),
                              ("Other", "Other")):
            self.assertEqual(checks.normal_gender(given), wanted)


class SearchTests(unittest.TestCase):
    def setUp(self):
        mock.patch.object(scraper_mod, "upload_screenshot_to_s3_sync", return_value="s3://x").start()
        mock.patch.object(scraper_mod.time, "sleep").start()
        mock.patch("scrapers.idu.session_keeper.touch_activity").start()
        self.addCleanup(mock.patch.stopall)
        self.s = s = object.__new__(scraper_mod.IDUScraper)
        s.context, s.page = mock.Mock(pages=[]), mock.Mock()
        s.page.is_closed.return_value = False
        s.page.url = "https://idu.example.invalid/"
        s.page.title.return_value = "IDU"
        s.page.eval_on_selector_all.side_effect = lambda sel, js: (
            OPTIONS if "gender" in sel else [{"text": "1 TEST STREET, LEEDS"}])
        s.retry_limit = 3
        s._ensure_logged_in = mock.Mock()
        self.missing = set()

        def wait_for_selector(selector, timeout=None):
            if selector in self.missing:
                raise PlaywrightTimeoutError(f"{selector} {timeout}")
        s.page.wait_for_selector.side_effect = wait_for_selector

    def presses(self):
        return [c for c in self.s.page.click.call_args_list if c.args[0] == "#inputbut"]

    def test_search_is_pressed_once_when_no_results_come(self):
        self.missing = {"#result-summary-status"}
        out = self.s.search(IDUConfig(**GOOD))
        self.assertEqual(len(self.presses()), 1)
        self.assertTrue(out.error.startswith("IDU results page did not render after search submit"), out.error)
        self.assertIn(mock.call("#result-summary-status", timeout=45000),
                      self.s.page.wait_for_selector.call_args_list)

    def test_a_press_that_fails_is_not_repeated(self):
        self.s.page.click.side_effect = lambda sel: (_ for _ in ()).throw(
            RuntimeError("click failed")) if sel == "#inputbut" else None
        self.assertEqual(self.s.search(IDUConfig(**GOOD)).error, "click failed")
        self.assertEqual(len(self.presses()), 1)

    def test_no_address_list_is_tried_again_and_never_searched(self):
        self.missing = {"#addressmatch a"}
        out = self.s.search(IDUConfig(**GOOD))
        self.assertEqual(self.s._ensure_logged_in.call_count, 3)
        self.assertEqual(self.presses(), [])
        self.assertEqual(out.error, "IDU did not list any address for this postcode")

    def test_a_gender_the_form_does_not_have_stops_at_once(self):
        out = self.s.search(IDUConfig(**{**GOOD, "gender": "Other"}))
        self.assertEqual(self.s._ensure_logged_in.call_count, 1)
        self.assertEqual(out.error, "The gender given is not on the IDU form. Use one of: Male, Female")
        self.assertEqual(self.presses(), [])

    def test_gender_is_matched_to_the_forms_option(self):
        coded = [{"value": "", "text": "Select"}, {"value": "1", "text": "Male"}, {"value": "2", "text": "Female"}]
        for options, given, value in ((OPTIONS, "M", "Male"), (OPTIONS, "Female", "Female"),
                                      (coded, "female", "2"), (coded, "1", "1")):
            with self.subTest(given=given, value=value):
                self.s.page.reset_mock()
                self.s.page.eval_on_selector_all.side_effect = lambda sel, js: options
                self.s._select_gender(given)
                self.s.page.select_option.assert_called_once_with("#gender", value=value)
        self.s.page.reset_mock()
        self.s._select_gender("")
        self.s.page.select_option.assert_not_called()
        self.s.page.eval_on_selector_all.side_effect = RuntimeError("not readable")
        self.s._select_gender("M")
        self.s.page.select_option.assert_called_once_with("#gender", "Male")


class ServiceTests(unittest.TestCase):
    def run_with(self, call):
        async def go():
            await concurrency.start(overrides={"SCRAPER_LOCK_DIR": tempfile.mkdtemp(),
                                               "SCRAPER_STATS_LOG_SECONDS": 0})
            try:
                return await call()
            finally:
                await concurrency.shutdown(1)
        with mock.patch.object(service, "_run_idu_task") as task:
            out = asyncio.run(go())
        task.assert_not_called()                    # no browser
        return out

    def test_a_refused_search_opens_no_browser(self):
        out = self.run_with(lambda: service.run_idu_scraper(**{**GOOD, "postcode": ""}))
        self.assertEqual(out, {"status": "error", "error": "IDU search not started: postcode is required",
                               "traceback": ""})

    def test_a_refused_start_is_answered_by_the_poll(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(service, "SESSION_RESULT_DIR", Path(tmp)):
            out = self.run_with(lambda: service.run_idu_scraper_start(**{**GOOD, "postcode": ""}))
            self.assertEqual(out["status"], "processing")
            saved = json.loads((Path(tmp) / f"{out['session_id']}.json").read_text(encoding="utf-8"))
        self.assertEqual((saved["status"], saved["message"]),
                         ("error", "IDU search not started: postcode is required"))
        self.assertEqual(len(service._idu_start_tasks), 0)


if __name__ == "__main__":
    unittest.main()
