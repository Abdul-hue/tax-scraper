"""
otp_email.py
============
Automatically retrieve the Tracesmart One-Time Password from an email inbox
using IMAP.  No human interaction required.

Required environment variables (in backend/.env):
    OTP_EMAIL_HOST     e.g. imap.gmail.com  or  imap.mail.yahoo.com
    OTP_EMAIL_PORT     e.g. 993  (SSL) or 143 (STARTTLS)
    OTP_EMAIL_USER     full email address used to receive the OTP
    OTP_EMAIL_PASS     email password (or app-password for Gmail/Outlook)
    OTP_EMAIL_USE_SSL  true | false  (default true)
    OTP_IMAP_TIMEOUT   seconds one IMAP network operation may wait (default 30)

Gmail note:
    Use an App Password (Google Account → Security → App passwords) instead of
    your normal password.  2-Step Verification must be enabled.

Outlook / Hotmail note:
    Host: imap-mail.outlook.com, Port: 993
    Also generate an app password if 2FA is enabled.
"""

from __future__ import annotations

import imaplib
import email
import re
import time
import os
import logging
from email.header import decode_header
from typing import Optional

logger = logging.getLogger(__name__)

# Senders Tracesmart uses to deliver OTPs (case-insensitive substring match)
# Includes lexisnexisrisk because Tracesmart is owned by LexisNexis,
# and your forwarding email address in case the 'From' gets replaced by Outlook.
_TRACESMART_SENDERS = [
    "tracesmart",
    "noreply@tracesmart",
    "no-reply@tracesmart",
    "lexisnexisrisk.com",
    "noreply@lexisnexisrisk.com",
    "abdul.wasay@theinsolvencygroup.co.uk"
]


# Regex patterns that match 4–8 digit OTP codes inside email bodies
_OTP_PATTERNS = [
    r"(?:one[- ]?time[- ]?(?:password|code|passcode)[^\d]{0,30})(\d{4,8})",
    r"(?:verification[- ]?code[^\d]{0,30})(\d{4,8})",
    r"(?:your[^\d]{0,20}code[^\d]{0,20}is[^\d]{0,10})(\d{4,8})",
    r"\b(\d{6})\b",   # fallback: any standalone 6-digit number
]


def _decode_part(part) -> str:
    """Decode a single email message part to a string."""
    charset = part.get_content_charset() or "utf-8"
    raw = part.get_payload(decode=True)
    if raw is None:
        return ""
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _extract_otp_from_text(text: str) -> Optional[str]:
    """Run all regex patterns against the text and return the first match."""
    for pattern in _OTP_PATTERNS:
        m = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
        if m:
            return m.group(1)
    return None


def _get_email_body(msg) -> str:
    """Walk the MIME tree and return all text content concatenated."""
    body_parts = []
    if msg.is_multipart():
        for part in msg.walk():
            ct = part.get_content_type()
            if ct in ("text/plain", "text/html"):
                body_parts.append(_decode_part(part))
    else:
        body_parts.append(_decode_part(msg))
    return "\n".join(body_parts)


def _is_tracesmart_sender(msg) -> bool:
    from_header = msg.get("From", "").lower()
    return any(s in from_header for s in _TRACESMART_SENDERS)


# ── IMAP network timeouts (Stage 3) ──────────────────────────────────────────
# Without a socket timeout, one IMAP server that stops answering blocks the
# login forever: while it holds the cross-process IDU login lock, the browser
# and its thread. Every network operation now waits at most OTP_IMAP_TIMEOUT
# seconds and never past fetch_otp_from_email's own deadline; none is started
# after it. A socket timeout bounds each blocking call (connect, one recv, one
# send), not a whole reply, so a server trickling data stays within the limit
# per call; and the DNS lookup before connecting is not covered at all.

#: Longest one IMAP network operation may wait, seconds (OTP_IMAP_TIMEOUT).
_DEFAULT_IMAP_TIMEOUT = 30.0


def _imap_timeout() -> float:
    """OTP_IMAP_TIMEOUT as a positive, finite number of seconds. Missing gives
    the default; anything else (text, 0, negative, nan, inf) gives the default
    with a warning."""
    raw = os.getenv("OTP_IMAP_TIMEOUT", "").strip()
    if not raw:
        return _DEFAULT_IMAP_TIMEOUT
    try:
        value = float(raw)
    except ValueError:
        value = 0.0
    if not 0 < value < float("inf"):     # also rejects nan
        # Never the value itself in the log: it could be a mistyped secret.
        logger.warning("OTP_IMAP_TIMEOUT is not a positive number of seconds; using %.0f",
                       _DEFAULT_IMAP_TIMEOUT)
        return _DEFAULT_IMAP_TIMEOUT
    return value


def _time_left(limit: float, deadline: float) -> float:
    """What the next network operation may wait: `limit`, but never past
    `deadline` (a time.monotonic() value). Zero or less: start nothing."""
    return min(limit, deadline - time.monotonic())


class _BudgetedIMAP:
    """Mixed into imaplib's IMAP4 / IMAP4_SSL (`_budgeted_class`). Before every
    send to and every read from the server, sets the socket timeout to
    `_time_left`, and starts nothing once the deadline has passed. imaplib
    documents read / readline / send as the methods to override, and every
    command, reply line and literal goes through them; the STARTTLS handshake
    runs under the timeout its reply was read with."""

    def __init__(self, *args, otp_limit: float, otp_deadline: float, **kwargs):
        self._otp_limit = otp_limit
        self._otp_deadline = otp_deadline
        super().__init__(*args, **kwargs)

    def _arm(self) -> None:
        left = _time_left(self._otp_limit, self._otp_deadline)
        if left <= 0:
            raise TimeoutError("OTP email time budget used up")
        self.sock.settimeout(left)

    def read(self, size):
        self._arm()
        return super().read(size)

    def readline(self):
        self._arm()
        return super().readline()

    def send(self, data):
        self._arm()
        return super().send(data)


_IMAP4 = imaplib.IMAP4          # the real base class, for `_open_connection`
_BUDGETED: dict = {}


def _budgeted_class(base: type) -> type:
    cls = _BUDGETED.get(base)
    if cls is None:
        cls = _BUDGETED.setdefault(base, type(f"_Budgeted{base.__name__}", (_BudgetedIMAP, base), {}))
    return cls


def _open_connection(use_ssl: bool, host: str, port: int, limit: float, deadline: float):
    """A connection not yet logged in (after STARTTLS when not SSL), each of
    its network operations bounded by `_time_left`."""
    first = _time_left(limit, deadline)
    if first <= 0:
        raise TimeoutError("OTP email time budget used up")
    cls = imaplib.IMAP4_SSL if use_ssl else imaplib.IMAP4
    if isinstance(cls, type) and issubclass(cls, _IMAP4):
        imap = _budgeted_class(cls)(host, port, timeout=first,
                                    otp_limit=limit, otp_deadline=deadline)
    else:
        # A stand-in for imaplib (tests): it is given the connect timeout only.
        imap = cls(host, port, timeout=first)
    if not use_ssl:
        try:
            imap.starttls()
        except BaseException:
            _close(imap, logout=False)
            raise
    return imap


def _close(imap, logout: bool) -> None:
    """End a connection without an unbounded wait. LOGOUT, when asked for, is
    bounded like any other operation (and not started after the deadline);
    when it fails, or is not asked for, the socket is closed here, locally."""
    if logout:
        try:
            imap.logout()
            return
        except Exception:
            pass
    try:
        shutdown = getattr(imap, "shutdown", None)
        if shutdown is not None:
            shutdown()
    except Exception:
        pass


def fetch_otp_from_email(
    *,
    poll_interval: float = 5.0,
    timeout: float = 120.0,
    since_timestamp: float = None,
) -> Optional[str]:
    """Poll the configured IMAP inbox and return the OTP code when found.

    Parameters
    ----------
    poll_interval:
        Seconds between inbox checks.
    timeout:
        Maximum seconds to wait before giving up (returns None).
    since_timestamp:
        Unix timestamp; only emails received *after* this time are considered.
        Defaults to ``time.time()`` at the moment this function is called, so
        old OTP emails are never re-used.

    Returns
    -------
    str | None
        The numeric OTP code, or None if not found within the timeout.
    """
    # ------------------------------------------------------------------ config
    host = os.getenv("OTP_EMAIL_HOST", "")
    port = int(os.getenv("OTP_EMAIL_PORT", "993"))
    user = os.getenv("OTP_EMAIL_USER", "")
    password = os.getenv("OTP_EMAIL_PASS", "")
    use_ssl = os.getenv("OTP_EMAIL_USE_SSL", "true").lower() != "false"

    if not host or not user or not password:
        logger.error(
            "OTP email not configured. Set OTP_EMAIL_HOST, OTP_EMAIL_USER, "
            "OTP_EMAIL_PASS in backend/.env"
        )
        return None

    if since_timestamp is None:
        since_timestamp = time.time()

    # ⚠️ READ OR UNREAD, AND NOT ONLY THE INBOX (2026-11-13). This searched
    # `SINCE today UNSEEN` in INBOX alone; on 13 Nov it found 0 messages on
    # every poll for five hours -- 101 codes requested, none found. An email
    # someone (or some mail app) had opened, one a filter moved out of the
    # inbox, or one in Spam was invisible to it. Now each poll reads the
    # newest messages of the inbox AND the server's all-mail / junk folders
    # (`_code_folders`), read or not, by sender; WHEN the server received it
    # (INTERNALDATE, not the sender's Date header) decides whether it is this
    # login's code. Nothing is marked read until a code is used.
    # The day before, too: IMAP SINCE is a whole day in the server's own zone.
    since_date_str = time.strftime("%d-%b-%Y", time.gmtime(since_timestamp - 86400))

    logger.info(
        "Polling %s for Tracesmart OTP email (timeout=%ds)...", host, int(timeout)
    )

    limit = _imap_timeout()
    deadline = time.monotonic() + timeout
    seen: dict = {}            # what each poll found, for the give-up message

    while time.monotonic() < deadline:
        try:
            # Open a fresh connection each poll so we always see new mail.
            # Each network operation waits at most `limit`, never past the
            # deadline (`_open_connection`, `_BudgetedIMAP`).
            imap = _open_connection(use_ssl, host, port, limit, deadline)

            # Google App passwords copy-pasted often include spaces, which break IMAP auth
            clean_password = password.replace(" ", "")
            try:
                imap.login(user, clean_password)
            except BaseException:
                _close(imap, logout=False)
                raise
            try:
                otp = _poll_once(imap, since_date_str, since_timestamp, seen)
            finally:
                _close(imap, logout=True)
            if otp:
                return otp

        except imaplib.IMAP4.error as exc:
            logger.warning("IMAP error: %s — retrying...", exc)
        except Exception as exc:
            logger.warning("Unexpected error reading email: %s — retrying...", exc)

        time.sleep(poll_interval)

    logger.warning("OTP not found in email within %d seconds. %s",
                   int(timeout), _what_was_seen(seen, since_timestamp, since_date_str))
    return None


#: Each poll reads the headers of at most this many of a folder's newest
#: messages since the day before -- a code is always among the newest.
_NEWEST_PER_FOLDER = 50

#: A code email the server received this long BEFORE the code was requested is
#: still this login's (clock difference between the server and this box); older
#: is an earlier login's code. Sends are at least `OTP_MIN_INTERVAL_SECONDS`
#: (90s) apart, so this never reaches back to the previous code.
_RECEIVED_TOLERANCE_SECONDS = 30

#: One row of an IMAP LIST reply: `(\HasNoChildren \All) "/" "[Gmail]/All Mail"`.
_LIST_ROW = re.compile(r'^\((?P<flags>[^)]*)\)\s+(?:"[^"]*"|NIL)\s+(?P<name>.+)$')


def _code_folders(imap) -> list:
    """Where a code email may be: INBOX, then the folders the server marks
    as all-mail and junk (RFC 6154 SPECIAL-USE -- Gmail's "[Gmail]/All Mail"
    and "[Gmail]/Spam", "[Google Mail]/..." on UK accounts). An inbox filter
    or a person archiving it moves it out of INBOX, never out of all-mail.
    `OTP_EMAIL_FOLDERS` (comma-separated) replaces the list."""
    configured = os.getenv("OTP_EMAIL_FOLDERS", "").strip()
    if configured:
        return [f.strip() for f in configured.split(",") if f.strip()]
    folders = ["INBOX"]
    try:
        status, rows = imap.list()
        if status == "OK":
            for row in rows or []:
                text = row.decode(errors="replace") if isinstance(row, bytes) else str(row)
                m = _LIST_ROW.match(text.strip())
                if not m:
                    continue
                flags = {f.lower() for f in m.group("flags").split()}
                if flags & {"\\all", "\\junk"}:
                    folders.append(m.group("name").strip())
    except Exception:
        logger.debug("IMAP LIST failed — reading INBOX only", exc_info=True)
    return folders


def _from_tracesmart_itself(sender: str) -> bool:
    """Sent by TraceSmart / LexisNexis, not forwarded by a person."""
    sender = sender.lower()
    return "tracesmart" in sender or "lexisnexisrisk" in sender


def _quoted(folder: str) -> str:
    folder = folder.strip()
    return folder if folder.startswith('"') else f'"{folder}"'


def _headers(imap, ids) -> list:
    """(id, From, received unix time or None, already read) for each id."""
    status, rows = imap.fetch(b",".join(ids), "(FLAGS INTERNALDATE BODY.PEEK[HEADER.FIELDS (FROM)])")
    if status != "OK":
        return []
    out = []
    for row in rows or []:
        if not isinstance(row, tuple) or len(row) < 2:
            continue
        head, header_bytes = row[0], row[1]
        msg_id = head.split(b" ", 1)[0]
        received = imaplib.Internaldate2tuple(head)
        received_ts = time.mktime(received) if received else None
        sender = email.message_from_bytes(header_bytes or b"").get("From", "")
        out.append((msg_id, sender, received_ts, b"\\Seen" in head))
    return out


def _poll_once(imap, since_date_str: str, since_timestamp: float, seen: dict):
    """One look through `_code_folders`: the code from the newest TraceSmart
    email received since the code was requested, else None. Records what it
    found in `seen` (folder -> [(received, already read)]) for the log."""
    for folder in _code_folders(imap):
        status, _ = imap.select(_quoted(folder))
        if status != "OK":
            continue
        status, data = imap.search(None, f'(SINCE "{since_date_str}")')
        if status != "OK" or not data or not data[0]:
            seen.setdefault(folder, [])
            continue
        ids = data[0].split()[-_NEWEST_PER_FOLDER:]
        tracesmart = [(msg_id, received_ts, read, _from_tracesmart_itself(sender))
                      for msg_id, sender, received_ts, read in _headers(imap, ids)
                      if any(s in sender.lower() for s in _TRACESMART_SENDERS)]
        seen[folder] = [(received_ts, read) for _id, received_ts, read, _own in tracesmart]
        fresh = [t for t in tracesmart
                 if t[1] is None or t[1] >= since_timestamp - _RECEIVED_TOLERANCE_SECONDS]
        for msg_id, _received, _read, own in sorted(fresh, key=lambda t: t[1] or 0, reverse=True):
            status2, msg_data = imap.fetch(msg_id, "(BODY.PEEK[])")
            if status2 != "OK" or not msg_data or not isinstance(msg_data[0], tuple):
                continue
            body = _get_email_body(email.message_from_bytes(msg_data[0][1]))
            # ⚠️ An email from the FORWARDING address is any email that person
            # sent, and the last pattern takes any 6-digit number: only one
            # that is TraceSmart's (forwarded) counts.
            if not own and not any(w in body.lower() for w in ("tracesmart", "lexisnexis")):
                continue
            otp = _extract_otp_from_text(body)
            if otp:
                # ⚠️ Never the code itself in the log (2026-11-13).
                logger.info("OTP found in email (%d digits) in %s", len(otp), folder)
                try:
                    imap.store(msg_id, "+FLAGS", "\\Seen")
                except Exception:
                    pass
                return otp
    return None


def _what_was_seen(seen: dict, since_timestamp: float, since_date_str: str) -> str:
    """What the last poll found, so the log says WHY no code was found --
    nothing at all (the code is not reaching this mailbox) or only older
    ones -- instead of "0 messages"."""
    if not seen:
        return "No mail folder could be read."
    looked = ", ".join(seen)
    # One email shows in both INBOX and all-mail: counted once.
    found = sorted({(ts, read) for rows in seen.values() for ts, read in rows},
                   key=lambda t: t[0] or 0)
    if not found:
        return (f"Looked in {looked}: no TraceSmart email at all since {since_date_str} — "
                f"the code is not reaching this mailbox (check where TraceSmart sends it "
                f"and any forwarding to this address).")
    newest_ts, newest_read = max(found, key=lambda t: t[0] or 0)
    when = time.strftime("%H:%M:%S UTC on %d %b", time.gmtime(newest_ts)) if newest_ts else "an unknown time"
    return (f"Looked in {looked}: {len(found)} TraceSmart email(s) since {since_date_str}, the "
            f"newest received {when} ({'already read' if newest_read else 'unread'}); none "
            f"received after this code was requested at "
            f"{time.strftime('%H:%M:%S UTC', time.gmtime(since_timestamp))}.")
