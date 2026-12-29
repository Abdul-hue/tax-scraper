"""Council tax by the results page's own address, with the search form behind
it, and the site's "temporary problem" page. No network, no S3.

Run from backend/:
    pytest scrapers/counciltax/tests -v
"""
from __future__ import annotations

import contextlib
import os
import unittest
from unittest import mock

from scrapers.counciltax import scraper as m

ROWS = ("<p>There were 1 results for your search in the Leeds billing area.</p><table><tr><th>Address</th></tr>"
        "<tr><td>1 Test St</td><td>A</td><td>£1448</td></tr></table>")
# Live, 2026-12-30, for a postcode that does not exist.
PROBLEM = ("<h3>Sorry there was a temporary problem obtaining information for\nyour postcode</h3>"
           "<p>This is most likely due to a problem with the VOA website</p>")
NOTHING = "<p>something else</p>"


class FakePage:
    """`direct`: what the results address shows (None: it does not load);
    `form`: after the form; `again`: after a reload (None: that fails)."""

    def __init__(self, direct, form=ROWS, again=ROWS):
        self.direct, self.form, self.again = direct, form, again
        self.steps, self.html = [], ""

    def goto(self, url, **_):
        if url == m.SEARCH_URL:
            self.steps.append("form")
            return
        self.steps.append(url)
        if self.direct is None:
            raise TimeoutError(f"no answer from {url}")
        self.html = self.direct

    @contextlib.contextmanager
    def expect_navigation(self, **_):
        yield
        self.html = self.form

    def reload(self, **_):
        self.steps.append("again")
        if self.again is None:
            raise TimeoutError("no answer")
        self.html = self.again

    def content(self):
        return self.html

    def screenshot(self, **_):
        return b"png"

    def __getattr__(self, name):
        return mock.MagicMock(name=name)


class ResultsAddressTests(unittest.TestCase):
    DIRECT = "https://www.mycounciltax.org.uk/results?postcode=LS27+8RR&search=Search"

    def lookup(self, page, fast="1"):
        browser = mock.MagicMock()
        browser.new_context.return_value.new_page.return_value = page
        cm = mock.MagicMock()
        self.launch = cm.__enter__.return_value.chromium.launch
        self.launch.return_value = browser
        with mock.patch.dict(os.environ, {"COUNCIL_TAX_FAST": fast, "SCRAPER_BLOCK_ADS": "1"}), \
                mock.patch.object(m, "sync_playwright", return_value=cm), \
                mock.patch.object(m, "debug_artifacts_enabled", return_value=False), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync", return_value="s3://shot"), \
                mock.patch.object(m.time, "sleep"):
            return m.CouncilTaxScraper().lookup("LS27 8RR")

    def assert_found(self, out):
        self.assertEqual((out.error, [(p.address, p.band, p.annual_amount) for p in out.properties]),
                         (None, [("1 Test St", "A", 1448.0)]))
        self.assertEqual(out.screenshot_url, "s3://shot")

    def test_direct_and_form_give_the_same_answer(self):
        for fast, steps in (("1", [self.DIRECT]), ("0", ["form"])):
            with self.subTest(fast=fast):
                page = FakePage(ROWS)
                self.assert_found(self.lookup(page, fast))
                self.assertEqual(page.steps, steps)
                self.assertEqual("apis.google.com" in str(self.launch.call_args), fast == "1")

    def test_anything_else_there_goes_to_the_form(self):
        for direct in (None, NOTHING, ""):
            with self.subTest(direct=direct), self.assertLogs(m.logger, "WARNING") as logs:
                page = FakePage(direct)
                self.assert_found(self.lookup(page))
                self.assertEqual(page.steps, [self.DIRECT, "form"])
                self.assertNotIn("8RR", "\n".join(logs.output))

    def test_no_properties_keeps_its_message(self):
        out = self.lookup(FakePage(NOTHING, form=NOTHING))
        self.assertEqual((out.error, out.properties), ("No properties found for this postcode", []))

    def test_a_temporary_problem_is_tried_once_more(self):
        for fast in ("1", "0"):
            with self.subTest(fast=fast):
                page = FakePage(PROBLEM, form=PROBLEM)
                self.assert_found(self.lookup(page, fast))
                self.assertEqual(page.steps[1:], ["again"])

    def test_a_problem_that_stays_is_not_no_properties(self):
        for again in (PROBLEM, None):
            with self.subTest(again=again):
                page = FakePage(PROBLEM, again=again)
                out = self.lookup(page)
                self.assertEqual((out.error, out.properties), (m.NO_ANSWER, []))
                self.assertEqual(page.steps.count("again"), 1)


if __name__ == "__main__":
    unittest.main()
