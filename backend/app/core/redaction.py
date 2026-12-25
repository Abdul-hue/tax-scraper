"""Keep credentials out of logs and error responses (Stage 1).

Two pieces, both text-only (no response key or log structure changes):

* :func:`redact` masks known credential values in text that is logged or
  returned to the caller: the request's own username / password and the
  server's env fallbacks (``CREDENTIAL_ENV_VARS``). It is applied
  unconditionally wherever the LR portal, IDU sync and ``/idu/start`` routes
  return or log exception text or a traceback, because nobody can know in
  advance what a Playwright error message will echo (a URL, a call log).

* :class:`StripQueryFromAccessLog` removes the query string from the path in
  Uvicorn's access log. The LR and IDU routes accept credentials as query
  parameters (``/scrapers/landregistry?username=...&password=...``); CAT does
  not send them (it relies on the server's env credentials), but any other
  caller may, and CAT's own query strings carry personal data. Uvicorn logs the
  full path. nginx's own access log is NOT covered by this (see the guide,
  Stage 1 step 7).
"""
from __future__ import annotations

import logging
import os
from typing import Any, Iterable
from urllib.parse import quote, quote_plus

#: Env vars whose values are credentials on the routes that use :func:`redact`.
CREDENTIAL_ENV_VARS = (
    "LAND_REGISTRY_USERNAME",
    "LAND_REGISTRY_PASSWORD",
    "IDU_USERNAME",
    "IDU_PASSWORD",
    "OTP_EMAIL_PASS",
)

MASK = "***"

#: Values shorter than this are not masked: replacing every "ab" in a
#: traceback would wreck it, and such a value is not a real credential.
MIN_SECRET_LENGTH = 4


def _variants(value: str) -> Iterable[str]:
    """The forms a credential can take in text: as given, stripped (the LR
    scraper strips whitespace), and URL-encoded (it may sit in a URL)."""
    for v in {value, value.strip()}:
        yield v
        yield quote(v, safe="")
        yield quote_plus(v)


def _secrets(values: Iterable[Any]) -> list[str]:
    found = set()
    candidates = list(values) + [os.getenv(name, "") for name in CREDENTIAL_ENV_VARS]
    for value in candidates:
        if not isinstance(value, str) or not value:
            continue
        for v in _variants(value):
            if len(v) >= MIN_SECRET_LENGTH:
                found.add(v)
    # Longest first, so a password that contains the username is masked whole.
    return sorted(found, key=len, reverse=True)


def redact(text: Any, *values: Any) -> Any:
    """`text` with every credential in `values` and in ``CREDENTIAL_ENV_VARS``
    replaced by ``***``. Anything that is not a string is returned unchanged,
    so a ``None`` error stays ``None``."""
    if not isinstance(text, str) or not text:
        return text
    for secret in _secrets(values):
        text = text.replace(secret, MASK)
    return text


def redact_fields(result: Any, *values: Any, fields: Iterable[str] = ("error", "traceback", "message")) -> Any:
    """A copy of the dict `result` with the text in `fields` redacted. Keys and
    every other value are kept as they are; a non-dict is returned unchanged."""
    if not isinstance(result, dict):
        return result
    out = dict(result)
    for key in fields:
        if isinstance(out.get(key), str):
            out[key] = redact(out[key], *values)
    return out


# ── Uvicorn access log ────────────────────────────────────────────────────────

class StripQueryFromAccessLog(logging.Filter):
    """Drop the query string from the path Uvicorn's access log records.

    Uvicorn (``protocols/http/h11_impl.py`` and ``httptools_impl.py``) logs
    ``'%s - "%s %s HTTP/%s" %d'`` with ``args = (client_addr, method,
    full_path, http_version, status_code)``. Only ``args[2]`` is changed, and
    only when the record has exactly that shape; anything else passes through
    untouched. The filter never drops a record."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            args = record.args
            if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str) and "?" in args[2]:
                record.args = args[:2] + (args[2].split("?", 1)[0],) + args[3:]
        except Exception:  # a logging filter must never break logging
            pass
        return True


def install_access_log_filter() -> None:
    """Add :class:`StripQueryFromAccessLog` to the ``uvicorn.access`` logger,
    once. Uvicorn configures logging in each worker before it imports the
    app, and ``dictConfig`` does not remove filters, so a filter added at
    import time of ``main`` applies in every worker."""
    access_logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, StripQueryFromAccessLog) for f in access_logger.filters):
        access_logger.addFilter(StripQueryFromAccessLog())
