"""Tests for tools/resource_sample.py (guide Part C, Phase 1 step 2).

Everything runs against fixture cgroup and /proc trees in a temp directory and
a fake Playwright: no real cgroup, no process inspection, no browser, no server.
"""
from __future__ import annotations

import ast
import builtins
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1]
TOOL = BACKEND / "tools" / "resource_sample.py"
sys.path.insert(0, str(BACKEND / "tools"))
import resource_sample as rs  # noqa: E402

MIB = 1024 * 1024
TICKS = 100


def stat_line(pid: int, comm: str, ppid: int = 1, ut: int = 0, st: int = 0,
              cut: int = 0, cst: int = 0, start: int = 1000) -> str:
    return (f"{pid} ({comm}) S {ppid} {pid} {pid} 0 -1 4194304 10 0 0 0 "
            f"{ut} {st} {cut} {cst} 20 0 1 0 {start} 1000000 100 18446744073709551615\n")


class _Tree:
    """A fixture cgroup directory and /proc directory."""

    def __init__(self, case: unittest.TestCase) -> None:
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cg = self.root / "cg"
        self.proc = self.root / "proc"
        self.cg.mkdir()
        self.proc.mkdir()

    def cgroup(self, usage_usec: int, mem: int, anon: int, pids: list[int]) -> None:
        (self.cg / "cpu.stat").write_text(f"usage_usec {usage_usec}\nuser_usec 1\nsystem_usec 1\n")
        (self.cg / "memory.current").write_text(f"{mem}\n")
        (self.cg / "memory.stat").write_text(f"file 5\nanon {anon}\nkernel 7\n")
        (self.cg / "cgroup.procs").write_text("".join(f"{p}\n" for p in pids))

    def process(self, pid: int, comm: str, cmdline: list[str] | None = None, **kw) -> None:
        d = self.proc / str(pid)
        d.mkdir(exist_ok=True)
        (d / "stat").write_text(stat_line(pid, comm, **kw))
        (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in (cmdline or [comm])) + b"\0")

    def remove(self, pid: int) -> None:
        for f in (self.proc / str(pid)).iterdir():
            f.unlink()
        (self.proc / str(pid)).rmdir()


class ParsingTests(unittest.TestCase):

    def test_proc_stat_with_spaces_and_parentheses_in_the_name(self):
        st = rs.parse_proc_stat(stat_line(42, "a b) c", ppid=7, ut=11, st=12, cut=13, cst=14, start=99))
        self.assertEqual((st.pid, st.comm, st.ppid), (42, "a b) c", 7))
        self.assertEqual((st.utime, st.stime, st.cutime, st.cstime, st.starttime), (11, 12, 13, 14, 99))

    def test_cpu_stat_and_memory_stat(self):
        self.assertEqual(rs.parse_cpu_usage_usec("usage_usec 123\nuser_usec 1\n"), 123)
        self.assertEqual(rs.parse_memory_stat_anon("file 1\nanon 456\nanon_thp 0\n"), 456)
        with self.assertRaises(ValueError):
            rs.parse_cpu_usage_usec("user_usec 1\n")
        with self.assertRaises(ValueError):
            rs.parse_memory_stat_anon("file 1\nanon_thp 2\n")

    def test_categories(self):
        cases = {"python3.12": "python", "python": "python", "chrome": "chrome",
                 "headless_shell": "chrome", "chrome_crashpad": "chrome", "chromium-browse": "chrome",
                 "node": "node", "nginx": "other", "supervisord": "other", "Xvfb": "other"}
        for comm, want in cases.items():
            self.assertEqual(rs.category(comm), want, comm)


class ReaderConfinementTests(unittest.TestCase):

    def test_reads_inside_roots_and_refuses_outside(self):
        t = _Tree(self)
        (t.cg / "x").write_text("ok")
        (t.root / "cg2").mkdir()
        (t.root / "cg2" / "y").write_text("no")
        r = rs.Reader([t.cg])
        self.assertEqual(r.text(t.cg / "x"), "ok")
        for bad in (t.root / "cg2" / "y",                 # sibling with the same prefix
                    t.cg / ".." / "cg2" / "y",            # escape with ..
                    t.root):
            with self.assertRaises(rs.OutsideAllowedRoots, msg=str(bad)):
                r.text(bad)

    def test_sample_opens_nothing_outside_the_given_directories(self):
        t = _Tree(self)
        t.cgroup(1_000_000, 10 * MIB, 5 * MIB, [10])
        t.process(10, "python3.12", ut=1)
        opened: list[str] = []
        real_open = builtins.open

        def spy(file, *a, **k):
            opened.append(os.path.abspath(file))
            return real_open(file, *a, **k)

        sampler = rs.CgroupSampler(t.cg, t.proc, by_process=True, ticks=TICKS)
        with mock.patch("builtins.open", spy):
            rs.run_sample(sampler, 1.0, 0.5, io.StringIO(), clock=iter([0, 0, 0.5, 0.5, 1.0, 1.0]).__next__,
                          sleep=lambda s: None)
        self.assertTrue(opened)
        for path in opened:
            self.assertTrue(path.startswith(str(t.cg)) or path.startswith(str(t.proc)), path)


class SampleModeTests(unittest.TestCase):

    def run_window(self, t: _Tree, steps: list, by_process: bool = True) -> tuple[list, str]:
        """``steps[i]`` mutates the fixtures before sample i+1."""
        state = {"i": 0}

        def sleep(_s):
            steps[state["i"]]()
            state["i"] += 1

        out = io.StringIO()
        sampler = rs.CgroupSampler(t.cg, t.proc, by_process=by_process, ticks=TICKS)
        # clock: start, then per loop "now" and the sample's own time
        times = iter([0.0] + [x for i in range(1, len(steps) + 2) for x in (float(i - 1), float(i))])
        samples = rs.run_sample(sampler, float(len(steps)), 1.0, out, clock=times.__next__, sleep=sleep)
        return samples, out.getvalue()

    def test_window_totals_maxima_and_split(self):
        t = _Tree(self)
        t.cgroup(1_000_000, 100 * MIB, 60 * MIB, [10, 20, 30])
        t.process(10, "python3.12", ut=100, st=0)
        t.process(20, "node", ut=50)
        t.process(30, "chrome", ut=200, start=500)

        def step1():
            t.cgroup(4_000_000, 300 * MIB, 200 * MIB, [10, 20, 30, 40])
            t.process(10, "python3.12", ut=150, st=10)      # +60 ticks
            t.process(20, "node", ut=70)                     # +20
            t.process(30, "chrome", ut=300, start=500)       # +100
            t.process(40, "chrome", ut=40, start=900)        # new: counted from 0 -> +40

        def step2():
            t.cgroup(5_000_000, 150 * MIB, 90 * MIB, [10, 20, 30])
            t.process(10, "python3.12", ut=160, st=10)      # +70 total
            t.process(30, "chrome", ut=310, start=777)       # PID reused: a new process, +310
            t.remove(40)                                     # ended: last seen value (40) counts

        samples, text = self.run_window(t, [step1, step2])
        self.assertEqual(len(samples), 3)
        summary = text.strip().splitlines()[-1]
        fields = dict(kv.split("=", 1) for kv in summary.split()[1:])
        self.assertEqual(fields["cpu_ms"], "4000")
        self.assertEqual(fields["mem_max_mb"], "300.0")       # maximum over the window, not the end
        self.assertEqual(fields["anon_max_mb"], "200.0")
        self.assertEqual(fields["anon_start_mb"], "60.0")
        self.assertEqual(fields["cpu_python_ms"], "700")      # 70 ticks at 100 Hz
        self.assertEqual(fields["cpu_node_ms"], "200")
        # chrome: pid 30 first life +100, pid 30 second life +310, pid 40 +40
        self.assertEqual(fields["cpu_chrome_ms"], "4500")
        self.assertEqual(fields["cpu_other_ms"], "0")
        self.assertEqual(fields["split_coverage"], f"{(700 + 200 + 4500) / 4000:.2f}")
        self.assertEqual(text.count("sample t_s="), 3)

    def test_without_by_process_no_split_and_proc_not_needed(self):
        t = _Tree(self)
        t.cgroup(0, MIB, MIB, [])
        samples, text = self.run_window(t, [lambda: t.cgroup(2000, 2 * MIB, MIB, [])], by_process=False)
        self.assertNotIn("cpu_python_ms", text)
        self.assertIn("cpu_ms=2", text.splitlines()[-1])

    def test_process_that_ends_between_reads_is_skipped(self):
        t = _Tree(self)
        t.cgroup(0, MIB, MIB, [10, 99])                     # 99 is listed but already gone
        t.process(10, "python3.12", ut=1)
        sample = rs.CgroupSampler(t.cg, t.proc, by_process=True, ticks=TICKS).sample(0.0)
        self.assertEqual([k[0] for k in sample.procs], [10])


class ProcessTreeTests(unittest.TestCase):

    def build(self) -> _Tree:
        t = _Tree(self)
        t.process(100, "python3.12", ppid=1, ut=10, st=5, cut=3, cst=2)       # the tool itself
        t.process(200, "node", ppid=100, ut=20)
        t.process(300, "chrome", ppid=200, ut=30,
                  cmdline=["/ms-playwright/chrome", "--headless", "--disable-features=A,B",
                           "--disable-features=C"])
        t.process(301, "chrome", ppid=300, ut=40, cmdline=["/ms-playwright/chrome", "--type=renderer"])
        t.process(999, "chrome", ppid=1, ut=5000, cmdline=["/other/chrome"])  # not ours
        (t.proc / "self").mkdir()                                              # non-numeric entry
        return t

    def test_members_and_cpu_include_reaped_children_only_once(self):
        tree = rs.ProcessTree(100, self.build().proc, ticks=TICKS)
        self.assertEqual(sorted(tree.members()), [100, 200, 300, 301])
        self.assertAlmostEqual(tree.cpu_seconds(), (10 + 5 + 3 + 2 + 20 + 30 + 40) / TICKS)

    def test_browser_cmdline_is_the_process_without_type(self):
        cmdlines = rs.ProcessTree(100, self.build().proc, ticks=TICKS).browser_cmdlines()
        self.assertEqual(cmdlines, [["/ms-playwright/chrome", "--headless",
                                     "--disable-features=A,B", "--disable-features=C"]])


class _FakePage:
    def __init__(self, log, fail_goto=False):
        self.log, self.fail_goto = log, fail_goto

    def goto(self, url):
        self.log.append(("goto", url))
        if self.fail_goto:
            raise RuntimeError("boom")


class _FakeContext:
    def __init__(self, log, fail_goto):
        self.log, self.fail_goto = log, fail_goto
        log.append("context")

    def new_page(self):
        return _FakePage(self.log, self.fail_goto)

    def close(self):
        self.log.append("context_close")


class _FakeBrowser:
    def __init__(self, log, fail_goto):
        self.log, self.fail_goto = log, fail_goto

    def new_context(self):
        return _FakeContext(self.log, self.fail_goto)

    def close(self):
        self.log.append("browser_close")


class _FakeChromium:
    def __init__(self, log, fail_goto):
        self.log, self.fail_goto = log, fail_goto

    def launch(self, headless, args):
        self.log.append(("launch", headless, tuple(args)))
        return _FakeBrowser(self.log, self.fail_goto)


class _FakePlaywright:
    def __init__(self, log, fail_goto=False):
        self.log = log
        self.chromium = _FakeChromium(log, fail_goto)

    def start(self):
        self.log.append("start")
        return self

    def stop(self):
        self.log.append("stop")


class _CountingTree:
    def __init__(self):
        self.calls = 0

    def cpu_seconds(self):
        self.calls += 1
        return self.calls * 0.5

    def browser_cmdlines(self):
        return [["/chrome", "--disable-features=X"]]


class LaunchBenchTests(unittest.TestCase):

    def test_cycles_contexts_args_and_everything_closed(self):
        log: list = []
        result = rs.run_launch_bench(3, 5, playwright_factory=lambda: _FakePlaywright(log),
                                     browser_args=lambda: ["--a", "--b"], tree=_CountingTree())
        launches = [e for e in log if isinstance(e, tuple) and e[0] == "launch"]
        self.assertEqual(len(launches), 4)                           # 3 cycles + 1 for the contexts
        self.assertTrue(all(e == ("launch", True, ("--a", "--b")) for e in launches))
        self.assertEqual(log.count("context"), 3 + 5)
        self.assertEqual(log.count("context_close"), 3 + 5)
        self.assertEqual(log.count("browser_close"), 4)
        self.assertEqual((log.count("start"), log.count("stop")), (4, 4))
        self.assertTrue(all(e == ("goto", "about:blank") for e in log if isinstance(e, tuple) and e[0] == "goto"))
        self.assertEqual((result.launch_cycles, result.context_cycles), (3, 5))
        self.assertAlmostEqual(result.launch_cpu_s, 0.5)
        self.assertAlmostEqual(result.context_cpu_s, 0.5)
        self.assertEqual(result.browser_cmdlines, [["/chrome", "--disable-features=X"]])

    def test_failure_still_closes_context_browser_and_driver(self):
        log: list = []
        with self.assertRaises(RuntimeError):
            rs.run_launch_bench(1, 1, playwright_factory=lambda: _FakePlaywright(log, fail_goto=True),
                                browser_args=lambda: [], tree=None)
        self.assertEqual(log.count("context"), log.count("context_close"))
        self.assertEqual(log.count("browser_close"), 1)
        self.assertEqual(log.count("start"), log.count("stop"))

    def test_without_proc_cpu_is_unavailable(self):
        result = rs.run_launch_bench(2, 2, playwright_factory=lambda: _FakePlaywright([]),
                                     browser_args=lambda: [], tree=None)
        lines = rs.format_bench(result, "win32")
        self.assertIn("launch_cpu_s_per_cycle=unavailable", lines[0])
        self.assertIn("context_cpu_s_per_cycle=unavailable", lines[1])
        self.assertEqual(lines[2], "browser_cmdline unavailable")

    def test_format_reports_disable_features_switches(self):
        result = rs.BenchResult(2, 4.0, 1.0, 4, 2.0, 0.4,
                                [["/chrome", "--disable-features=A", "--x", "--disable-features=B"]])
        lines = rs.format_bench(result, "linux")
        self.assertIn("launch_cpu_s_per_cycle=0.500", lines[0])
        self.assertIn("context_cpu_s_per_cycle=0.100", lines[1])
        self.assertIn("disable_features_switches=2", lines[3])


class CliTests(unittest.TestCase):

    def test_bounds_are_enforced(self):
        for argv in (["sample", "--cgroup", "x", "--duration", "0"],
                     ["sample", "--cgroup", "x", "--duration", "5", "--interval", "20"],
                     ["sample", "--cgroup", "x", "--duration", str(rs.MAX_DURATION_S + 1)],
                     ["launch-bench", "--cycles", "0"],
                     ["sample", "--duration", "5"]):
            with self.assertRaises(SystemExit, msg=argv), mock.patch("sys.stderr", io.StringIO()):
                rs.build_parser().parse_args(argv)

    def test_tool_uses_only_the_standard_library_at_import(self):
        tree = ast.parse(TOOL.read_text(encoding="utf-8"))
        top = set()
        for node in tree.body:
            if isinstance(node, ast.Import):
                top.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                top.add((node.module or "").split(".")[0])
        self.assertLessEqual(top, {"__future__", "argparse", "os", "sys", "time", "dataclasses",
                                   "pathlib", "typing"})

    def test_runs_standalone_isolated_against_a_fixture_cgroup(self):
        t = _Tree(self)
        t.cgroup(0, MIB, MIB, [])
        proc = subprocess.run([sys.executable, "-I", str(TOOL), "sample", "--cgroup", str(t.cg),
                               "--duration", "1", "--interval", "0.5"],
                              capture_output=True, text=True, timeout=60, cwd=str(t.root))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("summary samples=", proc.stdout)


if __name__ == "__main__":
    unittest.main()
