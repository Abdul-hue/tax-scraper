"""G1 (Batch 5 follow-up, 2026-12-25): the LR portal error path logs only
through the logger.

Before: ``run_landregistry_scraper``'s ``except Exception`` block also
``print``-ed the error and the traceback. ``print`` bypasses the RR4 privacy
filter (``app/core/log_privacy.py``), so a customer input quoted in a portal
exception reached the container log unmasked (the ``logger.error`` line beside
it was masked). Now the single ``logger.error`` line carries both.

Offline: the real app over ASGI with the Phase 2 fakes (no browser, network,
credentials or paid call). Captures the app's real log handler at INFO *and*
stdout/stderr, because the old leak went to stdout.

Run from backend/:
    python -m pytest -q -p no:cacheprovider tests/test_g1_lr_error_logging.py
"""
from __future__ import annotations

import ast
import asyncio
import contextlib
import io
import logging
import os
import re
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent
for _p in (str(BACKEND), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.core import log_privacy as lp  # noqa: E402

POSTCODE = "QX7 4ZJ"
HOUSE = "Quillfeather Grange"
REFERENCE = "CASE-G1-55821"
TITLE = "QZ771234"
USERNAME = "g1-user-sentinel"
PASSWORD = "G1pass-Zx81-sentinel"
SENTINELS = (POSTCODE, POSTCODE.replace(" ", ""), HOUSE, REFERENCE, TITLE, USERNAME, PASSWORD)
QUERY = {"customer_reference": REFERENCE, "title_number": TITLE, "house": HOUSE,
         "postcode": POSTCODE, "username": USERNAME, "password": PASSWORD}
EXC_TEXT = f"portal failed for {HOUSE}, {POSTCODE} (title {TITLE}, ref {REFERENCE}, login {USERNAME}:{PASSWORD})"
MARKER = "Land Registry scraper service error"


class LrErrorPathLogging(unittest.TestCase):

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
        self.log = io.StringIO()
        self.handler = lp.build_handler(self.log)
        root = logging.getLogger()
        saved = root.level
        root.setLevel(logging.INFO)           # INFO, WARNING and ERROR (DEBUG not in scope)
        root.addHandler(self.handler)
        self.addCleanup(root.removeHandler, self.handler)
        self.addCleanup(root.setLevel, saved)

    def _raise_in_job(self):
        def work():
            raise RuntimeError(EXC_TEXT)
        self.h.B.work = work

    def _run_lr(self):
        """One LR portal request whose job raises; returns (response, stdout, stderr)."""
        env = self.h.test_environment(self.lock_dir)
        out, err = io.StringIO(), io.StringIO()

        async def go():
            with mock.patch.dict(os.environ, env):
                with self.h.fakes():
                    async with self.h.lifespan(self.main.app):
                        return await self.h.request(self.main.app, "lr_portal", query=QUERY)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            response = asyncio.run(go())
        return response, out.getvalue(), err.getvalue()

    def _assert_no_sentinel(self, text, where):
        for s in SENTINELS:
            self.assertNotIn(s.lower(), text.lower(), f"{s!r} in {where}")

    def test_no_sentinel_in_logs_stdout_or_stderr(self):
        self._raise_in_job()
        response, stdout, stderr = self._run_lr()
        self.assertEqual(response.status, 200)
        self._assert_no_sentinel(self.log.getvalue(), "INFO+ logs")
        self._assert_no_sentinel(stdout, "stdout")
        self._assert_no_sentinel(stderr, "stderr")
        self.assertNotIn("[LR-SERVICE] ERROR", stdout)
        self.assertNotIn("[LR-SERVICE] TRACEBACK", stdout)

    def test_the_error_is_logged_once_at_error_with_its_traceback(self):
        self._raise_in_job()
        self._run_lr()
        text = self.log.getvalue()
        starts = [l for l in text.splitlines() if f" - ERROR - {MARKER}: " in l]
        self.assertEqual(len(starts), 1, text)                 # not dropped, not duplicated
        self.assertIn(" - app.scrapers.service - ", starts[0])
        self.assertIn("RuntimeError: portal failed for ***", text)
        self.assertIn("Traceback (most recent call last)", text)
        # One record: message, traceback, then the request ID at its end (still
        # correlated to the request).
        record = re.search(rf" - ERROR - {MARKER}: (.*?) request_id=([0-9a-f]{{12}})\n", text, re.S)
        self.assertIsNotNone(record, text)
        self.assertIn("Traceback (most recent call last)", record.group(1))
        self.assertIn("RuntimeError: portal failed for ***", record.group(1))

    def test_response_unchanged(self):
        """The returned shape and texts are exactly as before G1: `error` is the
        exception text with credentials redacted (the caller's own other inputs
        are returned, not logged), `traceback` holds it too."""
        self._raise_in_job()
        response, _, _ = self._run_lr()
        body = response.json()
        self.assertEqual(set(body), {"error", "traceback", "register_data", "title_plan_data"})
        self.assertEqual(body["register_data"], {})
        self.assertEqual(body["title_plan_data"], {})
        self.assertIn(f"portal failed for {HOUSE}, {POSTCODE}", body["error"])
        self.assertNotIn(PASSWORD, body["error"])
        self.assertNotIn(USERNAME, body["error"])
        self.assertIn("RuntimeError", body["traceback"])
        self.assertNotIn(PASSWORD, body["traceback"])

    def test_a_failing_privacy_filter_neither_drops_the_line_nor_raises(self):
        self._raise_in_job()
        with mock.patch.object(lp.RequestLogContext, "redact", side_effect=RuntimeError("filter broke")):
            response, _, _ = self._run_lr()
        self.assertEqual(response.status, 200)
        self.assertIsNone(response.raised)
        self.assertEqual(set(response.json()), {"error", "traceback", "register_data", "title_plan_data"})
        self.assertIn(f" - ERROR - {MARKER}: ", self.log.getvalue())
        # Credentials are still redacted before the logger (Stage 1), even then.
        self.assertNotIn(PASSWORD, self.log.getvalue())

    def test_success_path_unchanged(self):
        response, stdout, _ = self._run_lr()                   # the fake succeeds
        self.assertEqual(response.status, 200)
        self.assertNotIn(MARKER, self.log.getvalue())
        self.assertIn("[LR-SERVICE] Scraper completed successfully!", stdout)   # not touched by G1
        self._assert_no_sentinel(stdout, "stdout")


class NoPrintInTheErrorPath(unittest.TestCase):

    def test_except_block_has_no_print(self):
        source = (BACKEND / "app" / "scrapers" / "service.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        fn = next(n for n in ast.walk(tree)
                  if isinstance(n, ast.AsyncFunctionDef) and n.name == "run_landregistry_scraper")
        handlers = [h for n in ast.walk(fn) if isinstance(n, ast.Try) for h in n.handlers
                    if isinstance(h.type, ast.Name) and h.type.id == "Exception"]
        self.assertEqual(len(handlers), 1)
        calls = [n.func.id for n in ast.walk(handlers[0])
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
        self.assertNotIn("print", calls)
        logged = [n for n in ast.walk(handlers[0]) if isinstance(n, ast.Call)
                  and isinstance(n.func, ast.Attribute) and n.func.attr == "error"
                  and isinstance(n.func.value, ast.Name) and n.func.value.id == "logger"]
        self.assertEqual(len(logged), 1, textwrap.shorten(ast.dump(handlers[0]), 300))


if __name__ == "__main__":
    unittest.main()
