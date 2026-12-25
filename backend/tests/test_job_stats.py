"""Stage 4: the offline statistics script backend/tools/job_stats.py.

Fixture logs only: nothing is read from a server, no network.
"""
from __future__ import annotations

import ast
import importlib.util
import io
import random
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND / "tools" / "job_stats.py"

_spec = importlib.util.spec_from_file_location("job_stats_under_test", SCRIPT)
job_stats = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(job_stats)

P = "2026-12-23 10:00:00,000 - "


def request_line(route, ms, status=200, outcome="ok", method="GET"):
    return (f"{P}app.request_timing - INFO - request method={method} route={route} "
            f"status={status} duration_ms={ms} outcome={outcome}")


def job_line(name, kind="browser", outcome="ok", slot="0", **metrics):
    fields = " ".join(f"{k}={v}" for k, v in metrics.items())
    return f"{P}app.core.concurrency - INFO - job={name} kind={kind} {fields} outcome={outcome} slot={slot}"


def fixture_log():
    lines = [
        f"{P}uvicorn.error - INFO - Started server process [4242]",
        f"{P}uvicorn.error - INFO - Application startup complete.",
        f'{P}uvicorn.access - INFO - 127.0.0.1:50000 - "GET /core/health HTTP/1.1" 200',
        f"{P}app.scrapers.service - INFO - run_tax_scraper: headless_mode from env = True",
        f"{P}other - INFO - jobs=5 subjob=1 requests=3",
    ]
    # /scrapers/idu: durations 1..100 in random order, two errors.
    durations = list(range(1, 101))
    random.Random(4).shuffle(durations)
    for i, ms in enumerate(durations):
        outcome = "error" if i in (3, 77) else "ok"
        lines.append(request_line("/scrapers/idu", ms, status=500 if outcome == "error" else 200,
                                  outcome=outcome))
    lines.append(request_line("/core/health", 7))
    lines.append(request_line("<unmatched>", 3, status=404))
    lines.append(request_line("/scrapers/idu", 999, method="POST"))
    # job eiir, i = 1..20: queue i, run 10*i, total 11*i; extra Stage 10 fields.
    for i in range(1, 21):
        outcome = "error" if i % 5 == 0 else ("cancelled_while_running" if i == 7 else "ok")
        lines.append(job_line("eiir", queue_wait_ms=i, run_ms=10 * i, total_ms=11 * i,
                              outcome=outcome, slot=str(i % 3)) + " truncated=false pages_read=3")
    # job idu: two runs and one busy rejection with no run_ms.
    lines.append(job_line("idu", queue_wait_ms=5, run_ms=40000, total_ms=40005))
    lines.append(job_line("idu", queue_wait_ms=7, run_ms=50000, total_ms=50007, outcome="timeout"))
    lines.append(job_line("idu", queue_wait_ms=30000, total_ms=30000, outcome="busy", slot="-"))
    lines.append(job_line("propertydata", kind="api", queue_wait_ms=0, run_ms=850, total_ms=850))
    malformed = [
        f"{P}x - INFO - request method=GET route=/x status=200 duration_ms=abc outcome=ok",
        f"{P}x - INFO - request method=GET route=/x status=200 outcome=ok",
        f"{P}x - INFO - request method=GET route=/x status=200 duration_ms=5 outcome=ok trailing",
        f"{P}x - INFO - request method=GET route=/x status=2xx duration_ms=5 outcome=ok",
        f"{P}x - INFO - request method=GET route=/x status=200 duration_ms=5 duration_ms=6 outcome=ok",
        f"{P}x - INFO - job=idu kind=browser run_ms=-5 outcome=ok slot=0",
        f"{P}x - INFO - job= kind=api run_ms=5 outcome=ok slot=0",
        f"{P}x - INFO - job=idu kind=api outcome=ok slot=0",
        f"{P}x - INFO - job=idu run_ms=5 outcome=ok slot=0",
        f"{P}x - INFO - job=idu kind=api run_ms=1.5 outcome=ok slot=0",
    ]
    return lines + malformed, len(malformed)


class PercentileTests(unittest.TestCase):
    def test_nearest_rank(self):
        values = list(range(1, 101))
        random.Random(1).shuffle(values)
        self.assertEqual([job_stats.percentile(values, p) for p in (50, 95, 99, 100)],
                         [50, 95, 99, 100])
        self.assertEqual(job_stats.percentile([1, 2, 3, 4], 50), 2)
        self.assertEqual(job_stats.percentile([10, 20, 30], 95), 30)
        self.assertEqual(job_stats.percentile([10, 20, 30], 1), 10)

    def test_single_sample(self):
        for p in (50, 95, 99):
            self.assertEqual(job_stats.percentile([42], p), 42)

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            job_stats.percentile([], 50)

    def test_does_not_change_its_input(self):
        values = [3, 1, 2]
        job_stats.percentile(values, 50)
        self.assertEqual(values, [3, 1, 2])


class ParseTests(unittest.TestCase):
    def test_request_record(self):
        rec = job_stats.parse_line(request_line("/scrapers/idu/result/{session_id}", 12))
        self.assertEqual(rec["group"], "request GET /scrapers/idu/result/{session_id}")
        self.assertEqual(rec["metrics"], {"duration_ms": 12})
        self.assertEqual(rec["outcome"], "ok")

    def test_full_route_templates_group_separately(self):
        """The full templates now logged for prefixed routers, beside the
        scraper templates and the unmatched placeholder."""
        lines = [request_line("/core/", 1), request_line("/core/health", 2),
                 request_line("/auth/login", 3), request_line("/auth/register", 4, method="POST"),
                 request_line("/scrapers/idu/result/{session_id}", 5),
                 request_line("<unmatched>", 6, status=404), request_line("/core/health", 8)]
        summary = job_stats.summarise(lines)
        self.assertEqual(summary["malformed"], 0)
        self.assertEqual({k: g["count"] for k, g in summary["groups"].items()}, {
            "request GET /core/": 1, "request GET /core/health": 2, "request GET /auth/login": 1,
            "request POST /auth/register": 1, "request GET /scrapers/idu/result/{session_id}": 1,
            "request GET <unmatched>": 1})
        self.assertEqual(summary["groups"]["request GET /core/health"]["stats"]["duration_ms"]["max"], 8)

    def test_bare_records_without_log_prefix(self):
        self.assertEqual(job_stats.parse_line(
            "request method=GET route=/a status=200 duration_ms=1 outcome=ok")["group"],
            "request GET /a")
        self.assertEqual(job_stats.parse_line(
            "job=lps kind=browser queue_wait_ms=1 run_ms=2 total_ms=3 outcome=ok slot=1")["group"],
            "job lps")

    def test_job_record_with_extra_fields_and_missing_timer(self):
        rec = job_stats.parse_line(job_line("idu", queue_wait_ms=9, total_ms=9, outcome="busy"))
        self.assertEqual(rec["metrics"], {"queue_wait_ms": 9, "total_ms": 9})
        self.assertEqual((rec["kind"], rec["outcome"]), ("browser", "busy"))
        rec = job_stats.parse_line(job_line("eiir", run_ms=1) + " truncated=true pages_read=10")
        self.assertEqual(rec["metrics"], {"run_ms": 1})

    def test_other_lines_are_not_records(self):
        for line in ("", "   ", "Application startup complete.",
                     '127.0.0.1:1 - "GET /core/health HTTP/1.1" 200',
                     "jobs=5 subjob=1", "a request was made", "requested method=GET"):
            self.assertIsNone(job_stats.parse_line(line), line)

    def test_malformed_lines(self):
        _, n = fixture_log()
        for line in fixture_log()[0][-n:]:
            self.assertIs(job_stats.parse_line(line), job_stats.MALFORMED, line)

    def test_hostile_line_is_parsed_quickly(self):
        line = "request method=GET " + " ".join("a=b=c=d=e" for _ in range(20000)) + " !"
        begin = time.perf_counter()
        self.assertIs(job_stats.parse_line(line), job_stats.MALFORMED)
        line = "job=x " + " ".join("k==v=" for _ in range(20000)) + " x"
        self.assertIs(job_stats.parse_line(line), job_stats.MALFORMED)
        self.assertLess(time.perf_counter() - begin, 2.0)


class SummaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines, cls.n_malformed = fixture_log()
        cls.summary = job_stats.summarise(lines)
        cls.groups = cls.summary["groups"]

    def test_counts(self):
        self.assertEqual(self.summary["malformed"], self.n_malformed)
        self.assertEqual(self.summary["records"], 100 + 3 + 20 + 3 + 1)
        self.assertEqual(set(self.groups), {
            "request GET /scrapers/idu", "request POST /scrapers/idu", "request GET /core/health",
            "request GET <unmatched>", "job eiir", "job idu", "job propertydata"})

    def test_request_percentiles_and_outcomes(self):
        idu = self.groups["request GET /scrapers/idu"]
        self.assertEqual(idu["count"], 100)
        self.assertEqual(dict(idu["outcomes"]), {"ok": 98, "error": 2})
        self.assertEqual(idu["stats"]["duration_ms"],
                         {"n": 100, "p50": 50, "p95": 95, "p99": 99, "max": 100})

    def test_single_sample_group(self):
        self.assertEqual(self.groups["request GET /core/health"]["stats"]["duration_ms"],
                         {"n": 1, "p50": 7, "p95": 7, "p99": 7, "max": 7})

    def test_job_percentiles_and_outcomes(self):
        eiir = self.groups["job eiir"]
        self.assertEqual(eiir["count"], 20)
        self.assertEqual(dict(eiir["outcomes"]), {"ok": 15, "error": 4, "cancelled_while_running": 1})
        self.assertEqual(dict(eiir["kinds"]), {"browser": 20})
        self.assertEqual(eiir["stats"]["queue_wait_ms"], {"n": 20, "p50": 10, "p95": 19, "p99": 20, "max": 20})
        self.assertEqual(eiir["stats"]["run_ms"], {"n": 20, "p50": 100, "p95": 190, "p99": 200, "max": 200})
        self.assertEqual(eiir["stats"]["total_ms"], {"n": 20, "p50": 110, "p95": 209, "p99": 220, "max": 220})

    def test_absent_timer_is_not_counted_as_zero(self):
        idu = self.groups["job idu"]
        self.assertEqual(dict(idu["outcomes"]), {"ok": 1, "timeout": 1, "busy": 1})
        self.assertEqual(idu["stats"]["run_ms"], {"n": 2, "p50": 40000, "p95": 50000, "p99": 50000, "max": 50000})
        self.assertEqual(idu["stats"]["queue_wait_ms"]["n"], 3)
        self.assertEqual(idu["stats"]["queue_wait_ms"]["max"], 30000)

    def test_report_text(self):
        report = job_stats.format_report(self.summary)
        self.assertIn(f"timing records: 127  malformed lines skipped: {self.n_malformed}", report)
        self.assertIn("request GET /scrapers/idu\n  count=100  outcomes: error=2 ok=98", report)
        self.assertRegex(report, r"duration_ms\s+n=100\s+p50=50\s+p95=95\s+p99=99\s+max=100")
        self.assertIn("job eiir  (kind: browser)", report)
        self.assertRegex(report, r"total_ms\s+n=20\s+p50=110\s+p95=209\s+p99=220\s+max=220")
        self.assertIn("job propertydata  (kind: api)", report)
        for word in ("avg", "average", "mean"):
            self.assertNotIn(word, report.lower())

    def test_empty_input(self):
        summary = job_stats.summarise([])
        self.assertEqual((summary["records"], summary["malformed"], summary["groups"]), (0, 0, {}))
        self.assertIn("No timing records found.", job_stats.format_report(summary))
        only_noise = job_stats.summarise(["hello", "", '"GET / HTTP/1.1" 200'])
        self.assertEqual(only_noise["records"], 0)


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        lines, _ = fixture_log()
        self.text = "\n".join(lines) + "\n"
        self.path = Path(self.tmp.name) / "api.log"
        self.path.write_text(self.text, encoding="utf-8")

    def _main(self, argv, stdin_text=""):
        out = io.StringIO()
        code = job_stats.main(argv, stdin=io.StringIO(stdin_text), stdout=out)
        return code, out.getvalue()

    def test_file_stdin_and_dash_agree(self):
        from_file = self._main([str(self.path)])
        from_stdin = self._main([], self.text)
        from_dash = self._main(["-"], self.text)
        self.assertEqual(from_file[0], 0)
        self.assertEqual(from_file, from_stdin)
        self.assertEqual(from_file, from_dash)

    def test_several_files_are_combined(self):
        code, out = self._main([str(self.path), str(self.path)])
        self.assertEqual(code, 0)
        self.assertIn("timing records: 254", out)

    def test_empty_file(self):
        empty = Path(self.tmp.name) / "empty.log"
        empty.write_text("", encoding="utf-8")
        self.assertEqual(self._main([str(empty)]),
                         (0, "timing records: 0  malformed lines skipped: 0\nNo timing records found.\n"))

    def test_undecodable_bytes_do_not_stop_it(self):
        raw = Path(self.tmp.name) / "raw.log"
        raw.write_bytes(b"\xff\xfe garbage\n" + request_line("/a", 4).encode() + b"\n\x80\n")
        code, out = self._main([str(raw)])
        self.assertEqual(code, 0)
        self.assertIn("timing records: 1", out)

    def test_runs_standalone_isolated(self):
        """`python -I tools/job_stats.py`: no backend imports, no site packages
        needed, reading a file and reading stdin."""
        by_file = subprocess.run([sys.executable, "-I", str(SCRIPT), str(self.path)],
                                 capture_output=True, timeout=60)
        self.assertEqual(by_file.returncode, 0, by_file.stderr)
        by_pipe = subprocess.run([sys.executable, "-I", str(SCRIPT)], input=self.text.encode(),
                                 capture_output=True, timeout=60)
        self.assertEqual(by_pipe.returncode, 0, by_pipe.stderr)
        self.assertEqual(by_file.stdout, by_pipe.stdout)
        self.assertIn(b"job eiir", by_file.stdout)

    def test_standard_library_only_and_no_network(self):
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertEqual(imported - {"__future__", "argparse", "collections", "io", "math", "re", "sys"},
                         set())


if __name__ == "__main__":
    unittest.main()
