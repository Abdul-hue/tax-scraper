"""Batch 2 (Phase 5, §C.15.7), approved 2026-12-24.

- 16c: one S3 client per process, built from a private boto3 Session under a
  lock (never through boto3's shared default session); failures not cached;
  upload behaviour and errors unchanged.
- 16d (user agent): implemented, then reverted under the Phase 5 keep rule
  (it raised RAM); no test here, the code is as before.
- S1: a malformed proxy line is never logged (it can hold the proxy user and
  password); only its line number and a fixed reason. Parkers, Mouseprice,
  Rightmove.
- 16a: EIIR parses each results page once and shares the tree; no helper
  changes it; same answers from text and from the tree. Mouseprice no longer
  reads a page it always overwrote.
- 16e: the SCRAPER_DEBUG_ARTIFACTS switch (default on = today) and the LR
  portal's progress lines through logging.

Offline only: no AWS, no network, no site. Run from backend/:
    pytest tests/test_batch2_phase5.py -v
"""
from __future__ import annotations

import contextlib
import io
import logging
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

from bs4 import BeautifulSoup  # noqa: E402

from tests import _fake_playwright as fp  # noqa: E402
from tests._fake_playwright import FakePlaywright  # noqa: E402


class _Records(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)

    @property
    def text(self) -> str:
        return "\n".join(r.getMessage() for r in self.records)


@contextlib.contextmanager
def _capture_logs(*loggers):
    h = _Records()
    old = []
    for lg in loggers:
        old.append(lg.level)
        lg.addHandler(h)
        lg.setLevel(logging.DEBUG)
    try:
        yield h
    finally:
        for lg, lvl in zip(loggers, old):
            lg.removeHandler(h)
            lg.setLevel(lvl)


# ── 16c: S3 client ────────────────────────────────────────────────────────────
class S3ClientPerProcessTests(unittest.TestCase):
    from app.core import s3 as module

    def setUp(self):
        m = self.module
        for name, value in (("AWS_ACCESS_KEY_ID", "AKIDTEST"), ("AWS_SECRET_ACCESS_KEY", "secret"),
                            ("S3_BUCKET_NAME", "bucket"), ("AWS_REGION", "eu-west-2")):
            p = mock.patch.object(m, name, value)
            p.start()
            self.addCleanup(p.stop)
        self._reset()
        self.addCleanup(self._reset)

    def _reset(self):
        self.module._client = None
        self.module._client_pid = None

    def counting_build(self, delay=0.0, fail_first=False):
        calls = {"n": 0}
        clients = []

        def build():
            calls["n"] += 1
            if fail_first and calls["n"] == 1:
                raise RuntimeError("client creation failed")
            if delay:
                threading.Event().wait(delay)
            c = mock.MagicMock(name=f"client{calls['n']}")
            clients.append(c)
            return c
        return calls, clients, build

    def test_two_uploads_build_one_client(self):
        calls, clients, build = self.counting_build()
        with mock.patch.object(self.module, "_build_s3_client", build):
            a = self.module.upload_screenshot_to_s3_sync(b"x", "a.png")
            b = self.module.upload_screenshot_to_s3_sync(b"y", "b.pdf", content_type="application/pdf")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(clients[0].put_object.call_count, 2)
        self.assertEqual(a, "https://bucket.s3.eu-west-2.amazonaws.com/screenshots/a.png")
        self.assertEqual(b, "https://bucket.s3.eu-west-2.amazonaws.com/screenshots/b.pdf")
        kw = clients[0].put_object.call_args.kwargs
        self.assertEqual(kw, {"Bucket": "bucket", "Key": "screenshots/b.pdf", "Body": b"y",
                              "ContentType": "application/pdf", "ContentDisposition": "inline"})

    def test_eight_threads_at_once_build_one_client(self):
        calls, clients, build = self.counting_build(delay=0.05)
        start = threading.Barrier(8)
        urls, errors = [], []

        def upload(i):
            start.wait()
            try:
                urls.append(self.module.upload_screenshot_to_s3_sync(b"x", f"{i}.png"))
            except Exception as exc:
                errors.append(exc)

        with mock.patch.object(self.module, "_build_s3_client", build):
            threads = [threading.Thread(target=upload, args=(i,)) for i in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(10)
        self.assertEqual(errors, [])
        self.assertEqual(calls["n"], 1)
        self.assertEqual(len(urls), 8)
        self.assertEqual(clients[0].put_object.call_count, 8)

    def test_a_failed_creation_is_not_kept_and_raises_as_before(self):
        calls, clients, build = self.counting_build(fail_first=True)
        with mock.patch.object(self.module, "_build_s3_client", build):
            with self.assertRaisesRegex(RuntimeError, "client creation failed"):
                self.module.upload_screenshot_to_s3_sync(b"x", "a.png")
            self.assertIsNone(self.module._client)
            self.module.upload_screenshot_to_s3_sync(b"x", "a.png")
        self.assertEqual(calls["n"], 2)

    def test_upload_errors_are_unchanged(self):
        from botocore.exceptions import ClientError
        client = mock.MagicMock()
        client.put_object.side_effect = ClientError({"Error": {"Code": "AccessDenied"}}, "PutObject")
        with mock.patch.object(self.module, "_build_s3_client", return_value=client), \
                _capture_logs(self.module.logger):
            with self.assertRaises(RuntimeError) as ctx:
                self.module.upload_screenshot_to_s3_sync(b"x", "a.png")
        self.assertEqual(str(ctx.exception), "S3 upload failed.")
        for args, msg in (((b"", "a.png"), "Screenshot bytes cannot be empty."),
                          ((b"x", ""), "Filename is required for S3 upload.")):
            with self.subTest(msg=msg), self.assertRaisesRegex(ValueError, msg):
                self.module.upload_screenshot_to_s3_sync(*args)
        with mock.patch.object(self.module, "S3_BUCKET_NAME", ""), \
                self.assertRaisesRegex(ValueError, "Missing AWS configuration"):
            self.module.upload_screenshot_to_s3_sync(b"x", "a.png")

    def test_a_new_process_builds_its_own_client(self):
        calls, clients, build = self.counting_build()
        with mock.patch.object(self.module, "_build_s3_client", build):
            self.module.upload_screenshot_to_s3_sync(b"x", "a.png")
            with mock.patch.object(self.module.os, "getpid", return_value=os.getpid() + 1):
                self.module.upload_screenshot_to_s3_sync(b"x", "a.png")
        self.assertEqual(calls["n"], 2)

    def test_the_client_comes_from_a_private_session_with_the_same_settings(self):
        import boto3
        with mock.patch.object(boto3, "client", side_effect=AssertionError("shared default session used")):
            client = self.module._build_s3_client()
        cfg = client.meta.config
        self.assertEqual((cfg.connect_timeout, cfg.read_timeout), (5, 10))
        self.assertEqual(cfg.retries["total_max_attempts"], 3)   # botocore: max_attempts=2 retries + 1
        self.assertEqual(client.meta.region_name, "eu-west-2")
        self.assertEqual(client.meta.service_model.service_name, "s3")


# ── S1: proxy lines never logged ──────────────────────────────────────────────
SECRET_USER = "proxyuser-S1-sentinel"
SECRET_PASS = "PwS1sentinel:x9"      # a ':' in the password makes the line invalid
PROXY_FILE = "\n".join([
    "# comment",
    "proxy1.example.invalid:8080:user1:pw1",
    f"proxy2.example.invalid:8080:{SECRET_USER}:{SECRET_PASS}",
    "",
    f"{SECRET_USER}-only-two:{SECRET_PASS.split(':')[0]}",
    "proxy3.example.invalid:9090:user3:pw3",
]) + "\n"


class ProxyLinesAreNeverLoggedTests(unittest.TestCase):
    """The approved S1 fix, the same in all three loaders."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.path = self.tmp / "proxies.txt"
        self.path.write_text(PROXY_FILE, encoding="utf-8")

    def check(self, logger, load):
        with _capture_logs(logger) as logs:
            proxies = load()
        self.assertNotIn(SECRET_USER, logs.text)
        self.assertNotIn(SECRET_PASS.split(":")[0], logs.text)
        self.assertNotIn("proxy2.example.invalid", logs.text)
        msgs = [r.getMessage() for r in logs.records if r.levelno == logging.WARNING]
        self.assertIn("Skipping invalid proxy line 3: expected host:port:user:password", msgs)
        self.assertIn("Skipping invalid proxy line 5: expected host:port:user:password", msgs)
        return proxies

    def test_parkers(self):
        from scrapers.parkers import scraper as m
        s = m.ParkersScraper.__new__(m.ParkersScraper)
        s.proxy_file = str(self.path)
        proxies = self.check(m.logger, s._load_proxies)
        self.assertEqual(proxies, [
            {"http": "http://user1:pw1@proxy1.example.invalid:8080",
             "https": "http://user1:pw1@proxy1.example.invalid:8080", "_label": "proxy1.example.invalid:8080"},
            {"http": "http://user3:pw3@proxy3.example.invalid:9090",
             "https": "http://user3:pw3@proxy3.example.invalid:9090", "_label": "proxy3.example.invalid:9090"},
        ])

    def test_mouseprice(self):
        from scrapers import mouseprice_scraper as m
        s = m.MousePriceScraper.__new__(m.MousePriceScraper)
        s.proxy_file = self.path
        proxies = self.check(m.logger, s._load_proxies)
        self.assertEqual([p["_label"] for p in proxies],
                         ["proxy1.example.invalid:8080", "proxy3.example.invalid:9090"])
        self.assertEqual(proxies[0]["http"], "http://user1:pw1@proxy1.example.invalid:8080")

    def test_rightmove(self):
        from scrapers.rightmove import scraper as m
        proxies = self.check(m.logger, lambda: m.load_proxies(str(self.path)))
        self.assertEqual(proxies, [
            {"server": "http://proxy1.example.invalid:8080", "username": "user1", "password": "pw1",
             "label": "proxy1.example.invalid:8080"},
            {"server": "http://proxy3.example.invalid:9090", "username": "user3", "password": "pw3",
             "label": "proxy3.example.invalid:9090"},
        ])

    def test_missing_file_behaves_as_before(self):
        from scrapers.rightmove import scraper as rm
        self.assertEqual(rm.load_proxies(str(self.tmp / "missing.txt")), [])
        from scrapers.parkers import scraper as pk
        s = pk.ParkersScraper.__new__(pk.ParkersScraper)
        s.proxy_file = str(self.tmp / "missing.txt")
        self.assertEqual(s._load_proxies(), [])


# ── 16a: EIIR parse once ─────────────────────────────────────────────────────
from scrapers.eiir import parser as eiir_parser  # noqa: E402
from scrapers.eiir import scraper as eiir_scraper  # noqa: E402
from scrapers.eiir.tests.test_pagination import (  # noqa: E402
    SITE_ERROR_PAGE, FakeRegister, _fake_playwright, _results_page)

ZERO_PAGE = ("<html><body><main><h1>Search results</h1><p>We didn't find any results for "
             "'Nobody'</p></main></body></html>")
FALLBACK_PAGE = ('<html><body><header><a href="/eiir/">Register</a></header><main>'
                 '<a href="/eiir/case-details/7">Jane Doe</a>'
                 '<a href="/eiir/search-results/X/2/">2</a></main></body></html>')
PAGES = {
    "first of 3": _results_page(1, 3, 25),
    "last": _results_page(3, 3, 25, client_on=3),
    "site error": SITE_ERROR_PAGE,
    "zero results": ZERO_PAGE,
    "link fallback": FALLBACK_PAGE,
}


def _records(rows):
    return [vars(r) for r in rows]


class EiirParseOnceTests(unittest.TestCase):

    def test_each_helper_gives_the_same_answer_from_text_and_from_the_shared_tree(self):
        for name, html in PAGES.items():
            with self.subTest(page=name):
                soup = eiir_parser.parse_html(html)
                self.assertEqual(eiir_parser.is_results_page(soup), eiir_parser.is_results_page(html))
                self.assertEqual(_records(eiir_parser.parse_results(soup)),
                                 _records(eiir_parser.parse_results(html)))
                self.assertEqual(eiir_parser.parse_total_records(soup),
                                 eiir_parser.parse_total_records(html))
                self.assertEqual(eiir_parser.parse_next_page_url(soup),
                                 eiir_parser.parse_next_page_url(html))

    def test_no_helper_changes_the_shared_tree(self):
        for name, html in PAGES.items():
            with self.subTest(page=name):
                soup = eiir_parser.parse_html(html)
                before = (str(soup), len(list(soup.descendants)))
                for _ in range(2):
                    eiir_parser.is_results_page(soup)
                    eiir_parser.parse_results(soup)
                    eiir_parser.parse_total_records(soup)
                    eiir_parser.parse_next_page_url(soup)
                self.assertEqual((str(soup), len(list(soup.descendants))), before)

    def run_lookup(self, page):
        parses = []
        real = eiir_parser.BeautifulSoup

        class counting(real):          # a subclass, so isinstance() checks still hold
            def __init__(self, markup="", *a, **k):
                if isinstance(markup, str):
                    parses.append(page.url)
                super().__init__(markup, *a, **k)

        with mock.patch.object(eiir_scraper, "sync_playwright", _fake_playwright(page)), \
                mock.patch.object(eiir_scraper, "upload_screenshot_to_s3_sync", return_value="s3://shot"), \
                mock.patch.object(eiir_scraper.time, "sleep"), \
                mock.patch.object(eiir_scraper.os, "makedirs"), \
                mock.patch("builtins.open", mock.mock_open()), \
                mock.patch.object(eiir_parser, "BeautifulSoup", counting):
            result = eiir_scraper.EiirScraper().lookup("John", "Smith", dob="14/03/1985", follow_details=False)
        return result, parses

    def test_each_results_page_is_parsed_once(self):
        result, parses = self.run_lookup(FakeRegister(pages=4, total=40, client_on=3))
        self.assertEqual(result.pages_read, 4)
        self.assertEqual(len(result.records), 40)
        results_parses = [u for u in parses if "/search-results/" in u]
        self.assertEqual(len(results_parses), 4, results_parses)      # was 4 + 3 + 3 + 3 = 13

    def test_an_error_page_is_parsed_once_and_reported(self):
        result, parses = self.run_lookup(FakeRegister(pages=2, total=20, error_page={1: 99}))
        self.assertIn("error page", result.error)
        self.assertEqual(result.refused, "error page")      # `eiir/turns.py` tries again
        # Once each: the results page's own address, then the search form.
        self.assertEqual(len([u for u in parses if "/search-results/" in u]), 2)


# ── 16a: Mouseprice's unused page read ───────────────────────────────────────
class MousepriceUnusedReadTests(unittest.TestCase):
    from scrapers import mouseprice_scraper as module

    def test_after_an_anubis_challenge_the_page_is_read_once_after_the_chart_wait(self):
        m = self.module
        s = m.MousePriceScraper.__new__(m.MousePriceScraper)
        s.headless, s.request_timeout, s.base_url = True, 30, "https://www.mouseprice.com"
        s.ua = types.SimpleNamespace(random="Mozilla/5.0 test")
        reads = []

        def content(page):
            reads.append(len(reads))
            return "ANUBIS" if len(reads) == 1 else f"REAL-{len(reads)}"

        s._is_anubis_page = lambda c: c == "ANUBIS"
        s._wait_for_anubis_to_clear = lambda page, timeout_ms=60000: True
        pw = FakePlaywright()
        with mock.patch("playwright.sync_api.sync_playwright", pw), \
                mock.patch.object(m, "Stealth", mock.MagicMock()), \
                mock.patch.object(fp._FakePage, "content", content):
            out = s._fetch_direct_playwright(s.base_url)
        self.assertEqual(len(reads), 2)          # the check, then the final read (was 3)
        self.assertEqual(out, "REAL-2")          # the read after the chart wait, as before
        self.assertEqual(pw.open_objects(), [])


# ── Q35: IDU PDF fallback name (Feature A, the approved three lines) ──────────
class IduPdfFallbackNameTests(unittest.TestCase):
    SOURCE = (Path(__file__).resolve().parents[1] / "scrapers" / "idu" / "scraper.py").read_text(encoding="utf-8")

    def test_the_fallback_is_unique_and_the_search_id_name_is_unchanged(self):
        self.assertIn('_pdf_name = f"IDU-{search_id}.pdf" if search_id else f"IDU-{unique_stamp()}.pdf"',
                      self.SOURCE)
        self.assertNotIn("IDU-{_ts}", self.SOURCE)
        self.assertNotIn("_ts = time.strftime", self.SOURCE)

    def test_names_made_in_the_same_second_differ(self):
        import re
        from datetime import datetime
        from scrapers.common import naming
        with mock.patch.object(naming, "_now", return_value=datetime(2026, 12, 24, 9, 30, 0)):
            names = {f"IDU-{naming.unique_stamp()}.pdf" for _ in range(100)}
        self.assertEqual(len(names), 100)
        for n in names:
            self.assertRegex(n, r"^IDU-20261224_093000_[0-9a-f]{8}\.pdf$")
        self.assertIsNotNone(re.match(r"^IDU-\d{8}_\d{6}_[0-9a-f]{8}\.pdf$", next(iter(names))))


# ── 16e: debug switch and LR progress lines ──────────────────────────────────
class LrSourceTests(unittest.TestCase):
    def test_no_print_statements_remain_in_the_lr_portal_scraper(self):
        import re
        src = (Path(__file__).resolve().parents[1] / "scrapers" / "landregistry" / "scraper.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^\s*print\(", src, re.M), [])
        self.assertEqual(src.count("_lr_log("), 65)     # 64 converted lines + the definition
class DebugArtifactsSwitchTests(unittest.TestCase):
    from scrapers.common import debug_artifacts as module

    def test_default_and_values(self):
        cases = {None: True, "": True, "true": True, "1": True, "yes": True, "on": True,
                 "typo": True, "0": False, "false": False, "FALSE": False, "no": False,
                 " off ": False}
        for value, expected in cases.items():
            with self.subTest(value=value):
                env = {} if value is None else {"SCRAPER_DEBUG_ARTIFACTS": value}
                with mock.patch.dict(os.environ, env, clear=False):
                    if value is None:
                        os.environ.pop("SCRAPER_DEBUG_ARTIFACTS", None)
                    self.assertIs(self.module.debug_artifacts_enabled(), expected)


class _CouncilTaxPage:
    def __init__(self, html, fail_at=None):
        self.html, self.fail_at = html, fail_at

    def goto(self, *a, **k):
        if self.fail_at == "goto":
            raise RuntimeError("goto failed")

    def content(self):
        return self.html

    def screenshot(self, **k):
        return b"png"

    def __getattr__(self, name):
        return mock.MagicMock(name=name)


class DebugFilesFollowTheSwitchTests(unittest.TestCase):
    """Default (unset) = exactly today's files; off = no debug file, same results."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        cwd = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, cwd)

    def env(self, value):
        p = mock.patch.dict(os.environ, {} if value is None else {"SCRAPER_DEBUG_ARTIFACTS": value})
        p.start()
        self.addCleanup(p.stop)
        if value is None:
            os.environ.pop("SCRAPER_DEBUG_ARTIFACTS", None)

    def eiir(self):
        page = FakeRegister(pages=1, total=10)
        with mock.patch.object(eiir_scraper, "sync_playwright", _fake_playwright(page)), \
                mock.patch.object(eiir_scraper, "upload_screenshot_to_s3_sync", return_value="s3://shot"):
            return eiir_scraper.EiirScraper().lookup("John", "Smith", dob="14/03/1985", follow_details=False)

    def test_eiir_default_writes_the_debug_copy(self):
        self.env(None)
        res = self.eiir()
        self.assertEqual((self.tmp / "debug" / "eiir_last.html").read_text(encoding="utf-8"),
                         _results_page(1, 1, 10))
        self.assertEqual(len(res.records), 10)

    def test_eiir_off_writes_nothing_and_the_result_is_the_same(self):
        self.env(None)
        on = self.eiir()
        shutil.rmtree(self.tmp / "debug")
        self.env("off")
        off = self.eiir()
        self.assertFalse((self.tmp / "debug").exists())
        self.assertEqual((_records(off.records), off.verdict, off.total_records, off.screenshot_url),
                         (_records(on.records), on.verdict, on.total_records, on.screenshot_url))

    def council_tax(self, html, fail_at=None):
        from scrapers.counciltax import scraper as m
        page = _CouncilTaxPage(html, fail_at)
        with mock.patch.object(m, "sync_playwright", _fake_playwright(page)), \
                mock.patch.object(m, "upload_screenshot_to_s3_sync", return_value="s3://shot"), \
                mock.patch("time.sleep"), mock.patch("dotenv.load_dotenv"):
            with m.CouncilTaxScraper() as s:
                return s.lookup("AB1 2CD")

    def test_council_tax_off_keeps_the_message_and_writes_nothing(self):
        empty = "<html><body><p>nothing here</p></body></html>"
        self.env(None)
        on = self.council_tax(empty)
        self.assertTrue((self.tmp / "debug" / "counciltax_last.html").exists())
        shutil.rmtree(self.tmp / "debug")
        self.env("false")
        off = self.council_tax(empty)
        self.assertFalse((self.tmp / "debug").exists())
        self.assertEqual(off.error, "No properties found for this postcode")
        self.assertEqual(off.error, on.error)
        self.assertEqual(off.properties, on.properties)

    def test_council_tax_exception_path_off_writes_nothing(self):
        self.env("0")
        res = self.council_tax("<html></html>", fail_at="goto")
        self.assertTrue(res.error.startswith("Council tax fetch failed"), res.error)
        self.assertFalse((self.tmp / "debug").exists())


class LrProgressLinesTests(unittest.TestCase):
    """The LR portal's progress lines go through logging with the same text;
    the progress screenshots follow the switch (default on)."""

    def run_job(self, env_value):
        from tests.test_batch1_lr_portal_documents import LrPortalDocumentPathTests
        case = LrPortalDocumentPathTests("test_the_result_keys_are_unchanged")
        case.setUp()
        self.addCleanup(case.doCleanups)
        env = {} if env_value is None else {"SCRAPER_DEBUG_ARTIFACTS": env_value}
        uploads = []
        lr = case.module
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(lr, "upload_screenshot_to_s3_sync",
                                  side_effect=lambda b, name, **k: uploads.append(name) or "https://s3/x"), \
                _capture_logs(lr.logger) as logs:
            if env_value is None:
                os.environ.pop("SCRAPER_DEBUG_ARTIFACTS", None)
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                out, page, pw, _ = case.run_job()
        return out, uploads, logs, stdout.getvalue()

    def test_progress_lines_are_logged_not_printed_with_the_same_text(self):
        out, _, logs, stdout = self.run_job(None)
        self.assertIsNone(out.error)
        self.assertEqual(stdout, "")
        info = [r.getMessage() for r in logs.records if r.levelno == logging.INFO]
        debug = [r.getMessage() for r in logs.records if r.levelno == logging.DEBUG]
        for line in ("[LR-DEBUG] scrape() called. headless=True",
                     "[LR-DEBUG] Credentials source: username=query, password=query",
                     "[LR-DEBUG] STEP 1: Navigating to https://eservices.landregistry.gov.uk/eservices/",
                     "[LR-DEBUG] STEP 4: OCForm found!"):
            self.assertIn(line, info)
        self.assertTrue(any(m.startswith("[LR-DEBUG] Using user agent: ") for m in debug), debug)
        self.assertTrue(any(m.startswith("[LR-DEBUG] Launch args: ") for m in debug), debug)
        self.assertFalse(any("pass" == m.rsplit(" ", 1)[-1] for m in info + debug))

    def test_progress_screenshots_default_on_and_off_when_switched_off(self):
        _, on, _, _ = self.run_job(None)
        progress = ("landregistry_initial_page", "landregistry_after_human_sim")
        for prefix in progress:
            self.assertTrue(any(n.startswith(prefix + "_") for n in on), on)
        self.assertTrue(any(n.startswith("landregistry_2") for n in on), on)       # evidence
        out, off, _, _ = self.run_job("off")
        self.assertIsNone(out.error)
        self.assertFalse(any(n.startswith(progress) for n in off), off)
        self.assertEqual([n for n in off if n.startswith("landregistry_2")].__len__(), 1)  # evidence kept
        # The error-path screenshot (already signed in: no login form) is not a progress one.
        self.assertTrue(any(n.startswith("landregistry_no_login_form_") for n in off), off)


if __name__ == "__main__":
    unittest.main()
