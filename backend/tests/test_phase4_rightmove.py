"""Phase 4, checkpoint 6 (feature C, Rightmove; approved 2026-12-24).

Four changes in ``scrapers/rightmove/scraper.py``, each tested here:

1. Browser cleanup (Stage 11f): every failure closes the browser and the
   original error carries on, so its type still decides the proxy retry, the
   address candidates and the sign-in path; a close error after a success is
   raised exactly as before, also on the sign-in run, which is called from
   inside ``scrape_sync``'s ``except`` block.
2. Atomic session writes (Stage 11b) at both write sites: the same bytes as
   Playwright's ``storage_state(path=...)``, and a concurrent reader never
   sees a partial file.
3. Unique screenshot names (Stage 2 helper).
4. Unique debug stems: the .html/.txt/.png of one save share one stem, and
   saves in the same second never overwrite each other. Best effort; nothing
   is deleted.

Fake Playwright and fake pages only: no Rightmove, no sign-in, no network,
no S3. The session file and debug folder are temporary.

Run from backend/:
    pytest tests/test_phase4_rightmove.py -v
"""
from __future__ import annotations

import contextlib
import json
import logging
import re
import shutil
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scrapers.common import atomic  # noqa: E402
from scrapers.rightmove import scraper as rm  # noqa: E402
from tests import _fake_playwright as fp  # noqa: E402
from tests._fake_playwright import FakePlaywright, Injected  # noqa: E402
from tests.test_naming import LOCAL_STAMP, frozen_clock  # noqa: E402
from tests.test_phase4_browser_cleanup import CHROMIUM  # noqa: E402

ADDRESS, POSTCODE = "15 Coatham Vale, Stockton-On-Tees", "TS16 0RA"
URL = "https://s3.example.invalid/rightmove.png"
PROXIES = [{"server": f"http://proxy{i}.example.invalid:8080", "username": "u", "password": "p",
            "label": f"proxy{i}:8080"} for i in (1, 2)]


class _Logs(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.messages: list[str] = []

    def emit(self, record):
        self.messages.append(record.getMessage())


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="phase4_rightmove_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.session = self.tmp / "session.json"
        self.debug = self.tmp / "debug"
        for p in (mock.patch.object(rm, "SESSION_FILE", self.session),
                  mock.patch.object(rm, "DEBUG_DIR", self.debug),
                  mock.patch("time.sleep")):
            p.start()
            self.addCleanup(p.stop)
        self.logs = _Logs()
        rm.logger.addHandler(self.logs)
        self.addCleanup(rm.logger.removeHandler, self.logs)

    def scraper(self, **kw):
        kw.setdefault("take_screenshot", False)
        return rm.RightmoveScraper(**kw)


# ── 1. browser cleanup ───────────────────────────────────────────────────────
@contextlib.contextmanager
def _browser(pw, stealth=None, first_close_fails=False):
    """Patch the module onto ``pw``. ``first_close_fails``: only the first
    browser's close raises (the next route's browser closes normally)."""
    real_close = fp._FakeBrowser.close
    calls = []

    def close(browser):
        calls.append(browser)
        real_close(browser)
        if first_close_fails and len(calls) == 1:
            raise Injected("browser close failed")

    with mock.patch.object(rm, "sync_playwright", pw), \
            mock.patch("playwright_stealth.Stealth", stealth or mock.MagicMock()), \
            mock.patch.object(fp._FakeBrowser, "close", close):
        yield


class RightmoveCleanupTests(_Base):
    def scrape(self, pw, valuation, **kw):
        """scrape_sync with ``_valuation_flow`` replaced by ``valuation``."""
        s = self.scraper(**kw)
        with _browser(pw), mock.patch.object(type(s), "_valuation_flow", valuation):
            return s.scrape_sync(ADDRESS, POSTCODE)

    @staticmethod
    def found(self_, page, address, postcode, result, proxy, wait_for_login=False):
        result.estimate, result.matched_address = "£250,000", address

    def test_a_failure_at_each_start_step_closes_everything(self):
        for step in ("start", "launch", "new_context", "new_page"):
            with self.subTest(step=step):
                pw = FakePlaywright(fail_at=step)
                res = self.scrape(pw, self.found)
                self.assertEqual(res.error, f"{step} failed")          # as before
                self.assertEqual(pw.open_objects(), [])
                if step != "start":
                    self.assertEqual(pw.closes()[-1], "playwright")

    def test_a_stealth_failure_closes_the_browser(self):
        pw = FakePlaywright()
        stealth = mock.MagicMock()
        stealth.return_value.apply_stealth_sync.side_effect = Injected("stealth failed")
        s = self.scraper()
        with _browser(pw, stealth=stealth), self.assertRaises(Injected):
            s._run_in_browser(None, lambda page, proxy: None)
        self.assertEqual(pw.closes(), ["browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])

    def test_a_successful_run_closes_everything(self):
        pw = FakePlaywright()
        res = self.scrape(pw, self.found)
        self.assertEqual((res.error, res.estimate), (None, "£250,000"))
        self.assertEqual(pw.closes(), ["browser", "playwright"])
        self.assertEqual(pw.open_objects(), [])

    def test_each_flow_error_gives_the_same_result_as_before(self):
        def raises(exc):
            def flow(*a, **k):
                raise exc
            return flow

        not_found = rm.AddressNotFoundError("not in the list", candidates=["1 A Road", "2 A Road"])
        cases = [
            (rm.RightmoveBlockedError("HTTP 403"),
             "Rightmove blocked or unreachable on every route tried. Last error: HTTP 403", []),
            (not_found, "not in the list", ["1 A Road", "2 A Road"]),
            (rm.LoginRequiredError("sign in please"), "sign in please", []),
            (RuntimeError("parser broke"), "parser broke", []),
        ]
        for exc, error, candidates in cases:
            with self.subTest(exc=type(exc).__name__):
                pw = FakePlaywright()
                res = self.scrape(pw, raises(exc))
                self.assertEqual((res.error, res.candidates), (error, candidates))
                self.assertEqual(pw.open_objects(), [])

    def test_a_close_error_after_an_earlier_error_keeps_that_error(self):
        not_found = rm.AddressNotFoundError("not in the list", candidates=["1 A Road"])

        def flow(*a, **k):
            raise not_found

        pw = FakePlaywright(fail_close={"browser"})
        res = self.scrape(pw, flow)
        # Before: the close error replaced it (error "browser close failed", no candidates).
        self.assertEqual((res.error, res.candidates), ("not in the list", ["1 A Road"]))
        self.assertIn("playwright", pw.closes())
        self.assertTrue(any("Error closing the browser after an earlier error" in m
                            for m in self.logs.messages), self.logs.messages)

    def test_a_close_error_on_a_blocked_route_still_tries_the_next_route(self):
        calls = []

        def flow(self_, page, address, postcode, result, proxy, wait_for_login=False):
            calls.append(proxy["label"] if proxy else "direct")
            if len(calls) == 1:
                raise rm.RightmoveBlockedError("HTTP 429")
            result.estimate, result.proxy_used = "£250,000", calls[-1]

        s = self.scraper(allow_direct_fallback=False)
        s.proxies = list(PROXIES)
        pw = FakePlaywright()
        with _browser(pw, first_close_fails=True), \
                mock.patch.object(type(s), "_valuation_flow", flow):
            res = s.scrape_sync(ADDRESS, POSTCODE)
        self.assertEqual(len(calls), 2, calls)                 # the retry went on
        self.assertEqual((res.error, res.estimate), (None, "£250,000"))
        self.assertEqual(pw.open_objects(), [])

    def test_a_close_error_after_a_success_is_raised_as_before(self):
        pw = FakePlaywright(fail_close={"browser"})
        res = self.scrape(pw, self.found)
        self.assertEqual(res.error, "browser close failed")
        s = self.scraper()
        with _browser(FakePlaywright(fail_close={"browser"})), \
                self.assertRaisesRegex(Injected, "browser close failed"):
            s._run_in_browser(None, lambda page, proxy: "done")

    def test_the_sign_in_run_keeps_its_behaviour(self):
        """The sign-in run is called from inside scrape_sync's `except
        LoginRequiredError`. A close error after its success is still raised
        (and reported as before); a close error after the headless run's
        LoginRequiredError no longer hides it, so the sign-in run happens."""
        def valuation(self_, page, address, postcode, result, proxy, wait_for_login=False):
            if not wait_for_login:
                raise rm.LoginRequiredError("sign in please")
            result.estimate = "£250,000"

        def run(pw):
            s = self.scraper(interactive_login=True)
            with _browser(pw), mock.patch.object(type(s), "_valuation_flow", valuation), \
                    mock.patch.object(type(s), "assisted_login", lambda self_, page, t: True):
                return s.scrape_sync(ADDRESS, POSTCODE)

        pw = FakePlaywright()
        res = run(pw)
        self.assertEqual((res.error, res.estimate), (None, "£250,000"))
        self.assertEqual(pw.closes(), ["browser", "playwright"] * 2)
        pw = FakePlaywright(fail_close={"browser"})
        res = run(pw)
        self.assertEqual(res.error, "Sign-in window failed: browser close failed")
        self.assertEqual(pw.open_objects(), [])

    def test_an_interrupt_still_closes_the_browser(self):
        def flow(*a, **k):
            raise KeyboardInterrupt

        pw = FakePlaywright()
        s = self.scraper()
        with _browser(pw), self.assertRaises(KeyboardInterrupt):
            s._run_in_browser(None, flow)
        self.assertEqual(pw.closes(), ["browser", "playwright"])

    def test_fifty_failures_then_a_success_on_one_thread(self):
        steps = ["start", "launch", "new_context", "new_page"]
        fakes, threads = [], set()

        def job(step):
            threads.add(threading.get_ident())
            pw = FakePlaywright(fail_at=step)
            fakes.append(pw)
            return self.scrape(pw, self.found).error

        with ThreadPoolExecutor(max_workers=1) as pool:
            errors = [pool.submit(job, steps[i % 4]).result() for i in range(50)]
            last = pool.submit(job, None).result()
        self.assertEqual(errors, [f"{steps[i % 4]} failed" for i in range(50)])
        self.assertIsNone(last)
        self.assertEqual(len(threads), 1)
        self.assertEqual(sum(len(pw.open_objects()) for pw in fakes), 0)

    @unittest.skipUnless(CHROMIUM, "Playwright Chromium not installed")
    def test_real_chromium_thread_starts_again_after_a_failed_job(self):
        """Real local headless Chromium; ``new_context`` fails before any page
        exists, so nothing is fetched."""
        from playwright.sync_api._generated import Browser
        outcome = {}

        def body():
            try:
                with mock.patch.object(Browser, "new_context", side_effect=RuntimeError("injected")):
                    res = self.scraper().scrape_sync(ADDRESS, POSTCODE)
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
        self.assertEqual(outcome.get("page"), "about:blank")


# ── 2. session file ──────────────────────────────────────────────────────────
class _PlaywrightLikeContext:
    """``storage_state`` exactly as Playwright 1.44 implements it
    (``playwright/_impl/_browser_context.py``): with ``path`` it writes
    ``json.dumps(result)`` with a plain ``open(path, "w")``."""

    def __init__(self, state):
        self.state = state

    def storage_state(self, path=None):
        result = json.loads(json.dumps(self.state))
        if path:
            with open(path, "w") as fh:
                fh.write(json.dumps(result))
        return result


def _state(i=0, pad=0):
    return {"cookies": [{"name": "rmsession", "value": f"v{i}-é", "domain": ".rightmove.co.uk",
                         "path": "/", "expires": -1, "httpOnly": True, "secure": True,
                         "sameSite": "Lax"}],
            "origins": [{"origin": "https://www.rightmove.co.uk",
                         "localStorage": [{"name": "k", "value": "x" * pad}]}]}


def _page(state):
    return mock.MagicMock(context=_PlaywrightLikeContext(state))


class RightmoveSessionTests(_Base):
    def playwright_bytes(self, state):
        other = self.tmp / "playwright_wrote.json"
        _PlaywrightLikeContext(state).storage_state(path=str(other))
        return other.read_bytes()

    def run_valuation(self, page):
        s = self.scraper()
        with mock.patch.object(type(s), "_lookup_postcode", lambda self_, pg, pc: [("u", ADDRESS)]), \
                mock.patch.object(type(s), "_open_details", lambda self_, pg, url: None), \
                mock.patch.object(type(s), "_reveal_estimate", lambda self_, pg, **k: "body"), \
                mock.patch.object(rm, "parse_estimate", lambda body: {"estimate": "£250,000"}), \
                mock.patch.object(rm, "parse_sale_history", lambda body: []), \
                mock.patch.object(rm, "match_address", lambda a, opts: 0):
            page.evaluate.return_value = 0
            result = rm.RightmoveResult(query_address=ADDRESS, postcode=POSTCODE)
            s._valuation_flow(page, ADDRESS, POSTCODE, result, None)
        return result

    def leftovers(self):
        return [p.name for p in self.tmp.iterdir() if p.name.endswith(".tmp")]

    def test_save_session_writes_the_same_bytes_as_before(self):
        state = _state()
        self.scraper().save_session(_page(state))
        self.assertEqual(self.session.read_bytes(), self.playwright_bytes(state))
        self.assertEqual(self.leftovers(), [])

    def test_the_valuation_refresh_writes_the_same_bytes_as_before(self):
        state = _state(1)
        result = self.run_valuation(_page(state))
        self.assertEqual(result.estimate, "£250,000")
        self.assertEqual(self.session.read_bytes(), self.playwright_bytes(state))
        self.assertEqual(self.leftovers(), [])

    def test_a_failed_refresh_keeps_the_previous_session_and_warns_as_before(self):
        self.scraper().save_session(_page(_state(0)))
        before = self.session.read_bytes()
        with mock.patch.object(atomic, "_replace", side_effect=OSError("disk full")):
            result = self.run_valuation(_page(_state(1)))
        self.assertEqual(result.estimate, "£250,000")
        self.assertEqual(self.session.read_bytes(), before)
        self.assertEqual(self.leftovers(), [])
        self.assertIn("Rightmove: could not refresh saved session: disk full", self.logs.messages)

    def test_a_failed_save_session_raises_as_before(self):
        with mock.patch.object(atomic, "_replace", side_effect=OSError("disk full")), \
                self.assertRaisesRegex(OSError, "disk full"):
            self.scraper().save_session(_page(_state()))
        self.assertFalse(self.session.exists())
        self.assertEqual(self.leftovers(), [])

    def test_a_storage_state_failure_behaves_as_before_at_both_sites(self):
        # Injected where the old and new code both fail: Playwright's call.
        self.scraper().save_session(_page(_state(0)))
        before = self.session.read_bytes()
        page = mock.MagicMock()
        page.context.storage_state.side_effect = OSError("context closed")
        result = self.run_valuation(page)                     # warned, not raised
        self.assertEqual(result.estimate, "£250,000")
        self.assertIn("Rightmove: could not refresh saved session: context closed", self.logs.messages)
        with self.assertRaisesRegex(OSError, "context closed"):  # raised
            self.scraper().save_session(page)
        self.assertEqual(self.session.read_bytes(), before)

    def test_a_reader_never_sees_a_partial_session_while_jobs_write(self):
        states = [_state(i, pad=40000 + 997 * i) for i in range(8)]
        s = self.scraper()
        s.save_session(_page(states[0]))
        stop, bad = threading.Event(), []

        def reader():
            while not stop.is_set():
                try:
                    got = json.loads(self.session.read_text(encoding="utf-8"))
                except PermissionError:
                    continue                      # Windows: mid-replace
                except ValueError:
                    bad.append("partial")
                    continue
                if got not in states:
                    bad.append("unknown")

        r = threading.Thread(target=reader)
        r.start()
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda st: [s.save_session(_page(st)) for _ in range(25)], states))
        stop.set()
        r.join()
        self.assertEqual(bad, [])
        self.assertIn(json.loads(self.session.read_text(encoding="utf-8")), states)
        self.assertEqual(self.leftovers(), [])


# ── 3 and 4. names ───────────────────────────────────────────────────────────
class _DebugPage:
    def __init__(self, i):
        self.i = i

    def content(self):
        return f"<html>{self.i}</html>"

    def inner_text(self, selector):
        return f"text {self.i}"

    def screenshot(self, path=None, full_page=False):
        data = f"png {self.i}".encode()
        if path:
            Path(path).write_bytes(data)
        return data


class RightmoveNamingTests(_Base):
    def test_screenshots_in_one_second_differ(self):
        names = []

        def upload(data, name):
            names.append(name)
            return f"https://s3.example.invalid/{name}"

        s = self.scraper(take_screenshot=True)
        with frozen_clock(rm), mock.patch("app.core.s3.upload_screenshot_to_s3_sync", upload):
            urls = [s._screenshot(_DebugPage(i), POSTCODE) for i in range(2)]
        for n in names:
            self.assertRegex(n, rf"^rightmove_TS160RA_{LOCAL_STAMP}_[0-9a-f]{{8}}\.png$")
        self.assertEqual(len(set(names)), 2)
        self.assertNotEqual(urls[0], urls[1])

    def test_a_screenshot_failure_is_still_non_fatal(self):
        def upload(data, name):
            raise RuntimeError("s3 down")

        with mock.patch("app.core.s3.upload_screenshot_to_s3_sync", upload):
            self.assertIsNone(self.scraper()._screenshot(_DebugPage(0), POSTCODE))
        self.assertIn("Rightmove screenshot failed (non-fatal): s3 down", self.logs.messages)

    def test_debug_saves_in_one_second_never_mix(self):
        for label in (POSTCODE, "login_wall", "auto_login_failed"):
            with self.subTest(label=label):
                shutil.rmtree(self.debug, ignore_errors=True)
                s = self.scraper()
                with frozen_clock(rm):
                    paths = [s._save_debug(_DebugPage(i), label) for i in range(3)]
                stem_re = rf"^{re.escape(label.replace(' ', ''))}_{LOCAL_STAMP}_[0-9a-f]{{8}}$"
                stems = sorted({p.stem for p in self.debug.iterdir()})
                self.assertEqual(len(stems), 3)
                for i, path in enumerate(paths):
                    html = Path(path)
                    self.assertEqual(html.suffix, ".html")
                    self.assertRegex(html.stem, stem_re)
                    self.assertEqual(html.read_text(encoding="utf-8"), f"<html>{i}</html>")
                    self.assertEqual(html.with_suffix(".txt").read_text(encoding="utf-8"), f"text {i}")
                    self.assertEqual(html.with_suffix(".png").read_bytes(), f"png {i}".encode())

    def test_existing_debug_files_are_left_alone(self):
        self.debug.mkdir(parents=True)
        old = self.debug / "TS160RA_20261201_160810.html"
        old.write_text("old", encoding="utf-8")
        self.scraper()._save_debug(_DebugPage(0), POSTCODE)
        self.assertEqual(old.read_text(encoding="utf-8"), "old")
        self.assertEqual(len(list(self.debug.iterdir())), 4)

    def test_a_debug_failure_is_still_best_effort(self):
        class Broken(_DebugPage):
            def content(self):
                raise RuntimeError("page gone")

        self.assertIsNone(self.scraper()._save_debug(Broken(0), POSTCODE))
        self.assertIn("Rightmove debug save failed: page gone", self.logs.messages)


if __name__ == "__main__":
    unittest.main()
