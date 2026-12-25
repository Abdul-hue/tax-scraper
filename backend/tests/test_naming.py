"""
Stage 2 — unique evidence filenames (scrapers/common/naming.py and its callers).

Evidence files (screenshots, PDFs, saved HTML) used to be named
`{prefix}_{YYYYMMDD_HHMMSS}{ext}`. Two jobs on the same site in the same second
got the same name, so the second upload overwrote the first in S3 (or on disk),
and both jobs returned a URL to the same file: one case could receive another
case's evidence. Every name now ends in an 8-character random hex suffix.

These tests freeze every clock the scrapers read (the naming helper's, each
scraper module's `datetime`, and `time.strftime`) to ONE second, so the old
code collides deterministically and the new code must still give distinct names.
The frozen local time (12:00:00) and UTC time (11:00:00) differ, so a test can
tell which clock a name was stamped with.

No browser, network, S3 upload or login: Playwright, S3 and requests are mocked,
and anything written goes to a temporary directory.

Run from backend/:
    python -m pytest tests/test_naming.py -v
    python -m unittest tests.test_naming -v
"""
from __future__ import annotations

import ast
import contextlib
import json
import os
import re
import sys
import tempfile
import threading
import time
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1]
SCRAPERS = BACKEND / "scrapers"
sys.path.insert(0, str(BACKEND))
# Same convention as tests/test_landregistry_bg_service.py: register `scrapers`
# without running scrapers/__init__.py when it is not imported yet.
_pkg = types.ModuleType("scrapers")
_pkg.__path__ = [str(SCRAPERS)]
sys.modules.setdefault("scrapers", _pkg)

from scrapers.common import naming  # noqa: E402

LOCAL_STAMP = "20261223_120000"
UTC_STAMP = "20261223_110000"
_FIXED_LOCAL = datetime(2026, 12, 23, 12, 0, 0)
_FIXED_UTC = datetime(2026, 12, 23, 11, 0, 0, tzinfo=timezone.utc)
_REAL_DATETIME = datetime
_REAL_STRFTIME = time.strftime

SUFFIX = r"[0-9a-f]{8}"
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.\-]+$")


class _FrozenDatetime(datetime):
    """datetime whose now() is pinned: local 12:00:00, UTC 11:00:00."""

    @classmethod
    def now(cls, tz=None):
        return _FIXED_LOCAL if tz is None else _FIXED_UTC.astimezone(tz)

    @classmethod
    def utcnow(cls):
        return _FIXED_UTC.replace(tzinfo=None)


def _frozen_strftime(fmt, t=None):
    return _REAL_STRFTIME(fmt, _FIXED_LOCAL.timetuple() if t is None else t)


@contextlib.contextmanager
def frozen_clock(*modules):
    """Pin every clock a filename can be built from to one second."""
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(naming, "datetime", _FrozenDatetime))
        stack.enter_context(mock.patch("time.strftime", _frozen_strftime))
        for mod in modules:
            if getattr(mod, "datetime", None) is _REAL_DATETIME:
                stack.enter_context(mock.patch.object(mod, "datetime", _FrozenDatetime))
        yield


class UploadRecorder:
    """Stands in for upload_screenshot_to_s3_sync: records names, uploads nothing."""

    def __init__(self, fail: bool = False):
        self.names: list[str] = []
        self.fail = fail
        self._lock = threading.Lock()

    def __call__(self, data, filename, content_type="image/png"):
        with self._lock:
            self.names.append(filename)
        if self.fail:
            raise RuntimeError("S3 unavailable (test)")
        return f"https://bucket.example.invalid/screenshots/{filename}"


def fake_playwright() -> mock.MagicMock:
    """A sync_playwright stand-in whose pages return real str / bytes."""
    pw = mock.MagicMock()
    p = pw.return_value.__enter__.return_value
    browser = p.chromium.launch.return_value
    for page in (browser.new_context.return_value.new_page.return_value, browser.new_page.return_value):
        page.content.return_value = "<html><body></body></html>"
        page.screenshot.return_value = b"\x89PNG fake"
    return pw


def _pattern(prefix: str, stamp: str, ext: str) -> re.Pattern:
    return re.compile(rf"^{re.escape(prefix)}_{stamp}_{SUFFIX}{re.escape(ext)}$")


class _SiteTest(unittest.TestCase):
    """Common checks: names match the format, are safe, and are all distinct."""

    def assertEvidenceNames(self, names, prefix, stamp, ext, count=None):
        if count is not None:
            self.assertEqual(len(names), count, names)
        self.assertEqual(len(set(names)), len(names), f"names collided: {names}")
        pat = _pattern(prefix, stamp, ext)
        for n in names:
            self.assertRegex(n, pat)
            self.assertRegex(n, SAFE_NAME)

    def setUp(self):
        # Some scraper constructors call load_dotenv(); never read backend/.env here.
        p = mock.patch("dotenv.load_dotenv", return_value=False)
        p.start()
        self.addCleanup(p.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tmpdir = Path(self.tmp.name)


# ─────────────────────────────────────────────────────────────────────────────
# The helper
# ─────────────────────────────────────────────────────────────────────────────

class NamingHelperTests(unittest.TestCase):
    def test_exact_format(self):
        name = naming.evidence_name("eiir", ".png")
        self.assertRegex(name, rf"^eiir_\d{{8}}_\d{{6}}_{SUFFIX}\.png$")
        self.assertEqual(naming.SUFFIX_LENGTH, 8)
        self.assertEqual(naming.TIMESTAMP_FORMAT, "%Y%m%d_%H%M%S")

    def test_unique_stamp_format(self):
        self.assertRegex(naming.unique_stamp(), rf"^\d{{8}}_\d{{6}}_{SUFFIX}$")
        self.assertRegex(naming.unique_stamp(utc=True), rf"^\d{{8}}_\d{{6}}_{SUFFIX}$")

    def test_prefix_and_extension_preserved(self):
        cases = [
            ("eiir", ".png"), ("taxman_30000", ".png"), ("child_maintenance", ".pdf"),
            ("landregistry_bg_DN100", ".png"), ("mouseprice_SW1A1AA", ".png"),
            ("SW1A1AA", ".html"), ("landregistry_initial_page", ".png"),
        ]
        with frozen_clock():
            for prefix, ext in cases:
                name = naming.evidence_name(prefix, ext)
                self.assertRegex(name, _pattern(prefix, LOCAL_STAMP, ext))
                self.assertTrue(name.startswith(prefix + "_"))
                self.assertTrue(name.endswith(ext))

    def test_timestamp_format_unchanged(self):
        # Same timestamp text the scrapers wrote before Stage 2, plus the suffix.
        with frozen_clock():
            old = _FIXED_LOCAL.strftime("%Y%m%d_%H%M%S")
            self.assertEqual(naming.evidence_name("lps", ".png")[: len("lps_") + len(old)], f"lps_{old}")

    def test_thousand_calls_in_one_second_are_unique(self):
        with frozen_clock():
            names = [naming.evidence_name("eiir", ".png") for _ in range(1000)]
            stamps = [naming.unique_stamp() for _ in range(1000)]
        self.assertEqual(len(set(names)), 1000)
        self.assertEqual(len(set(stamps)), 1000)
        self.assertTrue(all(n.startswith(f"eiir_{LOCAL_STAMP}_") for n in names))

    def test_concurrent_threads_get_unique_names(self):
        barrier = threading.Barrier(16)

        def worker(_):
            barrier.wait()
            return [naming.evidence_name("counciltax", ".png") for _ in range(250)]

        with frozen_clock():
            with ThreadPoolExecutor(max_workers=16) as pool:
                batches = list(pool.map(worker, range(16)))
        names = [n for b in batches for n in b]
        self.assertEqual(len(names), 4000)
        self.assertEqual(len(set(names)), 4000)

    def test_local_and_utc(self):
        with frozen_clock():
            self.assertRegex(naming.evidence_name("x", ".png"), _pattern("x", LOCAL_STAMP, ".png"))
            self.assertRegex(naming.evidence_name("x", ".png", utc=True), _pattern("x", UTC_STAMP, ".png"))
            self.assertTrue(naming.unique_stamp(utc=True).startswith(UTC_STAMP + "_"))
            self.assertTrue(naming.unique_stamp().startswith(LOCAL_STAMP + "_"))

    def test_real_clocks(self):
        # Unfrozen: the stamp is the current time on the requested clock.
        for utc, now in ((False, lambda: datetime.now()), (True, lambda: datetime.now(timezone.utc))):
            before = now().replace(microsecond=0, tzinfo=None)
            stamp = naming.unique_stamp(utc=utc)[:15]
            after = now().replace(tzinfo=None)
            got = datetime.strptime(stamp, "%Y%m%d_%H%M%S")
            self.assertTrue(before <= got <= after + timedelta(seconds=1), (utc, before, got, after))

    def test_no_unsafe_characters(self):
        for _ in range(200):
            name = naming.evidence_name("propertydata_SW1A1AA", ".png")
            self.assertRegex(name, SAFE_NAME)
            for ch in ("/", "\\", " ", ":", "?", "#", "%", "&", ".."):
                self.assertNotIn(ch, name)
            self.assertEqual(name.lower().count(".png"), 1)


# ─────────────────────────────────────────────────────────────────────────────
# Per site, driven through the real code with mocked browser / S3
# ─────────────────────────────────────────────────────────────────────────────

class EiirTests(_SiteTest):
    def test_two_screenshots_in_one_second_differ(self):
        from scrapers.eiir import scraper as m
        rec = UploadRecorder()
        page = mock.MagicMock()
        with frozen_clock(m), mock.patch.object(m, "upload_screenshot_to_s3_sync", rec):
            urls = [m.EiirScraper._capture_screenshot(page) for _ in range(2)]
        self.assertEvidenceNames(rec.names, "eiir", LOCAL_STAMP, ".png", count=2)
        self.assertEqual(urls[0], f"https://bucket.example.invalid/screenshots/{rec.names[0]}")
        self.assertNotEqual(urls[0], urls[1])


class CouncilTaxTests(_SiteTest):
    def test_two_lookups_in_one_second_differ(self):
        from scrapers.counciltax import scraper as m
        rec = UploadRecorder()
        cwd = os.getcwd()
        os.chdir(self.tmpdir)  # the scraper writes debug/counciltax_last.html to cwd
        self.addCleanup(os.chdir, cwd)
        s = m.CouncilTaxScraper(headless=True)
        with frozen_clock(m), mock.patch.object(m, "sync_playwright", fake_playwright()), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync", rec), mock.patch("time.sleep"):
            urls = [s._fetch_council_tax_html("SW1A 1AA")[1] for _ in range(2)]
        self.assertEvidenceNames(rec.names, "counciltax", LOCAL_STAMP, ".png", count=2)
        self.assertNotEqual(urls[0], urls[1])


class LpsTests(_SiteTest):
    def test_two_searches_in_one_second_differ(self):
        from scrapers.lps import scraper as m
        from scrapers.lps.models import LpsQuery
        rec = UploadRecorder()
        session = mock.MagicMock()
        session.post.return_value.json.return_value = []  # no results: straight to the screenshot
        with frozen_clock(m), mock.patch.object(m.requests, "Session", return_value=session), \
                mock.patch.object(m, "sync_playwright", fake_playwright()), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync", rec):
            s = m.LpsScraper(headless=True)
            results = [s.scrape(LpsQuery(postcode="BT1 1AA", max_pages=1)) for _ in range(2)]
        self.assertEvidenceNames(rec.names, "lps", LOCAL_STAMP, ".png", count=2)
        self.assertNotEqual(results[0].screenshot_url, results[1].screenshot_url)


class NationwideTests(_SiteTest):
    def test_two_scrapes_in_one_second_differ(self):
        from scrapers.nationwide import scraper as m
        from scrapers.nationwide.models import NationwideResult
        rec = UploadRecorder()
        q = types.SimpleNamespace(region="UK", postcode="", property_value=200000,
                                  from_year=2020, from_quarter=1, to_year=2024, to_quarter=1)
        with frozen_clock(m), mock.patch.object(m, "sync_playwright", fake_playwright()), \
                mock.patch.object(m, "parse_results", side_effect=lambda *a: NationwideResult()), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync", rec):
            s = m.NationwideScraper(headless=True)
            results = [s._sync_scrape(q) for _ in range(2)]
        self.assertEvidenceNames(rec.names, "nationwide", LOCAL_STAMP, ".png", count=2)
        self.assertNotEqual(results[0].screenshot_url, results[1].screenshot_url)


class ParkersTests(_SiteTest):
    def test_two_valuations_in_one_second_differ(self):
        from scrapers.parkers import scraper as m
        rec = UploadRecorder()
        with frozen_clock(m), mock.patch.object(m, "PROFILE_DIR", str(self.tmpdir / "profile")), \
                mock.patch.object(m, "sync_playwright", fake_playwright()), \
                mock.patch.object(m, "Stealth", mock.MagicMock()), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync", rec), mock.patch("time.sleep"):
            s = m.ParkersScraper(headless=True)
            for _ in range(2):
                s.valuate_by_reg("AB12 CDE")
        main = [n for n in rec.names if n.startswith("parkers_")]
        self.assertEvidenceNames(main, "parkers", LOCAL_STAMP, ".png", count=2)
        self.assertEqual(len(set(rec.names)), len(rec.names))

    def test_error_screenshots_in_one_second_differ(self):
        from scrapers.parkers import scraper as m
        rec = UploadRecorder()
        s = m.ParkersScraper.__new__(m.ParkersScraper)
        with frozen_clock(m), mock.patch.object(m, "upload_screenshot_to_s3_sync", rec):
            for _ in range(2):
                s._take_error_screenshot(mock.MagicMock(), "parkers_error")
        self.assertEvidenceNames(rec.names, "parkers_error", LOCAL_STAMP, ".png", count=2)


class LandRegistryPortalTests(_SiteTest):
    def test_error_screenshots_in_one_second_differ(self):
        from scrapers.landregistry import scraper as m
        rec = UploadRecorder()
        s = m.LandRegistryScraper.__new__(m.LandRegistryScraper)
        with frozen_clock(m), mock.patch.object(m, "upload_screenshot_to_s3_sync", rec):
            for _ in range(2):
                s._take_error_screenshot(mock.MagicMock(), "landregistry_initial_page")
        self.assertEvidenceNames(rec.names, "landregistry_initial_page", LOCAL_STAMP, ".png", count=2)


class LandRegistryBusinessGatewayTests(_SiteTest):
    def setUp(self):
        super().setUp()
        from scrapers.landregistry_bg import service
        self.service = service
        for name in ("DOWNLOAD_DIR", "SCREENSHOT_DIR"):
            p = mock.patch.object(service, name, str(self.tmpdir / name.lower()))
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    def _res():
        return {k: None for k in ("register_local_path", "register_url", "register_data",
                                  "title_plan_local_path", "title_plan_url", "title_plan_data",
                                  "screenshot_url")}

    def _save(self, docs):
        res = self._res()
        kinds = {d["name"]: d["kind"] for d in docs}
        with mock.patch.object(self.service, "_doc_kind", side_effect=lambda d: kinds[d["name"]]), \
                mock.patch.object(self.service, "_parse", return_value={}), \
                mock.patch.object(self.service, "_render_preview", return_value=None):
            self.service._save_documents(res, docs, "DN100", register=True, title_plan=True)
        return res

    def test_one_order_shares_one_stamp_and_two_orders_differ(self):
        docs = [{"name": "reg.pdf", "kind": "register", "content": b"%PDF-reg"},
                {"name": "plan.pdf", "kind": "title_plan", "content": b"%PDF-plan"}]
        with frozen_clock(self.service):
            first = self._save(docs)
            second = self._save(docs)
        self.assertNotEqual(first["register_url"], second["register_url"], "orders collided")
        self.assertNotEqual(first["title_plan_url"], second["title_plan_url"], "orders collided")
        saved = sorted(os.listdir(self.tmpdir / "download_dir"))
        self.assertEqual(len(saved), 4, f"a second order overwrote the first: {saved}")
        stamp = rf"{LOCAL_STAMP}_{SUFFIX}"
        for res in (first, second):
            self.assertRegex(res["register_url"], rf"^/api/files/landregistry/BG_DN100_register_{stamp}\.pdf$")
            self.assertRegex(res["title_plan_url"], rf"^/api/files/landregistry/BG_DN100_title_plan_{stamp}_1\.pdf$")
            # register and title plan of one order share the stamp
            reg_stamp = res["register_url"].split("_register_")[1][: -len(".pdf")]
            plan_stamp = res["title_plan_url"].split("_title_plan_")[1][: -len("_1.pdf")]
            self.assertEqual(reg_stamp, plan_stamp)

    def _render(self, recorder):
        fake_pdf = mock.MagicMock()
        fake_pdf.__enter__.return_value.pages = [mock.MagicMock()]
        fake_pdf.__enter__.return_value.pages[0].extract_text.return_value = "register"
        with mock.patch("pdfplumber.open", return_value=fake_pdf), \
                mock.patch("app.core.s3.upload_screenshot_to_s3_sync", recorder):
            return self.service._render_preview("unused.pdf", "DN100")

    def test_preview_names_differ_s3_and_local_fallback(self):
        rec = UploadRecorder()
        with frozen_clock(self.service):
            urls = [self._render(rec) for _ in range(2)]
        self.assertEvidenceNames(rec.names, "landregistry_bg_DN100", LOCAL_STAMP, ".png", count=2)
        self.assertNotEqual(urls[0], urls[1])

        failing = UploadRecorder(fail=True)
        with frozen_clock(self.service):
            local = [self._render(failing) for _ in range(2)]
        self.assertEvidenceNames(failing.names, "landregistry_bg_DN100", LOCAL_STAMP, ".png", count=2)
        self.assertEqual(local, [f"/api/files/screenshots/{n}" for n in failing.names])
        self.assertEqual(sorted(os.listdir(self.tmpdir / "screenshot_dir")), sorted(failing.names))


class PropertyDataTests(_SiteTest):
    def _render(self, recorder):
        from scrapers.propertydata import evidence as m
        r = types.SimpleNamespace(postcode="SW1A 1AA", uprn=None)
        with mock.patch("playwright.sync_api.sync_playwright", fake_playwright()), \
                mock.patch.object(m, "build_evidence_html", return_value="<html></html>"), \
                mock.patch.object(m, "LOCAL_DIR", self.tmpdir / "screenshots"), \
                mock.patch("app.core.s3.upload_screenshot_to_s3_sync", recorder):
            return m.render_evidence(r)

    def test_s3_names_differ(self):
        from scrapers.propertydata import evidence as m
        rec = UploadRecorder()
        with frozen_clock(m):
            urls = [self._render(rec) for _ in range(2)]
        self.assertEvidenceNames(rec.names, "propertydata_SW1A1AA", LOCAL_STAMP, ".png", count=2)
        self.assertNotEqual(urls[0], urls[1])

    def test_local_fallback_names_differ(self):
        from scrapers.propertydata import evidence as m
        rec = UploadRecorder(fail=True)
        with frozen_clock(m):
            urls = [self._render(rec) for _ in range(2)]
        self.assertEvidenceNames(rec.names, "propertydata_SW1A1AA", LOCAL_STAMP, ".png", count=2)
        self.assertEqual(urls, [f"/static/screenshots/{n}" for n in rec.names])
        self.assertEqual(len(os.listdir(self.tmpdir / "screenshots")), 2)


class TaxmanTests(_SiteTest):
    def test_screenshots_in_one_second_differ(self):
        from scrapers import listentotaxman as m
        rec = UploadRecorder()
        s = m.ListenToTaxmanScraper.__new__(m.ListenToTaxmanScraper)
        s._page = mock.MagicMock()
        with frozen_clock(m), mock.patch.object(m, "upload_screenshot_to_s3_sync", rec):
            urls = [s._take_screenshot(30000) for _ in range(2)]
        self.assertEvidenceNames(rec.names, "taxman_30000", LOCAL_STAMP, ".png", count=2)
        self.assertNotEqual(urls[0], urls[1])

    def test_json_names_for_one_salary_in_one_second_differ(self):
        # Left out of Stage 2; renamed in Phase 4 checkpoint 1 (Q28, approved).
        from scrapers import listentotaxman as m
        s = m.ListenToTaxmanScraper.__new__(m.ListenToTaxmanScraper)
        s.output_dir = self.tmpdir
        with frozen_clock(m):
            paths = [s._save_json(types.SimpleNamespace(payslip=[{"n": i}]), 30000)
                     for i in range(2)]
        self.assertEvidenceNames([p.name for p in paths], "taxman_30000", LOCAL_STAMP,
                                 ".json", count=2)
        self.assertEqual([json.loads(p.read_text(encoding="utf-8")) for p in paths],
                         [{"payslip": [{"n": 0}]}, {"payslip": [{"n": 1}]}])


class MousepriceTests(_SiteTest):
    def _scraper(self):
        from scrapers import mouseprice_scraper as m
        s = m.MousePriceScraper.__new__(m.MousePriceScraper)
        s.output_dir = self.tmpdir
        s.headless = True
        return m, s

    def test_saved_html_in_one_second_is_not_overwritten(self):
        m, s = self._scraper()
        with frozen_clock(m):
            paths = [s.save_html(f"<html>{i}</html>", "SW1A1AA") for i in range(2)]
        self.assertEvidenceNames([p.name for p in paths], "SW1A1AA", LOCAL_STAMP, ".html", count=2)
        self.assertEqual(paths[0].read_text(encoding="utf-8"), "<html>0</html>")
        self.assertEqual(paths[1].read_text(encoding="utf-8"), "<html>1</html>")

    def test_screenshots_in_one_second_differ(self):
        m, s = self._scraper()
        html = self.tmpdir / "page.html"
        html.write_text("<html></html>", encoding="utf-8")
        rec = UploadRecorder()
        with frozen_clock(m), mock.patch("playwright.sync_api.sync_playwright", fake_playwright()), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync", rec):
            urls = [s._save_screenshot(html, "SW1A1AA") for _ in range(2)]
        self.assertEvidenceNames(rec.names, "mouseprice_SW1A1AA", LOCAL_STAMP, ".png", count=2)
        self.assertNotEqual(urls[0], urls[1])


# ─────────────────────────────────────────────────────────────────────────────
# Per site, structurally: steps buried in long live-browser flows (Child
# Maintenance's navigation loop, the LR portal's login/order flow, Taxman's
# form flow) that a mocked browser cannot reach. These check the source: every
# upload there takes its name from evidence_name, on the clock the site used.
# ─────────────────────────────────────────────────────────────────────────────

def _function(path: Path, name: str) -> ast.FunctionDef:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not found in {path}")


def _assignments(func: ast.FunctionDef) -> dict[str, list[ast.expr]]:
    out: dict[str, list[ast.expr]] = {}
    for node in ast.walk(func):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            out.setdefault(node.targets[0].id, []).append(node.value)
    return out


def _call_spec(node: ast.expr):
    """("evidence_name", (literal args...), {kw: literal}) for a call, else None."""
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
        return None
    args = tuple(ast.literal_eval(a) if isinstance(a, ast.Constant) else ast.unparse(a) for a in node.args)
    kws = {k.arg: ast.literal_eval(k.value) for k in node.keywords}
    return node.func.id, args, kws


def _upload_name_specs(path: Path, func_name: str):
    func = _function(path, func_name)
    assigns = _assignments(func)
    specs = []
    for node in ast.walk(func):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "upload_screenshot_to_s3_sync":
            arg = node.args[1]
            if isinstance(arg, ast.Name):
                values = assigns.get(arg.id, [])
                assert len(values) == 1, f"{arg.id} assigned {len(values)} times in {func_name}"
                arg = values[0]
            specs.append(_call_spec(arg))
    return specs


class StructuralSiteTests(unittest.TestCase):
    def test_child_maintenance_screenshot_and_pdf(self):
        # Phase 4 (11a) moved the browser flow into _run_flow_in_profile.
        specs = _upload_name_specs(SCRAPERS / "child_maintenance" / "scraper.py",
                                   "_run_flow_in_profile")
        self.assertEqual(specs, [
            ("evidence_name", ("child_maintenance", ".png"), {"utc": True}),
            ("evidence_name", ("child_maintenance", ".pdf"), {"utc": True}),
        ])

    def test_taxman_inline_screenshot(self):
        specs = _upload_name_specs(SCRAPERS / "listentotaxman.py", "scrape")
        self.assertEqual(specs, [("evidence_name", ("taxman", ".png"), {})])

    def test_land_registry_portal_screenshot(self):
        specs = _upload_name_specs(SCRAPERS / "landregistry" / "scraper.py", "scrape")
        self.assertEqual(specs, [("evidence_name", ("landregistry", ".png"), {})])

    def test_land_registry_portal_pdfs_share_one_utc_stamp(self):
        func = _function(SCRAPERS / "landregistry" / "scraper.py", "scrape")
        stamps = _assignments(func).get("timestamp", [])
        self.assertEqual([_call_spec(v) for v in stamps], [("unique_stamp", (), {"utc": True})])
        src = ast.unparse(func)
        self.assertIn("{title_safe}_register_{timestamp}.pdf", src)
        self.assertIn("{title_safe}_title_plan_{timestamp}.pdf", src)

    def test_no_bare_second_resolution_names_left_in_scope(self):
        """Only naming.py and the deferred integrations may still format a bare
        `%Y%m%d_%H%M%S` stamp under scrapers/ (Child Maintenance's run_id carries
        microseconds and names a temp profile directory, not evidence)."""
        allowed = {
            SCRAPERS / "common" / "naming.py",
            SCRAPERS / "idu" / "scraper.py",       # deferred with the IDU integration
        }
        offenders = []
        for path in SCRAPERS.rglob("*.py"):
            if "tests" in path.parts or path in allowed:
                continue
            for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if "%Y%m%d_%H%M%S" in line and "%Y%m%d_%H%M%S_%f" not in line:
                    offenders.append(f"{path.relative_to(BACKEND)}:{i}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
