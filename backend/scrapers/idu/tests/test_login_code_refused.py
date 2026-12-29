"""A one-time code TraceSmart does not accept (2026-12-29). Real headless
browser on local pages built from the selectors the login uses: no network,
no mailbox, no TraceSmart.

Run from backend/:
    pytest scrapers/idu/tests/test_login_code_refused.py -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scrapers.idu import otp_email, otp_guard  # noqa: E402
from scrapers.idu import scraper as scraper_mod  # noqa: E402

HOST = "https://sso.tracesmart.co.uk"
CODE = "482913"


def _form(action, body):
    return f'<form action="{action}" method="get">{body}</form>'


SIGN_IN = _form("/mfa/idu", '<input id="username"><input id="password">'
                            '<input type="submit" data-testid="sign-in">')
SEND = "<h1>Authentication required</h1>" + _form(
    "/mfa/confirm/idu", '<input type="submit" data-testid="otp-send" value="Send"><button>Cancel</button>')
UNKNOWN = "<h1>Notice for codes@example.com ref 12345678</h1>" + _form(
    "/clicked", '<input type="submit" value="Do it"><button>Cancel</button>')
DASHBOARD = '<a id="hd-logout-button">Log out</a>'


def _enter(action):
    return _form(action, '<input data-testid="otp-code">'
                         '<input type="submit" data-testid="otp-submit" value="Continue">')


class CodeRefusedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch(headless=True)
        cls.addClassCleanup(cls.browser.close)

    def login(self, after_code, pages):
        """Run the real `_full_login`; returns (error or None, paths visited, log)."""
        site = {"/login/idu": SIGN_IN, "/mfa/idu": SEND, "/mfa/confirm/idu": _enter(after_code), **pages}
        visited = []
        page = self.browser.new_page()
        self.addCleanup(page.close)

        def answer(route):
            path = route.request.url.replace(HOST, "").split("?")[0]
            visited.append(path)
            route.fulfill(content_type="text/html", body=site.get(path, ""))
        page.route("**/*", answer)
        s = object.__new__(scraper_mod.IDUScraper)
        s.page, s.username, s.password, s._code_requested = page, "u", "p", False
        wait = scraper_mod.IDUScraper._code_still_wanted
        error = None
        with mock.patch.object(otp_email, "fetch_otp_from_email", return_value=CODE), \
                mock.patch.object(otp_guard, "otp_send_allowed", return_value=True), \
                mock.patch.object(otp_guard, "mark_otp_sent") as sent, \
                mock.patch.object(s, "_code_still_wanted", lambda: wait(s, 1.0), create=True), \
                self.assertLogs(scraper_mod.logger, level="DEBUG") as logs:
            try:
                s._full_login()
            except otp_guard.LoginFailedError as exc:
                error = str(exc)
        self.assertEqual(sent.call_count, 1)
        return error, visited, "\n".join(logs.output)

    def test_a_good_code_logs_in(self):
        error, _visited, _log = self.login("/home", {"/home": DASHBOARD})
        self.assertIsNone(error)

    def test_sent_back_to_the_send_page_asks_for_no_second_code(self):
        error, visited, log = self.login("/mfa/idu", {})
        self.assertIn("did not accept the one-time code", error)
        self.assertEqual(visited.count("/mfa/confirm/idu"), 1)      # one code asked for, not two
        self.assertIn("Page says: Authentication required", log)
        self.assertNotIn(CODE, log)

    def test_the_retry_logs_in_with_a_new_code_and_never_the_refused_one(self):
        for second, works in (("731905", True), (CODE, False)):
            with self.subTest(second=second):
                context = self.browser.new_context()
                self.addCleanup(context.close)
                page, entered = context.new_page(), []

                def answer(route):
                    path, _, query = route.request.url.replace(HOST, "").partition("?")
                    if path == "/check":
                        entered.append(query)
                        body = DASHBOARD if len(entered) == 2 else SEND
                    else:
                        body = {"/login/idu": SIGN_IN, "/mfa/idu": SEND,
                                "/mfa/confirm/idu": _enter("/check").replace(
                                    'data-testid="otp-code"', 'data-testid="otp-code" name="c"')}.get(path, "")
                    route.fulfill(content_type="text/html", body=body)
                page.route("**/*", answer)
                s = object.__new__(scraper_mod.IDUScraper)
                s.page, s.context, s.username, s.password = page, context, "u", "p"
                s._code_requested = False
                wait = scraper_mod.IDUScraper._code_still_wanted
                with mock.patch.object(otp_email, "fetch_otp_from_email", side_effect=[CODE, second]), \
                        mock.patch.object(otp_guard, "otp_send_allowed", return_value=True), \
                        mock.patch.object(otp_guard, "mark_otp_sent") as sent, \
                        mock.patch.object(s, "_code_still_wanted", lambda: wait(s, 1.0), create=True):
                    if works:
                        s._login()
                        self.assertEqual(entered, [f"c={CODE}", f"c={second}"])
                    else:
                        with self.assertRaisesRegex(otp_guard.LoginFailedError, "no new one-time code"):
                            s._login()
                        self.assertEqual(entered, [f"c={CODE}"])
                self.assertEqual(sent.call_count, 2)

    def test_the_code_page_shown_again_is_a_refusal(self):
        error, visited, log = self.login("/mfa/confirm/idu", {
            "/mfa/confirm/idu": _enter("/mfa/confirm/idu") + '<p class="error">Incorrect code</p>'})
        self.assertIn("did not accept the one-time code", error)
        self.assertIn("Incorrect code", log)
        self.assertEqual(visited.count("/mfa/idu"), 1)

    def test_a_continue_page_is_still_passed(self):
        error, _visited, _log = self.login("/mfa/trust", {
            "/mfa/trust": _form("/home", "<button>Continue</button>"), "/home": DASHBOARD})
        self.assertIsNone(error)

    def test_nothing_is_clicked_on_an_unknown_page(self):
        error, visited, log = self.login("/mfa/new", {"/mfa/new": UNKNOWN})
        self.assertNotIn("/clicked", visited)
        self.assertIn("page says: Notice for <email> ref <number>", error)
        self.assertNotIn("codes@example.com", log + error)
        self.assertNotIn("12345678", log + error)


if __name__ == "__main__":
    unittest.main()
