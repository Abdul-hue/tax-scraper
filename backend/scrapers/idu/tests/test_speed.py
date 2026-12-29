"""Faster IDU searches: same answer, less waiting (2026-12-29).
Real headless browser on a fake site: no network, no TraceSmart.

Run from backend/:
    pytest scrapers/idu/tests/test_speed.py -v
"""
from __future__ import annotations

import contextvars
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scrapers.idu import same_person, scraper as scraper_mod, session, speed  # noqa: E402
from scrapers.idu.models import IDUConfig  # noqa: E402

PERSON = IDUConfig(forename="Ann", surname="O'Example", dd="01", mm="02", yyyy="1990", gender="Female",
                   house="1", street="Test Street", postcode="LS1 1AA")
PDF = b"%PDF-1.4 fake"
FIELDS = "forename middlename surname reference dd mm yyyy house street town postcode".split()
FORM = ("<body>" + "".join(f'<input id="{f}">' for f in FIELDS)
        + '<select id="gender"><option value="">Select<option>Male<option>Female</select>'
          '<button id="addchk" onclick="document.getElementById(\'addressmatch\').innerHTML='
          '\'<a href=#>1 TEST STREET, LEEDS</a>\'">Find</button><div id="addressmatch"></div>'
          '<button id="confirm-yes">Yes</button>'
          '<button id="inputbut" onclick="fetch(\'/pressed\').then(() => location = \'/?page=results&id=777\')">'
          'Search</button>'
          # Sent as the page closes, like a tracker's: Playwright never reports its end.
          '<script>addEventListener("pagehide", () => {'
          'fetch("/goodbye", {method: "POST", keepalive: true, body: "x"}); new Image().src = "/goodbye.png"; '
          'navigator.sendBeacon("/goodbye", "x"); })</script>')


def _section(name, text):
    # Opened like TraceSmart's: the arrow changes, the text comes from the server.
    return (f'<div id="res-{name}-profile-heading" class="res-profile-heading hide-show-trigger" '
            f'onclick="openIt(this, \'{name}\')">{name}<span class="icon-collapsed">+</span></div>'
            f'<div id="res-{name}-body" style="display:none" data-text="{text}"></div>')


RESULTS = ("<body><div id='result-summary-status'>PASS</div><div id='result-score'>8</div>"
           "<p>Ann O'Example</p><p>01/02/1990</p>"
           + "".join(_section(n, "No matches found") for n in ("ccj", "insolvency", "mortality", "sanction"))
           + '<a href="/report.pdf">Download PDF</a><div style="height:3000px"></div>'
           """<script>
           function openIt(h, name) {
               h.querySelector('.icon-collapsed').style.display = 'none';
               const b = document.getElementById('res-' + name + '-body');
               b.style.display = 'block';
               fetch('/slow').then(() => { b.innerHTML = '<div class=res-profile-row><span class=res-profile-item>'
                   + 'Result:</span><span class=res-profile-val-norm>' + b.dataset.text + '</span></div>'; });
           }
           </script>""")


class Site(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch(headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.context = self.browser.new_context()
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.page.set_default_timeout(5000)

    def env(self, **values):
        patch = mock.patch.dict(os.environ, values)
        patch.start()
        self.addCleanup(patch.stop)


class WholeSearchTests(Site):
    def search(self, on, logged_in=True, upload=lambda b, n, **k: n, steps=None, results=RESULTS, pdf=PDF):
        self.env(IDU_FAST_WAITS=on, IDU_SKIP_DASHBOARD=on, IDU_BACKGROUND_UPLOAD=on, IDU_FAST_STEPS=steps or on)
        context = self.browser.new_context()
        self.addCleanup(context.close)
        opened, pdfs = [], []
        self.pdfs = pdfs

        def answer(route):
            url = route.request.url
            if route.request.is_navigation_request():
                opened.append(url.split("tracesmart.co.uk")[1])
            if url.endswith("/slow"):
                time.sleep(0.15)
            if url.endswith(".pdf"):
                pdfs.append(url)
                return route.fulfill(content_type="application/pdf", body=pdf)
            body = ("ok" if "/slow" in url or "/pressed" in url else results if "page=results" in url
                    else "<input id=username>" if not logged_in
                    else FORM if "newSearch" in url else "<a id=hd-logout-button>Log out</a>")
            route.fulfill(content_type="text/html", body=body)
        context.route("**/*", answer)
        s = object.__new__(scraper_mod.IDUScraper)
        s.context, s.page, s.retry_limit, s.session_file = context, context.new_page(), 1, "none"
        s.page.set_default_timeout(5000)
        # The usual way of getting the PDF; `self.usual` counts its use.
        self.usual = []
        s._fetch_pdf_url = lambda url: self.usual.append(url) or (PDF if url.endswith("/report.pdf") else None)
        s._click_for_pdf = lambda selector, wait_s: self.usual.append(selector) or PDF
        s._refuse_if_login_blocked = mock.Mock(side_effect=RuntimeError("login needed"))
        with mock.patch.object(scraper_mod, "upload_screenshot_to_s3_sync", side_effect=upload), \
                mock.patch.object(session, "load_session", return_value=True), \
                mock.patch("scrapers.idu.session_keeper.touch_activity"):
            started = time.monotonic()
            out = s.search(PERSON)
        return out, opened, time.monotonic() - started

    def test_same_result_as_before_in_less_time(self):
        old, old_pages, old_s = self.search("0")
        with self.assertLogs("scrapers.idu", "INFO") as logs:
            new, new_pages, new_s = self.search("1")
        for out in (old, new):
            self.assertIsNone(out.error)
            self.assertEqual((out.verdict, out.search_id, out.pdf_url), ("PASS", "777", "IDU-777.pdf"))
            self.assertTrue(out.screenshot_url)
            for part in (out.ccj, out.insolvency, out.mortality):
                self.assertEqual(part, {"Result": "No matches found"})
        volatile = ("scraped_at", "screenshot_url")
        self.assertEqual({k: v for k, v in old.to_dict().items() if k not in volatile},
                         {k: v for k, v in new.to_dict().items() if k not in volatile})
        form = "/?page=newSearch&searchtype=1"
        self.assertEqual(old_pages[:2], ["/", form])
        self.assertEqual(new_pages[0], form)
        self.assertEqual((new_pages.count(form), new_pages.count("/")), (1, 0))
        self.assertLess(new_s, old_s - 3, f"old {old_s:.1f}s new {new_s:.1f}s")
        print(f"fake site: old {old_s:.1f}s, new {new_s:.1f}s")
        text = "\n".join(logs.output)
        self.assertIn("IDU step times (ms): login_check=", text)
        # Only the last 500 ms wait may run out: a still page needs 400 of them.
        self.assertNotRegex(text, r"not still within (2000|1000|[2-9]\d{3}) ms")
        self.assertIn("name on page=yes, date of birth on page=yes", text)
        self.assertNotIn("Example", text)

    def everything(self, out):
        self.assertIsNone(out.error)
        self.assertEqual((out.verdict, out.pdf_url), ("PASS", "IDU-777.pdf"))
        for part in (out.ccj, out.insolvency, out.mortality):
            self.assertEqual(part, {"Result": "No matches found"})

    def test_the_pdf_is_fetched_once_while_the_sections_open(self):
        with self.assertLogs("scrapers.idu", "INFO") as logs:
            out, _, _ = self.search("1")
        self.everything(out)
        self.assertEqual((len(self.pdfs), self.usual), (1, []))
        self.assertIn("opened 4 section(s) together", "\n".join(logs.output))

    def test_steps_off_is_the_version_before(self):
        out, _, _ = self.search("1", steps="0")
        self.everything(out)
        self.assertEqual((self.pdfs, len(self.usual)), ([], 1))

    def test_what_cannot_be_fetched_early_is_got_the_usual_way(self):
        link = '<a href="/report.pdf">Download PDF</a>'
        for name, change, pdf in (
                ("a button", {link: "<button>Save PDF</button>"}, PDF),
                ("another site", {link: link.replace("/report", "https://other.invalid/report")}, PDF),
                ("not a PDF", {}, b"<p>Please wait")):
            with self.subTest(name):
                page = RESULTS
                for old, new in change.items():
                    page = page.replace(old, new)
                out, _, _ = self.search("1", results=page, pdf=pdf)
                self.everything(out)
                self.assertEqual(len(self.usual), 1)

    def test_what_loads_only_when_scrolled_to_is_still_read(self):
        late = """<div style="height:3000px"></div><div id="res-goneaway-body" style="height:20px"></div>
            <div style="height:3000px"></div><script>
            new IntersectionObserver((seen, watcher) => {
                if (!seen[0].isIntersecting) return;
                watcher.disconnect();
                fetch('/slow').then(() => { seen[0].target.innerHTML = '<div class=res-profile-row>'
                    + '<span class=res-profile-item>Smartdepart:</span>'
                    + '<span class=res-profile-val-norm>No matches found</span></div>'; });
            }).observe(document.getElementById('res-goneaway-body'));</script>"""
        out, _, _ = self.search("1", results=RESULTS.replace('<div style="height:3000px"></div>', late))
        self.everything(out)
        self.assertEqual(out.gone_away, {"Smartdepart": "No matches found"})

    def test_a_section_that_ignores_the_joint_click_is_clicked_alone(self):
        out, _, _ = self.search("1", results=RESULTS.replace(
            'onclick="openIt(this, \'ccj\')"', 'onclick="event.isTrusted && openIt(this, \'ccj\')"'))
        self.everything(out)

    def test_one_failed_upload_does_not_lose_the_other(self):
        def upload(body, name, **kw):
            if name.endswith(".png"):
                raise RuntimeError("S3 upload failed.")
            return name
        out, _, _ = self.search("1", upload=upload)
        self.assertEqual((out.error, out.verdict, out.screenshot_url, out.pdf_url),
                         (None, "PASS", None, "IDU-777.pdf"))

    def test_an_expired_login_logs_in_at_once(self):
        out, opened, _ = self.search("1", logged_in=False)
        self.assertEqual(out.error, "login needed")
        # The login page was shown: the dashboard is not tried as well.
        self.assertEqual(opened, ["/?page=newSearch&searchtype=1"])


class SettlerTests(Site):
    def test_what_the_saved_login_check_answers(self):
        for body, wanted in ((FORM, True), ("<input id=username>", False), ("<p>error", None)):
            with self.subTest(wanted=wanted):
                self.page.unroute_all()
                self.page.route("**/*", lambda route: route.fulfill(content_type="text/html", body=body))
                real = self.page.wait_for_selector
                with mock.patch.object(self.page, "wait_for_selector", lambda s, timeout: real(s, timeout=1000)):
                    self.assertIs(session.opens_search_form(self.page), wanted)

    def waited(self, html, most, **kw):
        self.page.set_content(html)
        settler = speed.Settler(self.page)
        started = time.monotonic()
        settler.wait(most, **kw)
        return time.monotonic() - started

    def test_a_still_page_is_not_waited_for_in_full(self):
        self.assertLess(self.waited("<p>done", 3000), 1.5)

    def test_when_unsure_the_old_wait_is_kept(self):
        for name, html, kw in (
                ("changing", "<p id=p><script>setInterval(() => p.textContent = Date.now(), 50)</script>", {}),
                ("part missing", "<p>done", {"needs": "#res-sanction-body"}),
                ("section closed", "<div class='res-profile-heading hide-show-trigger'>"
                                   "<span class=icon-collapsed>+</span></div>", {"sections_open": True})):
            with self.subTest(name):
                self.assertGreaterEqual(self.waited(html, 1200, **kw), 1.15)

    def test_an_open_request_is_waited_for(self):
        held = []
        self.page.route("**/held", lambda route: held.append(route))
        self.page.route("**/start", lambda route: route.fulfill(content_type="text/html", body="<p>x"))
        self.page.goto("http://fake.invalid/start")
        settler = speed.Settler(self.page)
        self.page.evaluate("() => { fetch('/held').catch(() => {}); }")
        started = time.monotonic()
        settler.wait(1200)
        self.assertGreaterEqual(time.monotonic() - started, 1.15)
        held[0].abort()

    def test_a_page_that_cannot_be_read_gets_the_old_wait(self):
        page = mock.Mock()
        page.evaluate.side_effect = RuntimeError("navigating")
        speed.Settler(page).wait(2000)
        self.assertGreater(page.wait_for_timeout.call_args.args[0], 1900)

    def test_a_failed_set_up_uses_the_old_wait(self):
        page = mock.Mock()
        page.on.side_effect = RuntimeError("closed")
        speed.Settler(page).wait(2000)
        page.wait_for_timeout.assert_called_once_with(2000)

    def test_switched_off(self):
        self.env(IDU_FAST_WAITS="0")
        page = mock.Mock()
        speed.Settler(page).wait(2000)
        page.wait_for_timeout.assert_called_once_with(2000)
        page.on.assert_not_called()


class RestoreTests(Site):
    def test_the_saved_login_is_restored_without_asking_the_site(self):
        state = {"cookies": [{"name": "sid", "value": "1", "domain": "idu.invalid", "path": "/"}],
                 "origins": [{"origin": "http://idu.invalid", "localStorage": [{"name": "k", "value": "v'1"}]}]}
        for on, asked in (("1", 0), ("0", 1)):
            with self.subTest(on=on), tempfile.TemporaryDirectory() as tmp:
                self.env(IDU_FAST_STEPS=on)
                context, requests = self.browser.new_context(), []
                self.addCleanup(context.close)
                context.route("**/*", lambda route: requests.append(1) or route.fulfill(
                    content_type="text/html", body="<p>site"))
                path = Path(tmp) / "s.json"
                path.write_text(json.dumps(state), encoding="utf-8")
                self.assertTrue(session.load_session(context, path))
                self.assertEqual(len(requests), asked)
                page = context.new_page()
                page.goto("http://idu.invalid/")
                self.assertEqual(page.evaluate("[localStorage.getItem('k'), document.cookie, document.body.innerText]"),
                                 ["v'1", "sid=1", "site"])


class UploadTests(unittest.TestCase):
    def test_it_runs_meanwhile_and_gives_its_answer(self):
        go = threading.Event()
        link = speed.start_upload(lambda: go.wait(5) and "s3://x")
        go.set()                    # reached only because the upload did not hold us up
        self.assertEqual(link(), "s3://x")

    def test_its_error_comes_when_asked_for(self):
        link = speed.start_upload(mock.Mock(side_effect=RuntimeError("S3 upload failed.")))
        with self.assertRaisesRegex(RuntimeError, "S3 upload failed"):
            link()

    def test_the_request_id_follows(self):
        var = contextvars.ContextVar("rid", default="none")
        var.set("abc")
        self.assertEqual(speed.start_upload(var.get)(), "abc")

    def test_off_or_without_a_thread_it_runs_in_turn(self):
        upload = mock.Mock(return_value="s3://x")
        with mock.patch.dict(os.environ, IDU_BACKGROUND_UPLOAD="0"):
            link = speed.start_upload(upload)
        upload.assert_not_called()
        self.assertEqual(link(), "s3://x")
        with mock.patch.object(speed.ThreadPoolExecutor, "submit", side_effect=RuntimeError("no thread")):
            self.assertEqual(speed.start_upload(upload)(), "s3://x")
        self.assertEqual(upload.call_count, 2)


class PersonCheckTests(unittest.TestCase):
    def line(self, html, config=PERSON, **kw):
        with self.assertLogs("scrapers.idu.same_person", "INFO") as logs:
            same_person.check(BeautifulSoup(html, "lxml"), config, **kw)
        return logs.output[0]

    def test_yes_and_no(self):
        for dob in ("01/02/1990", "1-2-1990", "1 February 1990", "01 Feb 1990", "1990-02-01"):
            line = self.line(f"<b>ANN</b> Marie <b>O\u2019EXAMPLE</b> {dob}")
            self.assertTrue(line.startswith("INFO"), line)
            self.assertIn("name on page=yes, date of birth on page=yes", line)
        line = self.line("Annie Other 02/01/1990")
        self.assertTrue(line.startswith("WARNING"), line)
        self.assertIn("name on page=NO, date of birth on page=NO", line)
        self.assertNotIn("Other", line)

    def test_no_date_given_and_unreadable_pdf_are_unknown(self):
        line = self.line("Ann O'Example", IDUConfig(forename="Ann", surname="O'Example"), search_id="7", pdf=PDF)
        self.assertIn("date of birth on page=unknown, PDF has this search's number=unknown", line)
        self.assertTrue(line.startswith("INFO"), line)

    def test_pdf_number(self):
        for title, wanted in (("IDU-777", "yes"), ("IDU-778", "NO"), ("IDU-7770", "NO"), ("Report", "unknown")):
            for coded in (title.encode(), b"\xfe\xff" + title.encode("utf-16-be")):
                self.assertIn(f"number={wanted}", self.line(
                    "Ann O'Example 01/02/1990", search_id="777", pdf=PDF + b"/Title (" + coded + b")"))

    def test_it_never_raises_and_can_be_switched_off(self):
        same_person.check(None, PERSON)
        with mock.patch.dict(os.environ, IDU_PERSON_CHECK="0"), \
                self.assertNoLogs("scrapers.idu.same_person"):
            same_person.check(BeautifulSoup("x", "lxml"), PERSON)


if __name__ == "__main__":
    unittest.main()
