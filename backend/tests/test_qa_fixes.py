"""Fixes for the QA report of 2026-12-28, offline.

- Parkers: a refused page (HTTP 403/429) says so, and a missing registration
  box fails well inside the 60 s queue wait.
- Mouseprice: no server file path in the reply.
- Council tax: each row names its council.
- Speed: adverts are refused by the browser, council tax waits for the results
  page itself, LPS reads several detail pages at once, Rightmove does not wait
  for a cookie banner on its address search, Taxman skips a box that is gone.

Run from backend/:
    pytest tests/test_qa_fixes.py -v
"""
from __future__ import annotations

import contextlib
import contextvars
import os
import shutil
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scrapers import listentotaxman, mouseprice_scraper  # noqa: E402
from scrapers.common import adblock  # noqa: E402
from scrapers.counciltax import scraper as council  # noqa: E402
from scrapers.counciltax import parser as council_parser  # noqa: E402
from scrapers.lps import scraper as lps  # noqa: E402
from scrapers.lps.models import LpsProperty, LpsPropertyDetail  # noqa: E402
from scrapers.parkers import scraper as parkers  # noqa: E402
from scrapers.rightmove import scraper as rightmove  # noqa: E402
from tests import _fake_playwright as fp  # noqa: E402
from tests._fake_playwright import FakePlaywright  # noqa: E402
from tests.test_phase4_browser_cleanup import URL, _upload_patch  # noqa: E402
from tests.test_phase4_browser_cleanup_b3 import _mouseprice, _ParkersLocator  # noqa: E402


class _TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp(prefix="qa_fixes_"))
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)


class ParkersBlockedTests(_TmpCase):
    def valuate(self, status, present=()):
        """Open a page that answers ``status`` and shows only ``present`` selectors."""
        self.waits = []

        def wait_for_selector(page, selector, timeout=None, **kw):
            if not selector.startswith("input") or selector in present:
                return None
            self.waits.append((selector, timeout))
            raise TimeoutError(selector)

        prices = {"private_low": "£5,000"}
        with contextlib.ExitStack() as stack:
            for p in (mock.patch.object(parkers, "sync_playwright", FakePlaywright()),
                      mock.patch.object(parkers, "Stealth", mock.MagicMock()),
                      mock.patch.object(parkers, "PROFILE_DIR", str(self.tmpdir / "profile")),
                      _upload_patch(parkers),
                      mock.patch.object(fp._FakePage, "goto",
                                        lambda page, url, **kw: types.SimpleNamespace(status=status)),
                      mock.patch.object(fp._FakePage, "locator",
                                        lambda page, selector, **kw: _ParkersLocator(selector)),
                      mock.patch.object(fp._FakePage, "evaluate",
                                        lambda page, script, *a, **kw: prices, create=True),
                      mock.patch.object(fp._FakePage, "wait_for_selector", wait_for_selector, create=True)):
                stack.enter_context(p)
            return parkers.ParkersScraper(headless=True).valuate_by_reg("AB12 CDE")

    def test_a_refused_page_says_parkers_is_blocking(self):
        for status in (403, 429):
            with self.subTest(status=status):
                out = self.valuate(status)
                self.assertEqual(out.error, "scraper_error")
                self.assertEqual(out.message, parkers.MSG_BLOCKED.format(status=status))

    def test_a_normal_page_without_the_box_keeps_the_old_message(self):
        out = self.valuate(200)
        self.assertEqual((out.error, out.message), ("scraper_error", parkers.MSG_NO_VRM_INPUT))

    def test_a_403_that_clears_by_itself_still_gives_a_result(self):
        out = self.valuate(403, present=("input.vrm-lookup__input",))
        self.assertIsNone(out.error)
        self.assertEqual(out.prices.private_low, "£5,000")

    def test_a_fallback_selector_is_still_used(self):
        out = self.valuate(200, present=('input[placeholder*="reg" i]',))
        self.assertIsNone(out.error)

    def test_a_missing_box_fails_well_inside_the_queue_wait(self):
        self.valuate(403)
        self.assertEqual(len(self.waits), 6)
        self.assertEqual(self.waits[0], ("input.vrm-lookup__input", 10000))
        self.assertLessEqual(sum(t for _, t in self.waits), 15000)


class MousepriceReplyTests(_TmpCase):
    def scrape(self, no_results):
        s = _mouseprice(mouseprice_scraper, self.tmpdir)
        summary = {"number_of_sales": "3", "average_price": "£256,000", "avg_psqm": "N/A",
                   "parse_success": True}
        with mock.patch.object(s, "fetch_page", return_value="<html></html>"), \
                mock.patch.object(s, "_save_screenshot", return_value=URL) as shot, \
                mock.patch.object(s, "_detect_no_results", return_value=no_results), \
                mock.patch.object(s, "parse_postcode_summary", return_value=summary):
            out = s.scrape_postcode("LN6 9XY")
        return out, shot

    def test_no_server_path_in_the_reply(self):
        for no_results in ((False, ""), (True, "redirected to the homepage")):
            with self.subTest(no_results=no_results):
                out, shot = self.scrape(no_results)
                self.assertNotIn("html_file", out)
                self.assertNotIn(str(self.tmpdir), str(out))
                self.assertEqual(out["screenshot_url"], URL)
                self.assertTrue(Path(shot.call_args.args[0]).exists())   # still saved for the screenshot


class CouncilNameTests(unittest.TestCase):
    TABLE = ("<table><tr><th>Address</th></tr><tr><td>1 TEST ROAD</td><td>A</td><td>£1448</td></tr>"
             "<tr><td>2 TEST ROAD</td><td>B</td><td>£1690</td></tr></table>")
    HEAD = "<h1>mycounciltax.org.uk</h1><p>Find out how much Council Tax you pay</p>"

    def names(self, body):
        rows = council_parser.parse_properties(self.HEAD + body + self.TABLE, "ZZ1 1ZZ")
        self.assertEqual([(r.band, r.annual_amount) for r in rows], [("A", 1448.0), ("B", 1690.0)])
        return [r.local_authority for r in rows]

    def test_every_row_names_the_council(self):
        # The site's wording and line break, as read on 2026-12-28.
        self.assertEqual(self.names("<p>There were 41 results for your search in the\nLeeds billing area.</p>"),
                         ["Leeds", "Leeds"])

    def test_a_longer_name_is_kept_whole(self):
        self.assertEqual(self.names("<p>There were 2 results for your search in the "
                                    "Bournemouth, Christchurch &amp; Poole billing area.</p>"),
                         ["Bournemouth, Christchurch & Poole"] * 2)

    def test_no_area_or_two_areas_stays_empty(self):
        self.assertEqual(self.names(""), ["", ""])
        self.assertEqual(self.names("<p>3 results for your search in the Leeds billing area.</p>"
                                    "<p>2 results for your search in the Wakefield billing area.</p>"), ["", ""])


class AdBlockTests(unittest.TestCase):
    def test_on_by_default_and_names_no_scraped_site(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(adblock.ENV_NAME, None)
            (arg,) = adblock.ad_block_args()
        self.assertTrue(arg.startswith("--host-resolver-rules=MAP "))
        self.assertIn("MAP doubleclick.net ~NOTFOUND,MAP *.doubleclick.net ~NOTFOUND", arg)
        for site in ("mycounciltax", "listentotaxman", "nationwide", "rightmove", "onetrust", "cookielaw"):
            self.assertNotIn(site, arg)

    def test_an_off_value_turns_it_off(self):
        for value in ("0", "false", "No", " off "):
            with self.subTest(value=value), mock.patch.dict(os.environ, {adblock.ENV_NAME: value}):
                self.assertEqual(adblock.ad_block_args(), [])


class CouncilTaxWaitTests(unittest.TestCase):
    def test_it_waits_for_the_results_page_and_never_for_quiet(self):
        nav, load = [], []
        real = contextlib.nullcontext

        def expect_navigation(page, **kw):
            nav.append(kw)
            return real()

        with mock.patch.object(council, "sync_playwright", FakePlaywright()), \
                mock.patch.object(council, "debug_artifacts_enabled", return_value=False), \
                _upload_patch(council), mock.patch.object(council.time, "sleep") as sleep, \
                mock.patch.object(fp._FakePage, "expect_navigation", expect_navigation, create=True), \
                mock.patch.object(fp._FakePage, "wait_for_load_state",
                                  lambda page, state, **kw: load.append(state), create=True):
            _html, url = council.CouncilTaxScraper()._fetch_council_tax_html("LS27 8RR")
        self.assertEqual(url, URL)
        self.assertEqual([n["wait_until"] for n in nav], ["domcontentloaded"])
        self.assertEqual(load, ["load"])
        sleep.assert_not_called()


class TaxmanCheckboxTests(unittest.TestCase):
    def tick(self, present, desired):
        frame = mock.MagicMock()
        frame.query_selector.return_value = object() if present else None
        frame.is_checked.return_value = not desired
        s = listentotaxman.ListenToTaxmanScraper.__new__(listentotaxman.ListenToTaxmanScraper)
        s._checkbox(frame, ['input[name="exNI"]', "#exNI"], desired)
        return frame

    def test_a_missing_box_that_should_be_off_costs_no_wait(self):
        self.tick(present=False, desired=False).wait_for_selector.assert_not_called()

    def test_every_other_case_is_as_before(self):
        self.tick(present=False, desired=True).wait_for_selector.assert_called()
        self.tick(present=True, desired=False).click.assert_called_once()
        self.tick(present=True, desired=True).click.assert_called_once()


class LpsDetailTests(unittest.TestCase):
    def test_order_errors_and_request_context_are_kept(self):
        marker = contextvars.ContextVar("marker", default=None)
        marker.set("this request")
        seen, meet = [], threading.Barrier(2, timeout=10)

        def detail(_self, pid, session):
            seen.append(marker.get())
            if pid in ("0", "1"):
                meet.wait()                     # passes only if two run at once
            if pid == "2":
                raise RuntimeError("no page")
            return LpsPropertyDetail(property_id=pid)

        props = [LpsProperty(property_id=str(i), full_address="", capital_value="", total_nav="")
                 for i in range(7)]
        with mock.patch.object(lps.LpsScraper, "_fetch_detail", detail):
            out = lps.LpsScraper(headless=True)._fetch_details(props, None)
        self.assertEqual([d.property_id for d in out], [str(i) for i in range(7)])
        self.assertEqual([d.error for d in out if d.error], ["no page"])
        self.assertEqual(seen, ["this request"] * 7)

    def test_no_properties(self):
        self.assertEqual(lps.LpsScraper(headless=True)._fetch_details([], None), [])


class RightmoveBannerTests(unittest.TestCase):
    def test_only_the_address_search_skips_the_banner_wait(self):
        s = rightmove.RightmoveScraper.__new__(rightmove.RightmoveScraper)
        for wait_ms, waits in ((0, 0), (5000, 1)):
            page = mock.MagicMock()
            page.goto.return_value.status = 200
            page.title.return_value = "House prices"
            s._goto(page, "https://example.invalid", banner_wait_ms=wait_ms)
            self.assertEqual(page.wait_for_selector.call_count, waits)
            page.evaluate.assert_called_once_with(rightmove._CLEAR_COOKIE_BANNER_JS)


if __name__ == "__main__":
    unittest.main()
