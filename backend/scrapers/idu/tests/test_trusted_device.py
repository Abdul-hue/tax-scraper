"""IDU_TRUST_DEVICE (2026-12-29). Real headless browser on local pages: no
network, no mailbox, no TraceSmart. The fake site trusts a browser by cookie,
as IDU is expected to; the real cookie has not been seen.

Run from backend/:
    pytest scrapers/idu/tests/test_trusted_device.py -v
"""
from __future__ import annotations

import contextlib
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scrapers.idu import otp_email, otp_guard, trusted_device  # noqa: E402
from scrapers.idu import scraper as scraper_mod  # noqa: E402

HOST = "https://sso.tracesmart.co.uk"
PLAIN = '<label><input type="checkbox" name="trust" value="1"> Trust this device (30 days)</label>'
STYLED = ('<input type="checkbox" name="trust" value="1" id="t" style="display:none">'
          '<label for="t"><span>Trust this device (30 days)</span></label>')
DASHBOARD = '<a id="hd-logout-button">Log out</a>'


def _form(action, body):
    return f'<form action="{action}">{body}</form>'


class TrustedDeviceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch(headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.session = self.dir / "idu_session.json"
        self.trust = self.dir / trusted_device.FILE_NAME
        for patch in (mock.patch.object(otp_guard, "_OTP_STATE_PATH", self.dir / "otp.json"),
                      mock.patch.object(otp_guard, "otp_send_allowed", return_value=True),
                      mock.patch.object(otp_guard, "idu_login_lock", return_value=contextlib.nullcontext()),
                      mock.patch.object(scraper_mod.session_mod, "is_session_valid", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)

    def login(self, on, box=PLAIN, broken=False):
        """One search's login in a new browser. Returns (codes read, error)."""
        context = self.browser.new_context()
        self.addCleanup(context.close)

        def answer(route):
            path, _, query = route.request.url.replace(HOST, "").partition("?")
            headers = {"content-type": "text/html"}
            trusted = "trusted=yes" in (route.request.all_headers().get("cookie") or "")
            if path == "/login/idu":
                body = _form("/signin", '<input id="username"><input id="password">'
                                        '<input type="submit" data-testid="sign-in">')
            elif path == "/signin" and not trusted:
                body = _form("/code", '<input type="submit" data-testid="otp-send">')
            elif path == "/code":
                body = _form("/home", '<input data-testid="otp-code">' + box
                             + '<input type="submit" data-testid="otp-submit">')
            else:
                body = "<h1>Notice</h1>" if broken else DASHBOARD
                if "trust=1" in query:
                    headers["set-cookie"] = "trusted=yes; Max-Age=2592000; Path=/; Secure"
            route.fulfill(headers=headers, body=body)
        context.route("**/*", answer)
        s = object.__new__(scraper_mod.IDUScraper)
        s.context, s.page, s.username, s.password = context, context.new_page(), "u", "p"
        s.session_file = str(self.session)
        # The dashboard check waits 20 s for a page that never comes.
        short = 1000 if broken else None
        error = None
        with mock.patch.dict("os.environ", {"IDU_TRUST_DEVICE": "true" if on else "false"}), \
                mock.patch.object(otp_email, "fetch_otp_from_email", return_value="482913") as codes:
            if short:
                s.page.set_default_timeout(short)
            try:
                s._ensure_logged_in()
            except Exception as exc:
                error = exc
        return codes.call_count, error

    def test_off_by_default_ticks_and_keeps_nothing(self):
        with mock.patch.dict("os.environ"):
            trusted_device.os.environ.pop("IDU_TRUST_DEVICE", None)
            self.assertFalse(trusted_device.enabled())
        self.assertEqual(self.login(False), (1, None))
        self.assertFalse(self.trust.exists())
        self.assertEqual(self.login(False), (1, None))      # a code every time, as before

    def test_on_the_second_login_needs_no_code(self):
        self.assertEqual(self.login(True), (1, None))
        self.assertTrue(self.trust.exists())
        self.assertEqual(self.login(True), (0, None))

    def test_a_styled_box_is_ticked_too(self):
        self.assertEqual(self.login(True, box=STYLED), (1, None))
        self.assertEqual(self.login(True, box=STYLED), (0, None))

    def test_no_box_on_the_page_still_logs_in(self):
        self.assertEqual(self.login(True, box=""), (1, None))
        self.assertFalse(self.trust.exists())

    def test_the_trust_outlives_a_failed_login(self):
        self.login(True)
        self.assertIsNotNone(self.login(True, broken=True)[1])
        self.assertFalse(self.session.exists())             # the session is gone, as before
        self.assertIsNone(otp_guard.login_blocked())        # no code was asked for: no pause
        self.assertEqual(self.login(True), (0, None))

    def test_switched_off_again_the_trust_is_removed(self):
        self.login(True)
        self.assertEqual(self.login(False), (1, None))
        self.assertFalse(self.trust.exists())
        self.assertEqual(self.login(False), (1, None))

    def test_a_damaged_file_never_stops_a_login(self):
        self.trust.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.login(True), (1, None))

    def test_only_lasting_idu_cookies_are_kept(self):
        month = time.time() + 30 * 86400
        context = mock.Mock()
        context.cookies.return_value = [
            {"name": "a", "domain": ".tracesmart.co.uk", "expires": month},
            {"name": "b", "domain": "sso.tracesmart.co.uk", "expires": -1},
            {"name": "c", "domain": "example.com", "expires": month}]
        trusted_device.save(context, self.session)
        self.assertEqual([c["name"] for c in json.loads(self.trust.read_text())], ["a"])


if __name__ == "__main__":
    unittest.main()
