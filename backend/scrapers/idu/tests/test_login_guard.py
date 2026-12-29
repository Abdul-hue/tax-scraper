"""
The TraceSmart login guard (2026-11-13) — no browser, no network, no mailbox.

On 13 Nov the saved session expired overnight and the one-time code never
reached the inbox the scraper reads: every search logged in again and asked for
another code (101 in five hours) while holding the login lock, so every IDU
ran into nginx's 300s timeout. These pin the fix:

  * a login that asked for a code and failed pauses new logins
    (`otp_guard.login_blocked`), and a search then answers at once;
  * a failed or paused login is not retried within the search;
  * the code email is found read or unread, in the inbox or all-mail, and a
    forwarded email counts only when it is TraceSmart's;
  * the code itself never reaches the log.

Run from backend/:
    python -m unittest scrapers.idu.tests.test_login_guard -v
"""
from __future__ import annotations

import contextlib
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from scrapers.idu import otp_email, otp_guard                     # noqa: E402
from scrapers.idu import scraper as scraper_mod                    # noqa: E402
from scrapers.idu.models import IDUConfig                          # noqa: E402

CODE = "482913"


class _StateFile(unittest.TestCase):
    """Each test gets its own OTP / login state file."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(otp_guard, "_OTP_STATE_PATH",
                                    Path(self._dir.name) / "idu_otp_state.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._dir.cleanup)


# ── otp_guard: the pause itself ─────────────────────────────────────────────

class LoginPauseTests(_StateFile):

    def test_nothing_failed_nothing_paused(self):
        self.assertIsNone(otp_guard.login_blocked())

    def test_a_failed_login_pauses_new_ones_and_says_why(self):
        otp_guard.mark_login_failed("the one-time code email was not found")
        message = otp_guard.login_blocked()
        self.assertIn("TraceSmart login needs attention", message)
        self.assertIn("the one-time code email was not found", message)
        self.assertIn("15 more minutes", message)
        self.assertIn("let the CAT team know", message)

    def test_the_pause_ends_after_the_cooldown(self):
        otp_guard.mark_login_failed("x")
        state = otp_guard._read_state()
        state["login_failed_at"] = time.time() - otp_guard.LOGIN_FAILURE_COOLDOWN_SECONDS - 1
        otp_guard._write_state(state)
        self.assertIsNone(otp_guard.login_blocked())

    def test_a_good_login_clears_it_and_keeps_the_send_cooldown(self):
        otp_guard.mark_otp_sent()
        otp_guard.mark_login_failed("x")
        otp_guard.clear_login_failure()
        self.assertIsNone(otp_guard.login_blocked())
        self.assertLess(otp_guard.seconds_since_last_otp(), 60)


# ── IDUScraper._ensure_logged_in / search ───────────────────────────────────

def _bare_scraper():
    """An IDUScraper without a browser: `__init__` launches Playwright."""
    s = object.__new__(scraper_mod.IDUScraper)
    s.context = mock.Mock(pages=[])
    s.page = mock.Mock()
    s.page.is_closed.return_value = False
    s.session_file = "unused.json"
    s.retry_limit = 3
    return s


class EnsureLoggedInTests(_StateFile):

    def setUp(self):
        super().setUp()
        for target, value in ((scraper_mod.session_mod, "load_session"),):
            p = mock.patch.object(target, value, return_value=False)
            p.start()
            self.addCleanup(p.stop)
        self.saved = mock.patch.object(scraper_mod.session_mod, "save_session").start()
        self.addCleanup(mock.patch.stopall)
        lock = mock.patch.object(otp_guard, "idu_login_lock", return_value=contextlib.nullcontext())
        lock.start()

    def test_a_paused_login_answers_at_once_and_starts_nothing(self):
        otp_guard.mark_login_failed("the one-time code email was not found")
        s = _bare_scraper()
        s._full_login = mock.Mock()
        with self.assertRaises(otp_guard.LoginBlockedError) as caught:
            s._ensure_logged_in()
        self.assertIn("needs attention", str(caught.exception))
        s._full_login.assert_not_called()

    def test_a_missing_code_pauses_the_next_login(self):
        s = _bare_scraper()

        def no_code():
            s._code_requested = True
            raise otp_guard.LoginFailedError("the one-time code email was not found")
        s._full_login = mock.Mock(side_effect=no_code)
        with self.assertRaises(otp_guard.LoginFailedError):
            s._ensure_logged_in()
        self.assertIn("the one-time code email was not found", otp_guard.login_blocked())

        again = _bare_scraper()
        again._full_login = mock.Mock()
        with self.assertRaises(otp_guard.LoginBlockedError):
            again._ensure_logged_in()
        again._full_login.assert_not_called()

    def test_a_failure_before_any_code_was_asked_for_pauses_nothing(self):
        s = _bare_scraper()
        s._full_login = mock.Mock(side_effect=TimeoutError("login page did not load"))
        with self.assertRaises(TimeoutError):
            s._ensure_logged_in()
        self.assertIsNone(otp_guard.login_blocked())

    def test_any_failure_after_the_code_was_asked_for_pauses(self):
        s = _bare_scraper()

        def broke():
            s._code_requested = True
            raise TimeoutError("page closed")
        s._full_login = mock.Mock(side_effect=broke)
        with self.assertRaises(TimeoutError):
            s._ensure_logged_in()
        self.assertIn("after a one-time code was requested", otp_guard.login_blocked())

    def test_a_good_login_saves_the_session_and_clears_the_pause(self):
        otp_guard.mark_login_failed("x")
        state = otp_guard._read_state()
        state["login_failed_at"] = time.time() - otp_guard.LOGIN_FAILURE_COOLDOWN_SECONDS - 1
        otp_guard._write_state(state)
        s = _bare_scraper()
        s._full_login = mock.Mock()
        s._ensure_logged_in()
        self.saved.assert_called_once()
        self.assertNotIn("login_failed_at", otp_guard._read_state())


class RefusedCodeTests(EnsureLoggedInTests):
    """2026-12-29: one refused code is tried again once, then IDU pauses."""

    REFUSED = otp_guard.CodeRefusedError("IDU did not accept the one-time code")

    def _run(self, *outcomes):
        s = _bare_scraper()
        outcomes = iter(outcomes)

        def full_login(**_kwargs):
            s._code_requested = True
            outcome = next(outcomes)
            if outcome is not None:
                raise outcome
        s._full_login = mock.Mock(side_effect=full_login)
        return s

    def test_a_second_code_that_works_pauses_nothing(self):
        s = self._run(self.REFUSED, None)
        s._ensure_logged_in()
        self.assertEqual(s._full_login.call_count, 2)
        s.context.clear_cookies.assert_called_once()
        self.saved.assert_called_once()
        self.assertIsNone(otp_guard.login_blocked())

    def test_two_refusals_pause_and_there_is_no_third_try(self):
        s = self._run(self.REFUSED, self.REFUSED)
        with self.assertRaises(otp_guard.CodeRefusedError):
            s._ensure_logged_in()
        self.assertEqual(s._full_login.call_count, 2)
        self.assertIn("did not accept the one-time code", otp_guard.login_blocked())

    def test_another_failure_is_not_tried_again(self):
        s = self._run(otp_guard.LoginFailedError("email was not found"))
        with self.assertRaises(otp_guard.LoginFailedError):
            s._ensure_logged_in()
        self.assertEqual(s._full_login.call_count, 1)

    def test_a_slow_first_try_is_not_tried_again(self):
        s = self._run(self.REFUSED)
        with mock.patch.object(scraper_mod, "LOGIN_RETRY_MAX_FIRST_TRY_S", -1), \
                self.assertRaises(otp_guard.CodeRefusedError):
            s._ensure_logged_in()
        self.assertEqual(s._full_login.call_count, 1)
        self.assertIsNotNone(otp_guard.login_blocked())

    def test_the_search_itself_does_not_repeat_it(self):
        s = _bare_scraper()
        s._ensure_logged_in = mock.Mock(side_effect=self.REFUSED)
        with mock.patch.object(scraper_mod, "upload_screenshot_to_s3_sync", return_value="s3://x"):
            s.search(IDUConfig(forename="Emma", surname="Cooper"))
        self.assertEqual(s._ensure_logged_in.call_count, 1)


class SearchRetryTests(_StateFile):

    def setUp(self):
        super().setUp()
        mock.patch.object(scraper_mod, "upload_screenshot_to_s3_sync", return_value="s3://x").start()
        self.sleep = mock.patch.object(scraper_mod.time, "sleep").start()
        self.addCleanup(mock.patch.stopall)

    def _search(self, error):
        s = _bare_scraper()
        s._ensure_logged_in = mock.Mock(side_effect=error)
        result = s.search(IDUConfig(forename="Emma", surname="Cooper"))
        return s, result

    def test_a_failed_login_is_not_retried(self):
        s, result = self._search(otp_guard.LoginFailedError("the one-time code email was not found"))
        self.assertEqual(s._ensure_logged_in.call_count, 1)
        self.assertIn("one-time code email was not found", result.error)
        self.sleep.assert_not_called()

    def test_a_paused_login_is_not_retried_nor_screenshotted(self):
        s, result = self._search(otp_guard.LoginBlockedError("TraceSmart login needs attention: x"))
        self.assertEqual(s._ensure_logged_in.call_count, 1)
        self.assertIn("needs attention", result.error)
        s.page.screenshot.assert_not_called()

    def test_any_other_failure_before_search_is_still_retried(self):
        s, _result = self._search(RuntimeError("the form did not load"))
        self.assertEqual(s._ensure_logged_in.call_count, 3)


# ── otp_email: finding the code ─────────────────────────────────────────────

_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _internaldate(ts: float) -> bytes:
    t = time.gmtime(ts)
    return (f'{t.tm_mday:02d}-{_MONTHS[t.tm_mon - 1]}-{t.tm_year} '
            f'{t.tm_hour:02d}:{t.tm_min:02d}:{t.tm_sec:02d} +0000').encode()


class FakeIMAP:
    """Just enough of imaplib.IMAP4_SSL. `folders`: {name: [message dict]}."""

    def __init__(self, folders, special=None):
        self.folders = folders
        self.special = special or {}
        self.current = None
        self.stored = []

    def __call__(self, host, port, **kwargs):  # stands in for the class
        return self

    def login(self, user, password):
        return "OK", []

    def logout(self):
        return "BYE", []

    def list(self):
        rows = [b'(\\HasNoChildren) "/" "INBOX"']
        for name, flag in self.special.items():
            rows.append(f'(\\HasNoChildren {flag}) "/" "{name}"'.encode())
        return "OK", rows

    def select(self, name):
        self.current = name.strip('"')
        return ("OK", [b"1"]) if self.current in self.folders else ("NO", [b"no such folder"])

    def _messages(self):
        return self.folders[self.current]

    def search(self, charset, criteria):
        return "OK", [b" ".join(str(i + 1).encode() for i in range(len(self._messages())))]

    def fetch(self, message_set, parts):
        ids = message_set.split(b",") if isinstance(message_set, bytes) else [message_set]
        rows = []
        for raw_id in ids:
            m = self._messages()[int(raw_id) - 1]
            if "HEADER.FIELDS" in parts:
                flags = b"\\Seen" if m["read"] else b""
                head = (raw_id + b" (FLAGS (" + flags + b") INTERNALDATE \"" + _internaldate(m["at"])
                        + b"\" BODY[HEADER.FIELDS (FROM)] {40}")
                rows += [(head, f"From: {m['from']}\r\n\r\n".encode()), b")"]
            else:
                raw = (f"From: {m['from']}\r\nSubject: code\r\nContent-Type: text/plain\r\n\r\n"
                       f"{m['body']}\r\n").encode()
                rows += [(raw_id + b" (BODY[] {100}", raw), b")"]
        return "OK", rows

    def store(self, msg_id, op, flag):
        self.stored.append((self.current, msg_id, flag))
        return "OK", []


def _mail(sender, at, body, read=False):
    return {"from": sender, "at": at, "body": body, "read": read}


class OtpEmailTests(unittest.TestCase):

    def setUp(self):
        env = mock.patch.dict(os.environ, {"OTP_EMAIL_HOST": "imap.gmail.com",
                                            "OTP_EMAIL_USER": "codes@example.com",
                                            "OTP_EMAIL_PASS": "x", "OTP_EMAIL_FOLDERS": ""})
        env.start()
        self.addCleanup(env.stop)
        self.requested = time.time() - 5

    def fetch(self, fake):
        with mock.patch.object(otp_email.imaplib, "IMAP4_SSL", fake):
            with self.assertLogs(otp_email.logger, level="DEBUG") as logs:
                code = otp_email.fetch_otp_from_email(poll_interval=0.01, timeout=0.2,
                                                      since_timestamp=self.requested)
        return code, "\n".join(logs.output)

    def test_an_already_read_code_email_is_found(self):
        """13 Nov: `UNSEEN` alone missed every email someone had opened."""
        fake = FakeIMAP({"INBOX": [_mail("noreply@tracesmart.co.uk", self.requested + 3,
                                         f"Your one time password is {CODE}", read=True)]})
        code, log = self.fetch(fake)
        self.assertEqual(code, CODE)
        self.assertEqual(fake.stored, [("INBOX", b"1", "\\Seen")])
        self.assertNotIn(CODE, log)          # never the code itself in the log

    def test_a_code_moved_out_of_the_inbox_is_found_in_all_mail(self):
        fake = FakeIMAP({"INBOX": [], "[Gmail]/All Mail": [
            _mail("TraceSmart <noreply@tracesmart.co.uk>", self.requested + 3,
                  f"Your one time password is {CODE}")]},
            special={"[Gmail]/All Mail": "\\All", "[Gmail]/Spam": "\\Junk"})
        code, _log = self.fetch(fake)
        self.assertEqual(code, CODE)

    def test_an_earlier_logins_code_is_never_used(self):
        fake = FakeIMAP({"INBOX": [_mail("noreply@tracesmart.co.uk", self.requested - 130,
                                         f"Your one time password is {CODE}")]})
        code, log = self.fetch(fake)
        self.assertIsNone(code)
        self.assertIn("none received after this code was requested", log)

    def test_no_tracesmart_email_at_all_says_so(self):
        fake = FakeIMAP({"INBOX": [_mail("news@example.com", self.requested + 3, "Sale 123456")]})
        code, log = self.fetch(fake)
        self.assertIsNone(code)
        self.assertIn("no TraceSmart email at all", log)

    def test_a_forwarded_email_counts_only_when_it_is_tracesmarts(self):
        forwarder = otp_email._TRACESMART_SENDERS[-1]
        unrelated = FakeIMAP({"INBOX": [_mail(forwarder, self.requested + 3,
                                              "Meeting moved, ref 123456")]})
        self.assertIsNone(self.fetch(unrelated)[0])
        forwarded = FakeIMAP({"INBOX": [_mail(forwarder, self.requested + 3,
                                              f"FW: Tracesmart one time password: {CODE}")]})
        self.assertEqual(self.fetch(forwarded)[0], CODE)

    def test_the_newest_code_wins(self):
        fake = FakeIMAP({"INBOX": [
            _mail("noreply@tracesmart.co.uk", self.requested + 1, "Your one time password is 111111"),
            _mail("noreply@tracesmart.co.uk", self.requested + 4, f"Your one time password is {CODE}"),
        ]})
        self.assertEqual(self.fetch(fake)[0], CODE)


if __name__ == "__main__":
    unittest.main()
