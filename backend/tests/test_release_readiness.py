"""Release-readiness checks (Batch 2 release review, 2026-12-25).

Offline and read-only: no network, no browser, no credentials.

1. ``LOG_LEVEL``: a level name in any case is accepted; anything else gives
   INFO and one configuration ERROR instead of stopping both workers at import
   (``main._resolve_log_level``). Valid upper-case names give exactly the level
   they gave before.
2. ``backend/.env.example`` stays in step with the code: every variable the
   production code reads with ``os.getenv`` / ``os.environ`` is documented,
   every documented variable still appears in the code, and no secret-bearing
   entry carries a value.
3. The secret and runtime-data rules in ``.gitignore`` and ``.dockerignore``
   (Stage 1) are still present.
4. ``API_DOCUMENTATION.md`` mentions every scraper route and states the real
   status rule (HTTP 200 with ``error``), not the old "error -> HTTP 500" (RR5).
5. ``nginx.conf``'s access log uses the approved ``noquery`` format, which
   logs no query string or referer (batch LR-1). nginx's error log is not
   covered (S2, open).

Run from backend/:
    python -m pytest -q -p no:cacheprovider tests/test_release_readiness.py
"""
from __future__ import annotations

import ast
import logging
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from main import _resolve_log_level  # noqa: E402

ENV_EXAMPLE = BACKEND / ".env.example"
# Production code only: tests, scratch scripts and vendor docs are excluded.
PRODUCTION_ROOTS = [BACKEND / "app", BACKEND / "scrapers", BACKEND / "tools", BACKEND / "main.py"]
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]+$")
_DOC_LINE = re.compile(r"^#?\s*([A-Z][A-Z0-9_]+)=(.*)$")
# Read by the code but deliberately not in .env.example, with the reason.
ALLOWED_UNDOCUMENTED: dict[str, str] = {}
# Entries whose value must stay empty in the tracked template.
_SECRET_NAME = re.compile(r"(PASSWORD|_PASS$|SECRET|API_KEY|ACCESS_KEY|CLIENT_ID|USERNAME|_EMAIL$|_USER$)")


def _production_files():
    for root in PRODUCTION_ROOTS:
        files = [root] if root.is_file() else sorted(root.rglob("*.py"))
        for path in files:
            parts = set(path.relative_to(BACKEND).parts)
            if parts & {"tests", "docs", "__pycache__"}:
                continue
            yield path


def _is_environ(node) -> bool:
    return (isinstance(node, ast.Attribute) and node.attr == "environ") or (
        isinstance(node, ast.Name) and node.id == "environ")


def _scan_code():
    """(names read with getenv/environ, every upper-case string constant)."""
    read, constants = set(), set()
    for path in _production_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and _ENV_NAME.match(node.value):
                constants.add(node.value)
            key = None
            if isinstance(node, ast.Call) and node.args:
                f = node.func
                if ((isinstance(f, ast.Attribute) and f.attr == "getenv")
                        or (isinstance(f, ast.Name) and f.id == "getenv")
                        # RR6: whole-number settings read through env_settings.env_int
                        or (isinstance(f, ast.Name) and f.id == "IntSetting")
                        or (isinstance(f, ast.Attribute) and f.attr in ("get", "setdefault")
                            and _is_environ(f.value))):
                    key = node.args[0]
            elif isinstance(node, ast.Subscript) and _is_environ(node.value):
                key = node.slice
            if isinstance(key, ast.Constant) and isinstance(key.value, str) and _ENV_NAME.match(key.value):
                read.add(key.value)
    return read, constants


def _documented():
    """{name: value} for every `NAME=value` or `# NAME=value` line."""
    out = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        m = _DOC_LINE.match(line.strip())
        if m:
            value = m.group(2).split("#", 1)[0].strip()
            out.setdefault(m.group(1), value)
    return out


class LogLevelTests(unittest.TestCase):
    def test_valid_upper_case_names_are_unchanged(self):
        for name in ("CRITICAL", "FATAL", "ERROR", "WARNING", "WARN", "INFO", "DEBUG", "NOTSET"):
            with self.subTest(name=name):
                self.assertEqual(_resolve_log_level(name), (getattr(logging, name), None))

    def test_unset_is_info(self):
        self.assertEqual(_resolve_log_level(None), (logging.INFO, None))

    def test_any_case_and_spaces_are_accepted(self):
        for value, level in (("debug", logging.DEBUG), (" Warning ", logging.WARNING),
                             ("info", logging.INFO), ("Error\n", logging.ERROR)):
            with self.subTest(value=value):
                self.assertEqual(_resolve_log_level(value), (level, None))

    def test_invalid_values_fall_back_to_info_and_are_reported(self):
        # Each of these stopped the app at import before (AttributeError or TypeError).
        for value in ("", "   ", "bogus", "BASIC_FORMAT", "basicConfig", "10", "info()"):
            with self.subTest(value=value):
                self.assertEqual(_resolve_log_level(value), (logging.INFO, value))

    def test_app_imports_with_lower_case_and_invalid_values(self):
        """The real `import main` in a child process: the workers start."""
        for value, expected_level, reported in (("debug", logging.DEBUG, False),
                                                ("bogus", logging.INFO, True)):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp:
                env = dict(os.environ, LOG_LEVEL=value, PYTHONPATH=str(BACKEND),
                           PYTHONDONTWRITEBYTECODE="1", SCRAPER_LOCK_DIR=str(Path(tmp) / "locks"))
                proc = subprocess.run(
                    [sys.executable, "-c",
                     "import logging, main; print('ROOT_LEVEL', logging.getLogger().level)"],
                    cwd=tmp, env=env, capture_output=True, text=True, timeout=120)
                self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
                self.assertIn(f"ROOT_LEVEL {expected_level}", proc.stdout)
                self.assertNotIn("Traceback", proc.stderr)
                line = f"LOG_LEVEL={value!r} is not a logging level; using INFO"
                if reported:
                    self.assertIn(line, proc.stderr)
                else:
                    self.assertNotIn("is not a logging level", proc.stderr)


class EnvExampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.read, cls.constants = _scan_code()
        cls.documented = _documented()

    def test_scan_finds_known_reads(self):
        # Guards the scanner itself: if it found nothing, the next test would pass vacuously.
        for name in ("LOG_LEVEL", "HEADLESS", "OTP_EMAIL_PASS", "LR_BG_CERT_DIR", "PROXY_FILE_PATH"):
            self.assertIn(name, self.read)
        self.assertIn("SCRAPER_LOCK_DIR", self.constants)

    def test_every_variable_read_by_the_code_is_documented(self):
        missing = sorted(self.read - set(self.documented) - set(ALLOWED_UNDOCUMENTED))
        self.assertEqual(missing, [], "read by the code but not in backend/.env.example")

    def test_every_documented_variable_is_still_used(self):
        stale = sorted(set(self.documented) - self.constants)
        self.assertEqual(stale, [], "in backend/.env.example but no longer in the code")

    def test_secret_entries_have_no_value(self):
        filled = sorted(n for n, v in self.documented.items() if _SECRET_NAME.search(n) and v)
        self.assertEqual(filled, [], "the tracked template must never hold a credential")
        self.assertIn("OTP_EMAIL_PASS", self.documented)  # the pattern is exercised


class IgnoreRuleTests(unittest.TestCase):
    """The Stage 1 rules that keep secrets and runtime data out of git and the image."""

    GIT = (".env", "!.env.example", "backend/certs/", "*.pem", "*.key", "*.pfx", "*.p12",
           "*proxies.txt", "backend/output/", "backend/downloads/", "backend/chrome_profile/",
           "backend/debug/", "backend/static/screenshots/")
    DOCKER = ("backend/.env", "**/.env", "backend/certs/", "**/*.pem", "**/*.key", "**/*.pfx",
              "**/*.p12", "backend/output/", "backend/downloads/", "backend/chrome_profile/",
              "backend/debug/")

    def _rules(self, name):
        path = REPO / name
        if not path.is_file():
            self.skipTest(f"{name} is not in this copy of the repository")
        return {line.strip().lstrip("\ufeff") for line in path.read_text(encoding="utf-8").splitlines()}

    def test_gitignore_keeps_secrets_and_runtime_data_out(self):
        rules = self._rules(".gitignore")
        self.assertEqual([r for r in self.GIT if r not in rules], [])

    def test_dockerignore_keeps_secrets_and_runtime_data_out_of_the_image(self):
        rules = self._rules(".dockerignore")
        self.assertEqual([r for r in self.DOCKER if r not in rules], [])


class ApiDocumentationTests(unittest.TestCase):
    """API_DOCUMENTATION.md covers every route and states the real status rule (RR5)."""

    def setUp(self):
        path = REPO / "API_DOCUMENTATION.md"
        if not path.is_file():
            self.skipTest("API_DOCUMENTATION.md is not in this copy of the repository")
        self.doc = path.read_text(encoding="utf-8")

    @staticmethod
    def _routes():
        tree = ast.parse((BACKEND / "app" / "urls.py").read_text(encoding="utf-8"))
        routes = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for dec in node.decorator_list:
                    if (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)
                            and dec.func.attr in ("get", "post") and dec.args
                            and isinstance(dec.args[0], ast.Constant)):
                        routes.add(dec.args[0].value)
        return routes

    def test_every_scraper_route_is_documented(self):
        routes = {r for r in self._routes() if r.startswith("/scrapers/")}
        self.assertGreaterEqual(len(routes), 18)  # guards the scan itself (18 on 2026-12-25)
        missing = sorted(r for r in routes if r.split("{")[0].rstrip("/") not in self.doc)
        self.assertEqual(missing, [], "route in app/urls.py with no mention in API_DOCUMENTATION.md")

    def test_the_status_rule_matches_scraper_response(self):
        src = (BACKEND / "app" / "urls.py").read_text(encoding="utf-8")
        self.assertIn("JSONResponse(status_code=200, content=result)", src)
        self.assertNotIn("-> HTTP 500", self.doc)
        self.assertIn("HTTP 200 for every scraper result", self.doc)


class NginxAccessLogTests(unittest.TestCase):
    """The approved access-log format (Q13 / D20, batch LR-1) keeps query strings out.

    It does not cover nginx's error log (S2, open)."""

    FORBIDDEN = ("$request ", "$request\"", "$request'", "$request_uri", "$args", "$query_string",
                 "$is_args", "$arg_", "$http_referer")

    def setUp(self):
        path = REPO / "nginx.conf"
        if not path.is_file():
            self.skipTest("nginx.conf is not in this copy of the repository")
        self.conf = path.read_text(encoding="utf-8")

    def test_noquery_format_logs_no_query_string_or_referer(self):
        m = re.search(r"log_format\s+noquery\s+(.*?);", self.conf, re.S)
        self.assertIsNotNone(m, "log_format noquery is missing")
        fmt = m.group(1)
        self.assertIn("$uri", fmt)
        self.assertEqual([v for v in self.FORBIDDEN if v in fmt], [])

    def test_every_access_log_uses_noquery(self):
        lines = [ln.strip() for ln in self.conf.splitlines()
                 if ln.strip().startswith("access_log")]
        self.assertTrue(lines, "no access_log directive")
        self.assertEqual([ln for ln in lines if not re.match(r"access_log\s+\S+\s+noquery\s*;", ln)], [])


if __name__ == "__main__":
    unittest.main()
