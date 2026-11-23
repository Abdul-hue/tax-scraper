"""
The EIIR evidence screenshot is the RESULTS page (AML returns, Nov 2026) — no
browser, no network, no S3.

The scraper used to screenshot AFTER opening every result's case page to read
its date of birth, so the image CAT files into the case vault as AML evidence
was the last stranger's case page (e.g. "Matthew Robert Towler" for a "Robert
Towler" search), not the list of results. These pin the fix:

  * the screenshot is taken on the results page, before any case page opens;
  * it is still the results page when one of the results is a genuine match;
  * a zero-result search still screenshots the (empty) results page;
  * a failed screenshot never fails the search.

Run from backend/:
    python -m unittest scrapers.eiir.tests.test_screenshot -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scrapers.eiir import scraper as scraper_mod                   # noqa: E402

RESULTS_URL = "results"

RESULTS_HTML = """
<html><body><main>
<table class="govuk-table">
  <thead><tr><th>Name</th><th>Birth date</th><th>Trading details</th><th>Postcode</th></tr></thead>
  <tbody>
    <tr><td><a href="/eiir/case-details/1">Ryan Amos</a></td><td>05/11/1984</td><td></td><td>PL26 7YN</td></tr>
    <tr><td><a href="/eiir/case-details/2">Ryan Stephen Amos</a></td><td>25/08/1990</td><td></td><td>DY1 2DJ</td></tr>
  </tbody>
</table>
</main></body></html>
"""

EMPTY_HTML = """
<html><body><main>
<p class="govuk-body">We didn't find any results for 'Nobody Here'. Try searching again.</p>
</main></body></html>
"""


def _detail_html(dob: str, type_: str = "Individual Voluntary Arrangement") -> str:
    return f"""
    <html><body><main><dl class="govuk-summary-list">
      <dt>Date of birth</dt><dd>{dob}</dd>
      <dt>Type</dt><dd>{type_}</dd>
    </dl></main></body></html>
    """


DETAILS = {
    "https://www.insolvencydirect.bis.gov.uk/eiir/case-details/1": _detail_html("05/11/1984"),
    "https://www.insolvencydirect.bis.gov.uk/eiir/case-details/2": _detail_html("25/08/1990"),
}


class FakePage:
    """Just enough of a Playwright Page: knows which page it is on, and a
    screenshot is the name of that page."""

    def __init__(self, results_html: str, fail_screenshot: bool = False):
        self.results_html = results_html
        self.fail_screenshot = fail_screenshot
        self.url = ""
        self.screenshots: list[str] = []

    def goto(self, url, **_):
        self.url = RESULTS_URL if url == scraper_mod.SEARCH_URL else url

    def wait_for_selector(self, *_, **__):
        pass

    def fill(self, *_):
        pass

    def click(self, *_):
        self.url = RESULTS_URL

    def wait_for_load_state(self, *_, **__):
        pass

    def content(self) -> str:
        return self.results_html if self.url == RESULTS_URL else DETAILS[self.url]

    def screenshot(self, **_) -> bytes:
        if self.fail_screenshot:
            raise RuntimeError("screenshot blew up")
        self.screenshots.append(self.url)
        return self.url.encode()


def _fake_playwright(page: FakePage):
    browser = mock.MagicMock()
    browser.new_context.return_value.new_page.return_value = page
    p = mock.MagicMock()
    p.chromium.launch.return_value = browser
    cm = mock.MagicMock()
    cm.__enter__.return_value = p
    return mock.MagicMock(return_value=cm)


class ScreenshotIsTheResultsPage(unittest.TestCase):

    def _run(self, page: FakePage, dob: str = "01/01/1980", **lookup):
        uploads = mock.MagicMock(side_effect=lambda data, name: f"s3://{data.decode()}")
        with mock.patch.object(scraper_mod, "sync_playwright", _fake_playwright(page)), \
             mock.patch.object(scraper_mod, "upload_screenshot_to_s3_sync", uploads), \
             mock.patch.object(scraper_mod.os, "makedirs"), \
             mock.patch("builtins.open", mock.mock_open()):
            forename, surname = lookup.get("name", ("Ryan", "Amos"))
            return scraper_mod.EiirScraper().lookup(forename, surname, dob=dob), uploads

    def test_no_match_screenshots_results_not_last_case_page(self):
        page = FakePage(RESULTS_HTML)
        result, _ = self._run(page)

        self.assertIsNone(result.error)
        self.assertEqual(result.verdict, "not_on_register")
        # Both case pages WERE opened (that is how the DOBs are read) ...
        self.assertEqual(len(result.records), 2)
        self.assertTrue(all(r.date_of_birth for r in result.records))
        # ... but the one screenshot is the results list, not the last of them.
        self.assertEqual(page.screenshots, [RESULTS_URL])
        self.assertEqual(result.screenshot_url, f"s3://{RESULTS_URL}")

    def test_match_still_screenshots_results_page(self):
        page = FakePage(RESULTS_HTML)
        result, _ = self._run(page, dob="05/11/1984")

        self.assertEqual(result.verdict, "currently_in_iva")
        self.assertEqual([r.name for r in result.matched_records], ["Ryan Amos"])
        self.assertEqual(page.screenshots, [RESULTS_URL])

    def test_zero_results_screenshots_empty_results_page(self):
        page = FakePage(EMPTY_HTML)
        result, _ = self._run(page, name=("Nobody", "Here"))

        self.assertIsNone(result.error)
        self.assertEqual(result.records, [])
        self.assertEqual(result.verdict, "not_on_register")
        self.assertEqual(page.screenshots, [RESULTS_URL])

    def test_failed_screenshot_does_not_fail_search(self):
        page = FakePage(RESULTS_HTML, fail_screenshot=True)
        result, uploads = self._run(page)

        self.assertIsNone(result.error)
        self.assertIsNone(result.screenshot_url)
        self.assertEqual(result.verdict, "not_on_register")
        uploads.assert_not_called()


if __name__ == "__main__":
    unittest.main()
