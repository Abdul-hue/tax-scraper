"""Batch 1a: the LR portal's document path, offline (§C.15).

Phase 4 checkpoint 5 tested the LR portal's browser cleanup on a scripted page
that offered no documents, so the register / title-plan download step was
never reached. These tests drive ``LandRegistryScraper.scrape`` through that
step with a scripted portal page that is already signed in and offers the
document links, and a fake ``expect_download``. They record today's results
and error texts and check that the job's browser is closed on every path.

Nothing here touches HMLR: no login, no order, no real download. Playwright,
stealth, the user agent and the S3 upload are fakes; "downloaded" files are a
few bytes written into a temporary directory. The production code is not
changed by this file.

The gaps these tests first recorded (Q31 item 3: no document links, a
requested title plan not offered, an unreadable register, all without
``error``) were fixed in batch 3 (§C.15.9); the tests below now check the
batch 3 errors, which keep the purchase status (the order was submitted).

Run from backend/:
    pytest tests/test_batch1_lr_portal_documents.py -v
"""
from __future__ import annotations

import contextlib
import io
import shutil
import sys
import tempfile
import threading
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError  # noqa: E402

from tests import _fake_playwright as fp  # noqa: E402
from tests._fake_playwright import FakePlaywright  # noqa: E402
from tests.test_phase4_browser_cleanup import URL, _Logs, _upload_patch  # noqa: E402

REG_SEL = "a[href*='ImageServlet'][href*='OC1REG']"
TP_SEL = "a[href*='ImageServlet'][href*='OC1TP']"
REG_HREF = "/eservices/ImageServlet?doc=OC1REG&id=1"
TP_HREF = "/eservices/ImageServlet?doc=OC1TP&id=1"
BASE = "https://eservices.landregistry.gov.uk"

# The result keys callers receive today (LandRegistryResult.to_dict).
RESULT_KEYS = [
    "scraped_at", "title_number", "address", "tenure", "administered_by",
    "customer_reference", "register_url", "title_plan_url",
    "register_local_path", "title_plan_local_path", "register_data",
    "title_plan_data", "screenshot_url", "error",
]


def _doc_of(selector: str) -> str | None:
    if "OC1REG" in selector:
        return "register"
    if "OC1TP" in selector:
        return "title_plan"
    return None


class _DocLocator:
    def __init__(self, page: "_DocumentPortalPage", selector: str):
        self.page = page
        self.selector = selector

    first = property(lambda self: self)
    last = property(lambda self: self)

    def count(self):
        return 1

    def is_visible(self, **kw):
        return False                          # no login form, no displace link

    def all(self):
        return []

    def inner_text(self, **kw):
        if self.selector == "#formSubHeader span":
            return self.page.title_text
        if self.selector == "#formSubHeader .clearBoth":
            return self.page.subheader
        return ""

    def get_attribute(self, name):
        doc = _doc_of(self.selector)
        if name == "href" and doc:
            return self.page.hrefs.get(doc)
        return None

    def click(self, **kw):
        self.page.clicked.append(self.selector)

    def __getattr__(self, name):              # hover, ...
        return mock.MagicMock(name=f"locator.{name}")


class _FakeDownload:
    def __init__(self, page: "_DocumentPortalPage", doc: str):
        self.page = page
        self.doc = doc

    def save_as(self, path):
        fail = self.page.download_fail.get(self.doc)
        if fail == "save":
            raise OSError(f"{self.doc} save failed")
        if fail == "interrupt":
            raise KeyboardInterrupt
        Path(path).write_bytes(self.page.pdf_bytes.get(self.doc, b"%PDF-1.4 fake"))
        self.page.saved.append(path)


class _DownloadWait:
    """``page.expect_download(...)``: the download (or its timeout) is decided
    when the ``with`` block exits, as in Playwright."""

    def __init__(self, page: "_DocumentPortalPage", timeout):
        self.page = page
        page.download_timeouts.append(timeout)
        self._doc = None

    def __enter__(self):
        self._before = len(self.page.clicked)
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None:
            return False
        clicked = self.page.clicked[self._before:]
        self._doc = _doc_of(clicked[-1]) if clicked else None
        fail = self.page.download_fail.get(self._doc)
        if fail == "timeout":
            raise PlaywrightTimeoutError('Timeout 120000ms exceeded while waiting for event "download"')
        if fail == "no_download":
            raise RuntimeError("Download is starting failed: invalid response")
        return False

    @property
    def value(self):
        return _FakeDownload(self.page, self._doc)


class _DocumentPortalPage:
    """An HMLR portal page that is already signed in and walks through search,
    OC1, the fee page and the documents page. ``goto`` and ``screenshot``
    honour the fake's fail points."""

    def __init__(self, pw: FakePlaywright, *, hrefs=None, download_fail=None,
                 title_text="AB123456", no_fee_page=False, pdf_bytes=None):
        self.pw = pw
        self.url = "about:blank"
        self.mouse = types.SimpleNamespace(move=lambda *a, **k: None, wheel=lambda *a, **k: None)
        self.hrefs = {"register": REG_HREF, "title_plan": TP_HREF} if hrefs is None else hrefs
        self.download_fail = download_fail or {}
        self.title_text = title_text
        self.subheader = "Address: 1 Test Street, Testtown\nTenure: Freehold\nadministered by: Test Office"
        self.no_fee_page = no_fee_page
        self.pdf_bytes = pdf_bytes or {}
        self.clicked: list[str] = []
        self.saved: list[str] = []
        self.download_timeouts: list = []

    def goto(self, url, **kw):
        self.pw._maybe_fail("goto")
        self.url = url

    def title(self):
        return "HM Land Registry portal"

    def screenshot(self, **kw):
        self.pw._maybe_fail("screenshot")
        return b"\x89PNG fake"

    def wait_for_selector(self, selector, **kw):
        if "username" in selector:
            raise TimeoutError("no login form")   # already signed in
        if "btnSubmit" in selector and self.no_fee_page:
            raise PlaywrightTimeoutError("Timeout 30000ms exceeded.")
        return object()

    def locator(self, selector, **kw):
        return _DocLocator(self, selector)

    def expect_download(self, timeout=None, **kw):
        return _DownloadWait(self, timeout)

    def __getattr__(self, name):              # fill, click, check, wait_for_*, ...
        return mock.MagicMock(name=f"page.{name}")


def _fake_parse(path, doc_type="register"):
    data = {"doc_type": doc_type, "size": Path(path).stat().st_size}
    if doc_type == "register":     # a readable register has sections A and B (batch 3)
        data.update(a_register={"raw": "Property"}, b_register={"raw": "Proprietor"}, parse_error=None)
    return data


class LrPortalDocumentPathTests(unittest.TestCase):
    from scrapers.landregistry import scraper as module

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp(prefix="batch1_lr_docs_"))
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        self.dl_dir = self.tmpdir / "dl"
        m = self.module
        for p in (mock.patch("time.sleep"),
                  mock.patch.object(m, "UserAgent", lambda **k: types.SimpleNamespace(
                      random="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/128.0")),
                  mock.patch.object(m, "DOWNLOAD_DIR", str(self.dl_dir)),
                  mock.patch.object(m, "PROFILE_DIR", str(self.tmpdir / "profile")),
                  _upload_patch(m)):
            p.start()
            self.addCleanup(p.stop)

    def query(self, **kw):
        from scrapers.landregistry.models import LandRegistryQuery
        return LandRegistryQuery(username="user", password="pass", title_number="AB123456",
                                 customer_reference="r1", **kw)

    def run_job(self, pw=None, *, parse=_fake_parse, query=None, stealth=None, **page_kw):
        """Run scrape() over a scripted documents page; return (result or raised
        exception, page, fake playwright, log lines)."""
        pw = pw or FakePlaywright()
        holder = {}
        real_new_page = fp._FakeContext.new_page

        def new_page(ctx):
            real_new_page(ctx)                 # fail point and bookkeeping
            holder["page"] = _DocumentPortalPage(pw, **page_kw)
            return holder["page"]

        patches = [mock.patch.object(self.module, "sync_playwright", pw),
                   mock.patch.object(self.module, "Stealth", stealth or mock.MagicMock()),
                   mock.patch.object(fp._FakeContext, "new_page", new_page)]
        if parse is not None:
            patches.append(mock.patch.object(self.module, "parse_pdf", side_effect=parse))
        logs = _Logs()
        self.module.logger.addHandler(logs)
        try:
            with contextlib.ExitStack() as stack:
                for p in patches:
                    stack.enter_context(p)
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                try:
                    out = self.module.LandRegistryScraper(headless=True).scrape(query or self.query())
                except BaseException as exc:      # KeyboardInterrupt included
                    out = exc
        finally:
            self.module.logger.removeHandler(logs)
        return out, holder.get("page"), pw, logs.messages

    def assert_all_closed(self, pw):
        self.assertEqual(pw.open_objects(), [])
        self.assertEqual(pw.closes()[-2:], ["browser", "playwright"])

    def saved_names(self):
        return sorted(p.name for p in self.dl_dir.iterdir()) if self.dl_dir.exists() else []

    # ── success ──────────────────────────────────────────────────────────────
    def test_both_documents_download_parse_and_everything_closes(self):
        out, page, pw, _ = self.run_job()
        self.assertIsNone(out.error, out.error)
        self.assertEqual(out.title_number, "AB123456")
        self.assertEqual((out.address, out.tenure, out.administered_by),
                         ("1 Test Street, Testtown", "Freehold", "Test Office"))
        self.assertEqual(out.register_url, BASE + REG_HREF)
        self.assertEqual(out.title_plan_url, BASE + TP_HREF)
        reg, tp = (Path(out.register_local_path).name, Path(out.title_plan_local_path).name)
        self.assertTrue(out.register_local_path.startswith("/api/files/landregistry/AB123456_register_"))
        self.assertTrue(out.title_plan_local_path.startswith("/api/files/landregistry/AB123456_title_plan_"))
        self.assertEqual(self.saved_names(), sorted([reg, tp]))
        self.assertEqual(out.register_data, {"doc_type": "register", "size": len(b"%PDF-1.4 fake"),
                                             "a_register": {"raw": "Property"},
                                             "b_register": {"raw": "Proprietor"}, "parse_error": None})
        self.assertEqual(out.title_plan_data["doc_type"], "title_plan")
        self.assertEqual((out.screenshot_url, out.customer_reference), (URL, "r1"))
        self.assertEqual(page.clicked.count(REG_SEL), 1)
        self.assertEqual(page.clicked.count(TP_SEL), 1)
        self.assertEqual(pw.closes(), ["context", "browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])

    def test_the_result_keys_are_unchanged(self):
        out, _, _, _ = self.run_job()
        self.assertEqual(list(out.to_dict()), RESULT_KEYS)

    def test_both_documents_share_one_stamp_and_a_slash_in_the_title_is_replaced(self):
        out, _, _, _ = self.run_job(title_text="AB/123")
        reg = Path(out.register_local_path).name
        tp = Path(out.title_plan_local_path).name
        self.assertTrue(reg.startswith("AB_123_register_") and reg.endswith(".pdf"), reg)
        self.assertEqual(reg[len("AB_123_register_"):], tp[len("AB_123_title_plan_"):])

    def test_two_jobs_for_one_title_never_share_a_file_name(self):
        first, _, _, _ = self.run_job()
        second, _, _, _ = self.run_job()
        paths = {first.register_local_path, first.title_plan_local_path,
                 second.register_local_path, second.title_plan_local_path}
        self.assertEqual(len(paths), 4, paths)
        self.assertEqual(len(self.saved_names()), 4)

    def test_absolute_document_links_are_kept_as_given(self):
        hrefs = {"register": "https://other.example.invalid/OC1REG.pdf",
                 "title_plan": "https://other.example.invalid/OC1TP.pdf"}
        out, _, _, _ = self.run_job(hrefs=hrefs)
        self.assertEqual((out.register_url, out.title_plan_url),
                         (hrefs["register"], hrefs["title_plan"]))

    def test_downloads_wait_up_to_120_seconds(self):
        _, page, _, _ = self.run_job()
        self.assertEqual(page.download_timeouts, [120000, 120000])

    # ── failed downloads ─────────────────────────────────────────────────────
    def test_a_register_download_timeout_keeps_the_title_plan_and_closes_everything(self):
        out, _, pw, _ = self.run_job(download_fail={"register": "timeout"})
        self.assertTrue(out.error.startswith("Register PDF download error: Timeout 120000ms exceeded"), out.error)
        self.assertEqual((out.register_local_path, out.register_data), ("", {}))
        self.assertTrue(out.title_plan_local_path)
        self.assertEqual(len(self.saved_names()), 1)
        self.assert_all_closed(pw)

    def test_a_title_plan_save_failure_is_reported_and_the_register_kept(self):
        out, _, pw, _ = self.run_job(download_fail={"title_plan": "save"})
        self.assertEqual(out.error, "Title plan PDF download error: title_plan save failed")
        self.assertTrue(out.register_local_path)
        self.assertEqual(out.title_plan_local_path, "")
        self.assert_all_closed(pw)

    def test_an_invalid_download_response_is_reported(self):
        out, _, pw, _ = self.run_job(download_fail={"register": "no_download"})
        self.assertEqual(out.error, "Register PDF download error: Download is starting failed: invalid response")
        self.assert_all_closed(pw)

    def test_when_both_downloads_fail_the_errors_are_joined(self):
        out, _, pw, _ = self.run_job(download_fail={"register": "timeout", "title_plan": "save"})
        self.assertTrue(out.error.startswith("Register PDF download error: Timeout"), out.error)
        self.assertTrue(out.error.endswith(" | Title plan PDF download error: title_plan save failed"), out.error)
        self.assertEqual(self.saved_names(), [])
        self.assert_all_closed(pw)

    def test_an_unreadable_register_is_an_error_that_keeps_the_document(self):
        # Real parser on bytes that are not a PDF. Batch 3: an error that says
        # the order was charged (before: parse_error only, no error).
        out, _, pw, _ = self.run_job(parse=None, pdf_bytes={"register": b"not a pdf",
                                                            "title_plan": b"not a pdf"})
        self.assertEqual(out.error, self.module.MSG_REGISTER_UNREADABLE)
        self.assertIn("parse_error", out.register_data)
        self.assertIn("parse_error", out.title_plan_data)
        self.assertTrue(out.register_local_path)
        self.assert_all_closed(pw)

    # ── missing documents (Q31 item 3; errors since batch 3) ─────────────────
    def test_no_document_links_is_an_error_that_keeps_the_purchase_status(self):
        out, page, pw, _ = self.run_job(hrefs={})
        self.assertEqual(out.error, self.module.MSG_REGISTER_MISSING + " | "
                         + self.module.MSG_TITLE_PLAN_NOT_OFFERED)
        self.assertEqual((out.register_url, out.title_plan_url), ("", ""))
        self.assertEqual((out.register_local_path, out.title_plan_local_path), ("", ""))
        self.assertEqual(page.download_timeouts, [])
        self.assertEqual(self.saved_names(), [])
        self.assertEqual(pw.closes(), ["context", "browser", "playwright"])

    def test_a_requested_title_plan_that_is_not_offered_is_an_error(self):
        out, page, pw, _ = self.run_job(hrefs={"register": REG_HREF})
        self.assertEqual(out.error, self.module.MSG_TITLE_PLAN_MISSING)
        self.assertTrue(out.register_local_path)
        self.assertEqual((out.title_plan_url, out.title_plan_local_path), ("", ""))
        self.assertEqual(page.download_timeouts, [120000])
        self.assert_all_closed(pw)

    # ── failures around the document step ────────────────────────────────────
    def test_a_missing_fee_page_gives_an_error_and_downloads_nothing(self):
        out, page, pw, _ = self.run_job(no_fee_page=True)
        self.assertEqual(out.error, "Timeout 30000ms exceeded.")
        self.assertEqual(page.download_timeouts, [])
        self.assertEqual(self.saved_names(), [])
        self.assertEqual(pw.closes(), ["browser", "playwright"])     # context not closed, as before
        self.assertEqual(pw.open_objects(), [])

    def test_a_screenshot_failure_after_the_downloads_keeps_the_documents(self):
        out, _, pw, logs = self.run_job(FakePlaywright(fail_at="screenshot"))
        self.assertIsNone(out.error, out.error)
        self.assertIsNone(out.screenshot_url)
        self.assertTrue(out.register_local_path and out.title_plan_local_path)
        self.assertTrue(any(m.startswith("Screenshot failed: screenshot failed") for m in logs), logs)
        self.assert_all_closed(pw)

    def test_a_browser_close_error_after_the_downloads_never_changes_the_result(self):
        out, _, pw, logs = self.run_job(FakePlaywright(fail_close={"browser"}))
        self.assertIsNone(out.error, out.error)
        self.assertTrue(out.register_local_path and out.title_plan_local_path)
        self.assertTrue(any("Error closing the LR portal browser" in m for m in logs), logs)
        self.assertIn("playwright", pw.closes())

    def test_a_context_close_error_after_the_downloads_behaves_as_before(self):
        out, _, pw, _ = self.run_job(FakePlaywright(fail_close={"context"}))
        self.assertEqual(out.error, "context close failed")
        self.assertTrue(out.register_local_path and out.title_plan_local_path)
        self.assertEqual(len(self.saved_names()), 2)
        self.assertEqual(pw.open_objects(), [])

    def test_an_interrupt_during_a_download_closes_the_browser_and_propagates(self):
        out, _, pw, _ = self.run_job(download_fail={"register": "interrupt"})
        self.assertIsInstance(out, KeyboardInterrupt)
        self.assertEqual(pw.closes(), ["browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])

    def test_download_failures_then_a_success_on_one_thread(self):
        fails = [{"register": "timeout"}, {"title_plan": "save"},
                 {"register": "no_download", "title_plan": "timeout"}]
        fakes, threads = [], set()

        def job(fail):
            threads.add(threading.get_ident())
            pw = FakePlaywright()
            fakes.append(pw)
            out, _, _, _ = self.run_job(pw, download_fail=fail)
            return out.error

        with ThreadPoolExecutor(max_workers=1) as pool:
            errors = [pool.submit(job, fails[i % 3]).result() for i in range(30)]
            last = pool.submit(job, None).result()
        self.assertTrue(all(errors), errors)
        self.assertIsNone(last)
        self.assertEqual(len(threads), 1)
        self.assertEqual(sum(len(pw.open_objects()) for pw in fakes), 0)


if __name__ == "__main__":
    unittest.main()
