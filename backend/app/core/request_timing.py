"""Request timing (Stage 4): one log line per API request.

    request method=GET route=/scrapers/idu status=200 duration_ms=48213 outcome=ok

What the line holds, and why nothing else:

* ``route`` is the matched route TEMPLATE (``/scrapers/idu/result/{session_id}``),
  never the request path. The path can hold a session id, and a mistyped URL
  can hold anything (a postcode, a name). Requests that match no route are
  logged as ``<unmatched>``. The full template, router prefix included
  (``/core/health``), comes from the public ``app.url_path_for(name, ...)``
  with each path parameter given its own ``{name}`` placeholder: only the
  route's name and parameter names are used, both from the code. (FastAPI
  0.162 keeps included routers nested, so the matched route's own ``path``
  lacks its router's prefix.) If that lookup fails, or gives a path that does
  not end with the route's own template (two routes sharing a name), the
  route's own template is used: still code, never the request path.
* No query string (it carries passwords, OTP codes, names, postcodes, plates,
  salaries), no headers, no body, no client address.
* ``method`` is one of the standard HTTP methods, otherwise ``OTHER``: the
  method is free text sent by the client.
* ``status`` is the status the app sent. ``500`` when the app raised before
  sending a response (Starlette's ServerErrorMiddleware, outside this one,
  then sends that 500); ``0`` when the request was cancelled before a
  response started.
* ``outcome`` is ``ok``, ``error`` (the app raised) or ``cancelled``.
* ``duration_ms`` is wall time from the request reaching this middleware to
  the app returning (the response has been handed to the server by then).
  If the client went away first (nginx gives up after 300 s), Uvicorn drops
  the late response silently, so the line still shows the app's status and
  full duration; the client never saw it.

Paths under ``/static`` and ``/files`` are not timed (files, not API calls; their
names can hold title numbers or postcodes).

This is plain ASGI on purpose (not ``@app.middleware("http")``): it never reads
or changes a message, so bodies, streaming and file responses pass through as
they are, and every exception or cancellation is re-raised unchanged. A
failure to write the log line never fails the request.

There is no shared state, lock or background task: each Uvicorn worker logs
its own requests.

RR4: each timed request also starts its log context here (a random request
ID added to the end of every line logged while serving it, and its inputs
masked in them); see ``app/core/log_privacy.py``. The line above is never
masked (code-defined tokens and numbers only).
"""
from __future__ import annotations

import asyncio
import logging
import time

from app.core import log_privacy

logger = logging.getLogger("app.request_timing")

UNMATCHED = "<unmatched>"
OTHER_METHOD = "OTHER"
SKIPPED_PREFIXES = ("/static", "/files")
_KNOWN_METHODS = frozenset(
    {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"}
)


def is_skipped(path: str) -> bool:
    """True for ``/static``, ``/static/...``, ``/files`` and ``/files/...`` only
    (``/staticx`` or ``/files-old`` are still timed)."""
    for prefix in SKIPPED_PREFIXES:
        if path == prefix or path.startswith(prefix + "/"):
            return True
    return False


def _full_template(app, route, own: str) -> str:
    """The route's template with its router prefixes, from the public
    ``url_path_for``; ``own`` (the route's own template) when that cannot be
    established."""
    try:
        name = getattr(route, "name", None)
        params = {key: "{" + key + "}" for key in getattr(route, "param_convertors", {}) or {}}
        full = str(app.url_path_for(name, **params))
    except Exception:
        return own
    if full.startswith("/") and full.endswith(own) and " " not in full:
        return full
    return own


def _route_template(scope, cache=None) -> str:
    """The full template of the route the router matched (it records the route
    on this same scope dict), or ``<unmatched>``. Never the request path."""
    route = scope.get("route")
    own = getattr(route, "path", None)
    if not (isinstance(own, str) and own.startswith("/")):
        return UNMATCHED
    # Keyed by id(): Starlette routes define __eq__ and are unhashable. The
    # route is kept in the value, so its id cannot be reused while cached.
    if cache is not None:
        hit = cache.get(id(route))
        if hit is not None and hit[0] is route:
            return hit[1]
    app = scope.get("app")
    template = _full_template(app, route, own) if app is not None else own
    if cache is not None:
        cache[id(route)] = (route, template)
    return template


def _method(scope) -> str:
    method = scope.get("method")
    return method if method in _KNOWN_METHODS else OTHER_METHOD


class RequestTimingMiddleware:
    def __init__(self, app):
        self.app = app
        # id(route) -> (route, full template); one entry per route in the code
        self._templates: dict = {}

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or is_skipped(scope.get("path", "")):
            await self.app(scope, receive, send)
            return

        # RR4: a random request ID for this request's log lines, and its
        # query-string inputs masked in them (app/core/log_privacy.py). Set in
        # this request's own task, so Uvicorn's own error line for it is
        # covered too; never reset into another request.
        try:
            log_privacy.begin_request(scope.get("query_string", b""))
        except Exception:
            pass

        start = time.perf_counter()
        status = 0

        async def send_and_note_status(message):
            nonlocal status
            if message.get("type") == "http.response.start":
                status = message.get("status", 0)
            await send(message)

        outcome = "ok"
        try:
            await self.app(scope, receive, send_and_note_status)
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        except BaseException:
            outcome = "error"
            if not status:
                status = 500
            raise
        finally:
            _log(scope, status, start, outcome, self._templates)


def _log(scope, status, start, outcome, cache=None) -> None:
    try:
        duration_ms = int(round((time.perf_counter() - start) * 1000))
        logger.info(
            "request method=%s route=%s status=%d duration_ms=%d outcome=%s",
            _method(scope), _route_template(scope, cache), int(status), duration_ms, outcome,
        )
    except Exception:
        pass   # a timing line is never worth failing a request
