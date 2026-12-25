"""
Stage 3 — IMAP network timeouts for the IDU one-time-code mailbox
(scrapers/idu/otp_email.py).

Before Stage 3 the IMAP connections had no socket timeout: a mail server that
stopped answering blocked `fetch_otp_from_email` forever, and with it the IDU
login (which holds the cross-process login lock, a browser and a thread). Now
every network operation waits at most OTP_IMAP_TIMEOUT seconds (default 30) and
never past the function's own 120 s budget (time.monotonic), and none starts
after that budget is spent.

No real mailbox, no network beyond 127.0.0.1: the IMAP servers here are mocks,
or a small scripted IMAP server on 127.0.0.1 that answers, or stalls at a chosen
step, so the real imaplib code paths run. Nothing logs the password or the code.

Run from backend/:
    python -m pytest tests/test_stage3_imap_timeout.py -v
    python -m unittest tests.test_stage3_imap_timeout -v
"""
from __future__ import annotations

import contextlib
import imaplib
import logging
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from scrapers.idu import otp_email, otp_guard                     # noqa: E402
from scrapers.idu import scraper as scraper_mod                    # noqa: E402

CODE = "482913"
PASSWORD = "stage3-sentinel-pw"           # never a real credential
USER = "codes@example.invalid"
SLACK = 0.6                               # scheduling slack for wall-clock bounds (s)
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _internaldate(ts: float) -> bytes:
    t = time.gmtime(ts)
    return (f'{t.tm_mday:02d}-{_MONTHS[t.tm_mon - 1]}-{t.tm_year} '
            f'{t.tm_hour:02d}:{t.tm_min:02d}:{t.tm_sec:02d} +0000').encode()


# ─────────────────────────────────────────────────────────────────────────────
# A scripted IMAP server on 127.0.0.1
# ─────────────────────────────────────────────────────────────────────────────

class LocalIMAPServer:
    """Answers the commands fetch_otp_from_email sends, or stalls (says nothing
    more, keeps the connection open) at `stall_on`:
      "GREETING" — accepts the TCP connection and never sends a greeting (and,
                   for an SSL client, never answers its TLS handshake);
      "STARTTLS" — says OK to STARTTLS, then never does the TLS handshake;
      or any command name ("LOGIN", "SELECT", "LOGOUT", ...).
    Records (time.monotonic(), event) for every connection, command and client
    close, so a test can see what the client did and when."""

    def __init__(self, stall_on: str | None = None, message: dict | None = None):
        self.stall_on = stall_on
        self.message = message
        self.events: list[tuple[float, str]] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._conns: list[socket.socket] = []
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(16)
        self.listener.settimeout(0.05)
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._accept_loop, daemon=True).start()

    def record(self, event: str) -> None:
        with self._lock:
            self.events.append((time.monotonic(), event))

    def names(self) -> list[str]:
        with self._lock:
            return [e for _t, e in self.events]

    def times(self, event: str) -> list[float]:
        with self._lock:
            return [t for t, e in self.events if e == event]

    def close(self) -> None:
        self._stop.set()
        with contextlib.suppress(OSError):
            self.listener.close()
        for c in list(self._conns):
            with contextlib.suppress(OSError):
                c.close()

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                conn, _ = self.listener.accept()
            except (socket.timeout, OSError):
                continue
            self._conns.append(conn)
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _hold(self, conn):
        """Stall: answer nothing; note when the client closes its end."""
        conn.settimeout(0.05)
        while not self._stop.is_set():
            try:
                data = conn.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            if not data:
                self.record("client_closed")
                return

    def _handle(self, conn):
        self.record("connect")
        try:
            if self.stall_on == "GREETING":
                return self._hold(conn)
            conn.sendall(b"* OK local test IMAP ready\r\n")
            f = conn.makefile("rb")
            while not self._stop.is_set():
                line = f.readline()
                if not line:
                    self.record("client_closed")
                    return
                parts = line.rstrip(b"\r\n").split(b" ", 2)
                tag, cmd = parts[0], (parts[1].decode().upper() if len(parts) > 1 else "")
                rest = parts[2] if len(parts) > 2 else b""
                self.record(cmd)
                if cmd == self.stall_on:
                    return self._hold(conn)
                conn.sendall(self._answer(tag, cmd, rest))
                if cmd == "STARTTLS" and self.stall_on == "STARTTLS_HANDSHAKE":
                    return self._hold(conn)
                if cmd == "LOGOUT":
                    conn.close()
                    return
        except OSError:
            return

    def _answer(self, tag: bytes, cmd: str, rest: bytes) -> bytes:
        ok = tag + b" OK done\r\n"
        m = self.message
        if cmd == "CAPABILITY":
            return b"* CAPABILITY IMAP4rev1 STARTTLS\r\n" + ok
        if cmd in ("LOGIN", "STARTTLS"):
            return ok
        if cmd == "LIST":
            return b'* LIST (\\HasNoChildren) "/" "INBOX"\r\n' + ok
        if cmd == "SELECT":
            return (b"* 1 EXISTS\r\n" if m else b"* 0 EXISTS\r\n") + tag + b" OK [READ-WRITE] done\r\n"
        if cmd == "SEARCH":
            return (b"* SEARCH 1\r\n" if m else b"* SEARCH\r\n") + ok
        if cmd == "FETCH" and b"HEADER.FIELDS" in rest:
            hdr = f"From: {m['from']}\r\n\r\n".encode()
            return (b'* 1 FETCH (FLAGS () INTERNALDATE "' + _internaldate(m["at"])
                    + b'" BODY[HEADER.FIELDS (FROM)] {' + str(len(hdr)).encode() + b"}\r\n"
                    + hdr + b")\r\n" + ok)
        if cmd == "FETCH":
            raw = (f"From: {m['from']}\r\nSubject: code\r\nContent-Type: text/plain\r\n\r\n"
                   f"{m['body']}\r\n").encode()
            return (b"* 1 FETCH (BODY[] {" + str(len(raw)).encode() + b"}\r\n" + raw + b")\r\n" + ok)
        if cmd == "STORE":
            return b"* 1 FETCH (FLAGS (\\Seen))\r\n" + ok
        if cmd == "LOGOUT":
            return b"* BYE logging out\r\n" + ok
        return tag + b" BAD unknown\r\n"


def _as_imap4_class(cls: mock.MagicMock) -> mock.MagicMock:
    """A stand-in for imaplib.IMAP4 must still carry imaplib's exception classes:
    fetch_otp_from_email's `except imaplib.IMAP4.error` looks them up on it."""
    cls.error = imaplib.IMAP4.error
    cls.abort = imaplib.IMAP4.abort
    cls.readonly = imaplib.IMAP4.readonly
    return cls


def _no_starttls(self, ssl_context=None):
    """STARTTLS stand-in for the plain-IMAP local runs (no certificate here):
    the rest of the exchange is the real imaplib over a real socket."""
    return "OK", [b"Begin TLS"]


class _Env(unittest.TestCase):
    """Mailbox settings pointing nowhere real; logs captured for leak checks."""

    def setUp(self):
        self.default_timeout_before = socket.getdefaulttimeout()
        self.env = {"OTP_EMAIL_HOST": "127.0.0.1", "OTP_EMAIL_PORT": "993",
                    "OTP_EMAIL_USER": USER, "OTP_EMAIL_PASS": PASSWORD,
                    "OTP_EMAIL_USE_SSL": "true", "OTP_EMAIL_FOLDERS": "",
                    "OTP_IMAP_TIMEOUT": "30"}
        p = mock.patch.dict(os.environ, self.env)
        p.start()
        self.addCleanup(p.stop)
        self.log_records: list[logging.LogRecord] = []
        handler = logging.Handler()
        handler.emit = self.log_records.append
        handler.setLevel(logging.DEBUG)
        otp_email.logger.addHandler(handler)
        old_level = otp_email.logger.level
        otp_email.logger.setLevel(logging.DEBUG)
        self.addCleanup(otp_email.logger.removeHandler, handler)
        self.addCleanup(otp_email.logger.setLevel, old_level)

    def tearDown(self):
        # 14. Nothing here may change the process-wide default socket timeout.
        self.assertEqual(socket.getdefaulttimeout(), self.default_timeout_before)
        self.assertIsNone(socket.getdefaulttimeout())
        text = "\n".join(r.getMessage() for r in self.log_records)
        self.assertNotIn(PASSWORD, text)        # never the password
        self.assertNotIn(CODE, text)            # never the code

    def set_env(self, **values):
        for k, v in values.items():
            os.environ[k] = v

    def log_text(self) -> str:
        return "\n".join(r.getMessage() for r in self.log_records)

    def fetch(self, budget: float, poll_interval: float = 0.05, since=None):
        start = time.monotonic()
        code = otp_email.fetch_otp_from_email(poll_interval=poll_interval, timeout=budget,
                                              since_timestamp=since)
        return code, start, time.monotonic() - start


# ─────────────────────────────────────────────────────────────────────────────
# 8. Configuration
# ─────────────────────────────────────────────────────────────────────────────

class ConfigTests(_Env):
    def _value(self, raw):
        if raw is None:
            os.environ.pop("OTP_IMAP_TIMEOUT", None)
        else:
            os.environ["OTP_IMAP_TIMEOUT"] = raw
        return otp_email._imap_timeout()

    def test_missing_or_empty_uses_30_quietly(self):
        for raw in (None, "", "   "):
            self.log_records.clear()
            self.assertEqual(self._value(raw), 30.0, repr(raw))
            self.assertEqual([r for r in self.log_records if r.levelno >= logging.WARNING], [])

    def test_invalid_zero_negative_and_non_finite_fall_back_with_a_warning(self):
        for raw in ("abc", "0", "0.0", "-5", "-0.1", "nan", "inf", "-inf", "1e999",
                    "stage3-not-a-number-sentinel"):
            self.log_records.clear()
            self.assertEqual(self._value(raw), 30.0, repr(raw))
            warnings = [r.getMessage() for r in self.log_records if r.levelno == logging.WARNING]
            self.assertEqual(len(warnings), 1, (raw, warnings))
            self.assertEqual(warnings[0],
                             "OTP_IMAP_TIMEOUT is not a positive number of seconds; using 30")
            self.assertNotIn("sentinel", warnings[0])     # the raw value is never logged

    def test_valid_values_are_used(self):
        self.assertEqual(self._value("45"), 45.0)
        self.assertEqual(self._value(" 12.5 "), 12.5)
        self.assertEqual(self._value("0.25"), 0.25)


# ─────────────────────────────────────────────────────────────────────────────
# 1, 2, 9. Constructors get the timeout, capped by the remaining budget
# ─────────────────────────────────────────────────────────────────────────────

class ConstructorTimeoutTests(_Env):
    def _fake_class(self):
        imap = mock.MagicMock(name="imap")
        cls = mock.MagicMock(name="IMAP class", return_value=imap)
        return cls, imap

    def test_ssl_constructor_gets_the_configured_timeout(self):
        self.set_env(OTP_IMAP_TIMEOUT="7")
        cls, imap = self._fake_class()
        with mock.patch.object(otp_email.imaplib, "IMAP4_SSL", cls), \
                mock.patch.object(otp_email, "_poll_once", return_value=CODE):
            code, _start, _elapsed = self.fetch(budget=120)
        self.assertEqual(code, CODE)
        args, kwargs = cls.call_args
        self.assertEqual(args, ("127.0.0.1", 993))
        self.assertEqual(kwargs, {"timeout": 7.0})
        imap.login.assert_called_once_with(USER, PASSWORD)
        imap.starttls.assert_not_called()
        imap.logout.assert_called_once()

    def test_plain_constructor_gets_the_timeout_and_still_starts_tls(self):
        self.set_env(OTP_IMAP_TIMEOUT="7", OTP_EMAIL_USE_SSL="false", OTP_EMAIL_PORT="143")
        cls, imap = self._fake_class()
        with mock.patch.object(otp_email.imaplib, "IMAP4", _as_imap4_class(cls)), \
                mock.patch.object(otp_email.imaplib, "IMAP4_SSL", mock.Mock(side_effect=AssertionError)), \
                mock.patch.object(otp_email, "_poll_once", return_value=CODE):
            code, _s, _e = self.fetch(budget=120)
        self.assertEqual(code, CODE)
        args, kwargs = cls.call_args
        self.assertEqual(args, ("127.0.0.1", 143))
        self.assertEqual(kwargs, {"timeout": 7.0})
        imap.starttls.assert_called_once_with()
        # STARTTLS before LOGIN, as before
        names = [c[0] for c in imap.mock_calls]
        self.assertLess(names.index("starttls"), names.index("login"))

    def test_constructor_timeout_is_capped_by_the_remaining_budget(self):
        self.set_env(OTP_IMAP_TIMEOUT="30")
        cls, _imap = self._fake_class()
        with mock.patch.object(otp_email.imaplib, "IMAP4_SSL", cls), \
                mock.patch.object(otp_email, "_poll_once", return_value=CODE):
            self.fetch(budget=2.0)
        t = cls.call_args.kwargs["timeout"]
        self.assertLessEqual(t, 2.0)
        self.assertGreater(t, 1.0)

    def test_time_left_is_the_smaller_of_limit_and_remaining(self):
        with mock.patch.object(otp_email.time, "monotonic", return_value=100.0):
            self.assertEqual(otp_email._time_left(30, deadline=105.0), 5.0)
            self.assertEqual(otp_email._time_left(3, deadline=105.0), 3)
            self.assertEqual(otp_email._time_left(30, deadline=100.0), 0.0)
            self.assertLess(otp_email._time_left(30, deadline=99.0), 0)

    def test_budgeted_arm_sets_min_of_limit_and_remaining_before_each_io(self):
        cls = otp_email._budgeted_class(imaplib.IMAP4)
        imap = object.__new__(cls)               # no connection: just the arming logic
        imap.sock = mock.MagicMock()
        imap._otp_limit = 30.0
        with mock.patch.object(otp_email.time, "monotonic", return_value=100.0):
            imap._otp_deadline = 104.0
            imap._arm()
            imap.sock.settimeout.assert_called_with(4.0)
            imap._otp_limit = 2.0
            imap._arm()
            imap.sock.settimeout.assert_called_with(2.0)


# ─────────────────────────────────────────────────────────────────────────────
# 10. Nothing starts after the deadline (unit level)
# ─────────────────────────────────────────────────────────────────────────────

class AfterDeadlineUnitTests(_Env):
    def test_open_connection_after_the_deadline_never_connects(self):
        cls = mock.MagicMock()
        with mock.patch.object(otp_email.imaplib, "IMAP4_SSL", cls):
            with self.assertRaises(TimeoutError):
                otp_email._open_connection(True, "127.0.0.1", 993, 30.0, time.monotonic() - 0.01)
        cls.assert_not_called()

    def test_arm_after_the_deadline_raises_before_any_io(self):
        cls = otp_email._budgeted_class(imaplib.IMAP4)
        imap = object.__new__(cls)
        imap.sock = mock.MagicMock()
        imap.file = mock.MagicMock()
        imap._otp_limit = 30.0
        imap._otp_deadline = time.monotonic() - 0.01
        for op in (lambda: imap.send(b"x"), lambda: imap.readline(), lambda: imap.read(5)):
            with self.assertRaises(TimeoutError):
                op()
        imap.sock.settimeout.assert_not_called()
        imap.sock.sendall.assert_not_called()
        imap.file.readline.assert_not_called()
        imap.file.read.assert_not_called()

    def test_a_poll_is_not_started_once_the_budget_is_spent(self):
        cls = mock.MagicMock(return_value=mock.MagicMock())
        with mock.patch.object(otp_email.imaplib, "IMAP4_SSL", cls), \
                mock.patch.object(otp_email, "_poll_once", return_value=None):
            code, _s, elapsed = self.fetch(budget=0.3, poll_interval=0.1)
        self.assertIsNone(code)
        self.assertLessEqual(cls.call_count, 4)      # 0.3 s / 0.1 s interval
        self.assertLess(elapsed, 0.3 + SLACK)


# ─────────────────────────────────────────────────────────────────────────────
# 4–7. Timeouts at each step: mocks (exact cleanup) …
# ─────────────────────────────────────────────────────────────────────────────

class StepTimeoutMockTests(_Env):
    def test_connect_timeout_is_retried_and_ends_in_none(self):
        cls = mock.MagicMock(side_effect=socket.timeout("timed out"))
        with mock.patch.object(otp_email.imaplib, "IMAP4_SSL", cls):
            code, _s, elapsed = self.fetch(budget=0.5, poll_interval=0.05)
        self.assertIsNone(code)
        self.assertGreaterEqual(cls.call_count, 2)           # retried, as before
        self.assertIn("Unexpected error reading email", self.log_text())
        self.assertIn("OTP not found in email within", self.log_text())
        self.assertLess(elapsed, 0.5 + SLACK)

    def test_login_timeout_closes_locally_without_logout(self):
        imap = mock.MagicMock()
        imap.login.side_effect = socket.timeout("timed out")
        cls = mock.MagicMock(return_value=imap)
        with mock.patch.object(otp_email.imaplib, "IMAP4_SSL", cls):
            code, _s, _e = self.fetch(budget=0.3, poll_interval=0.05)
        self.assertIsNone(code)
        imap.logout.assert_not_called()          # no LOGOUT after a failed login (as before)
        self.assertEqual(imap.shutdown.call_count, cls.call_count)   # but the socket is closed

    def test_login_rejected_is_the_same_imap_error_path(self):
        imap = mock.MagicMock()
        imap.login.side_effect = imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        cls = mock.MagicMock(return_value=imap)
        with mock.patch.object(otp_email.imaplib, "IMAP4_SSL", cls):
            code, _s, _e = self.fetch(budget=0.2, poll_interval=0.05)
        self.assertIsNone(code)
        self.assertIn("IMAP error: AUTHENTICATIONFAILED", self.log_text())

    def test_poll_timeout_logs_out_and_retries(self):
        imap = mock.MagicMock()
        cls = mock.MagicMock(return_value=imap)
        with mock.patch.object(otp_email.imaplib, "IMAP4_SSL", cls), \
                mock.patch.object(otp_email, "_poll_once", side_effect=socket.timeout("timed out")):
            code, _s, _e = self.fetch(budget=0.3, poll_interval=0.05)
        self.assertIsNone(code)
        self.assertGreaterEqual(cls.call_count, 2)
        self.assertEqual(imap.logout.call_count, cls.call_count)
        imap.shutdown.assert_not_called()        # logout succeeded: it closed the socket itself

    def test_logout_timeout_still_returns_the_code_and_closes_locally(self):
        imap = mock.MagicMock()
        imap.logout.side_effect = socket.timeout("timed out")
        cls = mock.MagicMock(return_value=imap)
        with mock.patch.object(otp_email.imaplib, "IMAP4_SSL", cls), \
                mock.patch.object(otp_email, "_poll_once", return_value=CODE):
            code, _s, _e = self.fetch(budget=5)
        self.assertEqual(code, CODE)
        imap.logout.assert_called_once()
        imap.shutdown.assert_called_once()

    def test_cleanup_errors_never_escape(self):
        imap = mock.MagicMock()
        imap.logout.side_effect = OSError("broken pipe")
        imap.shutdown.side_effect = OSError("already closed")
        cls = mock.MagicMock(return_value=imap)
        with mock.patch.object(otp_email.imaplib, "IMAP4_SSL", cls), \
                mock.patch.object(otp_email, "_poll_once", return_value=CODE):
            code, _s, _e = self.fetch(budget=5)
        self.assertEqual(code, CODE)

    def test_starttls_failure_closes_locally_and_retries(self):
        self.set_env(OTP_EMAIL_USE_SSL="false")
        imap = mock.MagicMock()
        imap.starttls.side_effect = socket.timeout("timed out")
        cls = mock.MagicMock(return_value=imap)
        with mock.patch.object(otp_email.imaplib, "IMAP4", _as_imap4_class(cls)):
            code, _s, _e = self.fetch(budget=0.3, poll_interval=0.05)
        self.assertIsNone(code)
        imap.login.assert_not_called()
        self.assertEqual(imap.shutdown.call_count, cls.call_count)


# ─────────────────────────────────────────────────────────────────────────────
# … and over real sockets on 127.0.0.1 with the real imaplib (3, 4–7, 10, 11)
# ─────────────────────────────────────────────────────────────────────────────

class LocalSocketTests(_Env):
    LIMIT = 0.3          # OTP_IMAP_TIMEOUT for these runs

    def setUp(self):
        super().setUp()
        self.set_env(OTP_IMAP_TIMEOUT=str(self.LIMIT))

    def serve(self, stall_on=None, message=None, ssl=False):
        server = LocalIMAPServer(stall_on=stall_on, message=message)
        self.addCleanup(server.close)
        self.set_env(OTP_EMAIL_PORT=str(server.port),
                     OTP_EMAIL_USE_SSL="true" if ssl else "false")
        return server

    def plain_without_tls(self):
        p = mock.patch.object(imaplib.IMAP4, "starttls", _no_starttls)
        p.start()
        self.addCleanup(p.stop)

    def code_message(self, since):
        return {"from": "TraceSmart <noreply@tracesmart.co.uk>", "at": since + 3,
                "body": f"Your one time password is {CODE}"}

    def assertBounded(self, start, elapsed, budget, server):
        self.assertLess(elapsed, budget + SLACK, f"took {elapsed:.2f}s for a {budget}s budget")
        deadline = start + budget
        late = [round(t - deadline, 3) for t, e in server.events
                if e not in ("client_closed",) and t > deadline + 0.05]
        self.assertEqual(late, [], "network operation started after the deadline")

    # 11. The real exchange still yields the code
    def test_code_is_found_over_a_real_imap_exchange(self):
        self.plain_without_tls()
        since = time.time() - 5
        server = self.serve(message=self.code_message(since))
        code, start, elapsed = self.fetch(budget=10, since=since)
        self.assertEqual(code, CODE)
        self.assertLess(elapsed, 3)
        names = server.names()
        for step in ("connect", "CAPABILITY", "LOGIN", "LIST", "SELECT", "SEARCH", "FETCH", "STORE", "LOGOUT"):
            self.assertIn(step, names)
        self.assertEqual(names.count("connect"), 1)
        self.assertIn("OTP found in email (6 digits) in INBOX", self.log_text())

    def test_no_code_email_still_explains_why(self):
        self.plain_without_tls()
        server = self.serve(message=None)
        code, start, elapsed = self.fetch(budget=0.6, poll_interval=0.1)
        self.assertIsNone(code)
        self.assertIn("no TraceSmart email at all", self.log_text())
        self.assertGreaterEqual(server.names().count("connect"), 2)
        self.assertBounded(start, elapsed, 0.6, server)

    # 4. Connection establishment
    def test_no_greeting_times_out_each_connect(self):
        server = self.serve(stall_on="GREETING")
        self.plain_without_tls()
        code, start, elapsed = self.fetch(budget=1.2, poll_interval=0.05)
        self.assertIsNone(code)
        self.assertGreaterEqual(server.names().count("connect"), 2)   # each attempt gave up and retried
        self.assertBounded(start, elapsed, 1.2, server)

    def test_ssl_handshake_that_never_answers_times_out(self):
        server = self.serve(stall_on="GREETING", ssl=True)
        code, start, elapsed = self.fetch(budget=1.2, poll_interval=0.05)
        self.assertIsNone(code)
        self.assertGreaterEqual(server.names().count("connect"), 2)
        self.assertBounded(start, elapsed, 1.2, server)

    # 3. STARTTLS keeps the timeout through the TLS handshake
    def test_starttls_handshake_that_never_answers_times_out(self):
        server = self.serve(stall_on="STARTTLS_HANDSHAKE")
        code, start, elapsed = self.fetch(budget=1.2, poll_interval=0.05)
        self.assertIsNone(code)
        self.assertGreaterEqual(server.names().count("STARTTLS"), 2)
        self.assertNotIn("LOGIN", server.names())
        self.assertBounded(start, elapsed, 1.2, server)

    # 5. Authentication
    def test_login_that_never_answers_times_out_and_the_socket_is_closed(self):
        self.plain_without_tls()
        server = self.serve(stall_on="LOGIN")
        code, start, elapsed = self.fetch(budget=1.2, poll_interval=0.05)
        self.assertIsNone(code)
        logins = server.times("LOGIN")
        self.assertGreaterEqual(len(logins), 2)
        self.assertNotIn("LOGOUT", server.names())                 # no LOGOUT after a failed login
        time.sleep(0.2)
        self.assertGreaterEqual(server.names().count("client_closed"), len(logins) - 1)
        self.assertBounded(start, elapsed, 1.2, server)

    # 6. Polling
    def test_select_that_never_answers_times_out(self):
        self.plain_without_tls()
        server = self.serve(stall_on="SELECT")
        code, start, elapsed = self.fetch(budget=1.2, poll_interval=0.05)
        self.assertIsNone(code)
        self.assertGreaterEqual(server.names().count("SELECT"), 2)
        self.assertBounded(start, elapsed, 1.2, server)

    # 7. Logout
    def test_logout_that_never_answers_is_bounded_and_the_code_is_kept(self):
        self.plain_without_tls()
        since = time.time() - 5
        server = self.serve(stall_on="LOGOUT", message=self.code_message(since))
        code, start, elapsed = self.fetch(budget=10, since=since)
        self.assertEqual(code, CODE)
        self.assertLess(elapsed, self.LIMIT + 1.5)          # one LIMIT for LOGOUT, not forever
        time.sleep(0.2)
        self.assertIn("client_closed", server.names())     # closed locally after the timeout

    # 10. A connection still open at the deadline sends nothing more
    def test_logout_is_not_sent_after_the_deadline(self):
        self.plain_without_tls()
        server = self.serve(message=None)
        deadline = time.monotonic() + 5
        imap = otp_email._open_connection(False, "127.0.0.1", server.port, self.LIMIT, deadline)
        imap.login(USER, PASSWORD)
        imap._otp_deadline = time.monotonic() - 0.01        # the budget is now spent
        otp_email._close(imap, logout=True)
        time.sleep(0.2)
        self.assertNotIn("LOGOUT", server.names())
        self.assertIn("client_closed", server.names())

    def test_budget_shorter_than_the_limit_caps_every_operation(self):
        self.set_env(OTP_IMAP_TIMEOUT="30")             # per-operation limit far above the budget
        self.plain_without_tls()
        server = self.serve(stall_on="SELECT")
        code, start, elapsed = self.fetch(budget=0.8, poll_interval=0.05)
        self.assertIsNone(code)
        self.assertBounded(start, elapsed, 0.8, server)   # not 30 s


# ─────────────────────────────────────────────────────────────────────────────
# 12. The IDU login still fails the same way when no code arrives
# ─────────────────────────────────────────────────────────────────────────────

class FullLoginStillRaisesTests(_Env):
    def setUp(self):
        super().setUp()
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        p = mock.patch.object(otp_guard, "_OTP_STATE_PATH", Path(self._dir.name) / "idu_otp_state.json")
        p.start()
        self.addCleanup(p.stop)

    def test_mailbox_timeouts_end_in_the_existing_login_failed_error(self):
        s = object.__new__(scraper_mod.IDUScraper)
        s.page = mock.MagicMock()
        s.username, s.password = "idu-user", "idu-sentinel-pw"
        real_fetch = otp_email.fetch_otp_from_email
        calls = []

        def short_fetch(**kwargs):
            calls.append(kwargs)
            # the caller's contract is unchanged; only the wait is shortened here
            return real_fetch(poll_interval=0.05, timeout=0.4, since_timestamp=kwargs["since_timestamp"])

        cls = mock.MagicMock(side_effect=socket.timeout("timed out"))
        with mock.patch.object(otp_email.imaplib, "IMAP4_SSL", cls), \
                mock.patch.object(otp_email, "fetch_otp_from_email", side_effect=short_fetch):
            with self.assertRaises(otp_guard.LoginFailedError) as caught:
                s._full_login()
        self.assertEqual(str(caught.exception),
                         "the one-time code email was not found in the code mailbox within "
                         "120 seconds (OTP not received)")
        self.assertEqual(len(calls), 1)
        self.assertEqual((calls[0]["poll_interval"], calls[0]["timeout"]), (5.0, 120.0))
        self.assertTrue(s._code_requested)
        s.page.fill.assert_any_call("#password", "idu-sentinel-pw")
        self.assertNotIn(mock.call('[data-testid="otp-code"]', mock.ANY), s.page.fill.mock_calls)


if __name__ == "__main__":
    unittest.main()
