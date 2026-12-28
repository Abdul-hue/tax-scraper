"""Fixes for the QA report of 2026-12-28, offline.

- Parkers: a refused page (HTTP 403/429) says so, and a missing registration
  box fails well inside the 60 s queue wait.
- Mouseprice: no server file path in the reply; one search at a time; a complete
  answer is reused for a few days.
- Council tax: each row names its council; "no properties" names no server file.
- Speed: adverts are refused by the browser, council tax waits for the results
  page itself, LPS reads several detail pages at once, Rightmove does not wait
  for a cookie banner on its address search, Taxman skips a box that is gone.

Run from backend/:
    pytest tests/test_qa_fixes.py -v
"""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scrapers import listentotaxman, mouseprice_cache, mouseprice_pace, mouseprice_scraper  # noqa: E402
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


    def test_a_failure_names_no_server_file(self):
        s = _mouseprice(mouseprice_scraper, self.tmpdir)
        with mock.patch.object(s, "fetch_page", side_effect=RuntimeError("boom")):
            out = s.scrape_postcode("LN6 9XY")
        self.assertEqual((out["error"], out["traceback"], out["status"]), ("boom", "", "error"))


GOOD = {"postcode": "LN6 9XY", "number_of_sales": "3", "average_price": "£256,000", "avg_psqm": "N/A",
        "parse_success": True, "no_results": False, "no_results_reason": "",
        "url": "https://example.invalid/m", "screenshot_url": URL}


URL_PC = "https://www.mouseprice.com/house-prices/LN6+9XY/"


class MousepriceCacheTests(_TmpCase):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(mouseprice_cache, "CACHE_DIR", self.tmpdir / "cache"),
                      mock.patch.dict(os.environ, {"MOUSEPRICE_CACHE_DAYS": "7"})):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_good_answer_comes_back_marked_as_saved(self):
        mouseprice_cache.write("LN6 9XY", GOOD)
        out = mouseprice_cache.read(" ln6 9xy ")
        self.assertRegex(out.pop("retrieved_at"), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(out, {**GOOD, "postcode": " ln6 9xy ", "cached": True})
        self.assertIsNone(mouseprice_cache.read("LN6 9XZ"))
        self.assertEqual(mouseprice_cache.read("LN69XY")["average_price"], "£256,000")   # the same search
        self.assertNotIn("LN6", str([p.name for p in (self.tmpdir / "cache").iterdir()]))

    def test_an_incomplete_answer_is_never_saved(self):
        for change in ({"error": "x"}, {"no_results": True}, {"parse_success": False},
                       {"average_price": "N/A"}, {"screenshot_url": None}):
            with self.subTest(change=change):
                mouseprice_cache.write("LN6 9XY", {**GOOD, **change})
                self.assertIsNone(mouseprice_cache.read("LN6 9XY"))
        self.assertFalse((self.tmpdir / "cache").exists())

    def test_old_damaged_or_switched_off_is_no_answer(self):
        mouseprice_cache.write("LN6 9XY", GOOD)
        now = mouseprice_cache.time.time()
        for offset, found in ((7 * 86400 - 60, True), (7 * 86400 + 60, False)):
            with mock.patch.object(mouseprice_cache.time, "time", return_value=now + offset):
                self.assertEqual(mouseprice_cache.read("LN6 9XY") is not None, found)
        with mock.patch.dict(os.environ, {"MOUSEPRICE_CACHE_DAYS": "0"}):
            self.assertIsNone(mouseprice_cache.read("LN6 9XY"))
        next((self.tmpdir / "cache").iterdir()).write_text("[1]", encoding="utf-8")
        self.assertIsNone(mouseprice_cache.read("LN6 9XY"))

    def _bulk(self, postcodes):
        """All ``postcodes`` at once through the real service and slots."""
        from app.core import concurrency
        from app.scrapers import service
        state = types.SimpleNamespace(now=0, peak=0, searches=0)
        lock = threading.Lock()

        class Scraper:
            def __init__(self, **kw):
                pass

            def scrape_postcode(self, postcode):
                with lock:
                    state.now += 1
                    state.searches += 1
                    state.peak = max(state.peak, state.now)
                time.sleep(0.15)
                with lock:
                    state.now -= 1
                return {**GOOD, "postcode": postcode}

        async def go():
            await concurrency.start(overrides={"SCRAPER_LOCK_DIR": str(self.tmpdir / "locks"),
                                               "SCRAPER_STATS_LOG_SECONDS": 0})
            try:
                return await asyncio.gather(*(service.run_mouseprice_scraper(p) for p in postcodes))
            finally:
                await concurrency.shutdown(1)

        with mock.patch.object(mouseprice_scraper, "MousePriceScraper", Scraper):
            return asyncio.run(go()), state

    def test_the_same_postcode_at_once_is_searched_once(self):
        out, state = self._bulk(["LN6 9XY"] * 8)
        self.assertEqual([r["average_price"] for r in out], ["£256,000"] * 8)
        self.assertEqual(state.searches, 1)

    def test_different_postcodes_run_one_at_a_time(self):
        out, state = self._bulk([f"LN6 9X{x}" for x in "ABCD"])
        self.assertEqual([r["postcode"] for r in out], [f"LN6 9X{x}" for x in "ABCD"])
        self.assertEqual((state.searches, state.peak), (4, 1))


CHART = '<html><svg class="circular-chart"><text><tspan>3</tspan><tspan>sold</tspan></text></svg></html>'
NO_SALES = "<html><p>No results found for your query</p></html>"
CHECK = "<html>Making sure you're not a bot! anubis_challenge</html>"
STYLES_ONLY = "<html><style>.circular-chart{}</style></html>"


class MousepricePassTests(_TmpCase):
    """The pass Mouseprice gives after its check page is used by later searches."""

    def setUp(self):
        super().setUp()
        self.s = _mouseprice(mouseprice_scraper, self.tmpdir)
        self.s.pass_file = self.tmpdir / "mp" / "session.json"
        self.opened, self.contexts = [], []

    def fetch(self, pages, give_pass=True):
        """fetch_page with ``pages`` as what each opened URL shows, in order."""
        pages = iter(pages)
        test = self

        def new_context(browser, **kw):
            test.contexts.append(kw)
            ctx = fp._FakeContext(browser.pw, browser=browser)
            browser.contexts.append(ctx)
            if give_pass:
                ctx.storage_state = lambda: {"cookies": [{"name": "pass", "value": "v"}]}
            return ctx

        def goto(page, url, **kw):
            test.opened.append(url)
            shown = next(pages)
            status, page.now = shown if isinstance(shown, tuple) else (200, shown)
            return types.SimpleNamespace(status=status)

        pw = FakePlaywright()
        with mock.patch("playwright.sync_api.sync_playwright", pw), \
                mock.patch.object(mouseprice_scraper, "Stealth", mock.MagicMock()), \
                mock.patch.object(fp._FakeBrowser, "new_context", new_context), \
                mock.patch.object(fp._FakePage, "goto", goto), \
                mock.patch.object(fp._FakePage, "content", lambda page: page.now):
            out = self.s.fetch_page(URL_PC)
        self.assertEqual(pw.open_objects(), [])
        return out

    def test_the_second_search_goes_straight_to_the_page(self):
        self.assertEqual(self.fetch(["<html>home</html>", CHART]), CHART)
        self.assertEqual(self.opened, [self.s.base_url, URL_PC])
        self.assertNotIn("storage_state", self.contexts[0])
        self.opened.clear()
        self.s.ua = types.SimpleNamespace(random="Another browser")
        self.assertEqual(self.fetch([CHART]), CHART)
        self.assertEqual(self.opened, [URL_PC])
        self.assertEqual(self.contexts[1]["storage_state"], {"cookies": [{"name": "pass", "value": "v"}]})
        self.assertEqual(self.contexts[1]["user_agent"], "Mozilla/5.0 test")   # who the pass was given to

    def test_a_postcode_with_no_sales_is_an_answer_too(self):
        self.fetch(["<html>home</html>", CHART])
        self.opened.clear()
        self.assertEqual(self.fetch([NO_SALES]), NO_SALES)
        self.assertEqual(self.opened, [URL_PC])

    def test_a_pass_that_no_longer_works_means_a_full_visit(self):
        for first in (CHECK, "<html>500</html>", STYLES_ONLY):
            with self.subTest(first=first):
                self.fetch(["<html>home</html>", CHART]) if not self.s.pass_file.exists() else None
                self.opened.clear()
                self.assertEqual(self.fetch([first, "<html>home</html>", CHART]), CHART)
                self.assertEqual(self.opened, [URL_PC, self.s.base_url, URL_PC])

    def test_a_damaged_pass_or_one_that_cannot_be_kept_changes_nothing(self):
        self.s.pass_file.parent.mkdir()
        for damaged in ("not json", "[1]", "{}"):
            self.s.pass_file.write_text(damaged, encoding="utf-8")
            self.opened.clear()
            self.assertEqual(self.fetch(["<html>home</html>", CHART], give_pass=False), CHART)
            self.assertEqual(self.opened, [self.s.base_url, URL_PC])

    def test_a_page_without_an_answer_keeps_no_pass(self):
        self.fetch(["<html>home</html>", "<html>500</html>"])
        self.assertFalse(self.s.pass_file.exists())

    def test_a_server_error_is_tried_again_and_then_given_up(self):
        error, home = (500, "<html>500</html>"), "<html>home</html>"
        self.assertEqual(self.fetch([home, error, CHART]), CHART)
        self.assertEqual(self.opened, [self.s.base_url, URL_PC, URL_PC])
        self.opened.clear()
        self.assertEqual(self.fetch([error, error, CHART]), CHART)              # with the pass
        self.assertEqual(self.opened, [URL_PC] * 3)
        self.opened.clear()
        self.assertEqual(self.fetch([error] * 3 + [home] + [error] * 3), error[1])
        self.assertEqual(self.opened, [URL_PC] * 3 + [self.s.base_url] + [URL_PC] * 3)


    REFUSED = (429, "<html>429 Too Many Requests</html>")

    def test_a_refusal_is_tried_once_more_then_works(self):
        self.fetch(["<html>home</html>", CHART])
        self.opened.clear()
        self.s.pace = mock.Mock()
        self.assertEqual(self.fetch([self.REFUSED, CHART]), CHART)
        self.assertEqual(self.opened, [URL_PC] * 2)
        self.assertEqual([c[0] for c in self.s.pace.method_calls], ["wait_turn", "refused", "wait_turn"])

    def test_a_second_refusal_ends_the_search_without_a_full_visit(self):
        self.fetch(["<html>home</html>", CHART])
        self.opened.clear()
        with self.assertRaises(mouseprice_pace.TooManyRequestsError):
            self.fetch([self.REFUSED] * 2)
        self.assertEqual(self.opened, [URL_PC] * 2)
        self.assertTrue(self.s.pass_file.exists())          # the pass is still good

    def test_a_full_visit_that_is_refused_stops_too(self):
        for pages in ([self.REFUSED] * 2, ["<html>home</html>"] + [self.REFUSED] * 2):
            self.opened.clear()
            with self.subTest(pages=len(pages)), self.assertRaises(mouseprice_pace.TooManyRequestsError):
                self.fetch(pages)
            self.assertEqual(len(self.opened), len(pages))

    def test_the_reply_says_mouseprice_is_limiting_us(self):
        with mock.patch.object(self.s, "fetch_page", side_effect=mouseprice_pace.TooManyRequestsError()):
            out = self.s.scrape_postcode("LN6 9XY")
        self.assertEqual(out["error"], "Mouseprice is limiting how many searches we can make. "
                                       "Please try again in a few minutes.")
        self.assertEqual((out["status"], out["parse_success"]), ("error", False))

    def test_with_a_pass_only_the_page_itself_is_loaded(self):
        for kind, url, loaded in (("document", URL_PC, True), ("script", URL_PC, False),
                                  ("image", "https://www.mouseprice.com/a.png", False),
                                  ("document", "https://ads.example.invalid/", False)):
            route = mock.Mock(request=types.SimpleNamespace(resource_type=kind, url=url))
            self.s._page_only(route)
            self.assertEqual((route.continue_.called, route.abort.called), (loaded, not loaded))


class _Clock:
    """time.time / monotonic / sleep that never really wait."""

    def __init__(self):
        self.now, self.slept = 1_800_000_000.0, 0.0

    def time(self):
        return self.now

    monotonic = time

    def sleep(self, s):
        self.now += s
        self.slept += s


class MousepricePaceTests(_TmpCase):
    def setUp(self):
        super().setUp()
        self.clock = _Clock()
        for patch in (mock.patch.object(mouseprice_pace, "time", self.clock),
                      mock.patch.dict(os.environ, {"MOUSEPRICE_GAP_SECONDS": "3"})):
            patch.start()
            self.addCleanup(patch.stop)
        self.pace = mouseprice_pace.Pace(self.tmpdir / "mp")

    def waited(self, pace=None):
        before = self.clock.slept
        (pace or self.pace).wait_turn()
        return self.clock.slept - before

    def test_visits_are_a_gap_apart_also_between_workers(self):
        self.assertEqual(self.waited(), 0)
        self.assertAlmostEqual(self.waited(mouseprice_pace.Pace(self.tmpdir / "mp")), 3, delta=0.5)
        self.clock.now += 10
        self.assertEqual(self.waited(), 0)

    def test_a_gap_of_zero_is_off(self):
        with mock.patch.dict(os.environ, {"MOUSEPRICE_GAP_SECONDS": "0"}):
            self.assertEqual([self.waited(), self.waited()], [0, 0])

    def test_a_refusal_pauses_everyone(self):
        for given, pause in (("7", 7), (None, 20), ("Wed, 21 Oct 2026 07:28:00 GMT", 20), ("0", 20), ("nan", 20)):
            with self.subTest(given=given):
                self.pace.refused(given)
                self.assertAlmostEqual(self.waited(), pause, delta=0.5)
                self.clock.now += 5

    def test_a_long_pause_is_answered_at_once_and_ends(self):
        self.pace.refused("9999")
        with self.assertRaises(mouseprice_pace.TooManyRequestsError):
            self.pace.wait_turn()
        self.assertEqual(self.clock.slept, 0)
        self.clock.now += 301
        self.assertEqual(self.waited(), 0)

    def test_a_damaged_file_or_changed_clock_never_blocks(self):
        self.pace.wait_turn()
        for text in ("not json", "[1]", "{}", '{"next_at": 9999999999}'):
            self.pace.file.write_text(text, encoding="utf-8")
            self.assertEqual(self.waited(), 0)
        with mock.patch.object(mouseprice_pace.locks, "try_lock_path", return_value=None):
            self.assertLess(self.waited(), 3)               # lock busy: goes ahead
        with mock.patch.object(mouseprice_pace.locks, "try_lock_path", side_effect=PermissionError()):
            self.assertEqual(self.waited(), 0)
            self.pace.refused("5")                          # never raises

    def test_visits_at_the_same_moment_still_take_turns(self):
        starts = []

        def visit():
            mouseprice_pace.Pace(self.tmpdir / "real").wait_turn()
            starts.append(time.time())

        with mock.patch.object(mouseprice_pace, "time", time), \
                mock.patch.dict(os.environ, {"MOUSEPRICE_GAP_SECONDS": "1"}):
            threads = [threading.Thread(target=visit) for _ in range(4)]
            [t.start() for t in threads]
            [t.join(20) for t in threads]
        starts.sort()
        self.assertEqual(len(starts), 4)
        self.assertTrue(all(b - a > 0.9 for a, b in zip(starts, starts[1:])), starts)


class CouncilNameTests(unittest.TestCase):
    def test_no_properties_names_no_server_file(self):
        with mock.patch.object(council.CouncilTaxScraper, "_fetch_council_tax_html",
                               return_value=("<html><body>Nothing here</body></html>", URL)):
            out = council.CouncilTaxScraper().lookup("QX7 4ZJ")
        self.assertEqual((out.properties, out.error), ([], "No properties found for this postcode"))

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
