"""
The register lists 10 results a page; the scraper reads every page until 45s
have passed — no browser, no network, no S3.

It used to read page 1 only: a live "John Smith" search (Dec 2026) returned
148 records and the scraper saw 10, so a client on page 2+ came back
"not_on_register" — a false clear. These pin:

  * a match on a later page is found and matched on DOB;
  * every page is read while time remains; out of time, it stops and
    `truncated` says more exist;
  * the register's own count lands in `total_records`;
  * the site's intermittent "The specified URL cannot be found." page is
    retried, never read as "nobody found"; if it keeps coming (until time is
    up for the search, twice for a later page) the search errors (CAT asks for a re-run)
    unless the client was already matched;
  * a DOB match's case page is always opened; near hits' only on a one-page
    (or DOB-less, capped) search, to stay inside CAT's 60s timeout;
  * the pagination links are never parsed as records.

Run from backend/:
    python -m unittest scrapers.eiir.tests.test_pagination -v
"""
from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scrapers.eiir import scraper as scraper_mod                   # noqa: E402
from scrapers.eiir import turns                                    # noqa: E402
from scrapers.eiir.parser import (                                 # noqa: E402
    parse_next_page_url, parse_results, parse_total_records,
)

BASE = "https://www.insolvencydirect.bis.gov.uk"
TERM = "Sm9obiBTbWl0aA"
CLIENT_DOB = "14/03/1985"
STRANGER_DOB = "01/01/1970"


#: What the site intermittently sends instead of results (captured live, Dec 2026).
SITE_ERROR_PAGE = (
    '<html><head></head><body><div style="border: 3px solid #4991C5; padding:5px; '
    'text-align:center">  The specified URL cannot be found. </div><!--0123456789-->'
    '</body></html>'
)


def _results_url(n: int) -> str:
    return f"{BASE}/eiir/search-results/{TERM}/{n}/"


def _results_page(n: int, pages: int, total: int, client_on: int | None = None) -> str:
    """Page `n` of `pages`, 10 strangers a page — except the client's row on
    page `client_on`. Pagination markup copied from the live register."""
    rows = []
    for i in range(10):
        case = (n - 1) * 10 + i + 1
        dob = CLIENT_DOB if (client_on == n and i == 4) else STRANGER_DOB
        rows.append(f'<tr><td><a href="/eiir/case-details/{case}">John Smith</a></td>'
                    f'<td>{dob}</td><td></td><td>AB1 2CD</td></tr>')
    nxt = (f'<div class="govuk-pagination__next"><a class="govuk-link govuk-pagination__link" '
           f'href="/eiir/search-results/{TERM}/{n + 1}/" rel="next">Next</a></div>'
           if n < pages else "")
    nav = (f'<nav class="govuk-pagination" role="navigation"><ul class="govuk-pagination__list">'
           f'<li class="govuk-pagination__item"><a class="govuk-link govuk-pagination__link" '
           f'href="/eiir/search-results/{TERM}/1/">1</a></li></ul>{nxt}</nav>')
    return f"""<html><body><main>
    <h1>Search results</h1>
    <p class="govuk-body">Your search returned {total} records. These may include individuals
    with an alias or a previous name which matches your search criteria.</p>
    <table class="govuk-table">
      <thead><tr><th>Name</th><th>Birth date</th><th>Trading details</th><th>Postcode</th></tr></thead>
      <tbody>{''.join(rows)}</tbody>
    </table>{nav}</main></body></html>"""


def _detail(dob: str) -> str:
    return f"""<html><body><main><dl class="govuk-summary-list">
      <dt>Date of birth</dt><dd>{dob}</dd>
      <dt>Type</dt><dd>Individual Voluntary Arrangement</dd>
      <dt>Status</dt><dd>Current</dd>
    </dl></main></body></html>"""


class FakeRegister:
    """A Playwright Page over a paged register: page 1 after the search
    click, later pages and case pages by URL."""

    def __init__(self, pages: int, total: int, client_on: int | None = None,
                 broken_page: int | None = None, error_page: dict | None = None):
        self.pages, self.total, self.client_on = pages, total, client_on
        self.broken_page = broken_page
        # {results page number: how many loads answer with the site's error page}
        self.error_page = dict(error_page or {})
        self.url = ""
        self.visited: list[str] = []
        self.screenshots: list[str] = []

    def goto(self, url, **_):
        if self.broken_page and url == _results_url(self.broken_page):
            raise TimeoutError("page did not load")
        self.url = url if url != scraper_mod.SEARCH_URL else "search"
        self.visited.append(self.url)

    def click(self, *_):
        self.url = _results_url(1)

    def fill(self, *_):
        pass

    def wait_for_selector(self, *_, **__):
        pass

    def wait_for_load_state(self, *_, **__):
        pass

    def content(self) -> str:
        if "/search-results/" in self.url:
            n = int(self.url.rstrip("/").rsplit("/", 1)[1])
            if self.error_page.get(n, 0) > 0:
                self.error_page[n] -= 1
                return SITE_ERROR_PAGE
            return _results_page(n, self.pages, self.total, self.client_on)
        case = int(self.url.rstrip("/").rsplit("/", 1)[1])
        client_case = (self.client_on - 1) * 10 + 5 if self.client_on else None
        return _detail(CLIENT_DOB if case == client_case else STRANGER_DOB)

    def screenshot(self, **_) -> bytes:
        self.screenshots.append(self.url)
        return b"png"

    def case_pages_opened(self) -> list[str]:
        return [u for u in self.visited if "/case-details/" in u]


class BadCasePage(FakeRegister):
    """The first `times` case pages opened raise, or are the site's error page."""

    def __init__(self, times, bad, **kw):
        super().__init__(**kw)
        self.times, self.bad = times, bad

    def goto(self, url, **kw):
        super().goto(url, **kw)
        if "/case-details/" in url and self.times > 0 and self.bad == "raises":
            self.times -= 1
            raise TimeoutError("page did not load")

    def content(self):
        if "/case-details/" in self.url and self.times > 0:
            self.times -= 1
            return SITE_ERROR_PAGE
        return super().content()


def _fake_playwright(page):
    browser = mock.MagicMock()
    browser.new_context.return_value.new_page.return_value = page
    p = mock.MagicMock()
    p.chromium.launch.return_value = browser
    cm = mock.MagicMock()
    cm.__enter__.return_value = p
    return mock.MagicMock(return_value=cm)


class FakePace:
    """`turns.PACE` on a fake clock, without a file."""

    def __init__(self, clock: dict, gap: float = 4):
        self.clock, self.gap, self.next_at = clock, gap, 0.0

    def take_turn(self) -> float:
        now = self.clock["now"]
        if self.next_at > now:
            return self.next_at - now
        self.next_at = now + self.gap
        return 0.0

    def pause(self, seconds: float) -> None:
        self.next_at = max(self.next_at, self.clock["now"] + seconds)


async def inline(fn, *args):
    return fn(*args)


class ReadsEveryPage(unittest.TestCase):
    """By the search form; `ReadsEveryPageDirectly` runs all of it again by
    the results page's own address."""
    DIRECT = "0"

    def setUp(self):
        patch = mock.patch.dict(scraper_mod.os.environ, {"EIIR_DIRECT_SEARCH": self.DIRECT})
        patch.start()
        self.addCleanup(patch.stop)

    def _run(self, page: FakeRegister, dob: str = CLIENT_DOB, seconds_per_page: float = 0.0,
             waited: float | None = None):
        """`seconds_per_page`: a fake clock moves on that much per page load.
        `waited`: seconds the request queued before the search began."""
        clock = self.clock = {"now": 1000.0}
        self.pauses = []

        def sleep(seconds):
            self.pauses.append(seconds)
            clock["now"] += seconds
        real_goto = page.goto

        def timed_goto(url, **kw):
            clock["now"] += seconds_per_page
            return real_goto(url, **kw)

        page.goto = timed_goto
        with mock.patch.object(scraper_mod, "sync_playwright", _fake_playwright(page)), \
             mock.patch.object(scraper_mod, "upload_screenshot_to_s3_sync", return_value="s3://shot"), \
             mock.patch.object(scraper_mod.time, "monotonic", lambda: clock["now"]), \
             mock.patch.object(scraper_mod.time, "sleep", sleep), \
             mock.patch.object(scraper_mod.os, "makedirs"), \
             mock.patch("builtins.open", mock.mock_open()):
            arrival = clock["now"] - (waited or 0)
            self.visits = []

            async def once():
                self.visits.append(clock["now"] - 1000.0)
                return scraper_mod.EiirScraper().search(
                    scraper_mod.EiirQuery(forename="John", surname="Smith", dob=dob, follow_details=True),
                    arrival=arrival)

            async def fake_sleep(seconds):
                sleep(seconds)

            async def go():
                with mock.patch.object(turns.asyncio, "sleep", fake_sleep), \
                        mock.patch.object(turns, "PACE", FakePace(clock)):
                    return await turns.search(once, arrival, lambda: False, inline)
            result = asyncio.run(go())
            self.seconds = clock["now"] - 1000.0
            return result

    def test_client_on_a_later_page_is_found(self):
        page = FakeRegister(pages=4, total=40, client_on=3)
        result = self._run(page)

        self.assertIsNone(result.error)
        self.assertEqual(len(result.records), 40)
        self.assertEqual(result.pages_read, 4)
        self.assertEqual(result.total_records, 40)
        self.assertFalse(result.truncated)
        self.assertEqual(result.verdict, "currently_in_iva")
        self.assertEqual([r.detail_url for r in result.matched_records],
                         [f"{BASE}/eiir/case-details/25"])

    def test_reads_every_page_while_time_remains(self):
        # "John Smith", live: 148 results, 15 pages, ~2s a page.
        page = FakeRegister(pages=15, total=148, client_on=14)
        result = self._run(page, seconds_per_page=2)

        self.assertEqual(result.pages_read, 15)
        self.assertEqual(len(result.records), 150)
        self.assertEqual(result.total_records, 148)
        self.assertFalse(result.truncated)
        self.assertEqual(result.verdict, "currently_in_iva")

    def test_stops_when_time_runs_out_and_says_so(self):
        # 3s a page: the search page plus pages 2..15 reach 45s at page 15.
        page = FakeRegister(pages=40, total=400)
        result = self._run(page, seconds_per_page=3)

        self.assertEqual(result.pages_read, 15)
        self.assertEqual(len(result.records), 150)
        self.assertEqual(result.total_records, 400)
        self.assertTrue(result.truncated)
        self.assertIn("ran out of time", result.error)      # never a clear (2026-12-30)

        found = self._run(FakeRegister(pages=40, total=400, client_on=2), seconds_per_page=3)
        self.assertEqual((found.error, found.verdict), (None, "currently_in_iva"))

        no_dob = self._run(FakeRegister(pages=40, total=400), seconds_per_page=3, dob="")
        self.assertEqual((no_dob.error, no_dob.verdict), (None, "no_dob_provided"))

    def test_page_backstop(self):
        page = FakeRegister(pages=scraper_mod.MAX_RESULT_PAGES + 5, total=9999)
        result = self._run(page)

        self.assertEqual(result.pages_read, scraper_mod.MAX_RESULT_PAGES)
        self.assertTrue(result.truncated)

    def test_one_page_is_not_truncated(self):
        page = FakeRegister(pages=1, total=10)
        result = self._run(page)

        self.assertEqual(result.pages_read, 1)
        self.assertFalse(result.truncated)

    def test_failed_later_page_keeps_a_match_already_found(self):
        page = FakeRegister(pages=5, total=50, client_on=2, broken_page=3)
        result = self._run(page)

        self.assertIsNone(result.error)
        self.assertEqual(result.pages_read, 2)
        self.assertEqual(len(result.records), 20)
        self.assertTrue(result.truncated)
        self.assertEqual(result.verdict, "currently_in_iva")

    def test_failed_later_page_without_a_match_is_an_error_not_a_clear(self):
        page = FakeRegister(pages=5, total=50, broken_page=3)
        result = self._run(page)

        self.assertIn("page 3", result.error)
        self.assertTrue(result.truncated)

    def test_site_error_page_mid_walk_is_retried(self):
        # Live: "John Smith" stopped at page 5 of 15, untruncated, "not on register".
        page = FakeRegister(pages=8, total=80, client_on=7, error_page={5: 1})
        result = self._run(page)

        self.assertIsNone(result.error)
        self.assertEqual(result.pages_read, 8)
        self.assertFalse(result.truncated)
        self.assertEqual(result.verdict, "currently_in_iva")

    def test_site_error_page_twice_mid_walk_is_an_error(self):
        page = FakeRegister(pages=8, total=80, error_page={5: 2})
        result = self._run(page)

        self.assertIn("page 5", result.error)
        self.assertEqual(result.pages_read, 4)

    def test_site_error_page_for_the_search_is_retried(self):
        # Live: "David Jones" came back with 0 records -> "not_on_register".
        page = FakeRegister(pages=1, total=10, client_on=1, error_page={1: 1})
        result = self._run(page)

        self.assertIsNone(result.error)
        self.assertEqual(result.verdict, "currently_in_iva")

    def test_a_refused_search_waits_for_the_pause_then_tries_again(self):
        page = FakeRegister(pages=1, total=10, client_on=1, error_page={1: 2})
        result = self._run(page, seconds_per_page=0.2)

        self.assertIsNone(result.error)
        self.assertEqual(result.verdict, "currently_in_iva")
        self.assertEqual(len(self.visits), 3)
        for a, b in zip(self.visits, self.visits[1:]):
            self.assertGreaterEqual(b - a, turns.REFUSED_PAUSE_SECONDS)

    def test_no_further_try_without_time_for_it(self):
        page = FakeRegister(pages=1, total=10, client_on=1, error_page={1: 99})
        result = self._run(page, seconds_per_page=2)

        self.assertIn("error page", result.error)
        self.assertLessEqual(max(self.visits), turns.LAST_START_SECONDS)
        self.assertLess(self.seconds, 55)

    def test_a_late_try_never_waits_past_the_limit(self):
        page = FakeRegister(pages=1, total=10, client_on=1, error_page={1: 2})
        timeouts = []
        real = page.goto
        page.goto = lambda url, **kw: (timeouts.append(kw["timeout"]) if url == scraper_mod.SEARCH_URL
                                       else None, real(url, **kw))
        self._run(page, seconds_per_page=1)
        self.assertEqual(timeouts[0], 45000)
        self.assertLess(timeouts[2], 31000)

    def test_waiting_up_to_ten_seconds_changes_nothing(self):
        for waited in (None, 0, 10):
            with self.subTest(waited=waited):
                result = self._run(FakeRegister(pages=40, total=400), seconds_per_page=3, waited=waited)
                self.assertEqual((result.pages_read, result.truncated), (15, True))
                self.assertIn("ran out of time", result.error)

    def test_a_long_wait_that_leaves_pages_unread_is_an_error_not_a_clear(self):
        result = self._run(FakeRegister(pages=40, total=400), seconds_per_page=3, waited=20)
        self.assertLess(self.seconds, 40)                   # 20 waited + this < CAT's 60
        self.assertTrue(result.truncated)
        self.assertIn("ran out of time", result.error)

        found = self._run(FakeRegister(pages=40, total=400, client_on=2), seconds_per_page=3, waited=20)
        self.assertIsNone(found.error)                      # a match stands
        self.assertEqual(found.verdict, "currently_in_iva")

        short = self._run(FakeRegister(pages=2, total=20), seconds_per_page=3, waited=20)
        self.assertEqual((short.error, short.verdict), (None, "not_on_register"))

    def test_extra_tries_that_leave_pages_unread_are_an_error_not_a_clear(self):
        result = self._run(FakeRegister(pages=40, total=400, error_page={1: 1}), seconds_per_page=3)
        self.assertTrue(result.truncated)
        self.assertIn("ran out of time", result.error)

    def test_site_error_page_for_every_try_is_an_error_not_a_clear(self):
        page = FakeRegister(pages=1, total=10, client_on=1, error_page={1: 99})
        result = self._run(page)
        self.assertGreater(len(self.visits), 1)

        self.assertIn("error page", result.error)
        self.assertEqual(result.records, [])
        self.assertNotEqual(result.verdict, "not_on_register")

    def test_fewer_rows_than_the_register_s_count_is_truncated(self):
        page = FakeRegister(pages=2, total=25)     # 20 rows served, register says 25
        result = self._run(page)
        self.assertTrue(result.truncated)
        # Every page was read: not an error, a re-run would give the same.
        self.assertEqual((result.error, result.verdict), (None, "not_on_register"))

    def test_the_clients_case_page_is_tried_twice(self):
        for bad in ("raises", "error page"):
            for times in (1, 2):
                with self.subTest(bad=bad, times=times):
                    page = BadCasePage(times, bad, pages=2, total=20, client_on=2)
                    result = self._run(page)
                    self.assertEqual(len(page.case_pages_opened()), 2)
                    if times == 1:
                        self.assertEqual((result.error, result.verdict), (None, "currently_in_iva"))
                    else:
                        self.assertIn("case page did not open", result.error)

    def test_no_second_try_at_a_case_page_without_time_for_it(self):
        page = BadCasePage(9, "raises", pages=2, total=20, client_on=2)
        result = self._run(page, seconds_per_page=18)       # 54 of 55s gone
        self.assertEqual(len(page.case_pages_opened()), 1)
        self.assertIn("case page did not open", result.error)

    def test_a_strangers_case_page_that_fails_changes_nothing(self):
        result = self._run(BadCasePage(10, "raises", pages=1, total=10))
        self.assertEqual((result.error, result.verdict), (None, "not_on_register"))

    def test_screenshot_is_still_page_one(self):
        page = FakeRegister(pages=3, total=30)
        self._run(page)
        self.assertEqual(page.screenshots, [_results_url(1)])

    def test_multi_page_with_dob_opens_only_the_match(self):
        # Near-hit case pages pushed a live 10-page search past CAT's 60s.
        page = FakeRegister(pages=10, total=100, client_on=9)
        result = self._run(page)

        self.assertEqual(page.case_pages_opened(), [f"{BASE}/eiir/case-details/85"])
        self.assertEqual(result.verdict, "currently_in_iva")

    def test_one_page_with_dob_still_opens_near_hits(self):
        page = FakeRegister(pages=1, total=10, client_on=1)
        result = self._run(page)

        self.assertEqual(len(page.case_pages_opened()), 10)
        self.assertEqual(result.verdict, "currently_in_iva")

    def test_a_blank_list_dob_is_not_opened_as_a_possible_match(self):
        # Live (Dec 2026): "No Date of Birth Found" in the list is the same on
        # the case page, so opening it can never produce a match.
        from scrapers.eiir.models import EiirRecord
        page = mock.MagicMock()
        records = [EiirRecord(name="No DOB", detail_url=f"{BASE}/eiir/case-details/1"),
                   EiirRecord(name="Client", date_of_birth="1985-03-14",
                              detail_url=f"{BASE}/eiir/case-details/2")]
        page.content.return_value = _detail(CLIENT_DOB)
        scraper_mod.EiirScraper()._enrich_with_details(page, records, "1985-03-14", near_hit_budget=0)
        self.assertEqual([c.args[0] for c in page.goto.call_args_list], [f"{BASE}/eiir/case-details/2"])

    def test_no_dob_opens_at_most_the_near_hit_cap(self):
        page = FakeRegister(pages=10, total=100)
        result = self._run(page, dob="")

        self.assertEqual(len(page.case_pages_opened()), scraper_mod.MAX_NEAR_HIT_DETAILS)
        self.assertEqual(len(result.records), 100)
        self.assertEqual(result.verdict, "no_dob_provided")


class ReadsEveryPageDirectly(ReadsEveryPage):
    DIRECT = "1"

    def test_the_form_is_not_used(self):
        page = FakeRegister(pages=2, total=20, client_on=2)
        self._run(page)
        self.assertNotIn("search", page.visited)
        self.assertEqual(page.visited[0], _results_url(1))

    # The form is tried within the same visit, so a refusal shows up later.
    def test_a_refused_search_waits_for_the_pause_then_tries_again(self):
        page = FakeRegister(pages=1, total=10, client_on=1, error_page={1: 4})
        result = self._run(page, seconds_per_page=0.2)
        self.assertEqual((result.error, result.verdict), (None, "currently_in_iva"))
        self.assertEqual(len(self.visits), 3)
        for a, b in zip(self.visits, self.visits[1:]):
            self.assertGreaterEqual(b - a, turns.REFUSED_PAUSE_SECONDS)

    def test_extra_tries_that_leave_pages_unread_are_an_error_not_a_clear(self):
        result = self._run(FakeRegister(pages=40, total=400, error_page={1: 2}), seconds_per_page=3)
        self.assertTrue(result.truncated)
        self.assertIn("ran out of time", result.error)

    def test_a_late_try_never_waits_past_the_limit(self):
        page = FakeRegister(pages=1, total=10, client_on=1, error_page={1: 99})
        waits = []
        real = page.goto
        page.goto = lambda url, **kw: (waits.append((self.clock["now"] - 1001, kw["timeout"] / 1000)),
                                       real(url, **kw))
        self._run(page, seconds_per_page=1)
        for now, wait in waits:
            self.assertLessEqual(now + wait, scraper_mod.TOTAL_TIME_BUDGET_SECONDS + 0.01)


class DirectAddress(unittest.TestCase):
    """`_open_results`: only this name's results are taken from it."""

    def open(self, body, name="John Smith"):
        page = mock.MagicMock()
        page.content.return_value = body
        with mock.patch.object(scraper_mod.logger, "warning") as warn:
            html, _soup = scraper_mod.EiirScraper._open_results(page, name, scraper_mod.time.monotonic() + 45)
        self.assertNotIn("Smith", str(warn.call_args_list))
        return html is not None, page.goto.call_args.args[0]

    @staticmethod
    def nobody(name):
        return (f"<main><p class='govuk-body'>We didn't find any results for '{name}'. "
                "Try searching again.</p></main>")

    def test_the_address_is_the_sites_own(self):
        # Seen live 2026-12-30, after the site's own search form.
        for name, term in (("John Smith", TERM), ("Zo\u00eb Smith", "Wm_DqyBTbWl0aA"),
                           ("Sean O'Brien", "U2VhbiBPJ0JyaWVu")):
            self.assertEqual(self.open(_results_page(1, 1, 3), name), (True, f"{BASE}/eiir/search-results/{term}/1/"))

    def test_nobody_found_counts_only_for_this_name(self):
        self.assertTrue(self.open(self.nobody("John Smith"))[0])
        self.assertTrue(self.open(self.nobody("john  SMITH"))[0])
        self.assertTrue(self.open(self.nobody("Sean O'Brien"), "Sean O'Brien")[0])
        self.assertFalse(self.open(self.nobody("&\ufffd\u049a+a"))[0])      # live: a name sent unencoded
        self.assertFalse(self.open(self.nobody("John Smithson"))[0])

    def test_anything_else_goes_to_the_form(self):
        self.assertFalse(self.open(SITE_ERROR_PAGE)[0])
        self.assertFalse(self.open("<title>Problem</title><p>Sorry")[0])

    def test_a_page_that_does_not_load_goes_to_the_form(self):
        page = FakeRegister(pages=1, total=10, client_on=1)
        real = page.goto

        def goto(url, **kw):
            if "/search-results/" in url:
                raise TimeoutError(f"no answer from {url}")
            return real(url, **kw)
        page.goto = goto
        with mock.patch.dict(scraper_mod.os.environ, {"EIIR_DIRECT_SEARCH": "1"}), \
                mock.patch.object(scraper_mod, "sync_playwright", _fake_playwright(page)), \
                mock.patch.object(scraper_mod, "debug_artifacts_enabled", return_value=False), \
                mock.patch.object(scraper_mod, "upload_screenshot_to_s3_sync", return_value="s3://shot"), \
                self.assertLogs(scraper_mod.logger, "WARNING") as logs:
            result = scraper_mod.EiirScraper().lookup("John", "Smith", dob=CLIENT_DOB)
        self.assertEqual((result.error, result.verdict), (None, "currently_in_iva"))
        self.assertIn("search", page.visited)
        self.assertNotIn(TERM, "\n".join(logs.output))          # the name, encoded


class PaginationParsing(unittest.TestCase):

    def test_next_url_and_total(self):
        html = _results_page(1, pages=15, total=148)
        self.assertEqual(parse_next_page_url(html), _results_url(2))
        self.assertEqual(parse_total_records(html), 148)

    def test_last_page_has_no_next(self):
        self.assertIsNone(parse_next_page_url(_results_page(15, pages=15, total=148)))

    def test_count_with_thousands_separator(self):
        self.assertEqual(parse_total_records("<p>Your search returned 1,204 records.</p>"), 1204)

    def test_site_error_page_is_not_a_results_page(self):
        from scrapers.eiir.parser import is_results_page
        self.assertFalse(is_results_page(SITE_ERROR_PAGE))
        self.assertTrue(is_results_page(_results_page(1, pages=1, total=3)))
        self.assertTrue(is_results_page(
            "<main><p class='govuk-body'>We didn't find any results for 'Zqxwv Plmokn'. "
            "Try searching again.</p></main>"))

    def test_pagination_links_are_never_records(self):
        # No table rows -> the anchor fallback runs; it must skip the page links.
        html = ('<html><body><main><nav class="govuk-pagination">'
                f'<a href="/eiir/search-results/{TERM}/1/">1</a>'
                f'<a href="/eiir/search-results/{TERM}/2/" rel="next">Next</a>'
                '</nav></main></body></html>')
        self.assertEqual(parse_results(html), [])


if __name__ == "__main__":
    unittest.main()
