"""Batch LR-1, F7: the LR portal never orders one of several titles.

Before this batch, step 6 of ``LandRegistryScraper.scrape`` clicked the
*first* "Order Official Copies" link of the search results and went on to the
fee page (step 10), where the paid order is submitted. A search that matched
several titles therefore ordered whichever came first, without asking.

These tests drive ``scrape`` over the batch 1a scripted portal page (already
signed in; fake Playwright, stealth, user agent, S3 and downloads) with 0, 1
and several title links, and check:

- zero titles: ``no_results``, as before, and nothing ordered;
- one title: the order goes ahead exactly as before (its href is not read);
- one title linked twice (same href): counted once, the order goes ahead;
- several titles: the job stops before the order with an error, never clicks
  a title, never selects OC1, never presses the fee page's submit button and
  downloads nothing; the result keys are unchanged; the browser is closed;
- a title link whose href cannot be read counts as a title of its own, and an
  error while counting ends the job before anything is ordered.

Nothing here touches HMLR: no login, no search, no order, no download.

Run from backend/:
    pytest tests/test_batch_lr1_titles.py -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError  # noqa: E402

from unittest import mock  # noqa: E402

import tests.test_batch1_lr_portal_documents as b1  # noqa: E402

RESULT_KEYS = b1.RESULT_KEYS

TITLE_SEL = "a[href*='OCS2205.do']"
FEE_SUBMIT = "input[name='btnSubmit']"
OC1 = "input[value='OC1']"
HREF_A = "/eservices/ECOCS_OfficialCopies/ocs/OCS2205.do?row=1"
HREF_B = "/eservices/ECOCS_OfficialCopies/ocs/OCS2205.do?row=2"
HREF_C = "/eservices/ECOCS_OfficialCopies/ocs/OCS2205.do?row=3"

# CAT's permanent-failure phrases (§C.13). CAT does not call the portal path
# (it orders through the Business Gateway), but no new text may contain them.
CAT_PERMANENT = ("Could not find '", "Ambiguous match for '", "No house number or name was given",
                 "This case has no partner to search", "to_dict")


class _TitleLink:
    def __init__(self, page: "_TitlesPage", index: int):
        self.page, self.index = page, index

    def get_attribute(self, name):
        self.page.href_reads.append(self.index)
        if self.page.href_error:
            raise RuntimeError("element is not attached to the DOM")
        return self.page.title_hrefs[self.index] if name == "href" else None

    def click(self, **kw):
        self.page.clicked.append(TITLE_SEL)
        self.page.title_clicks.append(self.index)


class _TitleLinks:
    """``page.locator(TITLE_SEL)``: one link per entry of ``title_hrefs``."""

    def __init__(self, page: "_TitlesPage"):
        self.page = page

    def count(self):
        self.page.count_calls += 1
        if self.page.count_error:
            raise RuntimeError("Target page, context or browser has been closed")
        return len(self.page.title_hrefs)

    def nth(self, i):
        return _TitleLink(self.page, i)

    first = property(lambda self: _TitleLink(self.page, 0))


class _TitlesPage(b1._DocumentPortalPage):
    """The batch 1a page, with a configurable search-results list and a record
    of every ``page.click`` / ``page.check`` (the fee submit is a page click)."""

    def __init__(self, pw, *, title_hrefs=(HREF_A,), count_error=False, href_error=False, **kw):
        super().__init__(pw, **kw)
        self.title_hrefs = list(title_hrefs)
        self.count_error = count_error
        self.href_error = href_error
        self.count_calls = 0
        self.href_reads: list[int] = []
        self.title_clicks: list[int] = []
        self.checked: list[str] = []

    def wait_for_selector(self, selector, **kw):
        if "OCS2205" in selector and not self.title_hrefs:
            raise PlaywrightTimeoutError("Timeout 30000ms exceeded.")
        return super().wait_for_selector(selector, **kw)

    def locator(self, selector, **kw):
        if selector == TITLE_SEL:
            return _TitleLinks(self)
        return super().locator(selector, **kw)

    def click(self, selector, **kw):
        self.clicked.append(selector)

    def check(self, selector, **kw):
        self.checked.append(selector)


class LrPortalMultipleTitleTests(b1.LrPortalDocumentPathTests):
    """Reuses the batch 1a fixture (temp download dir, fake UA, S3 patch).
    The inherited document-path tests are not re-run here."""

    def run_titles(self, *, title_number="", **page_kw):
        q = self.query()
        q.title_number = title_number
        q.house, q.postcode = "1 Test Street", "TE1 1ST"
        holder = {}

        def factory(pw, **kw):
            holder["page"] = _TitlesPage(pw, **{**kw, **page_kw})
            return holder["page"]

        with mock.patch.object(b1, "_DocumentPortalPage", factory):
            out, _, pw, logs = self.run_job(query=q)
        return out, holder.get("page"), pw, logs

    def assert_nothing_ordered(self, out, page, pw):
        self.assertNotIn(FEE_SUBMIT, page.clicked)        # the paid step
        self.assertNotIn(OC1, page.checked)               # the order type
        self.assertEqual(page.title_clicks, [])           # no title chosen
        self.assertEqual(page.download_timeouts, [])      # no document step
        self.assertEqual(self.saved_names(), [])
        self.assertEqual((out.register_local_path, out.title_plan_local_path), ("", ""))
        self.assertEqual((out.title_number, out.address, out.tenure), ("", "", ""))
        self.assertEqual((out.register_data, out.title_plan_data), ({}, {}))
        self.assertEqual(list(out.to_dict()), RESULT_KEYS)
        self.assert_all_closed(pw)

    def assert_ordered_once(self, out, page, pw):
        self.assertIsNone(out.error, out.error)
        self.assertEqual(page.title_clicks, [0])          # the first (only) title
        self.assertEqual(page.checked.count(OC1), 1)
        self.assertEqual(page.clicked.count(FEE_SUBMIT), 1)
        self.assertTrue(out.register_local_path)
        self.assertEqual(list(out.to_dict()), RESULT_KEYS)
        self.assert_all_closed(pw)

    # ── zero, one ────────────────────────────────────────────────────────────
    def test_zero_titles_is_no_results_and_nothing_is_ordered(self):
        out, page, pw, _ = self.run_titles(title_hrefs=())
        self.assertEqual(out.error, "no_results")
        self.assertEqual(page.count_calls, 0)             # stopped at the wait, as before
        self.assert_nothing_ordered(out, page, pw)

    def test_one_title_is_ordered_as_before_without_reading_its_href(self):
        out, page, pw, _ = self.run_titles(title_hrefs=(HREF_A,))
        self.assert_ordered_once(out, page, pw)
        self.assertEqual(page.count_calls, 1)
        self.assertEqual(page.href_reads, [])

    def test_one_title_ordered_by_title_number_as_before(self):
        out, page, pw, _ = self.run_titles(title_number="AB123456", title_hrefs=(HREF_A,))
        self.assert_ordered_once(out, page, pw)
        self.assertEqual(out.title_number, "AB123456")

    def test_one_title_linked_twice_counts_once_and_is_ordered(self):
        out, page, pw, _ = self.run_titles(title_hrefs=(HREF_A, " " + HREF_A + " "))
        self.assert_ordered_once(out, page, pw)
        self.assertEqual(page.href_reads, [0, 1])

    # ── several ──────────────────────────────────────────────────────────────
    def test_several_titles_stop_before_the_order(self):
        for hrefs in [(HREF_A, HREF_B), (HREF_A, HREF_B, HREF_C), (HREF_A, HREF_A, HREF_B)]:
            n = len(set(hrefs))
            with self.subTest(hrefs=hrefs):
                out, page, pw, _ = self.run_titles(title_hrefs=hrefs)
                self.assertEqual(out.error, self.module.MSG_MULTIPLE_TITLES.format(n=n))
                self.assertTrue(out.error.startswith(f"{n} titles match this search. Nothing was ordered."))
                self.assert_nothing_ordered(out, page, pw)

    def test_several_titles_with_a_title_number_also_stop(self):
        out, page, pw, _ = self.run_titles(title_number="AB123456", title_hrefs=(HREF_A, HREF_B))
        self.assertEqual(out.error, self.module.MSG_MULTIPLE_TITLES_FOR_TITLE.format(n=2))
        self.assert_nothing_ordered(out, page, pw)

    def test_links_whose_href_cannot_be_read_each_count_as_a_title(self):
        for hrefs, n in [((None, None), 2), ((HREF_A, None), 2), (("", HREF_A, HREF_A), 2)]:
            with self.subTest(hrefs=hrefs):
                out, page, pw, _ = self.run_titles(title_hrefs=hrefs)
                self.assertEqual(out.error, self.module.MSG_MULTIPLE_TITLES.format(n=n))
                self.assert_nothing_ordered(out, page, pw)

    def test_an_error_while_counting_ends_the_job_before_the_order(self):
        for kw, text in [({"count_error": True}, "browser has been closed"),
                         ({"href_error": True, "title_hrefs": (HREF_A, HREF_B)}, "not attached")]:
            with self.subTest(**{k: v for k, v in kw.items() if k != "title_hrefs"}):
                out, page, pw, _ = self.run_titles(**kw)
                self.assertIn(text, out.error)
                self.assert_nothing_ordered(out, page, pw)

    def test_the_log_line_names_the_count_and_no_search_input(self):
        out, _, _, logs = self.run_titles(title_number="AB123456", title_hrefs=(HREF_A, HREF_B, HREF_C))
        hits = [m for m in logs if "matched 3 titles; nothing ordered" in m]
        self.assertEqual(len(hits), 1, logs)
        for line in logs:
            for value in ("1 Test Street", "TE1 1ST", "AB123456", "OCS2205.do?row"):
                self.assertNotIn(value, line)

    def test_the_new_texts_say_nothing_was_ordered_and_avoid_cat_phrases(self):
        for text in (self.module.MSG_MULTIPLE_TITLES, self.module.MSG_MULTIPLE_TITLES_FOR_TITLE):
            self.assertIn("Nothing was ordered.", text)
            self.assertNotIn("no_results", text)
            for phrase in CAT_PERMANENT:
                self.assertNotIn(phrase, text)

    # ── the helper on its own ────────────────────────────────────────────────
    def test_count_title_results(self):
        count = self.module.LandRegistryScraper._count_title_results

        class _Page:
            def __init__(self, hrefs):
                self.title_hrefs, self.count_error, self.href_error = list(hrefs), False, False
                self.count_calls, self.href_reads, self.clicked, self.title_clicks = 0, [], [], []

            def locator(self, selector):
                assert selector == TITLE_SEL, selector
                return _TitleLinks(self)

        for hrefs, n in [((), 0), ((HREF_A,), 1), ((HREF_A, HREF_A), 1), ((HREF_A, HREF_B), 2),
                         ((HREF_A, None), 2), ((None,), 1), ((HREF_A, HREF_B, HREF_A, HREF_C), 3)]:
            with self.subTest(hrefs=hrefs):
                self.assertEqual(count(_Page(hrefs)), n)

    def test_the_step_6_selector_is_unchanged(self):
        self.assertEqual(self.module.TITLE_RESULT_LINK, TITLE_SEL)


# Only the F7 tests run from this file; the batch 1a tests run from their own.
for _name in [n for n in dir(b1.LrPortalDocumentPathTests) if n.startswith("test_")]:
    if _name not in LrPortalMultipleTitleTests.__dict__:
        setattr(LrPortalMultipleTitleTests, _name, None)

if __name__ == "__main__":
    unittest.main()
