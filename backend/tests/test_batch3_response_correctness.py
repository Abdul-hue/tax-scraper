"""Batch 3: response correctness (§C.15.9), offline.

One regression test (or more) for every approved batch 3 change:

- LR portal (3b-1a/b/c): a signed-out session before the search results is not
  "no_results" and says nothing was ordered; a document missing or unreadable
  after the order keeps the purchase status; a later error is joined to an
  earlier one instead of replacing it.
- Quick routes: child maintenance without a result paragraph, Mouseprice with
  none of the figures, Parkers without prices, Nationwide without a
  percentage, council tax rows without a band or amount, a payslip without a
  required row, LPS with no properties / unread details / a capped search.
- IDU API (item 14): a report that contains none of the checks is incomplete,
  and what it does contain is kept.

Nothing here reaches a network, HMLR, IDU or S3: browsers, HTTP sessions and
uploads are fakes, files go to temporary directories, the people are made up.
The Land Registry Business Gateway is not covered: its batch 3 items are held.

Run from backend/:
    pytest tests/test_batch3_response_correctness.py -v
"""
from __future__ import annotations

import contextlib
import copy
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests import _fake_playwright as fp  # noqa: E402
from tests import test_batch1_lr_portal_documents as b1  # noqa: E402
from tests._fake_playwright import FakePlaywright  # noqa: E402
from tests.test_phase4_browser_cleanup import URL, _upload_patch  # noqa: E402
from tests.test_phase4_browser_cleanup_b3 import _mouseprice, _ParkersLocator  # noqa: E402


class _OfflineCase(unittest.TestCase):
    """A temporary working directory; no .env, no sleeps."""

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp(prefix="batch3_"))
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        old_cwd = os.getcwd()
        os.chdir(self.tmpdir)
        self.addCleanup(os.chdir, old_cwd)
        for p in (mock.patch("dotenv.load_dotenv", return_value=False), mock.patch("time.sleep")):
            p.start()
            self.addCleanup(p.stop)


# ═════════════════════════════════════════════════════════════════════════════
# Land Registry portal (3b-1a, 3b-1b, 3b-1c)
# ═════════════════════════════════════════════════════════════════════════════
def _page(url="https://eservices.landregistry.gov.uk/eservices/results", visible=(), raises=False):
    def locator(selector):
        if raises:
            raise RuntimeError("page closed")
        return types.SimpleNamespace(is_visible=lambda: selector in visible)
    return types.SimpleNamespace(url=url, locator=locator)


class LrSessionLostTests(unittest.TestCase):
    from scrapers.landregistry import scraper as module

    def test_the_sign_in_page_or_its_prompts_mean_the_session_was_lost(self):
        lost = self.module.LandRegistryScraper._session_lost
        self.assertTrue(lost(_page(url="https://eservices.landregistry.gov.uk/pkmslogin.form")))
        self.assertTrue(lost(_page(visible=("input#username",))))
        self.assertTrue(lost(_page(visible=("a[href='/pkmsdisplace']",))))

    def test_a_results_page_without_titles_is_not_a_lost_session(self):
        self.assertFalse(self.module.LandRegistryScraper._session_lost(_page()))

    def test_a_failing_page_counts_as_not_lost_and_never_raises(self):
        self.assertFalse(self.module.LandRegistryScraper._session_lost(_page(raises=True)))

    def test_the_lost_session_message_says_nothing_was_ordered(self):
        # It is used only before the fee step (step 10), where that is true.
        self.assertIn("Nothing was ordered", self.module.MSG_SESSION_LOST)
        self.assertNotEqual(self.module.MSG_SESSION_LOST, "no_results")


class LrDocumentProblemsTests(unittest.TestCase):
    """``_document_problems`` alone, over every combination that matters."""
    from scrapers.landregistry import scraper as module

    READABLE = {"a_register": {"raw": "Property"}, "b_register": {"raw": "Proprietor"},
                "parse_error": None}

    def problems(self, *, register=True, plan=True, reg_path="r.pdf", reg_data=READABLE,
                 plan_path="p.pdf", reg_failed=False, plan_failed=False):
        result = types.SimpleNamespace(register_local_path=reg_path, register_data=reg_data,
                                       title_plan_local_path=plan_path)
        query = types.SimpleNamespace(order_register=register, order_title_plan=plan)
        return self.module.LandRegistryScraper._document_problems(result, query, reg_failed, plan_failed)

    def test_complete_documents_have_no_problem(self):
        self.assertEqual(self.problems(), [])
        self.assertEqual(self.problems(plan=False, plan_path=""), [])
        self.assertEqual(self.problems(register=False, reg_path="", reg_data={}), [])

    def test_unreadable_registers(self):
        m = self.module
        cases = {"parse error": {"parse_error": "bad pdf"},
                 "no section A": {"b_register": {"raw": "Proprietor"}},
                 "no section B": {"a_register": {"raw": "Property"}},
                 "empty sections": {"a_register": {"raw": ""}, "b_register": {"raw": ""}},
                 "sections not objects": {"a_register": "x", "b_register": "y"},
                 "nothing parsed": {}}
        for name, data in cases.items():
            with self.subTest(name):
                self.assertEqual(self.problems(reg_data=data), [m.MSG_REGISTER_UNREADABLE])

    def test_a_missing_register_keeps_the_purchase_status(self):
        m = self.module
        self.assertEqual(self.problems(reg_path="", reg_data={}),
                         [m.MSG_REGISTER_MISSING])
        self.assertIn("may have been charged", m.MSG_REGISTER_MISSING)
        self.assertNotIn("Nothing was ordered", m.MSG_REGISTER_MISSING)

    def test_the_title_plan_message_says_the_register_is_complete_only_when_it_is(self):
        m = self.module
        self.assertEqual(self.problems(plan_path=""), [m.MSG_TITLE_PLAN_MISSING])
        self.assertEqual(self.problems(plan_path="", reg_data={}),
                         [m.MSG_REGISTER_UNREADABLE, m.MSG_TITLE_PLAN_NOT_OFFERED])
        self.assertEqual(self.problems(plan_path="", reg_path="", reg_data={}),
                         [m.MSG_REGISTER_MISSING, m.MSG_TITLE_PLAN_NOT_OFFERED])
        self.assertEqual(self.problems(plan_path="", reg_path="", reg_failed=True),
                         [m.MSG_TITLE_PLAN_NOT_OFFERED])

    def test_a_title_plan_only_order_without_the_plan_keeps_the_purchase_status(self):
        m = self.module
        self.assertEqual(self.problems(register=False, reg_path="", reg_data={}, plan_path=""),
                         [m.MSG_TITLE_PLAN_ONLY_MISSING])
        self.assertIn("may have been charged", m.MSG_TITLE_PLAN_ONLY_MISSING)

    def test_a_reported_download_error_is_not_reported_twice(self):
        self.assertEqual(self.problems(reg_path="", reg_data={}, reg_failed=True), [])
        self.assertEqual(self.problems(plan_path="", plan_failed=True), [])


class LrPortalBatch3Tests(unittest.TestCase):
    """The whole job, on batch 1a's scripted documents page."""
    from scrapers.landregistry import scraper as module

    setUp = b1.LrPortalDocumentPathTests.setUp
    query = b1.LrPortalDocumentPathTests.query
    run_job = b1.LrPortalDocumentPathTests.run_job
    assert_all_closed = b1.LrPortalDocumentPathTests.assert_all_closed

    def test_a_register_only_order_needs_no_title_plan(self):
        out, _, pw, _ = self.run_job(query=self.query(order_title_plan=False),
                                        hrefs={"register": b1.REG_HREF})
        self.assertIsNone(out.error, out.error)
        self.assertTrue(out.register_local_path)
        self.assert_all_closed(pw)

    def test_a_title_plan_only_order_that_succeeds_has_no_error(self):
        out, _, pw, _ = self.run_job(query=self.query(order_register=False),
                                     hrefs={"title_plan": b1.TP_HREF})
        self.assertIsNone(out.error, out.error)
        self.assertEqual(out.register_local_path, "")
        self.assertTrue(out.title_plan_local_path)
        self.assert_all_closed(pw)

    def test_a_title_plan_only_order_without_the_plan_keeps_the_purchase_status(self):
        out, _, pw, _ = self.run_job(query=self.query(order_register=False), hrefs={})
        self.assertEqual(out.error, self.module.MSG_TITLE_PLAN_ONLY_MISSING)
        self.assert_all_closed(pw)

    def test_a_register_without_section_a_is_an_error_and_the_document_is_kept(self):
        def parse(path, doc_type="register"):
            data = b1._fake_parse(path, doc_type)
            if doc_type == "register":
                data["a_register"] = {"raw": ""}
            return data
        out, _, pw, _ = self.run_job(parse=parse)
        self.assertEqual(out.error, self.module.MSG_REGISTER_UNREADABLE)
        self.assertTrue(out.register_local_path and out.title_plan_local_path)
        self.assertEqual(out.register_data["a_register"], {"raw": ""})
        self.assert_all_closed(pw)

    def test_a_register_download_failure_is_reported_once(self):
        out, _, pw, _ = self.run_job(download_fail={"register": "timeout"})
        self.assertTrue(out.error.startswith("Register PDF download error: "), out.error)
        self.assertNotIn(self.module.MSG_REGISTER_MISSING, out.error)
        self.assertNotIn(self.module.MSG_REGISTER_UNREADABLE, out.error)
        self.assertEqual(out.error.count(" | "), 0, out.error)
        self.assert_all_closed(pw)

    def test_a_later_error_is_joined_to_a_document_problem_not_put_in_its_place(self):
        # 3b-1c: the context close fails after the title plan was found missing.
        out, _, _, _ = self.run_job(FakePlaywright(fail_close={"context"}),
                                    hrefs={"register": b1.REG_HREF})
        self.assertEqual(out.error, self.module.MSG_TITLE_PLAN_MISSING + " | context close failed")

    def test_a_later_error_alone_reads_as_before(self):
        out, _, _, _ = self.run_job(FakePlaywright(fail_close={"context"}))
        self.assertEqual(out.error, "context close failed")


# ═════════════════════════════════════════════════════════════════════════════
# Child maintenance (3a-1)
# ═════════════════════════════════════════════════════════════════════════════
class ChildMaintenanceResultTests(_OfflineCase):
    from scrapers.child_maintenance import scraper as module

    def run_job(self, *extra):
        from scrapers.child_maintenance.models import (
            ChildMaintenanceQuery, ChildOvernightStay, ReceivingParent)
        pw = FakePlaywright(page_url="https://child-maintenance.example.invalid/your-calculation")
        q = ChildMaintenanceQuery(receiving_parents=[
            ReceivingParent(children=[ChildOvernightStay(name="Child")])])
        with contextlib.ExitStack() as stack:
            for p in (mock.patch.object(self.module, "sync_playwright", pw),
                      mock.patch.object(self.module, "PROFILE_DIR", str(self.tmpdir / "profiles")),
                      _upload_patch(self.module), *extra):
                stack.enter_context(p)
            return self.module.ChildMaintenanceScraper(headless=True).scrape(q)

    def test_a_page_without_a_result_paragraph_is_an_error(self):
        out = self.run_job()
        self.assertEqual(out.error, "Could not parse final result page")
        self.assertFalse(out.result)
        self.assertNotIn("Successfully processed", str(out.result))

    def test_a_cookie_banner_is_not_read_as_the_result(self):
        out = self.run_job(fp.child_maintenance_result("We use cookies to make this service work"))
        self.assertEqual(out.error, "Could not parse final result page")

    def test_a_result_paragraph_is_the_result(self):
        out = self.run_job(fp.child_maintenance_result())
        self.assertIsNone(out.error)
        self.assertEqual(out.result, fp.CM_RESULT_TEXT)


# ═════════════════════════════════════════════════════════════════════════════
# Mouseprice (3a-2)
# ═════════════════════════════════════════════════════════════════════════════
class MousepriceResultTests(_OfflineCase):
    from scrapers import mouseprice_scraper as module

    def scrape(self, summary=None, no_results=(False, "")):
        s = _mouseprice(self.module, self.tmpdir)
        summary = summary or {"number_of_sales": "N/A", "average_price": "N/A",
                              "avg_psqm": "N/A", "parse_success": False}
        with mock.patch.object(s, "fetch_page", return_value="<html></html>"), \
                mock.patch.object(s, "_save_screenshot", return_value=URL), \
                mock.patch.object(s, "_detect_no_results", return_value=no_results), \
                mock.patch.object(s, "parse_postcode_summary", return_value=summary):
            return s.scrape_postcode("ls27 8rr")

    def test_a_page_with_none_of_the_figures_is_an_error(self):
        out = self.scrape()
        self.assertEqual(out["error"], self.module.MSG_PAGE_UNREADABLE)
        self.assertFalse(out["parse_success"])
        self.assertEqual((out["no_results"], out["screenshot_url"]), (False, URL))

    def test_partial_figures_are_kept_without_an_error(self):
        out = self.scrape({"number_of_sales": "12", "average_price": "N/A",
                           "avg_psqm": "N/A", "parse_success": True})
        self.assertNotIn("error", out)
        self.assertEqual(out["number_of_sales"], "12")

    def test_no_results_is_unchanged(self):
        out = self.scrape(no_results=(True, "redirected to the homepage"))
        self.assertNotIn("error", out)
        self.assertTrue(out["no_results"])


# ═════════════════════════════════════════════════════════════════════════════
# Parkers (3a-3)
# ═════════════════════════════════════════════════════════════════════════════
class ParkersPriceTests(_OfflineCase):
    from scrapers.parkers import scraper as module

    def valuate(self, prices_raw):
        with contextlib.ExitStack() as stack:
            for p in (mock.patch.object(self.module, "sync_playwright", FakePlaywright()),
                      mock.patch.object(self.module, "Stealth", mock.MagicMock()),
                      mock.patch.object(self.module, "PROFILE_DIR", str(self.tmpdir / "profile")),
                      _upload_patch(self.module),
                      mock.patch.object(fp._FakePage, "locator",
                                        lambda page, selector, **kw: _ParkersLocator(selector)),
                      mock.patch.object(fp._FakePage, "evaluate",
                                        lambda page, script, *a, **kw: prices_raw, create=True)):
                stack.enter_context(p)
            return self.module.ParkersScraper(headless=True).valuate_by_reg("AB12 CDE")

    def test_a_vehicle_without_prices_is_an_extraction_error_that_keeps_the_vehicle(self):
        for raw in ({}, None, dict.fromkeys(("private_low", "private_high", "dealer_low",
                                             "dealer_high", "part_exchange"))):
            with self.subTest(raw=raw):
                out = self.valuate(raw)
                self.assertEqual((out.error, out.message), ("extraction_error", self.module.MSG_NO_PRICES))
                self.assertFalse(out.success)
                self.assertEqual((out.make, out.vehicle_full_name), ("Ford", "Ford Focus 2019"))
                self.assertEqual(out.screenshot_url, URL)

    def test_the_frontend_not_found_branch_is_not_used(self):
        self.assertNotEqual(self.valuate({}).error, "not_found")

    def test_one_price_is_enough(self):
        out = self.valuate({"part_exchange": "£5,000"})
        self.assertIsNone(out.error)
        self.assertIsNone(out.message)
        self.assertEqual(out.prices.part_exchange, "£5,000")


# ═════════════════════════════════════════════════════════════════════════════
# Nationwide (3a-4)
# ═════════════════════════════════════════════════════════════════════════════
class NationwidePercentageTests(unittest.TestCase):
    from scrapers.nationwide import parser

    def parse(self, pct):
        return self.parser.parse_results(["Q1 2015", "Q4 2026"], ["£100,000", "£125,000", pct],
                                         "Your property may be worth")

    def test_a_percentage_is_a_result(self):
        for pct in ("25.0%", "+5.2 %", "-1.3%", "\u22121.3%", "25%"):
            with self.subTest(pct=pct):
                out = self.parse(pct)
                self.assertIsNone(out.error)
                self.assertEqual(out.percentage_change, pct)

    def test_a_missing_or_unreadable_percentage_is_incomplete(self):
        for pct in ("", "n/a", "N/A", "%", "unchanged"):
            with self.subTest(pct=pct):
                out = self.parse(pct)
                self.assertEqual(out.error, self.parser.MSG_NO_PERCENTAGE)
                self.assertEqual(out.to_value, "£125,000")        # what was read is kept

    def test_the_message_is_not_read_by_cat_as_no_results(self):
        # CAT reads "no results found" (case-insensitive) as no_result.
        self.assertNotIn("no results found", self.parser.MSG_NO_PERCENTAGE.lower())

    def test_an_empty_page_still_reads_no_results(self):
        self.assertEqual(self.parser.parse_results([], [], "").error, "No results found")


# ═════════════════════════════════════════════════════════════════════════════
# Council tax (3a-5)
# ═════════════════════════════════════════════════════════════════════════════
class CouncilTaxRowsTests(_OfflineCase):
    from scrapers.counciltax import parser

    @staticmethod
    def row(address, band="C", amount="£1,842"):
        from scrapers.counciltax.models import PropertyRecord
        return PropertyRecord(address=address, band=band, annual_amount=amount)

    def test_complete_rows_have_no_message(self):
        self.assertIsNone(self.parser.incomplete_rows_message([self.row("1 Test St"), self.row("2 Test St")]))
        self.assertIsNone(self.parser.incomplete_rows_message([]))

    def test_rows_without_a_band_or_amount_are_counted(self):
        rows = [self.row("1 Test St"), self.row("2 Test St", band=""), self.row("3 Test St", amount=""),
                self.row("4 Test St", band="  ", amount="")]
        self.assertEqual(self.parser.incomplete_rows_message(rows),
                         "Council tax results incomplete: 3 of 4 rows have no band or annual amount")

    def test_the_scraper_keeps_every_row_and_adds_the_message(self):
        from scrapers.counciltax import scraper as module
        rows = [self.row("1 Test St"), self.row("2 Test St", band="")]
        pw = FakePlaywright()
        with mock.patch.object(module, "sync_playwright", pw), _upload_patch(module), \
                mock.patch("scrapers.counciltax.parser.parse_properties", return_value=rows):
            out = module.CouncilTaxScraper().lookup("LS27 8RR")
        self.assertEqual(out.error, "Council tax results incomplete: 1 of 2 rows have no band or annual amount")
        self.assertEqual([p.address for p in out.properties], ["1 Test St", "2 Test St"])


# ═════════════════════════════════════════════════════════════════════════════
# Listen to Taxman (3a-6)
# ═════════════════════════════════════════════════════════════════════════════
class TaxmanRequiredRowsTests(unittest.TestCase):
    from scrapers import listentotaxman as module

    ROWS = {"Gross Pay": {}, "Total Tax Due": {}, "National Insurance": {}, "Net Wage": {}}

    def check(self, summary, **cfg):
        self.module.ListenToTaxmanScraper._verify_required_rows(self.module.ScrapeConfig(**cfg), summary)

    def test_a_complete_payslip_passes(self):
        self.check(dict(self.ROWS))
        self.check({"gross pay": {}, "TOTAL TAX DUE": {}, "Employee National Insurance": {},
                    "Net Wage (take home)": {}})

    def test_each_missing_row_is_named(self):
        for row in ("Total Tax Due", "National Insurance", "Net Wage"):
            with self.subTest(row=row):
                summary = {k: v for k, v in self.ROWS.items() if k != row}
                with self.assertRaises(ValueError) as cm:
                    self.check(summary)
                self.assertEqual(str(cm.exception), f"Payslip is missing the {row} row(s); "
                                                    "page structure may have changed.")

    def test_several_missing_rows_are_named_together(self):
        with self.assertRaises(ValueError) as cm:
            self.check({"Gross Pay": {}})
        self.assertIn("Total Tax Due, National Insurance, Net Wage", str(cm.exception))

    def test_national_insurance_is_not_required_when_excluded(self):
        summary = {k: v for k, v in self.ROWS.items() if k != "National Insurance"}
        self.check(summary, no_ni=True)
        with self.assertRaises(ValueError):
            self.check({"Gross Pay": {}, "National Insurance": {}}, no_ni=True)


# ═════════════════════════════════════════════════════════════════════════════
# LPS (3a-7a, 3a-7b, 3a-7c)
# ═════════════════════════════════════════════════════════════════════════════
class LpsResultTests(_OfflineCase):
    from scrapers.lps import scraper as module

    @staticmethod
    def items(n, start=0):
        return [{"propertyId": str(start + i), "fullAddress": f"{start + i} Test Street",
                 "capitalValue": "100000"} for i in range(n)]

    def scrape(self, pages, max_pages=3, detail_errors=()):
        from scrapers.lps.models import LpsPropertyDetail, LpsQuery
        session = mock.MagicMock()
        session.post.return_value.json.side_effect = list(pages) + [[]] * 5

        def detail(scraper, property_id, session):
            return LpsPropertyDetail(property_id=property_id,
                                     error="boom" if property_id in detail_errors else None)
        with mock.patch.object(self.module.requests, "Session", return_value=session), \
                mock.patch.object(self.module, "sync_playwright", FakePlaywright()), \
                mock.patch.object(self.module.LpsScraper, "_fetch_detail", detail), \
                _upload_patch(self.module):
            return self.module.LpsScraper(headless=True).scrape(
                LpsQuery(postcode="BT1 1AA", max_pages=max_pages))

    def test_no_properties_is_an_error(self):
        out = self.scrape([[]])
        self.assertEqual(out.error, self.module.MSG_NO_PROPERTIES)
        self.assertEqual((out.total_found, out.properties), (0, []))

    def test_unread_details_are_counted_and_every_property_kept(self):
        out = self.scrape([self.items(3)], detail_errors=("1", "2"))
        self.assertEqual(out.error, "Details could not be read for 2 of 3 properties")
        self.assertEqual(out.total_found, 3)
        self.assertEqual(len(out.property_details), 3)

    def test_a_clean_search_has_no_error(self):
        out = self.scrape([self.items(3)])
        self.assertEqual(out.error, "")                   # the model's default, as before
        self.assertEqual(out.screenshot_url, URL)

    def test_a_search_that_stops_at_max_pages_on_a_full_page_is_truncated(self):
        out = self.scrape([self.items(10), self.items(10, 10)], max_pages=2)
        self.assertTrue(out.truncated)
        self.assertEqual((out.pages_scraped, out.total_found), (2, 20))
        self.assertEqual(out.error, "")                   # a capped search is not an error

    def test_a_search_that_ends_on_its_own_is_not_truncated(self):
        for pages, max_pages in (([self.items(10), self.items(4, 10)], 3),
                                 ([self.items(10), self.items(4, 10)], 2),
                                 ([self.items(10), []], 3),
                                 ([self.items(9)], 1)):
            with self.subTest(pages=[len(p) for p in pages], max_pages=max_pages):
                self.assertFalse(self.scrape(pages, max_pages=max_pages).truncated)

    def test_truncated_is_an_added_key_and_the_others_are_unchanged(self):
        d = self.scrape([self.items(1)]).to_dict()
        self.assertIs(d["truncated"], False)
        keys = list(d)
        self.assertEqual(keys[keys.index("pages_scraped") + 1], "truncated")
        for key in ("total_found", "pages_scraped", "properties", "property_details",
                    "screenshot_url", "error"):
            self.assertIn(key, d)


# ═════════════════════════════════════════════════════════════════════════════
# IDU API (item 14, Feature B)
# ═════════════════════════════════════════════════════════════════════════════
class IduApiNoChecksTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from scrapers.idu_api import mapping
        from scrapers.idu_api.tests import test_idu_api as t
        cls.t, cls.mapping = t, mapping

    def bare(self, **changes):
        r = copy.deepcopy(self.t.CLEAN)
        for key in self.mapping.SECTIONS.values():
            r.pop(key, None)
        r.update(changes)
        return r

    def search(self, report, **cfg):
        cfg.setdefault("report_type_id", "rt-1")
        cfg.setdefault("actions", ())
        out, _, _ = self.t._search(self.t._token(), self.t._created(report), **cfg)
        return out

    def test_the_mapping_names_the_problem_without_calling_it_no_match(self):
        out = self.mapping.report_to_canonical(self.bare())
        self.assertEqual(out["problems"], ["the report contains none of the checks"])
        self.assertFalse(out["no_match"])

    def test_a_report_type_with_no_checks_is_incomplete_not_clear(self):
        out = self.search(self.bare())
        self.assertEqual(out["code"], "incomplete")
        self.assertEqual(out["error"], f"IDU API search {self.t.REPORT_ID} is incomplete, so it cannot "
                                       "be relied on as clear: the report contains none of the checks")

    def test_what_the_report_does_contain_is_kept(self):
        report = self.bare(assessment={"scorecard_id": "sc-1", "score": 85, "result": "REFER",
                                       "reasons": []},
                           annotations=[{"message": "Electoral roll provider unavailable"}])
        out = self.search(report)
        self.assertEqual(out["code"], "incomplete")
        self.assertEqual((out["search_id"], out["verdict"], out["score"]), (self.t.REPORT_ID, "REFER", "85"))
        self.assertIn("a data provider failed: Electoral roll provider unavailable; "
                      "the report contains none of the checks", out["error"])

    def test_genuine_alerts_in_a_report_type_are_unchanged(self):
        out = self.search(self.t._hits())
        self.assertEqual(out["code"], "ok")
        self.assertEqual([e["list_type"] for e in out["pep_entries"]], ["pep", "sanction"])

    def test_one_check_is_enough_for_a_report_type(self):
        only_pep = self.bare(pep_screening=copy.deepcopy(self.t._hits()["pep_screening"]))
        out = self.search(only_pep)
        self.assertEqual(out["code"], "ok")
        self.assertEqual(len(out["pep_entries"]), 1)

    def test_inline_checks_that_all_came_back_empty_are_still_no_match(self):
        out, _, _ = self.t._search(self.t._token(), self.t._created(self.bare()))
        self.assertEqual(out["code"], "no_match")
        self.assertNotIn("the report contains none of the checks", out["error"])


if __name__ == "__main__":
    unittest.main()
