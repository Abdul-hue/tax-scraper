"""Stage 4: request timing middleware (app/core/request_timing.py).

All requests are driven straight through the ASGI interface (no httpx, no
TestClient) or, in the last test, against `uvicorn main:app --workers 2` on
127.0.0.1. Only /core/health, /core/, a mocked IDU result route, 404s and
tiny in-test apps are called: no scraper, browser, mailbox, paid API or
external network call runs.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import dotenv  # noqa: E402

from app.core import request_timing  # noqa: E402
from app.core.request_timing import RequestTimingMiddleware, is_skipped  # noqa: E402

# ── sentinels: none of these may ever reach a timing line ─────────────────────
Q_USER = "SentinelS4User9c1"
Q_PASS = "Sentinel S4/Pass&7q?"
Q_OTP = "S4otp482913"
Q_NAME = "SentinelS4Surname"
PATH_PII = "SW1A1AA-SentinelS4PathName"
SESSION = "s4-session-5e5510n-7d2b"
HEADER_SECRET = "SentinelS4HeaderToken"
BODY_SECRET = "SentinelS4BodySecret"
CLIENT_IP = "203.0.113.77"
SENTINELS = [Q_USER, Q_PASS, Q_OTP, Q_NAME, PATH_PII, SESSION, HEADER_SECRET,
             BODY_SECRET, CLIENT_IP, "S4otp", "SentinelS4", "SW1A1AA"]
SENTINEL_QUERY = urlencode({"username": Q_USER, "password": Q_PASS, "otp": Q_OTP,
                            "surname": Q_NAME}).encode()

LINE = re.compile(r"request method=(?P<method>\S+) route=(?P<route>\S+) status=(?P<status>\d+) "
                  r"duration_ms=(?P<ms>\d+) outcome=(?P<outcome>ok|error|cancelled)")


# ── the real application, imported without the real .env or a root logging
#    change (production configures both in main.py; the subprocess test runs
#    that real configuration) ─────────────────────────────────────────────────
_MAIN = None


def main_module():
    global _MAIN
    if _MAIN is None:
        cwd = os.getcwd()
        os.chdir(BACKEND)            # main.py creates and mounts ./static
        try:
            with mock.patch.object(dotenv, "load_dotenv", lambda *a, **k: False), \
                    mock.patch.object(logging, "basicConfig", lambda *a, **k: None):
                import main as _imported
        finally:
            os.chdir(cwd)
        _MAIN = _imported
    return _MAIN


# ── ASGI driving helpers ──────────────────────────────────────────────────────
def http_scope(method="GET", path="/", query=b"", headers=None, client=(CLIENT_IP, 51515)):
    return {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
        "query_string": query, "root_path": "", "headers": headers or [],
        "client": client, "server": ("127.0.0.1", 7887),
    }


class Receiver:
    """Gives the body once, then waits for the end of the exchange."""

    def __init__(self, body=b""):
        self.body = body
        self.calls = 0
        self.finished = asyncio.Event()

    async def __call__(self):
        self.calls += 1
        if self.calls == 1:
            return {"type": "http.request", "body": self.body, "more_body": False}
        await self.finished.wait()
        return {"type": "http.disconnect"}


async def call(app, scope, body=b""):
    messages = []
    receiver = Receiver(body)

    async def send(message):
        messages.append(message)

    try:
        await app(scope, receiver, send)
    finally:
        receiver.finished.set()
    return messages, receiver


def run(app, *args, **kwargs):
    return asyncio.run(call(app, http_scope(*args, **kwargs)))[0]


def status_of(messages):
    return next(m["status"] for m in messages if m["type"] == "http.response.start")


def body_of(messages):
    return b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")


class TimingLog(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)

    @property
    def lines(self):
        return [r.getMessage() for r in self.records]


class _Base(unittest.TestCase):
    def setUp(self):
        self.log = TimingLog()
        self.logger = logging.getLogger("app.request_timing")
        self._level = self.logger.level
        self.logger.setLevel(logging.INFO)
        self.logger.addHandler(self.log)

    def tearDown(self):
        self.logger.removeHandler(self.log)
        self.logger.setLevel(self._level)
        everything = "\n".join(self.log.lines)
        for sentinel in SENTINELS:
            self.assertNotIn(sentinel, everything, "a sentinel reached a timing line")
        self.assertNotIn("?", everything, "a query string reached a timing line")

    def one_line(self):
        self.assertEqual(len(self.log.lines), 1, self.log.lines)
        match = LINE.fullmatch(self.log.lines[0])
        self.assertIsNotNone(match, self.log.lines[0])
        self.assertEqual(self.log.records[0].levelno, logging.INFO)
        return match


# ── unit: skip rule and method ────────────────────────────────────────────────
class SkipRuleTests(unittest.TestCase):
    def test_exact_prefix_boundaries(self):
        for path in ("/static", "/static/", "/static/screenshots/a.png",
                     "/files", "/files/", "/files/landregistry/T123.pdf",
                     "/files/screenshots/x.png"):
            self.assertTrue(is_skipped(path), path)
        for path in ("/staticx", "/static-old/a", "/filesystem", "/files-old/x", "/",
                     "/core/health", "/scrapers/static", "/api/files/x", "", "static/x"):
            self.assertFalse(is_skipped(path), path)

    def test_method_is_known_or_other(self):
        for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
            self.assertEqual(request_timing._method({"method": method}), method)
        for method in ("get", "SW1A1AA", "", None, "PROPFIND"):
            self.assertEqual(request_timing._method({"method": method}), "OTHER")


# ── the real main.app ─────────────────────────────────────────────────────────
class RealAppTests(_Base):
    @classmethod
    def setUpClass(cls):
        cls.app = main_module().app

    def stack(self):
        run(self.app, "GET", "/core/health")        # builds the middleware stack
        self.log.records.clear()
        chain, node = [], self.app.middleware_stack
        while node is not None and len(chain) < 20:
            chain.append(node)
            node = getattr(node, "app", None)
        return chain

    def timing_instance(self):
        found = [n for n in self.stack() if isinstance(n, RequestTimingMiddleware)]
        self.assertEqual(len(found), 1)
        return found[0]

    def test_registered_once_outside_cors(self):
        from fastapi.middleware.cors import CORSMiddleware
        classes = [m.cls for m in self.app.user_middleware]
        self.assertEqual(classes, [RequestTimingMiddleware, CORSMiddleware])
        chain = self.stack()
        names = [type(n).__name__ for n in chain]
        self.assertEqual(names[0], "ServerErrorMiddleware")
        at = names.index("RequestTimingMiddleware")
        self.assertIsInstance(chain[at + 1], CORSMiddleware)
        # Only framework middleware (FastAPI's ExceptionTelemetryMiddleware in
        # 0.162) sits between ServerErrorMiddleware and ours.
        self.assertNotIn("CORSMiddleware", names[:at])

    def test_health_line(self):
        messages = run(self.app, "GET", "/core/health")
        self.assertEqual(status_of(messages), 200)
        self.assertEqual(json.loads(body_of(messages)), {"status": "ok"})
        m = self.one_line()
        self.assertEqual((m["method"], m["route"], m["status"], m["outcome"]),
                         ("GET", "/core/health", "200", "ok"))

    def test_core_root_line(self):
        run(self.app, "GET", "/core/")
        self.assertEqual(self.one_line()["route"], "/core/")

    def test_prefixed_router_routes_log_their_full_templates(self):
        """The four routes of the routers included with a prefix (core_router
        at /core, auth_router at /auth). FastAPI 0.162 keeps included routers
        nested, so each matched route's own path lacks the prefix ("/health");
        the logged template must still be the full one. These endpoints only
        return fixed JSON."""
        from app.auth.router import router as auth_router
        from app.core.router import router as core_router
        own = {(sorted(r.methods)[0], r.path) for r in list(core_router.routes) + list(auth_router.routes)}
        self.assertEqual(own, {("GET", "/"), ("GET", "/health"), ("GET", "/login"), ("POST", "/register")})
        cases = [("GET", "/core/", {"module": "core", "status": "active"}),
                 ("GET", "/core/health", {"status": "ok"}),
                 ("GET", "/auth/login", {"message": "Login successful"}),
                 ("POST", "/auth/register", {"message": "Registration successful"})]
        for method, path, body in cases:
            with self.subTest(path=path):
                self.log.records.clear()
                messages = run(self.app, method, path, query=SENTINEL_QUERY)
                self.assertEqual(status_of(messages), 200)
                self.assertEqual(json.loads(body_of(messages)), body)
                m = self.one_line()
                self.assertEqual((m["method"], m["route"], m["status"], m["outcome"]),
                                 (method, path, "200", "ok"))
        self.log.records.clear()

    def test_template_lookup_runs_once_per_route(self):
        inner = self.timing_instance()
        with mock.patch.object(type(self.app), "url_path_for",
                               autospec=True, side_effect=type(self.app).url_path_for) as lookup:
            inner._templates.clear()
            for _ in range(5):
                run(self.app, "GET", "/core/health")
                run(self.app, "GET", "/auth/login")
        self.assertEqual(lookup.call_count, 2)
        self.assertEqual([LINE.fullmatch(l)["route"] for l in self.log.lines],
                         ["/core/health", "/auth/login"] * 5)

    def test_every_scraper_route_logs_its_full_template(self):
        """Every api_router route outside /files, matched by a real request
        shape (its own template, with a placeholder value for any parameter),
        is logged with exactly its template. Nothing runs: the endpoint is
        swapped for a stub before routing reaches it."""
        from fastapi.routing import APIRoute

        from app import urls
        from app.scrapers import service
        from scrapers.landregistry_bg import service as bg_service

        async def stub(scope, receive, send):
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        def must_not_run(*args, **kwargs):
            raise AssertionError("a real endpoint ran in a timing test")

        routes = [r for r in urls.api_router.routes
                  if isinstance(r, APIRoute) and not is_skipped(r.path)]
        self.assertGreaterEqual(len(routes), 18)
        with contextlib.ExitStack() as guard:
            # Fail-safe: should a stub ever not intercept, every service entry
            # point a route can reach raises instead of scraping or calling out.
            for module in (urls, service):
                for name in dir(module):
                    if name.startswith("run_") or name == "resolve_idu_method":
                        guard.enter_context(mock.patch.object(module, name, must_not_run))
            guard.enter_context(mock.patch.object(bg_service, "stored_result", must_not_run))
            for route in routes:
                guard.enter_context(mock.patch.object(route, "handle", stub))
            # The stub must be what routing reaches before anything else runs.
            probe = run(self.app, "GET", f"/scrapers/idu/result/{SESSION}")
            self.assertEqual(status_of(probe), 204, "route.handle was not intercepted")
            for route in routes:
                path = re.sub(r"\{[^}]+\}", "x", route.path)
                method = sorted(route.methods)[0]
                with self.subTest(route=route.path):
                    self.log.records.clear()
                    messages = run(self.app, method, path)
                    self.assertEqual(status_of(messages), 204)
                    m = self.one_line()
                    self.assertEqual((m["route"], m["method"]), (route.path, method))
        self.log.records.clear()

    def test_query_headers_and_client_never_logged(self):
        headers = [(b"authorization", f"Bearer {HEADER_SECRET}".encode()),
                   (b"cookie", f"s={HEADER_SECRET}".encode())]
        messages = run(self.app, "GET", "/core/health", query=SENTINEL_QUERY, headers=headers)
        self.assertEqual(status_of(messages), 200)
        m = self.one_line()
        self.assertEqual(m["route"], "/core/health")
        line = self.log.lines[0]
        for word in ("username", "password", "otp", "surname", "authorization", "cookie"):
            self.assertNotIn(word, line.lower())

    def test_path_parameter_logged_as_template(self):
        # The real route, with the service's file reads and expired-session
        # cleanup replaced: nothing on disk is touched.
        from app.scrapers import service
        with mock.patch.object(service, "_maybe_cleanup_sessions") as cleanup, \
                mock.patch.object(service, "_load_idu_result", return_value=None) as load:
            messages = run(self.app, "GET", f"/scrapers/idu/result/{SESSION}")
        load.assert_called_once_with(SESSION)
        cleanup.assert_called_once_with()
        self.assertEqual(status_of(messages), 200)
        self.assertEqual(json.loads(body_of(messages)),
                         {"status": "error", "message": "Session not found"})
        m = self.one_line()
        self.assertEqual(m["route"], "/scrapers/idu/result/{session_id}")

    def test_unmatched_path_logs_placeholder_only(self):
        messages = run(self.app, "GET", f"/{PATH_PII}/{Q_NAME}", query=SENTINEL_QUERY)
        self.assertEqual(status_of(messages), 404)
        m = self.one_line()
        self.assertEqual((m["route"], m["status"], m["outcome"]), ("<unmatched>", "404", "ok"))

    def test_unmatched_under_router_prefixes_logs_placeholder_only(self):
        # Inside an included router's prefix, and under real route prefixes.
        for path in (f"/core/{PATH_PII}", f"/auth/{PATH_PII}", f"/scrapers/{PATH_PII}",
                     f"/scrapers/idu/result/{SESSION}/{PATH_PII}", f"/core/health/{Q_NAME}"):
            with self.subTest(path=path):
                self.log.records.clear()
                messages = run(self.app, "GET", path, query=SENTINEL_QUERY)
                m = self.one_line()
                self.assertEqual(m["route"], "<unmatched>")
                self.assertEqual(m["status"], str(status_of(messages)))
                self.assertIn(m["status"], ("404", "307"))
        self.log.records.clear()

    def test_unmatched_slash_redirect_logs_placeholder(self):
        messages = run(self.app, "GET", "/core/health/")
        m = self.one_line()
        self.assertEqual(m["route"], "<unmatched>")
        self.assertEqual(m["status"], str(status_of(messages)))

    def test_unusual_method_is_not_logged_verbatim(self):
        messages = run(self.app, PATH_PII, "/core/health")
        self.assertEqual(status_of(messages), 405)
        m = self.one_line()
        self.assertEqual((m["method"], m["route"], m["status"]),
                         ("OTHER", "/core/health", "405"))

    def test_static_and_files_not_timed(self):
        for path in ("/static", "/static/screenshots/S4-none.png",
                     f"/files/landregistry/{PATH_PII}.pdf", f"/files/screenshots/{PATH_PII}.png"):
            messages = run(self.app, "GET", path)
            self.assertIn(status_of(messages), (404, 307), path)
        self.assertEqual(self.log.lines, [])

    def test_lookalike_prefixes_are_timed(self):
        run(self.app, "GET", "/staticx")
        run(self.app, "GET", "/files-old/x")
        self.assertEqual(len(self.log.lines), 2)
        for line in self.log.lines:
            self.assertEqual(LINE.fullmatch(line)["route"], "<unmatched>")

    def test_responses_identical_with_and_without_middleware(self):
        inner = self.timing_instance()
        cors = [(b"origin", b"http://192.168.80.52:2310")]
        preflight = cors + [(b"access-control-request-method", b"GET"),
                            (b"access-control-request-headers", b"content-type")]
        cases = [
            ("GET", "/core/health", b"", []),
            ("GET", "/core/", SENTINEL_QUERY, []),
            ("GET", "/core/health", b"", cors),
            ("OPTIONS", "/core/health", b"", preflight),
            ("OPTIONS", "/core/health", b"", [(b"origin", b"http://evil.example"),
                                              (b"access-control-request-method", b"GET")]),
            ("GET", f"/{PATH_PII}", SENTINEL_QUERY, cors),
            ("POST", "/core/health", b"", []),
            ("GET", "/core/health/", b"", []),
            ("HEAD", "/core/health", b"", []),
        ]
        for method, path, query, headers in cases:
            with self.subTest(method=method, path=path):
                with_mw = run(inner, method, path, query=query, headers=headers)
                without = run(inner.app, method, path, query=query, headers=headers)
                self.assertEqual(with_mw, without)
        self.assertEqual(len(self.log.lines), len(cases))


# ── a tiny in-test app: bodies, streaming, errors, cancellation, concurrency ──
def mini_app(**extra_routes):
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse, PlainTextResponse, StreamingResponse
    from starlette.routing import Route

    async def echo(request):
        return PlainTextResponse(await request.body())

    async def stream(request):
        async def chunks():
            for part in (b"one,", b"two,", b"three"):
                yield part
        return StreamingResponse(chunks(), media_type="text/plain")

    async def sleep(request):
        await asyncio.sleep(float(request.path_params["seconds"]))
        return JSONResponse({"slept": request.path_params["seconds"]})

    async def thread_sleep(request):
        seconds = float(request.path_params["seconds"])
        await asyncio.get_running_loop().run_in_executor(None, time.sleep, seconds)
        return JSONResponse({"slept": seconds})

    routes = [Route("/echo", echo, methods=["POST"]), Route("/stream", stream),
              Route("/sleep/{seconds}", sleep), Route("/thread/{seconds}", thread_sleep)]
    routes += [Route(path, endpoint) for path, endpoint in extra_routes.items()]
    return Starlette(routes=routes)


class RaisingApp:
    def __init__(self, exc, start_first=False):
        self.exc, self.start_first = exc, start_first

    async def __call__(self, scope, receive, send):
        if self.start_first:
            await send({"type": "http.response.start", "status": 200, "headers": []})
        raise self.exc


class RouteTemplateTests(_Base):
    """How the logged template is worked out: the public url_path_for with
    {name} placeholders, the route's own template as the only fallback, never
    the request path."""

    @staticmethod
    def fake_route(path="/items/{item_id}", name="item", params=("item_id",)):
        route = mock.Mock(spec=["path", "name", "param_convertors"])
        route.path, route.name = path, name          # Mock(name=...) would not set .name
        route.param_convertors = {p: object() for p in params}
        return route

    def test_full_template_from_url_path_for_placeholders(self):
        app = mock.Mock(spec=["url_path_for"])
        app.url_path_for.return_value = "/api/v1/items/{item_id}"
        route = self.fake_route()
        scope = {"route": route, "app": app, "path": f"/api/v1/items/{SESSION}"}
        self.assertEqual(request_timing._route_template(scope), "/api/v1/items/{item_id}")
        app.url_path_for.assert_called_once_with("item", item_id="{item_id}")

    def test_fallbacks_are_the_routes_own_template(self):
        route = self.fake_route()
        failing = mock.Mock(spec=["url_path_for"])
        failing.url_path_for.side_effect = RuntimeError("no such route")
        other = mock.Mock(spec=["url_path_for"])
        other.url_path_for.return_value = "/somewhere/else"        # a same-named route
        spaced = mock.Mock(spec=["url_path_for"])
        spaced.url_path_for.return_value = "/a b/items/{item_id}"
        for app in (failing, other, spaced, None):
            scope = {"route": route, "path": f"/x/{PATH_PII}"}
            if app is not None:
                scope["app"] = app
            with self.subTest(app=app):
                self.assertEqual(request_timing._route_template(scope), "/items/{item_id}")

    def test_no_route_or_no_template_is_unmatched(self):
        for scope in ({}, {"route": None}, {"route": mock.Mock(spec=["name"])},
                      {"route": self.fake_route(path="items")},
                      {"route": self.fake_route(path=None)}):
            self.assertEqual(request_timing._route_template(scope), "<unmatched>")

    def test_cache_works_with_unhashable_starlette_routes(self):
        from starlette.routing import Route

        async def endpoint(request):
            return None
        route = Route("/things/{thing}", endpoint, name="thing")
        with self.assertRaises(TypeError):
            hash(route)                               # Route defines __eq__
        app = mock.Mock(spec=["url_path_for"])
        app.url_path_for.return_value = "/v2/things/{thing}"
        cache = {}
        for _ in range(3):
            self.assertEqual(request_timing._route_template({"route": route, "app": app}, cache),
                             "/v2/things/{thing}")
        self.assertEqual(app.url_path_for.call_count, 1)
        self.assertEqual(list(cache.values()), [(route, "/v2/things/{thing}")])

    def test_starlette_mounts_and_shared_names(self):
        """A plain Starlette app (public Mount/Router API): templates under a
        mount come out whole; a second route reusing a name falls back to its
        own template; a non-string parameter falls back to its own template.
        A path that enters a Mount but matches nothing inside it is recorded by
        Starlette with the Mount as its route, so the mount's own prefix (code)
        is logged; in main.app the only Mount, /static, is not timed."""
        from starlette.applications import Starlette
        from starlette.responses import PlainTextResponse
        from starlette.routing import Mount, Route

        async def ok(request):
            return PlainTextResponse("ok")
        app = Starlette(routes=[
            Route("/ping", ok, name="ping"),
            Mount("/api/v1", routes=[
                Route("/items/{item_id}", ok, name="item"),
                Route("/pong", ok, name="ping"),               # name already used
                Route("/orders/{order_id:int}", ok, name="order"),
            ]),
        ])
        mw = RequestTimingMiddleware(app)
        cases = [("/ping", "/ping"), (f"/api/v1/items/{PATH_PII}", "/api/v1/items/{item_id}"),
                 ("/api/v1/pong", "/pong"), ("/api/v1/orders/123456", "/orders/{order_id:int}"),
                 (f"/api/v1/{PATH_PII}", "/api/v1"), (f"/{PATH_PII}", "<unmatched>")]
        for path, expected in cases:
            with self.subTest(path=path):
                self.log.records.clear()
                run(mw, "GET", path)
                self.assertEqual(self.one_line()["route"], expected)
        self.log.records.clear()


class PassThroughTests(_Base):
    def test_request_body_reaches_the_app_unread(self):
        inner = mini_app()
        body = f"payload {BODY_SECRET}".encode()
        with_mw, rcv_with = asyncio.run(call(RequestTimingMiddleware(inner),
                                             http_scope("POST", "/echo"), body))
        without, rcv_without = asyncio.run(call(inner, http_scope("POST", "/echo"), body))
        self.assertEqual(body_of(with_mw), body)
        self.assertEqual(with_mw, without)
        self.assertEqual(rcv_with.calls, rcv_without.calls)
        self.assertEqual(self.one_line()["route"], "/echo")

    def test_streaming_messages_pass_through_unchanged(self):
        inner = mini_app()
        seen = []

        async def go():
            async def send(message):
                seen.append(message)
            await RequestTimingMiddleware(inner)(http_scope("GET", "/stream"), Receiver(), send)
        asyncio.run(go())
        bodies = [m["body"] for m in seen if m["type"] == "http.response.body" and m.get("body")]
        self.assertEqual(bodies, [b"one,", b"two,", b"three"])
        self.assertEqual(seen, run(inner, "GET", "/stream"))
        self.assertEqual(self.one_line()["route"], "/stream")

    def test_message_objects_are_forwarded_as_is(self):
        sent_by_app = []

        async def app(scope, receive, send):
            for message in ({"type": "http.response.start", "status": 201, "headers": [(b"x", b"1")]},
                            {"type": "http.response.body", "body": b"a", "more_body": True},
                            {"type": "http.response.body", "body": b""}):
                sent_by_app.append(message)
                await send(message)
        messages = run(RequestTimingMiddleware(app), "GET", "/x")
        self.assertEqual(len(messages), 3)
        for got, original in zip(messages, sent_by_app):
            self.assertIs(got, original)
        self.assertEqual(self.one_line()["status"], "201")

    def test_non_http_scopes_pass_through_silently(self):
        calls = []

        async def app(scope, receive, send):
            calls.append(scope["type"])

        async def go():
            mw = RequestTimingMiddleware(app)
            for kind in ("lifespan", "websocket"):
                await mw({"type": kind, "path": "/core/health"}, None, None)
        asyncio.run(go())
        self.assertEqual(calls, ["lifespan", "websocket"])
        self.assertEqual(self.log.lines, [])


class FailureTests(_Base):
    def test_exception_before_response_is_reraised_and_logged_as_500(self):
        exc = RuntimeError(f"boom {BODY_SECRET}")
        with self.assertRaises(RuntimeError) as ctx:
            run(RequestTimingMiddleware(RaisingApp(exc)), "GET", "/x")
        self.assertIs(ctx.exception, exc)
        m = self.one_line()
        self.assertEqual((m["status"], m["outcome"]), ("500", "error"))

    def test_exception_after_response_start_keeps_sent_status(self):
        exc = ValueError("late")
        with self.assertRaises(ValueError) as ctx:
            run(RequestTimingMiddleware(RaisingApp(exc, start_first=True)), "GET", "/x")
        self.assertIs(ctx.exception, exc)
        m = self.one_line()
        self.assertEqual((m["status"], m["outcome"]), ("200", "error"))

    def test_real_app_error_still_reaches_server_error_middleware(self):
        async def broken(request):
            raise RuntimeError("route failed")
        from starlette.applications import Starlette
        from starlette.routing import Route
        app = Starlette(routes=[Route("/broken", broken)])
        app.add_middleware(RequestTimingMiddleware)
        sent = []

        async def go():
            async def send(message):
                sent.append(message)
            with self.assertRaises(RuntimeError):
                await app(http_scope("GET", "/broken"), Receiver(), send)
        asyncio.run(go())
        self.assertEqual(status_of(sent), 500)          # ServerErrorMiddleware's 500
        m = self.one_line()
        self.assertEqual((m["route"], m["status"], m["outcome"]), ("/broken", "500", "error"))

    def test_cancellation_is_reraised_and_logged(self):
        started = asyncio.Event

        async def go():
            ready = started()

            async def forever(scope, receive, send):
                ready.set()
                await asyncio.sleep(3600)

            async def send(message):
                pass
            task = asyncio.ensure_future(
                RequestTimingMiddleware(forever)(http_scope("GET", "/x"), Receiver(), send))
            await ready.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertTrue(task.cancelled())
        asyncio.run(go())
        m = self.one_line()
        self.assertEqual((m["status"], m["outcome"]), ("0", "cancelled"))

    def test_http_exception_inside_app_logs_its_status(self):
        from starlette.exceptions import HTTPException

        async def missing(request):
            raise HTTPException(status_code=404, detail=f"File not found: {PATH_PII}")
        messages = run(RequestTimingMiddleware(mini_app(**{"/missing/{name}": missing})),
                       "GET", f"/missing/{PATH_PII}")
        self.assertEqual(status_of(messages), 404)
        m = self.one_line()
        self.assertEqual((m["route"], m["status"], m["outcome"]), ("/missing/{name}", "404", "ok"))

    def test_logging_failure_never_fails_a_request(self):
        inner = mini_app()
        with mock.patch.object(request_timing.logger, "info", side_effect=OSError("disk full")):
            with_mw = run(RequestTimingMiddleware(inner), "POST", "/echo")
        self.assertEqual(with_mw, run(inner, "POST", "/echo"))

    def test_logging_failure_never_replaces_the_apps_exception(self):
        exc = RuntimeError("original")
        with mock.patch.object(request_timing.logger, "info", side_effect=OSError("disk full")):
            with self.assertRaises(RuntimeError) as ctx:
                run(RequestTimingMiddleware(RaisingApp(exc)), "GET", "/x")
        self.assertIs(ctx.exception, exc)

    def test_broken_log_handler_never_fails_a_request(self):
        class Broken(logging.Handler):
            def emit(self, record):
                raise OSError("handler broke")
        broken = Broken()
        self.logger.addHandler(broken)
        try:
            with mock.patch.object(logging, "raiseExceptions", False):
                messages = run(RequestTimingMiddleware(mini_app()), "GET", "/stream")
        finally:
            self.logger.removeHandler(broken)
        self.assertEqual(status_of(messages), 200)


class ConcurrencyTests(_Base):
    def _overlap(self, prefix):
        app = RequestTimingMiddleware(mini_app())
        delays = {"0.45": 450, "0.05": 50, "0.25": 250}

        async def go():
            begin = time.perf_counter()
            await asyncio.gather(*(call(app, http_scope("GET", f"/{prefix}/{d}")) for d in delays))
            return time.perf_counter() - begin
        elapsed = asyncio.run(go())
        self.assertLess(elapsed, 0.45 + 0.05 + 0.25, "the requests did not overlap")
        lines = [LINE.fullmatch(line) for line in self.log.lines]
        self.assertEqual(len(lines), 3)
        self.assertEqual([m["route"] for m in lines], [f"/{prefix}/{{seconds}}"] * 3)
        durations = sorted(int(m["ms"]) for m in lines)
        for got, expected in zip(durations, sorted(delays.values())):
            self.assertGreaterEqual(got, expected - 20)
            self.assertLess(got, expected + 200)

    def test_overlapping_async_requests_are_timed_independently(self):
        self._overlap("sleep")

    def test_overlapping_executor_jobs_are_timed_independently(self):
        # The scrapers run in run_in_executor threads, as here.
        self._overlap("thread")


# ── the real server: uvicorn main:app --workers 2 on 127.0.0.1 ────────────────
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(url: str, timeout: float = 5.0) -> int:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _kill(pid: int) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
    else:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


class UvicornTwoWorkerTimingTest(unittest.TestCase):
    """The production command on a free localhost port: the real logging setup,
    the real middleware order, the Stage 1 access filter, two workers. Only
    /core/, /core/health and paths that 404 are requested."""

    N_HEALTH = 8
    N_UNMATCHED = 4

    def test_timing_lines_from_two_workers(self):
        port = _free_port()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log_path = Path(tmp.name) / "uvicorn.log"
        # The app's lifespan (Phase 2) creates lock files: a private directory,
        # never backend/output/locks.
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1", LOG_LEVEL="INFO",
                   SCRAPER_LOCK_DIR=str(Path(tmp.name) / "locks"))
        # Windows: the server gets its own (hidden) console and is stopped with
        # taskkill, never a console break. Uvicorn stops its workers with
        # os.kill(worker, CTRL_BREAK_EVENT); a worker is not a process-group
        # leader, so on a shared console that break can reach every process on
        # it, this test runner included.
        kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} \
            if os.name == "nt" else {"start_new_session": True}
        cmd = [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1",
               "--port", str(port), "--workers", "2"]
        base = f"http://127.0.0.1:{port}"
        query = SENTINEL_QUERY.decode()

        with open(log_path, "wb") as out:
            proc = subprocess.Popen(cmd, cwd=BACKEND, stdout=out, stderr=subprocess.STDOUT,
                                    env=env, **kwargs)
        worker_pids: list[int] = []
        try:
            deadline = time.monotonic() + 120
            while True:
                self.assertIsNone(proc.poll(), "uvicorn exited during startup")
                try:
                    if _get(f"{base}/core/", timeout=2) == 200:
                        break
                except OSError:
                    pass
                self.assertLess(time.monotonic(), deadline, "uvicorn did not start in time")
                time.sleep(0.5)
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                if log_path.read_text(encoding="utf-8", errors="replace") \
                        .count("Application startup complete") >= 2:
                    break
                time.sleep(0.5)
            for _ in range(self.N_HEALTH):
                self.assertEqual(_get(f"{base}/core/health?{query}"), 200)
            for _ in range(self.N_UNMATCHED):
                # Uvicorn's own access line still shows this path (it always
                # has); the timing line must not.
                self.assertEqual(_get(f"{base}/{PATH_PII}?{query}"), 404)
            self.assertEqual(_get(f"{base}/files/landregistry/{PATH_PII}.pdf?{query}"), 404)
            self.assertEqual(_get(f"{base}/files/screenshots/{PATH_PII}.png"), 404)
            self.assertEqual(_get(f"{base}/static/screenshots/{PATH_PII}.png"), 404)
            time.sleep(1.0)
        finally:
            text = log_path.read_text(encoding="utf-8", errors="replace")
            worker_pids = [int(p) for p in re.findall(r"Started server process \[(\d+)\]", text)]
            if os.name == "nt":
                _kill(proc.pid)                  # taskkill /T /F: the whole tree
            else:
                proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                _kill(proc.pid)
                proc.wait(timeout=10)
            for pid in worker_pids:
                if _pid_alive(pid):
                    _kill(pid)

        text = log_path.read_text(encoding="utf-8", errors="replace")
        self.assertGreaterEqual(text.count("Started server process"), 2, "expected two workers")
        timing = [l for l in text.splitlines() if " - app.request_timing - " in l]
        self.assertGreaterEqual(len(set(worker_pids)), 2, "expected two worker processes")
        full = re.compile(r"\S+ \S+ - app\.request_timing - INFO - " + LINE.pattern)
        for line in timing:
            self.assertRegex(line, full)
        health_t, root_t = "/core/health", "/core/"
        routes = [LINE.search(l)["route"] for l in timing]
        self.assertEqual(routes.count(health_t), self.N_HEALTH)
        self.assertEqual(routes.count("<unmatched>"), self.N_UNMATCHED)
        self.assertEqual(set(routes) - {root_t, health_t, "<unmatched>"}, set(),
                         "a /files or /static request was timed")
        health = [LINE.search(l) for l in timing if f"route={health_t} " in l]
        self.assertEqual(len(health), self.N_HEALTH)
        self.assertTrue(all(m["status"] == "200" and m["outcome"] == "ok" for m in health))
        unmatched = [LINE.search(l) for l in timing if "route=<unmatched>" in l]
        self.assertTrue(all(m["status"] == "404" for m in unmatched))

        joined = "\n".join(timing)
        for sentinel in SENTINELS:
            self.assertNotIn(sentinel, joined, "a sentinel reached a timing line")
        self.assertNotIn("?", joined)
        # Stage 1 is intact: the access lines are still there, path only.
        access = [l for l in text.splitlines() if '"GET /core/health HTTP/1.1" 200' in l]
        self.assertEqual(len(access), self.N_HEALTH)
        for secret in (Q_USER, Q_OTP, Q_NAME, "S4%2FPass", "password="):
            self.assertNotIn(secret, text, "a query value reached the process output")
        for pid in worker_pids:
            self.assertFalse(_pid_alive(pid), f"uvicorn worker {pid} was left running")

        # The offline script reads this real output: one group per template.
        import importlib.util
        spec = importlib.util.spec_from_file_location("job_stats_s4", BACKEND / "tools" / "job_stats.py")
        job_stats = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(job_stats)
        summary = job_stats.summarise(text.splitlines())
        self.assertEqual(summary["malformed"], 0)
        self.assertEqual(summary["records"], len(timing))
        self.assertEqual(summary["groups"]["request GET /core/health"]["count"], self.N_HEALTH)
        self.assertEqual(summary["groups"]["request GET <unmatched>"]["count"], self.N_UNMATCHED)
        self.assertEqual(set(summary["groups"]) - {"request GET /core/", "request GET /core/health",
                                                   "request GET <unmatched>"}, set())


if __name__ == "__main__":
    unittest.main()
