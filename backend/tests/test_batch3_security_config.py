"""Batch 3 (2026-12-25): security, logging privacy and configuration reliability.

Offline: no network, no browser, no credentials, no Docker, no paid call.
``deploy.sh`` is only read, never run.

RR3  ``.dockerignore``: the build context leaves out ``backend/static/``, every
     ``.env`` variant except ``backend/.env.example``, ``frontend/node_modules/``
     and ``frontend/dist/``; the proxy list is deliberately still included. The
     rules are checked with a port of Docker's own matcher
     (moby/patternmatcher, as ``docker build`` applies ``.dockerignore``),
     against named paths and against the real working tree.
RR4  Logging privacy (``app/core/log_privacy.py``): a random request ID on every
     line logged while a request is served (request-timing line, job line,
     the job thread's lines); the request's inputs masked at INFO, WARNING and
     ERROR, in exception and stack text, in the job thread; nothing changed
     outside a request. End to end through the real app (``main.app`` with the
     Phase 2 fakes), plus the scraper source fixes.
RR6  The five IDU whole-number settings: defaults, valid values kept, invalid
     values -> default and one configuration ERROR that names the variable,
     never the value; the IDU modules always import.
RR7  ``deploy.sh`` is marked obsolete and unsafe and stops at its first command;
     README documents the manual deployment.

Run from backend/:
    python -m pytest -q -p no:cacheprovider tests/test_batch3_security_config.py
"""
from __future__ import annotations

import asyncio
import contextvars
import io
import json
import logging
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
TESTS = Path(__file__).resolve().parent
for _p in (str(BACKEND), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.core import log_privacy as lp  # noqa: E402
from scrapers.common.env_settings import IntSetting, env_int, parse_int_setting  # noqa: E402


# ═════════════════════════════════════════════════════════════════════════════
# RR3 -- .dockerignore, with Docker's own matching rules
# ═════════════════════════════════════════════════════════════════════════════

def _docker_regex(pattern: str) -> re.Pattern:
    """moby/patternmatcher Pattern.compile, for "/" as the separator."""
    out = "^"
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "*":
            if i + 1 < len(pattern) and pattern[i + 1] == "*":
                i += 1
                if i + 1 < len(pattern) and pattern[i + 1] == "/":
                    i += 1
                if i + 1 >= len(pattern):
                    out += ".*"
                else:
                    out += "(.*/)?"
            else:
                out += "[^/]*"
        elif ch == "?":
            out += "[^/]"
        elif ch == "\\":
            i += 1
            if i < len(pattern):
                out += re.escape(pattern[i])
        elif ch in ".$+()|{}^":
            out += "\\" + ch
        else:
            out += ch
        i += 1
    return re.compile(out + "$")


def _read_dockerignore(text: str) -> list:
    """moby/patternmatcher/ignorefile.ReadAll: (regex, exclusion, pattern)."""
    patterns = []
    for n, raw in enumerate(text.splitlines()):
        if n == 0:
            raw = raw.lstrip("\ufeff")
        if raw.startswith("#"):
            continue
        line = raw.strip()
        if not line:
            continue
        exclusion = line.startswith("!")
        if exclusion:
            line = line[1:].strip()
        if line:
            line = posixpath.normpath(line)
            if len(line) > 1 and line.startswith("/"):
                line = line[1:]
        patterns.append((_docker_regex(line), exclusion, line))
    return patterns


class DockerIgnore:
    def __init__(self, text: str):
        self.patterns = _read_dockerignore(text)

    def ignored(self, path: str) -> bool:
        """PatternMatcher.MatchesOrParentMatches: last matching line wins; a
        pattern also matches a file when it matches one of its parent dirs."""
        path = posixpath.normpath(path)
        parent = posixpath.dirname(path) or "."
        dirs = parent.split("/") if parent != "." else []
        matched = False
        for regex, exclusion, _ in self.patterns:
            if exclusion != matched:
                continue
            hit = bool(regex.match(path))
            if not hit:
                for k in range(len(dirs)):
                    if regex.match("/".join(dirs[:k + 1])):
                        hit = True
                        break
            if hit:
                matched = not exclusion
        return matched

    def may_reinclude_under(self, directory: str) -> bool:
        prefix = directory.rstrip("/") + "/"
        return any(exc and (p.startswith(prefix) or "*" in p) for _, exc, p in self.patterns)


DOCKERIGNORE = REPO / ".dockerignore"
# What the Dockerfile COPYs from the context (the rest is never used).
COPY_SOURCES = ("frontend", "backend", "nginx.conf", "supervisord.conf")


def _context_files(rules: DockerIgnore) -> list:
    """Files of the COPY sources that reach the build context."""
    out = []
    for source in COPY_SOURCES:
        top = REPO / source
        if top.is_file():
            if not rules.ignored(source):
                out.append(source)
            continue
        for root, dirnames, filenames in os.walk(top):
            rel_root = Path(root).relative_to(REPO).as_posix()
            keep = []
            for d in dirnames:
                rel = f"{rel_root}/{d}"
                if rules.ignored(rel) and not rules.may_reinclude_under(rel):
                    continue
                keep.append(d)
            dirnames[:] = keep
            for f in filenames:
                rel = f"{rel_root}/{f}"
                if not rules.ignored(rel):
                    out.append(rel)
    return out


@unittest.skipUnless(DOCKERIGNORE.exists(), "no .dockerignore in this checkout")
class DockerIgnoreTests(unittest.TestCase):
    """RR3."""

    @classmethod
    def setUpClass(cls):
        cls.rules = DockerIgnore(DOCKERIGNORE.read_text(encoding="utf-8"))

    def test_matcher_follows_docker_semantics(self):
        """The port agrees with Docker's documented behaviour on known cases."""
        rules = DockerIgnore("**/*.pem\nbackend/certs/\n**/.env.*\n!backend/.env.example\n*.md\n!README.md\n")
        for path, ignored in (
            ("a.pem", True), ("x/y/a.pem", True), ("a.pem.txt", False),
            ("backend/certs/x/y.crt", True), ("backend/certsx/y", False),
            (".env.deploy", True), ("backend/.env.local", True), ("backend/.env.example", False),
            ("frontend/.env.example", True), ("backend/.env", False),
            ("CHANGES.md", True), ("README.md", False), ("docs/x.md", False),
        ):
            with self.subTest(path=path):
                self.assertEqual(rules.ignored(path), ignored)

    def test_required_exclusions(self):
        for path in (
            "backend/static/screenshots/evidence_20261225_101500_ab12cd34.png",
            "backend/static/pdfs/BG_T1_register_20261225.pdf",
            "backend/static/anything.txt",
            "backend/.env", ".env", "frontend/.env",
            "backend/.env.local", "backend/.env.production", "backend/.env.deploy",
            ".env.deploy", ".env.staging", "frontend/.env.local",
            "frontend/node_modules/react/index.js", "frontend/node_modules/.bin/vite",
            "frontend/dist/index.html", "frontend/dist/assets/index-abc.js",
            "backend/certs/client.pem", "backend/x.key", "backend/a.pfx", "backend/b.p12",
            "backend/venv/Lib/site.py", "backend/output/sessions/idu_session.json",
            "backend/downloads/x.pdf", "backend/chrome_profile/Default/Cookies",
            "backend/debug/counciltax_last.html", "backend/app/__pycache__/x.pyc",
        ):
            with self.subTest(path=path):
                self.assertTrue(self.rules.ignored(path), f"{path} would reach the image")

    def test_required_inclusions(self):
        for path in (
            "backend/.env.example", "backend/main.py", "backend/requirements.txt",
            "backend/app/core/log_privacy.py", "backend/scrapers/idu/scraper.py",
            "frontend/package.json", "frontend/package-lock.json", "frontend/src/App.jsx",
            "frontend/index.html", "frontend/vite.config.js", "nginx.conf", "supervisord.conf",
            "Dockerfile", "docker-compose.yml",
            # Deliberately still included (RR3: proxy handling is a separate decision).
            "backend/webshare_100_proxies.txt",
        ):
            with self.subTest(path=path):
                self.assertFalse(self.rules.ignored(path), f"{path} would be left out of the image")

    def test_exception_for_the_template_comes_after_the_env_rule(self):
        """Last match wins: the template's exception must follow ``**/.env.*``."""
        lines = [p for _, _, p in self.rules.patterns]
        raw = [("!" if exc else "") + p for _, exc, p in self.rules.patterns]
        self.assertIn("**/.env.*", lines)
        self.assertIn("!backend/.env.example", raw)
        self.assertGreater(raw.index("!backend/.env.example"), raw.index("**/.env.*"))
        self.assertFalse(any("prox" in p for p in lines), "proxies must not be excluded (RR3)")

    def test_real_working_tree_context(self):
        """Walk the real COPY sources as Docker would send them."""
        files = _context_files(self.rules)
        self.assertTrue(files)
        bad_prefixes = ("backend/static/", "frontend/node_modules/", "frontend/dist/",
                        "backend/venv/", "backend/output/", "backend/downloads/",
                        "backend/chrome_profile/", "backend/debug/", "backend/certs/")
        leaked = [f for f in files if f.startswith(bad_prefixes)]
        self.assertEqual(leaked, [])
        env_files = [f for f in files if re.search(r"(^|/)\.env(\.|$)", f)]
        self.assertEqual(env_files, ["backend/.env.example"] if (BACKEND / ".env.example").exists() else [])
        keys = [f for f in files if f.endswith((".pem", ".key", ".pfx", ".p12"))]
        self.assertEqual(keys, [])
        for needed in ("backend/main.py", "backend/requirements.txt", "frontend/package.json",
                       "nginx.conf"):
            if (REPO / needed).exists():
                self.assertIn(needed, files)
        for proxy in BACKEND.glob("*proxies.txt"):
            self.assertIn(f"backend/{proxy.name}", files)   # deliberately kept


# ═════════════════════════════════════════════════════════════════════════════
# RR4 -- request IDs and masking
# ═════════════════════════════════════════════════════════════════════════════

FORENAME, SURNAME = "Zebedee", "Quixotewright"
DOB = "1979-11-23"
POSTCODE = "QX9 8ZZ"
PLATE = "QZ19XQV"
SALARY = "87654"
SENTINELS = (FORENAME, SURNAME, POSTCODE, POSTCODE.replace(" ", ""), PLATE, SALARY, "87,654",
             "23/11/1979", "1979-11-23")


def _run_in_fresh_context(fn, *args):
    return contextvars.Context().run(fn, *args)


class _Capture:
    """The app's real handler (format + privacy filter) on a private logger."""

    def __init__(self, name="rr4.test"):
        self.stream = io.StringIO()
        self.handler = lp.build_handler(self.stream)
        self.logger = logging.getLogger(name)
        self._saved = (self.logger.level, self.logger.propagate)
        self.logger.setLevel(logging.DEBUG)
        self.logger.propagate = False
        self.logger.addHandler(self.handler)

    def close(self):
        self.logger.removeHandler(self.handler)
        self.logger.setLevel(self._saved[0])
        self.logger.propagate = self._saved[1]

    @property
    def text(self):
        return self.stream.getvalue()


class AlternativesTests(unittest.TestCase):

    def _ctx(self, *values):
        ctx = lp.RequestLogContext()
        ctx.register(*values)
        return ctx

    def test_text_in_any_case_and_separator(self):
        ctx = self._ctx("John Smith", "SW1A 1AA")
        for line in ("JOHN SMITH", "john+smith", "John%20Smith", "johnsmith", "John_Smith",
                     "sw1a1aa", "SW1A+1AA", "/house-prices/SW1A+1AA/", "Sw1a-1aa"):
            with self.subTest(line=line):
                self.assertNotIn("1aa", ctx.redact(line).lower())
                self.assertNotIn("smith", ctx.redact(line).lower())

    def test_parts_of_a_several_word_value(self):
        ctx = self._ctx("10 Downing Street")
        self.assertEqual(ctx.redact("road: DOWNING"), "road: ***")

    def test_dates_in_both_orders(self):
        ctx = self._ctx("1979-11-23")
        for line in ("23/11/1979", "1979-11-23", "23-11-1979", "1979/11/23", "23.11.1979"):
            with self.subTest(line=line):
                self.assertEqual(ctx.redact(f"dob={line}"), "dob=***")

    def test_numbers_with_separators_and_decimals(self):
        ctx = self._ctx("87654")
        for line in ("87654", "87,654", "87654.0", "87654.00", "87,654.00"):
            with self.subTest(line=line):
                self.assertEqual(ctx.redact(f"salary {line} a year"), "salary *** a year")
        self.assertEqual(ctx.redact("987654 and 876540"), "987654 and 876540")

    def test_word_boundaries_and_short_values(self):
        ctx = self._ctx("Ann", "No", "12", True, None)
        self.assertEqual(ctx.redact("Ann, Annabel, planning"), "***, Annabel, planning")
        self.assertEqual(ctx.redact("No 12 items"), "No 12 items")

    def test_nothing_registered_changes_nothing(self):
        ctx = lp.RequestLogContext()
        self.assertFalse(ctx.has_values)
        self.assertEqual(ctx.redact("John Smith"), "John Smith")

    def test_non_personal_parameters_are_not_masked(self):
        def body():
            ctx = lp.begin_request(b"method=api&tax_year=2025%2F26&region=Scotland&"
                                   b"message_id=MSG123456&salary_period=month&surname=Smith")
            return ctx.redact("method=api tax_year=2025/26 region=Scotland MSG123456 month Smith")
        self.assertEqual(_run_in_fresh_context(body),
                         "method=api tax_year=2025/26 region=Scotland MSG123456 month ***")

    def test_idu_date_parts_mask_the_whole_date(self):
        def body():
            ctx = lp.begin_request(b"forename=Ann&surname=Example&dd=3&mm=4&yyyy=1981")
            return ctx.redact("dob 03/04/1981 and 1981-04-03")
        self.assertEqual(_run_in_fresh_context(body), "dob *** and ***")

    def test_payload_values_are_registered_except_choices(self):
        def body():
            lp.begin_request(b"")
            lp.register_payload({"role": "paying", "income": 87654,
                                 "paying_parent_name": "Zebedee",
                                 "receiving_parents": [{"children_names": ["Quixotewright"],
                                                        "overnight_stays": "never"}]})
            return lp.current().redact("paying Zebedee Quixotewright 87,654 never")
        self.assertEqual(_run_in_fresh_context(body), "paying *** *** *** never")

    def test_url_for_log_keeps_host_only(self):
        self.assertEqual(lp.url_for_log("https://www.mouseprice.com/house-prices/QX9+8ZZ/"),
                         "https://www.mouseprice.com/...")
        self.assertEqual(lp.url_for_log(
            "https://www.insolvencydirect.bis.gov.uk/eiir/search-results/zebedee%20q/2/"),
            "https://www.insolvencydirect.bis.gov.uk/...")
        self.assertEqual(lp.url_for_log(None), "<url>")
        self.assertEqual(lp.url_for_log("not a url"), "<url>")


class PrivacyFilterTests(unittest.TestCase):

    def setUp(self):
        self.cap = _Capture()
        self.addCleanup(self.cap.close)

    def _in_request(self, query: bytes, fn):
        def body():
            ctx = lp.begin_request(query)
            fn(self.cap.logger)
            return ctx.request_id
        return _run_in_fresh_context(body)

    def test_info_warning_error_with_several_fields(self):
        q = (f"forename={FORENAME}&surname={SURNAME}&dob={DOB}&postcode={POSTCODE}"
             f"&plate={PLATE}&salary={SALARY}").encode()

        def log(logger):
            logger.info("search %s %s born %s", FORENAME.upper(), SURNAME, "23/11/1979")
            logger.warning("no results for %s (plate %s)", POSTCODE.replace(" ", "+"), PLATE)
            logger.error("salary %s rejected for %s", "87,654", SURNAME.lower())
        rid = self._in_request(q, log)
        lines = self.cap.text.splitlines()
        self.assertEqual(len(lines), 3)
        for line in lines:
            self.assertTrue(line.endswith(f" request_id={rid}"), line)
            self.assertIn("***", line)
        for sentinel in SENTINELS:
            self.assertNotIn(sentinel.lower(), self.cap.text.lower())
        self.assertIn(" - INFO - search *** *** born ***", lines[0])
        self.assertIn(" - WARNING - no results for *** (plate ***)", lines[1])
        self.assertIn(" - ERROR - salary *** rejected for ***", lines[2])

    def test_exception_text_and_traceback(self):
        def log(logger):
            try:
                raise RuntimeError(f"no title for {POSTCODE} owner {SURNAME}")
            except RuntimeError:
                logger.exception("lookup failed for %s", FORENAME)
            try:
                raise ValueError(SURNAME)
            except ValueError:
                logger.error("second", exc_info=True)
            logger.warning("with stack", stack_info=True)
        self._in_request(f"surname={SURNAME}&forename={FORENAME}&postcode={POSTCODE}".encode(), log)
        text = self.cap.text
        self.assertIn("Traceback (most recent call last)", text)
        self.assertIn("RuntimeError: no title for *** owner ***", text)
        self.assertIn("ValueError: ***", text)
        self.assertIn("Stack (most recent call last)", text)
        for sentinel in (FORENAME, SURNAME, POSTCODE):
            self.assertNotIn(sentinel.lower(), text.lower())

    def test_outside_a_request_nothing_changes(self):
        def body():
            self.cap.logger.info("keeper %s", SURNAME)
        _run_in_fresh_context(body)
        line = self.cap.text.strip()
        self.assertTrue(line.endswith(f" - INFO - keeper {SURNAME}"), line)
        self.assertNotIn("request_id", line)

    def test_timing_and_job_lines_are_not_masked_but_get_the_id(self):
        timing = logging.getLogger("app.request_timing")
        jobs = logging.getLogger("app.job_timing")
        saved = [(lg, lg.level, lg.propagate) for lg in (timing, jobs)]
        for lg in (timing, jobs):
            lg.setLevel(logging.INFO)
            lg.propagate = False
            lg.addHandler(self.cap.handler)
        try:
            def log(_):
                timing.info("request method=GET route=/scrapers/taxman status=200 "
                            "duration_ms=87654 outcome=ok")
                jobs.info("job=taxman kind=browser queue_wait_ms=1 run_ms=87654 total_ms=87655 "
                          "outcome=ok slot=0")
            rid = self._in_request(f"salary={SALARY}".encode(), log)
        finally:
            for lg, level, prop in saved:
                lg.removeHandler(self.cap.handler)
                lg.setLevel(level)
                lg.propagate = prop
        from tools import job_stats
        lines = self.cap.text.splitlines()
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertIn("87654", line)
            self.assertTrue(line.endswith(f" request_id={rid}"))
            record = job_stats.parse_line(line)
            self.assertIsNotNone(record)
            self.assertIsNot(record, job_stats.MALFORMED, line)

    def test_filter_never_raises_or_drops(self):
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "%d", ("not a number",), None)

        def body():
            lp.begin_request(f"surname={SURNAME}".encode())
            return lp.PrivacyFilter().filter(record)
        self.assertTrue(_run_in_fresh_context(body))
        self.assertTrue(hasattr(record, "request_ctx"))


class RequestIdTests(unittest.TestCase):

    def test_format_and_uniqueness(self):
        ids = {lp.new_request_id() for _ in range(2000)}
        self.assertEqual(len(ids), 2000)
        for rid in list(ids)[:50]:
            self.assertRegex(rid, r"^[0-9a-f]{12}$")

    def test_random_not_derived_from_the_request(self):
        q = f"forename={FORENAME}&surname={SURNAME}".encode()
        a = _run_in_fresh_context(lambda: lp.begin_request(q).request_id)
        b = _run_in_fresh_context(lambda: lp.begin_request(q).request_id)
        self.assertNotEqual(a, b)
        with mock.patch.object(lp.secrets, "token_hex", return_value="feedfacecafe") as th:
            c = _run_in_fresh_context(lambda: lp.begin_request(q).request_id)
        th.assert_called_once_with(lp.REQUEST_ID_BYTES)
        self.assertEqual(c, "feedfacecafe")

    def test_each_request_its_own_context(self):
        async def main():
            async def one(q):
                ctx = lp.begin_request(q)
                await asyncio.sleep(0.01)
                return lp.current_request_id() == ctx.request_id, ctx.request_id
            return await asyncio.gather(*(asyncio.create_task(one(f"surname=S{i}xx".encode()))
                                          for i in range(20)))
        results = asyncio.run(main())
        self.assertTrue(all(ok for ok, _ in results))
        self.assertEqual(len({rid for _, rid in results}), 20)
        self.assertIsNone(lp.current_request_id())


class EndToEndTests(unittest.TestCase):
    """The real app over ASGI (Phase 2 harness: lifespan, real middleware,
    real run_browser_job, fakes for the scrapers). A sentinel logger runs
    inside the job thread, as a scraper's would."""

    @classmethod
    def setUpClass(cls):
        import _phase2_harness as h
        cls.h = h
        cls.main = h.import_main()

    def setUp(self):
        self.h.B.reset()
        self.addCleanup(self.h.B.reset)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lock_dir = str(Path(tmp.name) / "locks")
        self.stream = io.StringIO()
        self.handler = lp.build_handler(self.stream)
        root = logging.getLogger()
        self._root_level = root.level
        root.setLevel(logging.INFO)
        root.addHandler(self.handler)
        self.addCleanup(root.removeHandler, self.handler)
        self.addCleanup(root.setLevel, self._root_level)

    def _run(self, scenario):
        env = self.h.test_environment(self.lock_dir)

        async def go():
            with mock.patch.dict(os.environ, env):
                with self.h.fakes():
                    async with self.h.lifespan(self.main.app):
                        return await scenario(self.main.app)
        return asyncio.run(go())

    @staticmethod
    def _job_work(values):
        """Logs ``values`` at every level and through an exception, in the job thread."""
        log = logging.getLogger("scrapers.rr4_sentinel")

        def work():
            log.info("INFO sentinel %s thread=%s", " ".join(values), threading.current_thread().name)
            log.warning("WARNING sentinel %s", " ".join(values))
            log.error("ERROR sentinel %s", " ".join(values))
            try:
                raise RuntimeError("EXC sentinel " + " ".join(values))
            except RuntimeError:
                log.exception("EXCEPTION sentinel")
        return work

    def _lines_with(self, marker):
        return [l for l in self.stream.getvalue().splitlines() if marker in l]

    def _rid(self, line):
        m = re.search(r" request_id=([0-9a-f]{12})$", line)
        self.assertIsNotNone(m, line)
        return m.group(1)

    def test_query_inputs_masked_and_correlated_across_the_job_thread(self):
        values = [FORENAME, SURNAME, "23/11/1979"]
        self.h.B.work = self._job_work(values)

        async def scenario(app):
            r1 = await self.h.request(app, "eiir", query={"forename": FORENAME, "surname": SURNAME,
                                                          "dob": "23/11/1979"})
            r2 = await self.h.request(app, "eiir", query={"forename": FORENAME, "surname": SURNAME,
                                                          "dob": "23/11/1979"})
            return r1.status, r2.status
        self.assertEqual(self._run(scenario), (200, 200))
        text = self.stream.getvalue()
        for sentinel in (FORENAME, SURNAME, "23/11/1979", "1979-11-23"):
            self.assertNotIn(sentinel.lower(), text.lower())
        sentinel_lines = self._lines_with(" - scrapers.rr4_sentinel - ")
        self.assertEqual(len(sentinel_lines), 8, text)            # 4 per request
        self.assertIn("EXC sentinel *** *** ***", text)
        timing = self._lines_with(" - app.request_timing - ")
        jobs = [l for l in self._lines_with(" - app.job_timing - ") if " job=eiir " in l]
        self.assertEqual(len(timing), 2)
        self.assertEqual(len(jobs), 2)
        timing_ids = [self._rid(l) for l in timing]
        self.assertNotEqual(timing_ids[0], timing_ids[1])
        self.assertEqual([self._rid(l) for l in jobs], timing_ids)
        info = [l for l in sentinel_lines if "INFO sentinel" in l]
        self.assertNotIn("MainThread", " ".join(info))         # really in the job thread
        self.assertEqual(sorted(self._rid(l) for l in info), sorted(timing_ids))
        for level in ("INFO", "WARNING", "ERROR"):
            self.assertTrue(any(f" - {level} - {level} sentinel *** *** ***" in l
                                for l in sentinel_lines), level)

    def test_service_exception_path_and_numbers(self):
        """The LR portal route logs the exception and its traceback at ERROR."""
        def work():
            self.h.B.work = None            # the taxman job after it succeeds
            raise RuntimeError(f"no title at {POSTCODE} for ref CASE-77123")
        self.h.B.work = work

        async def scenario(app):
            r = await self.h.request(app, "lr_portal",
                                     query={"customer_reference": "CASE-77123", "postcode": POSTCODE,
                                            "house": "Quixote Lodge"})
            t = await self.h.request(app, "taxman", query={"salary": SALARY})
            return r.status, t.status
        self.h.B.outcome = "success"
        self.assertEqual(self._run(scenario), (200, 200))
        text = self.stream.getvalue()
        self.assertIn("Land Registry scraper service error", text)
        self.assertIn("Traceback", text)
        for sentinel in (POSTCODE, POSTCODE.replace(" ", ""), "CASE-77123", "Quixote Lodge",
                         SALARY, "87,654"):
            self.assertNotIn(sentinel.lower(), text.lower())
        self.assertIn("TAXMAN ROUTE PARAMS: salary_period=month", text)

    def test_json_body_inputs_masked(self):
        values = ["Zebedee", "Quixotewright", "87654"]
        self.h.B.work = self._job_work(values)
        body = {"role": "paying", "income": 87654, "income_frequency": "weekly",
                "add_parent_names": True, "paying_parent_name": "Zebedee",
                "receiving_parent_name": "Quixotewright",
                "receiving_parents": [{"children_count": 1, "children_names": ["Quixotewright"],
                                       "overnight_stays": "never"}]}

        async def scenario(app):
            with mock.patch.dict(self.h.ROUTES["child_maintenance"], {"json": body}):
                return (await self.h.request(app, "child_maintenance")).status
        self.assertEqual(self._run(scenario), 200)
        text = self.stream.getvalue()
        for sentinel in values + ["87,654"]:
            self.assertNotIn(sentinel.lower(), text.lower())
        self.assertEqual(len(self._lines_with(" - scrapers.rr4_sentinel - ")), 4)


class SourceFixTests(unittest.TestCase):
    """The scraper lines that logged customer inputs or page text (RR4
    inventory) no longer do: checked on the source, as the lines run only in
    a real browser."""

    FORBIDDEN = {
        "scrapers/child_maintenance/scraper.py": [
            'logger.info(f"Normalization Input: {query}")',
            "inner_text() for l in page.locator('label').all()",
            "page.locator('h1').first.inner_text() if",
            'parent name: {name}")', '(personalisation): {name}")'],
        "scrapers/counciltax/scraper.py": ["postcode: {postcode}", 'Filling postcode: {postcode}'],
        "scrapers/eiir/scraper.py": ["search for '%s' (dob=%s)", "for '%s' returned",
                                     "%s failed (attempt %d): %s\", next_url",
                                     "detail page %s: %s\", record.detail_url"],
        "scrapers/idu/scraper.py": ["MFA page HTML preview", 'best_idx, best_link["text"]',
                                    "dl.suggested_filename)", "results page: %s\", len(candidates), candidates",
                                    "cfg.forename, cfg.surname"],
        "scrapers/idu/address_match.py": ['house, link["text"]'],
        "scrapers/idu/session_keeper.py": ["MFA page HTML preview", "page.content()[:2000],"],
        "scrapers/listentotaxman.py": ["cfg.rental_income, cfg.rental_expenses)",
                                       "salary=%s %s", "expected=%s actual=%s",
                                       "force-set: actual=%s", "Could not fill '%s'"],
        "scrapers/mouseprice_scraper.py": ["Scraping postcode: {postcode}", "No results for {postcode}",
                                           'logger.error(f"❌ {err_msg}', "local cache: {file_path}"],
        "scrapers/nationwide/scraper.py": ["value={query.property_value}"],
        "scrapers/parkers/scraper.py": ["reg plate: {plate}", "Typed plate: {plate}",
                                        "free valuation: {free_val_url}"],
        "scrapers/propertydata/lookup.py": ["query or uprn, e.code", "query or uprn, 0 if",
                                            "postcode, property_type or"],
        "scrapers/rightmove/scraper.py": ["addresses for %s\", len(options), postcode",
                                          "matched '%s' -> %s"],
        "app/urls.py": ["salary=%s salary_period=%s rental_income=%s"],
        "app/scrapers/service.py": ['logger.error("Rightmove address lookup failed: %s", e)'],
    }

    def test_inventory_lines_are_gone(self):
        for rel, needles in self.FORBIDDEN.items():
            text = (BACKEND / rel).read_text(encoding="utf-8")
            for needle in needles:
                with self.subTest(file=rel, line=needle):
                    self.assertNotIn(needle, text)

    def test_main_uses_the_privacy_handler(self):
        text = (BACKEND / "main.py").read_text(encoding="utf-8")
        self.assertIn("handlers=[log_privacy.build_handler()]", text)
        self.assertIn("log_privacy.install_on_handlers()", text)

    def test_jobs_run_in_a_copy_of_the_request_context(self):
        text = (BACKEND / "app" / "core" / "concurrency.py").read_text(encoding="utf-8")
        self.assertIn("executor.submit(contextvars.copy_context().run,", text)


# ═════════════════════════════════════════════════════════════════════════════
# RR6 -- the five IDU settings
# ═════════════════════════════════════════════════════════════════════════════

IDU_SETTINGS = {
    # env: (module, attribute holding the IntSetting, attribute holding the value, factor)
    "IDU_OTP_MIN_INTERVAL_SECONDS": ("scrapers.idu.otp_guard", "OTP_MIN_INTERVAL_SETTING",
                                     "OTP_MIN_INTERVAL_SECONDS", 1),
    "IDU_LOGIN_LOCK_TIMEOUT_SECONDS": ("scrapers.idu.otp_guard", "LOGIN_LOCK_TIMEOUT_SETTING",
                                       "_LOGIN_LOCK_TIMEOUT_SECONDS", 1),
    "IDU_LOGIN_FAILURE_COOLDOWN_SECONDS": ("scrapers.idu.otp_guard", "LOGIN_FAILURE_COOLDOWN_SETTING",
                                           "LOGIN_FAILURE_COOLDOWN_SECONDS", 1),
    "IDU_PING_INTERVAL_MINUTES": ("scrapers.idu.session_keeper", "PING_INTERVAL_SETTING",
                                  "PING_INTERVAL_SECONDS", 60),
    "IDU_SESSION_WINDOW_HOURS": ("scrapers.idu.session_keeper", "SESSION_WINDOW_SETTING",
                                 "SESSION_ACTIVE_WINDOW_SECONDS", 3600),
}
EXPECTED_RULES = {   # env: (default, minimum, maximum)
    "IDU_OTP_MIN_INTERVAL_SECONDS": (90, 30, 3600),
    "IDU_LOGIN_LOCK_TIMEOUT_SECONDS": (180, 30, 3600),
    "IDU_LOGIN_FAILURE_COOLDOWN_SECONDS": (900, 60, 86400),
    "IDU_PING_INTERVAL_MINUTES": (25, 1, 120),
    "IDU_SESSION_WINDOW_HOURS": (2, 1, 24),
}
SECRET_LOOKING = "pa55-Zebedee-90s"


def _spec(env):
    import importlib
    module, attr, _, _ = IDU_SETTINGS[env]
    return getattr(importlib.import_module(module), attr)


class IduSettingTests(unittest.TestCase):

    def test_declared_rules(self):
        for env, (default, low, high) in EXPECTED_RULES.items():
            with self.subTest(env=env):
                spec = _spec(env)
                self.assertEqual((spec.env, spec.default, spec.minimum, spec.maximum),
                                 (env, default, low, high))

    def test_missing_and_empty_give_the_default_silently(self):
        for env in EXPECTED_RULES:
            spec = _spec(env)
            for raw in (None, "", "   ", "\t"):
                with self.subTest(env=env, raw=raw), self.assertNoLogs("scrapers", logging.ERROR):
                    self.assertEqual(env_int(spec, {} if raw is None else {env: raw}), spec.default)

    def test_valid_values_are_kept(self):
        for env in EXPECTED_RULES:
            spec = _spec(env)
            for raw, value in ((str(spec.minimum), spec.minimum), (str(spec.maximum), spec.maximum),
                               (f" {spec.default + 1} ", spec.default + 1), (f"+{spec.minimum}", spec.minimum)):
                with self.subTest(env=env, raw=raw):
                    self.assertEqual(parse_int_setting(spec, raw), (value, None))

    def test_invalid_values_give_the_default_and_one_error_without_the_value(self):
        for env in EXPECTED_RULES:
            spec = _spec(env)
            for raw, problem in (("90s", "not a whole number"), ("1.5", "not a whole number"),
                                 ("ninety", "not a whole number"), ("1e3", "not a whole number"),
                                 (SECRET_LOOKING, "not a whole number"),
                                 (str(spec.minimum - 1), "below the minimum"),
                                 ("-5", "below the minimum"), ("0", "below the minimum"),
                                 (str(spec.maximum + 1), "above the maximum")):
                with self.subTest(env=env, raw=raw):
                    log = logging.getLogger("rr6.test")
                    with self.assertLogs(log, logging.ERROR) as cm:
                        self.assertEqual(env_int(spec, {env: raw}, log=log), spec.default)
                    self.assertEqual(len(cm.output), 1)
                    self.assertIn(f"Configuration error: {env} is invalid ({problem};", cm.output[0])
                    self.assertIn(f"using the default {spec.default}", cm.output[0])
                    if raw not in (str(spec.minimum - 1), str(spec.maximum + 1), "0", "-5"):
                        self.assertNotIn(raw, cm.output[0])
                    self.assertNotIn(SECRET_LOOKING, cm.output[0])

    def test_spec_rejects_a_default_outside_its_range(self):
        with self.assertRaises(ValueError):
            IntSetting("X", 5, 10, 20)

    def _import_child(self, env_values):
        code = (
            "import json, logging, dotenv\n"
            "dotenv.load_dotenv = lambda *a, **k: False\n"
            "import scrapers.idu.otp_guard as g, scrapers.idu.session_keeper as k\n"
            "import scrapers.idu.scraper, app.urls\n"
            "print('VALUES', json.dumps({'otp': g.OTP_MIN_INTERVAL_SECONDS,"
            " 'lock': g._LOGIN_LOCK_TIMEOUT_SECONDS, 'cool': g.LOGIN_FAILURE_COOLDOWN_SECONDS,"
            " 'ping': k.PING_INTERVAL_SECONDS, 'window': k.SESSION_ACTIVE_WINDOW_SECONDS,"
            " 'routes': len(app.urls.api_router.routes)}))\n"
        )
        env = {k: v for k, v in os.environ.items() if not k.startswith("IDU_")}
        env.update(env_values, PYTHONPATH=str(BACKEND), PYTHONDONTWRITEBYTECODE="1")
        with tempfile.TemporaryDirectory() as tmp:
            env["SCRAPER_LOCK_DIR"] = str(Path(tmp) / "locks")
            proc = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env,
                                  capture_output=True, text=True, timeout=180)
        self.assertEqual(proc.returncode, 0, proc.stderr[-3000:])
        line = next(l for l in proc.stdout.splitlines() if l.startswith("VALUES "))
        return json.loads(line[7:]), proc.stderr

    def test_invalid_values_never_stop_the_idu_modules_or_routes_importing(self):
        """Before RR6, any of these stopped `scrapers.idu` importing (ValueError)."""
        bad = {env: SECRET_LOOKING for env in EXPECTED_RULES}
        bad["IDU_LOGIN_FAILURE_COOLDOWN_SECONDS"] = "0"
        values, stderr = self._import_child(bad)
        self.assertEqual(values["otp"], 90)
        self.assertEqual(values["lock"], 180)
        self.assertEqual(values["cool"], 900)
        self.assertEqual(values["ping"], 25 * 60)
        self.assertEqual(values["window"], 2 * 3600)
        self.assertGreaterEqual(values["routes"], 18)
        for env in EXPECTED_RULES:
            self.assertEqual(stderr.count(f"Configuration error: {env} is invalid"), 1, stderr)
        self.assertNotIn(SECRET_LOOKING, stderr)
        self.assertNotIn("Traceback", stderr)

    def test_valid_configuration_is_preserved(self):
        good = {"IDU_OTP_MIN_INTERVAL_SECONDS": "120", "IDU_LOGIN_LOCK_TIMEOUT_SECONDS": "240",
                "IDU_LOGIN_FAILURE_COOLDOWN_SECONDS": "1800", "IDU_PING_INTERVAL_MINUTES": "20",
                "IDU_SESSION_WINDOW_HOURS": "3"}
        values, stderr = self._import_child(good)
        self.assertEqual((values["otp"], values["lock"], values["cool"], values["ping"], values["window"]),
                         (120, 240, 1800, 20 * 60, 3 * 3600))
        self.assertNotIn("Configuration error", stderr)

    def test_env_example_documents_the_ranges(self):
        text = (BACKEND / ".env.example").read_text(encoding="utf-8")
        for env, (default, low, high) in EXPECTED_RULES.items():
            with self.subTest(env=env):
                line = next(l for l in text.splitlines() if l.lstrip("# ").startswith(f"{env}="))
                self.assertIn(f"{env}={default}", line)
                self.assertIn(f"{low}..{high}", line)
        self.assertNotIn("an invalid value breaks the IDU", text)


# ═════════════════════════════════════════════════════════════════════════════
# RR7 -- deploy.sh retired
# ═════════════════════════════════════════════════════════════════════════════

DEPLOY = REPO / "deploy.sh"
README = REPO / "README.md"


@unittest.skipUnless(DEPLOY.exists(), "deploy.sh not in this checkout")
class DeployScriptTests(unittest.TestCase):
    """Read only: the script is never executed."""

    @classmethod
    def setUpClass(cls):
        cls.lines = DEPLOY.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")

    def _commands(self):
        """(index, line) of every line that is not blank or a comment."""
        return [(i, l) for i, l in enumerate(self.lines)
                if l.strip() and not l.lstrip().startswith("#")]

    def test_kept_and_marked_obsolete_and_unsafe(self):
        head = "\n".join(self.lines[:25])
        self.assertTrue(self.lines[0].startswith("#!"))
        self.assertIn("OBSOLETE AND UNSAFE -- DO NOT RUN", head)
        self.assertIn("NOT the deployment process", head)
        self.assertIn("README.md", head)
        self.assertGreater(len(self.lines), 150, "the historical body is kept")

    def test_stops_before_any_other_command(self):
        commands = self._commands()
        (_, first), (_, second) = commands[0], commands[1]
        self.assertTrue(first.startswith('echo "deploy.sh is obsolete and unsafe'), first)
        self.assertIn(">&2 #", first)
        self.assertRegex(second, r"^exit 1 #")        # a CR in a CRLF checkout lands in the comment
        later = [l for _, l in commands[2:]]
        for dangerous in ("rm -rf", "StrictHostKeyChecking=no", "scraper_sudo_pass", "prune"):
            self.assertTrue(any(dangerous in l for l in later), dangerous)   # only after the exit

    def test_old_usage_is_not_presented_as_instructions(self):
        head = "\n".join(self.lines[:30])
        self.assertNotIn("# Usage: ./deploy.sh", head)
        self.assertIn("Former usage (do not run)", head)

    def test_readme_documents_the_manual_deployment(self):
        text = README.read_text(encoding="utf-8")
        self.assertIn("`git pull`, then `sudo docker compose up -d --build`", text)
        self.assertIn("`deploy.sh` is **obsolete and unsafe**", text)
        self.assertNotIn("./deploy.sh", text)


if __name__ == "__main__":
    unittest.main()
