"""TraceSmart's Pendo survey over the Search button (SQA report of 2026-12-29).
Real headless browser on a fake page: no network, no TraceSmart.

Run from backend/:
    pytest scrapers/idu/tests/test_survey.py -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scrapers.idu import scraper as scraper_mod, survey  # noqa: E402
from scrapers.idu.models import IDUConfig  # noqa: E402

FIELDS = "forename middlename surname reference dd mm yyyy house street town postcode".split()
# The survey is added by script after the page has loaded, as Pendo does it.
FORM = ("<body>" + "".join(f'<input id="{f}">' for f in FIELDS)
        + '<select id="gender"><option value="">Select<option>Male<option>Female</select>'
          '<button id="addchk" onclick="document.getElementById(\'addressmatch\').innerHTML='
          '\'<a href=#>1 TEST STREET, LEEDS</a>\'">Find</button><div id="addressmatch"></div>'
          '<button id="inputbut" onclick="fetch(\'/pressed\')">Search</button>'
          '<script>setTimeout(() => { const d = document.createElement("div"); d.id = "pendo-base";'
          'd.style.cssText = "position:fixed;inset:0;z-index:300000;display:block";'
          'd.innerHTML = "<div id=pendo-guide-container>How likely are you to recommend us?</div>";'
          'document.body.append(d); window.surveyShown = true; }, 50)</script>')


class SurveyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch(headless=True)
        cls.addClassCleanup(cls.browser.close)

    def search(self, hidden):
        """One search on the fake form. Returns (times Search was pressed, error)."""
        context = self.browser.new_context()
        self.addCleanup(context.close)
        pressed = []

        def answer(route):
            if route.request.url.endswith("/pressed"):
                pressed.append(1)
            route.fulfill(headers={"content-type": "text/html", "content-security-policy": "style-src 'none'"
                                   if hidden else "default-src * 'unsafe-inline'"}, body=FORM)
        context.route("**/*", answer)
        if hidden:
            survey.hide(context)
        s = object.__new__(scraper_mod.IDUScraper)
        s.context, s.page, s.retry_limit = context, context.new_page(), 3
        s.page.set_default_timeout(3000)
        # The survey must be on the page before the form is filled.
        s._select_gender = lambda gender: s.page.wait_for_function("window.surveyShown")
        s._ensure_logged_in = mock.Mock()
        with mock.patch.object(scraper_mod, "upload_screenshot_to_s3_sync", return_value="s3://x"), \
                mock.patch.object(scraper_mod, "RESULTS_TIMEOUT_MS", 500), \
                mock.patch("scrapers.idu.session_keeper.touch_activity"):
            out = s.search(IDUConfig(forename="Ann", surname="Example", dd="01", mm="02", yyyy="1990",
                                     gender="Female", house="1", street="Test Street", postcode="LS1 1AA"))
        return len(pressed), out.error

    def test_without_the_fix_the_survey_stops_the_search(self):
        pressed, error = self.search(hidden=False)
        self.assertEqual(pressed, 0)
        self.assertIn("intercepts pointer events", error)

    def test_search_is_pressed_once_under_a_survey(self):
        pressed, error = self.search(hidden=True)
        self.assertEqual(pressed, 1)
        # The fake site has no results page: the search got past the button.
        self.assertIn("did not render after search submit", error)

    def test_every_browser_of_the_scraper_hides_it(self):
        with mock.patch.object(survey, "hide") as hide, \
                mock.patch.object(scraper_mod, "sync_playwright"):
            s = scraper_mod.IDUScraper("u", "p", headless=True)
            hide.assert_called_once_with(s.context)
            s.page.is_closed.return_value = True        # `search` opens a new one
            s.retry_limit = 1
            s._ensure_logged_in = mock.Mock(side_effect=RuntimeError("stop"))
            with mock.patch.object(scraper_mod, "upload_screenshot_to_s3_sync"), \
                    mock.patch("scrapers.idu.session_keeper.touch_activity"):
                s.search(IDUConfig(forename="Ann", surname="Example"))
            self.assertEqual(hide.call_count, 2)

    def test_a_failure_to_set_it_up_never_stops_a_search(self):
        survey.hide(mock.Mock(add_init_script=mock.Mock(side_effect=RuntimeError("closed"))))


if __name__ == "__main__":
    unittest.main()
