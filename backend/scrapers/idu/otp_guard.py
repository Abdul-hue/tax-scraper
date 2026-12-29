"""
otp_guard.py
============
Cross-process safety net around the IDU/Tracesmart login + OTP-send flow.

Why this exists
----------------
In production the app runs behind ``uvicorn --workers 2`` (see
supervisord.conf).  That means there are TWO separate OS processes serving
requests.  The old ``_idu_operation_lock = threading.Lock()`` in
app/scrapers/service.py only ever protected threads *within one process* —
it did nothing to stop the other worker from independently deciding the
session was missing/expired and starting its own full login at the same
time.  Two (or more) concurrent logins each click "Send One Time Password",
so Tracesmart fires off 2+ OTP emails for the same account in quick
succession — which is exactly the behaviour that trips their account lock
after a handful of sends.

On top of that, ``IDUScraper.search()`` retries its whole body (including
``_ensure_logged_in()``) up to ``retry_limit`` times on ANY exception. If the
full login flow throws *after* the OTP was submitted but *before*
``save_session()`` runs (e.g. a slow dashboard-detection timeout), the retry
re-enters the login flow from scratch and clicks "Send OTP" again — a second
resend for the very same logical request.

This module fixes both problems with two small, file-backed primitives that
work across processes (unlike an in-memory threading.Lock):

1. ``idu_login_lock()`` — a real cross-process mutex (via ``filelock``)
   guarding the entire login critical section. Only one process, across
   however many uvicorn workers exist, can be mid-login at any moment.
2. ``otp_send_allowed()`` / ``mark_otp_sent()`` — a persisted cooldown so
   that even serialized, sequential login attempts won't click "Send OTP"
   again within IDU_OTP_MIN_INTERVAL_SECONDS of the previous send. Any
   attempt that arrives inside the cooldown window is expected to just wait
   for the OTP email that is already in flight instead of asking Tracesmart
   to send another one.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from filelock import FileLock

from ..common.atomic import atomic_write_json
from ..common.env_settings import IntSetting, env_int

logger = logging.getLogger(__name__)

_SESSIONS_DIR = Path(__file__).parent.parent.parent / "output" / "sessions"
_SESSIONS_DIR.mkdir(parents=True, exist_ok=True)

_LOGIN_LOCK_PATH = _SESSIONS_DIR / "idu_login.lock"
_OTP_STATE_PATH = _SESSIONS_DIR / "idu_otp_state.json"

# Minimum seconds between two "Send One Time Password" clicks for the same
# account. Tracesmart's OTP page itself has a resend cooldown, and repeated
# sends within it are what causes Tracesmart to lock the account — this must
# stay comfortably above that page's own cooldown. Configurable via env.
# RR6: validated (scrapers/common/env_settings.py) -- an invalid value logs one
# configuration ERROR and gives the default; it never stops this module
# importing. Below 30 s would let sends fall inside the page's own cooldown.
OTP_MIN_INTERVAL_SETTING = IntSetting("IDU_OTP_MIN_INTERVAL_SECONDS", 90, 30, 3600, "seconds")
OTP_MIN_INTERVAL_SECONDS = env_int(OTP_MIN_INTERVAL_SETTING, log=logger)

# How long a process may hold the login lock before we assume something is
# stuck and let a waiter proceed anyway (avoids indefinite deadlock if a
# process dies mid-login without releasing cleanly).
# RR6: validated as above.
LOGIN_LOCK_TIMEOUT_SETTING = IntSetting("IDU_LOGIN_LOCK_TIMEOUT_SECONDS", 180, 30, 3600, "seconds")
_LOGIN_LOCK_TIMEOUT_SECONDS = env_int(LOGIN_LOCK_TIMEOUT_SETTING, log=logger)


def idu_login_lock() -> FileLock:
    """Cross-process mutex for the IDU login critical section.

    Usage::

        with idu_login_lock():
            ... full login / OTP flow ...

    Backed by a lock *file*, so it serializes correctly across separate
    uvicorn worker processes (and separate containers sharing the same
    output volume), which an in-memory ``threading.Lock`` cannot do.
    """
    return FileLock(str(_LOGIN_LOCK_PATH), timeout=_LOGIN_LOCK_TIMEOUT_SECONDS)


def _read_state() -> dict:
    try:
        if _OTP_STATE_PATH.exists():
            return json.loads(_OTP_STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        logger.debug("Could not read OTP state file, treating as empty", exc_info=True)
    return {}


def _write_state(state: dict) -> None:
    # Atomic (guide 11b, P18): a reader in the other worker never sees a
    # partial file, which `_read_state` would take as "no OTP sent yet".
    try:
        atomic_write_json(_OTP_STATE_PATH, state)
    except Exception:
        logger.warning("Could not persist OTP state file", exc_info=True)


def otp_send_allowed() -> bool:
    """True if enough time has passed since the last OTP send to allow another.

    Callers MUST hold :func:`idu_login_lock` while calling this and while
    acting on the result, otherwise two processes could both read "allowed"
    before either marks a send.
    """
    last_sent = _read_state().get("last_otp_sent_at", 0)
    elapsed = time.time() - last_sent
    allowed = elapsed >= OTP_MIN_INTERVAL_SECONDS
    if not allowed:
        logger.warning(
            "[OTPGuard] Skipping 'Send OTP' click — only %.0fs since the last "
            "send (cooldown %ds). Will wait for the in-flight OTP email instead "
            "of asking Tracesmart to resend.",
            elapsed, OTP_MIN_INTERVAL_SECONDS,
        )
    return allowed


def mark_otp_sent() -> None:
    """Record that an OTP was just requested, starting the cooldown window."""
    state = _read_state()
    state["last_otp_sent_at"] = time.time()
    _write_state(state)


def seconds_since_last_otp() -> float:
    """How long ago (seconds) the last OTP send happened. Large if never sent."""
    last_sent = _read_state().get("last_otp_sent_at", 0)
    if not last_sent:
        return float("inf")
    return time.time() - last_sent


# ── A failed login stops new logins for a while ──────────────────────────────
#
# ⚠️ WHY (2026-11-13). The saved session expired overnight; at 06:23 the first
# search logged in, clicked "Send OTP", and the code never reached the inbox.
# Every search then logged in AGAIN and asked for ANOTHER code -- 101 code
# requests in under five hours, each search holding the login lock for 2+
# minutes while it waited, so every IDU (and EIIR, starved of threads) ran into
# nginx's 300s timeout. The account-lock risk this module exists for, from the
# other side.
#
# So a login that asked TraceSmart for a code and still failed is RECORDED
# here (file-backed: both uvicorn workers see it), and for
# LOGIN_FAILURE_COOLDOWN_SECONDS no new login is started: a search that needs
# one answers at once with why (`login_blocked`), instead of asking for yet
# another code. A successful login clears it. A failure BEFORE any code was
# requested (the login page did not load) is not recorded -- it cost no code,
# and the next search may well get through.

#: How long one failed login stops new ones. Configurable via env.
#: RR6: validated as above; 0 (no cooldown) is not accepted.
LOGIN_FAILURE_COOLDOWN_SETTING = IntSetting("IDU_LOGIN_FAILURE_COOLDOWN_SECONDS", 900, 60, 86400, "seconds")
LOGIN_FAILURE_COOLDOWN_SECONDS = env_int(LOGIN_FAILURE_COOLDOWN_SETTING, log=logger)


class LoginFailedError(RuntimeError):
    """A login that got as far as asking for a one-time code, and failed.
    Not retried within the same search: every retry asks for another code."""


class CodeRefusedError(LoginFailedError):
    """TraceSmart did not accept the one-time code. The one failed login tried
    again, ONCE, with a fresh code (`IDUScraper._login`) before it pauses."""


class LoginBlockedError(RuntimeError):
    """A recent failed login (`mark_login_failed`) stops this one starting."""


def mark_login_failed(reason: str) -> None:
    """Record a failed login, starting LOGIN_FAILURE_COOLDOWN_SECONDS.
    Callers hold :func:`idu_login_lock` (the state file is read-modify-write)."""
    state = _read_state()
    state["login_failed_at"] = time.time()
    state["login_failed_reason"] = str(reason or "the login failed")[:200]
    _write_state(state)
    logger.error(
        "[OTPGuard] TraceSmart login failed (%s) — no new login for %ds, so no "
        "more one-time codes are requested meanwhile.",
        state["login_failed_reason"], LOGIN_FAILURE_COOLDOWN_SECONDS,
    )


def clear_login_failure() -> None:
    """A login succeeded: searches may log in again whenever they need to."""
    state = _read_state()
    if state.pop("login_failed_at", None) is not None:
        state.pop("login_failed_reason", None)
        _write_state(state)


def login_blocked() -> str | None:
    """While a recent failed login blocks new ones, the message a search
    answers with -- the reason and when the next login may be tried. Else None."""
    state = _read_state()
    failed_at = state.get("login_failed_at")
    if not failed_at:
        return None
    left = LOGIN_FAILURE_COOLDOWN_SECONDS - (time.time() - failed_at)
    if left <= 0:
        return None
    minutes = max(1, -(-int(left) // 60))      # whole minutes, rounded up
    reason = state.get("login_failed_reason") or "the login failed"
    # ⚠️ ADVISORS READ THIS: CAT's IDU window shows it as it is. What they can
    # do (tell someone, don't keep re-running) first; the cause for whoever fixes it.
    return (
        f"TraceSmart login needs attention, so IDU checks are paused for "
        f"{minutes} more minute{'s' if minutes != 1 else ''}. Please let the CAT "
        f"team know — running it again before then will not help. "
        f"(Cause: {reason}.)"
    )
