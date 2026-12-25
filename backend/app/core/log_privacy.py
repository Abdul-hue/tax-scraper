"""Log privacy (RR4): request IDs and request-scoped masking of customer inputs.

Two jobs, both done by :class:`PrivacyFilter` on the app's log handler:

1. **Correlation.** Every API request gets a random request ID
   (``secrets.token_hex``: 12 hex characters, never derived from the request).
   The handler's format adds `` request_id=<id>`` at the END of every line
   logged while that request is being served -- the request-timing line, the
   job line from ``app.core.concurrency``, and every scraper line logged in
   the job's thread (the job is submitted to its executor in a copy of the
   request's context, see ``concurrency``). Lines logged outside a request (start-up, the
   IDU session keeper) carry no suffix. Appending a ``key=value`` token keeps
   ``tools/job_stats.py`` and the Stage 4 line format readable: the token is
   never added inside a message, so a line never holds the key twice.

2. **Defence in depth.** The request's own inputs -- the query-string values
   (names, dates of birth, postcodes, plates, addresses, salaries, phone
   numbers, e-mail addresses, credentials, OTP codes), and for the child
   maintenance route its JSON body -- are registered for the request; any of
   them appearing in a log message, exception text or stack text logged
   while serving that request is replaced by ``***``. Only the parameters in
   :data:`NON_PERSONAL_PARAMS` (choices from fixed lists, flags, years,
   operational ids) are not registered: a parameter added later is masked
   until someone decides otherwise.

   This is a safety net, not the policy: the scrapers no longer put customer
   inputs or page text in INFO/WARNING/ERROR lines (RR4 source fixes). It
   catches what a source fix cannot -- an exception message that quotes a URL
   holding a postcode, a third-party library echoing a value.

Nothing here hashes or stores a customer value outside the request's memory;
the values live in the request's context object and go with it.

The records of ``app.request_timing`` and ``app.job_timing`` (the job line) are
not masked: they are built from code-defined tokens and numbers only (Stage 4,
guide 2.10), and masking a number in them (a salary equal to a duration)
would break ``tools/job_stats.py``. They still get the request ID.

A failure in this module never stops a log line or a request.
"""
from __future__ import annotations

import contextvars
import logging
import re
import secrets
import threading
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit

MASK = "***"

#: Bytes of randomness in a request ID (12 hex characters).
REQUEST_ID_BYTES = 6

#: The app's log line. ``request_ctx`` is "" outside a request.
LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s%(request_ctx)s"

#: Loggers whose lines are code-defined tokens and numbers only (the Stage 4
#: request line, the job line): request ID added, values never masked.
UNMASKED_LOGGERS = frozenset({"app.request_timing", "app.job_timing"})

#: Query parameters that are NOT customer data: fixed choices, flags, years,
#: page limits and operational ids. Every other parameter's value is masked.
NON_PERSONAL_PARAMS = frozenset({
    # taxman: choices from fixed lists and flags
    "salary_period", "tax_year", "region", "age", "ni_letter", "student_loan",
    "pension_type", "pension_relief", "married", "blind", "no_ni",
    # nationwide: the period compared
    "from_year", "from_quarter", "to_year", "to_quarter",
    # lps / eiir / land registry: how to search, not what
    "search_type", "max_pages", "follow_details", "order_register",
    "order_title_plan", "method", "service",
    # operational ids the logs need (LR Business Gateway message, IDU session)
    "message_id", "session_id",
    # misc flags
    "headless", "screenshot",
})

#: JSON body keys (child maintenance) that are choices, not customer data.
NON_PERSONAL_BODY_KEYS = frozenset({
    "role", "income_frequency", "multiple_receiving_parents", "add_parent_names",
    "headless", "overnight_stays", "children_count",
})

#: Shortest value worth masking: shorter values (``A``, ``No``, ``12``) would
#: mask ordinary words and numbers in every line of the request.
MIN_LENGTH = 3

_SEP = r"(?:[\s+,_./\\-]|%20|%2C|%2F)*"
_SPLIT = re.compile(r"(?:[\s+,_./\\-]|%20|%2C|%2F)+", re.IGNORECASE)
_WORDS = re.compile(r"[\s,]+")
_NUMBER = re.compile(r"[+-]?\d+(?:\.\d+)?")
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d", "%d %m %Y")
_TEXT_START, _TEXT_END = r"(?<![A-Za-z0-9])", r"(?![A-Za-z0-9])"
_NUM_START, _NUM_END = r"(?<![\d.,])", r"(?!\d)"
_DATE_SEP = r"(?:[\s/._-]|%2F)?"


def new_request_id() -> str:
    """A fresh random request ID: 12 hex characters from the OS random source."""
    return secrets.token_hex(REQUEST_ID_BYTES)


# ── value -> regex alternatives ──────────────────────────────────────────────

def _number_alternatives(number: float) -> list:
    if number != number or number in (float("inf"), float("-inf")):  # NaN / inf
        return []
    forms = set()
    if float(number).is_integer():
        n = int(number)
        if len(str(abs(n))) < MIN_LENGTH:
            return []
        forms.update({str(n), f"{n:,}", f"{n}.0", f"{n:.2f}", f"{n:,.2f}"})
    else:
        forms.update({repr(float(number)), f"{number:.2f}", f"{number:,.2f}"})
        if len(f"{number:.2f}") < MIN_LENGTH + 1:
            return []
    return [_NUM_START + re.escape(f) + _NUM_END for f in forms]


def _date_alternatives(text: str) -> list:
    for fmt in _DATE_FORMATS:
        try:
            when = datetime.strptime(text, fmt)
        except ValueError:
            continue
        d, m, y = rf"0?{when.day}", rf"0?{when.month}", str(when.year)
        return [
            _TEXT_START + d + _DATE_SEP + m + _DATE_SEP + y + _TEXT_END,
            _TEXT_START + y + _DATE_SEP + m + _DATE_SEP + d + _TEXT_END,
        ]
    return []


def alternatives(value) -> list:
    """Regex sources matching ``value`` as it may appear in a log line:
    any case; spaces, ``+``, ``%20``, commas, dots, dashes, slashes or
    underscores (or nothing) between its parts; dates in day-first and
    year-first order; numbers with or without thousands separators and
    decimals. Each word of four or more characters (with a letter) of a
    several-word value is matched on its own too (a street, a surname).
    An empty list for values too short or of no use (booleans, None)."""
    if value is None or isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        return _number_alternatives(value)
    if not isinstance(value, str):
        return []
    text = value.strip()
    if len(text) < MIN_LENGTH:
        return []
    out = []
    if _NUMBER.fullmatch(text):
        # A number: its numeric forms, and the text as given (a leading zero,
        # as in a phone number, is kept). Not the text pattern below, which
        # would stop at a decimal point and leave "***.00".
        out.extend(_number_alternatives(float(text)))
        out.append(_NUM_START + re.escape(text) + _NUM_END)
        return out
    out.extend(_date_alternatives(text))
    parts = [p for p in _SPLIT.split(text) if p]
    if parts:
        out.append(_TEXT_START + _SEP.join(re.escape(p) for p in parts) + _TEXT_END)
    words = [w for w in _WORDS.split(text) if w]
    if len(words) > 1:
        for word in words:
            if len(word) >= 4 and any(c.isalpha() for c in word):
                out.append(_TEXT_START + re.escape(word) + _TEXT_END)
    return out


# ── the request's context ────────────────────────────────────────────────────

class RequestLogContext:
    """One request's ID and the inputs to mask while it is served."""

    __slots__ = ("request_id", "_sources", "_pattern", "_lock")

    def __init__(self, request_id: str | None = None):
        self.request_id = request_id or new_request_id()
        self._sources: set = set()
        self._pattern = None
        self._lock = threading.Lock()

    def register(self, *values) -> None:
        new = set()
        for value in values:
            new.update(alternatives(value))
        with self._lock:
            if new - self._sources:
                self._sources |= new
                ordered = sorted(self._sources, key=len, reverse=True)
                self._pattern = re.compile("|".join(ordered), re.IGNORECASE)

    @property
    def has_values(self) -> bool:
        return self._pattern is not None

    def redact(self, text):
        pattern = self._pattern
        if pattern is None or not isinstance(text, str) or not text:
            return text
        return pattern.sub(MASK, text)


_current: contextvars.ContextVar = contextvars.ContextVar(
    "scraper_request_log_context", default=None)


def current() -> RequestLogContext | None:
    return _current.get()


def current_request_id() -> str | None:
    ctx = _current.get()
    return ctx.request_id if ctx is not None else None


def begin_request(query_string=b"") -> RequestLogContext:
    """Start a request's log context in the CURRENT context (the request's
    own task): a new request ID, and the query-string values to mask."""
    ctx = RequestLogContext()
    _current.set(ctx)
    try:
        register_query_string(query_string, ctx)
    except Exception:
        pass
    return ctx


def register_query_string(query_string, ctx: RequestLogContext | None = None) -> None:
    ctx = ctx or _current.get()
    if ctx is None or not query_string:
        return
    if isinstance(query_string, bytes):
        query_string = query_string.decode("latin-1")
    params = parse_qsl(query_string, keep_blank_values=False)
    ctx.register(*(value for key, value in params if key not in NON_PERSONAL_PARAMS))
    # IDU sends the date of birth as dd / mm / yyyy: mask the whole date too.
    found = {key: value for key, value in params}
    dd, mm, yyyy = found.get("dd", ""), found.get("mm", ""), found.get("yyyy", "")
    if dd.isdigit() and mm.isdigit() and yyyy.isdigit():
        ctx.register(f"{yyyy}-{mm.zfill(2)}-{dd.zfill(2)}")


def register_sensitive(*values) -> None:
    """Mask these values in the current request's log lines (no-op outside a
    request)."""
    ctx = _current.get()
    if ctx is not None:
        try:
            ctx.register(*values)
        except Exception:
            pass


def register_payload(payload, skip_keys=NON_PERSONAL_BODY_KEYS) -> None:
    """Mask every string and number in a JSON body (nested lists and objects
    included) except under the keys in ``skip_keys``."""
    values = []

    def walk(node, key=None):
        if key in skip_keys:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, k)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v, key)
        elif isinstance(node, (str, int, float)) and not isinstance(node, bool):
            values.append(node)

    try:
        walk(payload)
    except Exception:
        return
    register_sensitive(*values)


# ── safe forms of page-derived values ─────────────────────────────────────────

def url_for_log(url) -> str:
    """Scheme and host of a URL only. A results or detail page URL can hold
    the search input (a postcode in the path, a name in the query), so lines
    show where the scraper was, never the full URL."""
    try:
        parts = urlsplit(str(url))
        if parts.scheme and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}/..."
    except Exception:
        pass
    return "<url>"


# ── the logging side ──────────────────────────────────────────────────────────

_EXC_FORMATTER = logging.Formatter()


class PrivacyFilter(logging.Filter):
    """Adds ``request_ctx`` to every record and masks the current request's
    inputs in its message, exception text and stack text. Never drops a
    record, never raises."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            ctx = _current.get()
            record.request_ctx = f" request_id={ctx.request_id}" if ctx is not None else ""
            if ctx is None or not ctx.has_values or record.name in UNMASKED_LOGGERS:
                return True
            if getattr(record, "_rr4_masked", False):
                return True
            message = record.getMessage()
            masked = ctx.redact(message)
            if masked != message:
                record.msg, record.args = masked, None
            if record.exc_info and not record.exc_text:
                record.exc_text = _EXC_FORMATTER.formatException(record.exc_info)
            if record.exc_text:
                record.exc_text = ctx.redact(record.exc_text)
            if record.stack_info:
                record.stack_info = ctx.redact(record.stack_info)
            record._rr4_masked = True
        except Exception:
            if not hasattr(record, "request_ctx"):
                try:
                    record.request_ctx = ""
                except Exception:
                    pass
        return True


def build_handler(stream=None) -> logging.Handler:
    """The app's stderr handler: :data:`LOG_FORMAT` and :class:`PrivacyFilter`."""
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter(LOG_FORMAT, defaults={"request_ctx": ""}))
    handler.addFilter(PrivacyFilter())
    return handler


def install_on_handlers(logger_names=("uvicorn", "uvicorn.error", "uvicorn.access")) -> int:
    """Add :class:`PrivacyFilter` to the handlers Uvicorn configured before
    the app was imported (its error log prints tracebacks). Their formats are
    unchanged. Returns how many handlers were given the filter."""
    added = 0
    for name in logger_names:
        for handler in list(logging.getLogger(name).handlers):
            if not any(isinstance(f, PrivacyFilter) for f in handler.filters):
                handler.addFilter(PrivacyFilter())
                added += 1
    return added
