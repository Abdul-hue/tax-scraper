"""Phase 4, checkpoint 5 (4b-3, Stage 11f; Q34a).

Browser cleanup on failure for Parkers, Mouseprice (its three browser
blocks: direct fetch, proxy fetch, screenshot) and the LR portal, plus the
LR portal's second-browser leak (Q34a). Parkers and Mouseprice reuse the
shared checks of checkpoint 2 (``tests/test_phase4_browser_cleanup.py``):

- a failure at each start step closes what was opened, same error as before;
- a later failure closes everything, same error as before;
- a close error after an earlier error keeps the earlier error;
- a close error after a success behaves exactly as before;
- a successful job closes everything;
- 50 failures then a success on one reused executor thread;
- real local headless Chromium (L9): after a failed job the same thread can
  start Playwright again. Only about:blank / a local file is opened; the
  failure is injected before any navigation to a site.

The LR portal has its own tests (its launch retries once, and it never
closed its browser explicitly before). Its normal finish is driven by a
scripted portal page that is already signed in and offers no documents to
download, so no order step is reached. No network, no HMLR, no S3: uploads
are mocked; files go to a temporary directory.

Run from backend/:
    pytest tests/test_phase4_browser_cleanup_b3.py -v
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

from tests import _fake_playwright as fp  # noqa: E402
from tests._fake_playwright import FakePlaywright, Injected  # noqa: E402
from tests.test_phase4_browser_cleanup import (  # noqa: E402
    CHROMIUM, URL, _CleanupChecks, _Logs, _upload_patch)


def _raised(fn):
    """Run ``fn``; return its result, or the exception it raised."""
    try:
        return fn()
    except Exception as exc:
        return exc


# ── Parkers ──────────────────────────────────────────────────────────────────
class _ParkersLocator:
    """Enough of a locator for Parkers' flow to reach its result page."""

    def __init__(self, selector):
        self.selector = selector

    first = property(lambda self: self)
    last = property(lambda self: self)

    def count(self):
        return 0 if "span.error" in self.selector else 1

    def is_visible(self, **kw):
        return False                          # no cookie / consent banners

    def inner_text(self, **kw):
        return "Ford Focus 2019"

    def all(self):
        return []

    def __getattr__(self, name):              # click, fill, type, ...
        return mock.MagicMock(name=f"locator.{name}")


class ParkersCleanupTests(_CleanupChecks, unittest.TestCase):
    from scrapers.parkers import scraper as module
    start_steps = ["start", "launch_persistent_context", "new_page"]
    closes_kind = "context"

    def setUp(self):
        super().setUp()
        p = mock.patch.object(self.module, "PROFILE_DIR", str(self.tmpdir / "profile"))
        p.start()
        self.addCleanup(p.stop)

    def entry(self):
        return _raised(lambda: self.module.ParkersScraper(headless=True).valuate_by_reg("AB12 CDE"))

    def patches(self, pw, success):
        ps = [mock.patch.object(self.module, "sync_playwright", pw),
              mock.patch.object(self.module, "Stealth", mock.MagicMock()),
              _upload_patch(self.module)]
        if success:
            ps.append(mock.patch.object(fp._FakePage, "locator",
                                        lambda page, selector, **kw: _ParkersLocator(selector)))
        return ps

    def real_failure_patches(self):
        # A persistent context opens with a page; fail its first navigation.
        from playwright.sync_api._generated import Page
        return [mock.patch.object(Page, "goto", side_effect=RuntimeError("injected")),
                _upload_patch(self.module)]

    def seen_error(self, out, logs):
        return str(out) if isinstance(out, Exception) else out.message

    def succeeded(self, out):
        return not isinstance(out, Exception) and out.error is None and out.screenshot_url == URL

    # Parkers turns a failure inside its flow into an error result (its
    # ``except Exception`` returns it) before the ``finally`` closes the
    # context, so the error that can be lost to a close error is one that
    # escapes: a failed start step.
    def test_a_close_error_after_an_earlier_error_keeps_the_earlier_error(self):
        pw = self.fake(fail_at="new_page", fail_close={"context"})
        out, logs = self.run_job(pw)
        self.assertEqual(self.seen_error(out, logs), "new_page failed")
        self.assertEqual(pw.closes(), ["context", "playwright"])
        self.assertTrue(any("Error closing the browser context" in m for m in logs), logs)

    def test_a_close_error_after_a_handled_error_is_raised_as_before(self):
        pw = self.fake(fail_at="goto", fail_close={"context"})
        out, _ = self.run_job(pw)
        self.assertEqual(self.seen_error(out, []), "context close failed")

    def test_a_handled_error_gives_the_same_result_as_before(self):
        out, _ = self.run_job(self.fake(fail_at="goto"))
        self.assertEqual((out.error, out.message), ("scraper_error", "goto failed"))

    def test_a_failed_launch_is_retried_once_as_before(self):
        pw = self.fake(fail_at="launch_persistent_context", fail_times=1)
        out, _ = self.run_job(pw, success=True)
        self.assertTrue(self.succeeded(out), out)
        self.assertEqual(pw.open_objects(), [])

    def test_the_shared_profile_is_used_as_before(self):
        dirs, real = [], fp._FakeBrowserType.launch_persistent_context

        def launch(browser_type, user_data_dir=None, **kw):
            dirs.append(user_data_dir)
            return real(browser_type, user_data_dir, **kw)

        with mock.patch.object(fp._FakeBrowserType, "launch_persistent_context", launch):
            self.run_job(self.fake(), success=True)
        self.assertEqual(dirs, [str((self.tmpdir / "profile").resolve() / "default")])


# ── Mouseprice ───────────────────────────────────────────────────────────────
def _mouseprice(module, tmpdir, proxies=()):
    s = module.MousePriceScraper.__new__(module.MousePriceScraper)
    s.headless = True
    s.output_dir = tmpdir
    s.request_timeout = 30
    s.max_retries = 1
    s.base_url = "https://www.mouseprice.com"
    s.proxy_pool = list(proxies)
    s.ua = types.SimpleNamespace(random="Mozilla/5.0 test")
    return s


PROXY = {"http": "http://user:pass@proxy.example.invalid:8080",
         "https": "http://user:pass@proxy.example.invalid:8080", "_label": "proxy:8080"}
HTML = "<html><body>prices</body></html>"


class _MousepriceBase(_CleanupChecks):
    from scrapers import mouseprice_scraper as module
    start_steps = ["start", "launch", "new_context", "new_page"]

    def fake(self, **kw):
        kw.setdefault("html", HTML)
        return super().fake(**kw)

    def patches(self, pw, success):
        # The three blocks import sync_playwright inside the function.
        return [mock.patch("playwright.sync_api.sync_playwright", pw),
                mock.patch.object(self.module, "Stealth", mock.MagicMock()),
                _upload_patch(self.module)]

    def seen_error(self, out, logs):
        return str(out) if isinstance(out, Exception) else None

    def succeeded(self, out):
        return out == HTML


class MousepriceDirectFetchCleanupTests(_MousepriceBase, unittest.TestCase):
    def entry(self):
        s = _mouseprice(self.module, self.tmpdir)
        # The homepage itself: no warm-up step, so `goto` failing is fatal.
        return _raised(lambda: s._fetch_direct_playwright(s.base_url))

    def test_the_fallback_after_all_proxies_failed_behaves_as_before(self):
        # fetch_page calls the direct fetch from inside its `except` block.
        # A close error after a successful fallback is still raised, and a
        # close error after a failed one still keeps that failure.
        s = _mouseprice(self.module, self.tmpdir, proxies=[PROXY])
        fail = mock.patch.object(type(s), "_do_fetch_with_proxy",
                                 side_effect=self.module.ProxyFailedError("all proxies failed"))
        with fail:
            pw = self.fake(fail_close={"browser"})
            out, _ = self._run(pw, lambda: s.fetch_page(s.base_url))
            self.assertEqual(str(out), "browser close failed")
            pw = self.fake(fail_at="goto", fail_close={"browser"})
            out, logs = self._run(pw, lambda: s.fetch_page(s.base_url))
            self.assertEqual(str(out), "goto failed")
            self.assertTrue(any("Error closing the browser" in m for m in logs), logs)
            pw = self.fake()
            out, _ = self._run(pw, lambda: s.fetch_page(s.base_url))
            self.assertEqual(out, HTML)
            self.assertEqual(pw.closes(), ["browser", "playwright"])

    def test_a_warm_up_failure_is_still_non_fatal(self):
        s = _mouseprice(self.module, self.tmpdir)
        pw = self.fake(fail_at="goto", fail_times=1)
        out, _ = self._run(pw, lambda: s._fetch_direct_playwright(s.base_url + "/house-prices/X/"))
        self.assertEqual(out, HTML)
        self.assertEqual(pw.open_objects(), [])

    def _run(self, pw, fn):
        logs = _Logs()
        self.module.logger.addHandler(logs)
        try:
            with contextlib.ExitStack() as stack:
                for cm in self.patches(pw, True):
                    stack.enter_context(cm)
                return _raised(fn), logs.messages
        finally:
            self.module.logger.removeHandler(logs)


class MousepriceProxyFetchCleanupTests(_MousepriceBase, unittest.TestCase):
    later_error = "Proxy nav error: goto failed"   # as before (max_retries 1)

    def entry(self):
        s = _mouseprice(self.module, self.tmpdir, proxies=[PROXY])
        return _raised(lambda: s._do_fetch_with_proxy(s.base_url))

    def test_retries_each_close_their_browser(self):
        s = _mouseprice(self.module, self.tmpdir, proxies=[PROXY])
        s.max_retries = 3
        pw = self.fake(fail_at="goto", fail_times=2)          # two proxy failures, then success
        with contextlib.ExitStack() as stack:
            for cm in self.patches(pw, True):
                stack.enter_context(cm)
            out = _raised(lambda: s._do_fetch_with_proxy(s.base_url))
        self.assertEqual(out, HTML)
        self.assertEqual(pw.closes(), ["browser", "playwright"] * 3)
        self.assertEqual(pw.open_objects(), [])


class MousepriceScreenshotCleanupTests(_MousepriceBase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.html_file = self.tmpdir / "page.html"
        self.html_file.write_text(HTML, encoding="utf-8")

    def entry(self):
        return _mouseprice(self.module, self.tmpdir)._save_screenshot(self.html_file, "SW1A1AA")

    def real_failure_patches(self):
        from playwright.sync_api._generated import Browser
        return [mock.patch.object(Browser, "new_page", side_effect=RuntimeError("injected"))]

    # The screenshot is optional: a failure returns None and logs a warning
    # (as before); a success returns the uploaded URL.
    def seen_error(self, out, logs):
        if out is not None:
            return None
        prefix = "Screenshot failed (non-fatal): "
        found = [m[len(prefix):] for m in logs if m.startswith(prefix)]
        return found[-1] if found else None

    def succeeded(self, out):
        return out == URL


# ── LR portal ────────────────────────────────────────────────────────────────
class _LRLocator:
    def __init__(self, selector):
        self.selector = selector

    first = property(lambda self: self)
    last = property(lambda self: self)

    def count(self):
        return 1

    def is_visible(self, **kw):
        return False                          # no login form, no displace link

    def inner_text(self, **kw):
        return ""

    def get_attribute(self, name):
        return None                           # no document links: nothing to download

    def all(self):
        return []

    def __getattr__(self, name):              # click, hover, ...
        return mock.MagicMock(name=f"locator.{name}")


class _ScriptedLRPage:
    """An HMLR portal page that is already signed in, shows the search form and
    offers no documents, so ``scrape()`` reaches its normal finish without any
    order step. ``goto`` and ``screenshot`` honour the fake's fail points."""

    def __init__(self, pw: FakePlaywright):
        self.pw = pw
        self.url = "about:blank"
        self.mouse = types.SimpleNamespace(move=lambda *a, **k: None, wheel=lambda *a, **k: None)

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
        return object()

    def locator(self, selector, **kw):
        return _LRLocator(selector)

    def __getattr__(self, name):              # fill, click, check, wait_for_*, ...
        return mock.MagicMock(name=f"page.{name}")


def _max_open_browsers(events):
    n = peak = 0
    for e in events:
        if e == "open:browser":
            n += 1
            peak = max(peak, n)
        elif e == "close:browser":
            n -= 1
    return peak


class LrPortalCleanupTests(unittest.TestCase):
    from scrapers.landregistry import scraper as module

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp(prefix="phase4_lr_portal_"))
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        m = self.module
        for p in (mock.patch("time.sleep"),
                  mock.patch.object(m, "UserAgent", lambda **k: types.SimpleNamespace(
                      random="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/128.0")),
                  mock.patch.object(m, "DOWNLOAD_DIR", str(self.tmpdir / "dl")),
                  mock.patch.object(m, "PROFILE_DIR", str(self.tmpdir / "profile")),
                  _upload_patch(m)):
            p.start()
            self.addCleanup(p.stop)

    def query(self):
        from scrapers.landregistry.models import LandRegistryQuery
        # No documents requested: this page offers none (the document path is
        # batch 1a's), so batch 3's document checks (§C.15.9) have nothing to report.
        return LandRegistryQuery(username="user", password="pass", title_number="T1",
                                 customer_reference="r1", order_register=False,
                                 order_title_plan=False)

    def run_job(self, pw, stealth=None):
        """Run scrape() on ``pw``; return (result or raised exception, log lines)."""
        real_new_page = fp._FakeContext.new_page

        def new_page(ctx):
            real_new_page(ctx)                 # fail point and bookkeeping
            return _ScriptedLRPage(pw)

        logs = _Logs()
        self.module.logger.addHandler(logs)
        try:
            with mock.patch.object(self.module, "sync_playwright", pw), \
                    mock.patch.object(self.module, "Stealth", stealth or mock.MagicMock()), \
                    mock.patch.object(fp._FakeContext, "new_page", new_page), \
                    contextlib.redirect_stdout(io.StringIO()):
                try:
                    out = self.module.LandRegistryScraper(headless=True).scrape(self.query())
                except BaseException as exc:      # KeyboardInterrupt included
                    out = exc
        finally:
            self.module.logger.removeHandler(logs)
        return out, logs.messages

    # ── Q34(a) ───────────────────────────────────────────────────────────────
    def test_q34a_the_first_browser_is_closed_before_the_retry_launches(self):
        pw = FakePlaywright(fail_at="new_context", fail_times=1)
        out, _ = self.run_job(pw)
        self.assertIsNone(out.error, out.error)
        self.assertEqual(_max_open_browsers(pw.events), 1, pw.events)
        self.assertEqual(pw.events[:3], ["open:playwright", "open:browser", "close:browser"])
        self.assertEqual(pw.open_objects(), [])

    def test_q34a_a_failing_retry_leaves_no_browser_either(self):
        pw = FakePlaywright(fail_at="new_context")       # fails on the retry too
        out, _ = self.run_job(pw)
        self.assertEqual(out.error, "new_context failed")
        self.assertEqual(_max_open_browsers(pw.events), 1, pw.events)
        self.assertEqual(pw.closes(), ["browser", "browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])

    def test_q34a_a_close_error_on_the_first_browser_does_not_stop_the_retry(self):
        pw = FakePlaywright(fail_at="new_context", fail_times=1, fail_close={"browser"})
        out, logs = self.run_job(pw)
        self.assertIsNone(out.error, out.error)
        self.assertTrue(any("Error closing the LR portal browser (Injected" in m for m in logs), logs)
        self.assertEqual(pw.open_objects(), [])

    # ── cleanup ──────────────────────────────────────────────────────────────
    def test_a_failure_at_each_start_step_closes_everything(self):
        for step in ("start", "launch", "new_context", "new_page"):
            with self.subTest(step=step):
                pw = FakePlaywright(fail_at=step)
                out, _ = self.run_job(pw)
                self.assertEqual(out.error, f"{step} failed")     # as before
                self.assertEqual(pw.open_objects(), [])
                self.assertLessEqual(_max_open_browsers(pw.events), 1)
                if step != "start":
                    self.assertEqual(pw.closes()[-1], "playwright")

    def test_a_later_failure_closes_everything(self):
        pw = FakePlaywright(fail_at="goto")
        out, _ = self.run_job(pw)
        self.assertEqual(out.error, "goto failed")
        self.assertEqual(pw.closes(), ["browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])

    def test_a_browser_close_error_after_an_earlier_error_keeps_the_earlier_error(self):
        pw = FakePlaywright(fail_at="goto", fail_close={"browser"})
        out, logs = self.run_job(pw)
        self.assertEqual(out.error, "goto failed")
        self.assertIn("playwright", pw.closes())
        self.assertTrue(any("Error closing the LR portal browser" in m for m in logs), logs)

    def test_a_normal_finish_closes_the_context_then_the_browser(self):
        pw = FakePlaywright()
        out, _ = self.run_job(pw)
        self.assertIsNone(out.error, out.error)
        self.assertEqual((out.screenshot_url, out.customer_reference), (URL, "r1"))
        self.assertEqual(pw.closes(), ["context", "browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])

    def test_a_context_close_error_after_a_normal_finish_behaves_as_before(self):
        pw = FakePlaywright(fail_close={"context"})
        out, _ = self.run_job(pw)
        self.assertEqual(out.error, "context close failed")
        self.assertEqual(pw.open_objects(), [])

    def test_a_browser_close_error_never_changes_the_result(self):
        # The browser was never closed explicitly before: its close is new
        # and must not turn a finished job into an error.
        pw = FakePlaywright(fail_close={"browser"})
        out, logs = self.run_job(pw)
        self.assertIsNone(out.error, out.error)
        self.assertEqual(out.screenshot_url, URL)
        self.assertTrue(any("Error closing the LR portal browser" in m for m in logs), logs)

    def test_an_interrupt_still_closes_the_browser(self):
        pw = FakePlaywright()
        stealth = mock.MagicMock()
        stealth.return_value.apply_stealth_sync.side_effect = KeyboardInterrupt
        out, _ = self.run_job(pw, stealth=stealth)
        self.assertIsInstance(out, KeyboardInterrupt)
        self.assertEqual(pw.closes(), ["browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])

    def test_fifty_failures_then_a_success_on_one_thread(self):
        steps = ["start", "launch", "new_context", "new_page", "goto"]
        fakes, threads = [], set()

        def job(step):
            threads.add(threading.get_ident())
            pw = FakePlaywright(fail_at=step)
            fakes.append(pw)
            out, _ = self.run_job(pw)
            return out.error

        with ThreadPoolExecutor(max_workers=1) as pool:
            errors = [pool.submit(job, steps[i % len(steps)]).result() for i in range(50)]
            last = pool.submit(job, None).result()
        self.assertEqual(errors, [f"{steps[i % len(steps)]} failed" for i in range(50)])
        self.assertIsNone(last)
        self.assertEqual(len(threads), 1)
        self.assertEqual(sum(len(pw.open_objects()) for pw in fakes), 0)

    @unittest.skipUnless(CHROMIUM, "Playwright Chromium not installed")
    def test_real_browser_q34a_and_the_thread_starts_again(self):
        """Real local headless Chromium (Playwright's own build: the platform
        the scraper sees is set to Linux, so it does not ask for the installed
        Chrome). ``new_context`` fails on every attempt, before any page
        exists, so nothing is fetched. At the retry the first browser must
        already be disconnected; afterwards the same thread starts again."""
        from playwright.sync_api._generated import Browser
        outcome = {"browsers": []}

        def failing_new_context(browser, **kw):
            if outcome["browsers"]:
                outcome.setdefault("first_connected_at_retry", outcome["browsers"][0].is_connected())
            outcome["browsers"].append(browser)
            raise RuntimeError("injected")

        def body():
            try:
                with mock.patch.object(Browser, "new_context", autospec=True,
                                       side_effect=failing_new_context), \
                        mock.patch.object(self.module, "sys", types.SimpleNamespace(platform="linux")), \
                        contextlib.redirect_stdout(io.StringIO()):
                    res = self.module.LandRegistryScraper(headless=True).scrape(self.query())
                outcome["error"] = res.error
                from playwright.sync_api import sync_playwright
                with sync_playwright() as p:          # same thread, fresh start
                    browser = p.chromium.launch(headless=True)
                    try:
                        outcome["page"] = browser.new_page().url
                    finally:
                        browser.close()
            except BaseException as exc:
                outcome["crash"] = repr(exc)

        t = threading.Thread(target=body)
        t.start()
        t.join(180)
        self.assertNotIn("crash", outcome)
        self.assertEqual(outcome.get("error"), "injected")
        self.assertEqual(len(outcome["browsers"]), 2)       # launched, then retried
        self.assertFalse(outcome["first_connected_at_retry"])
        self.assertEqual(outcome.get("page"), "about:blank")


if __name__ == "__main__":
    unittest.main()
