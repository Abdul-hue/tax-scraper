"""Read-only CPU and memory measurement for the Scraper Tool (guide Part C,
Phase 1 step 2; Stage 15 with the corrections in C.8 R3 and R11).

Two modes. Both only READ files and print key=value lines; neither changes,
signals or attaches to any process, and neither makes a network call.

``sample``: cgroup v2 counters of one container, every ``--interval`` seconds
for ``--duration`` seconds::

    python tools/resource_sample.py sample --cgroup /sys/fs/cgroup/system.slice/docker-<id>.scope \\
        --duration 600 [--by-process] [--proc-root /proc]

  * CPU from ``cpu.stat`` ``usage_usec`` (every process in the cgroup,
    Chromium grandchildren included). This total is the figure of record.
  * Memory: ``memory.current`` (includes page cache) and the ``anon`` line of
    ``memory.stat`` (process memory). Both are reported, never confused, and
    the summary gives their MAXIMUM OVER THIS WINDOW. ``memory.peak`` is not
    used: it is the cgroup's lifetime peak and cannot give a per-job figure.
  * ``--by-process`` splits CPU by process type (python = Uvicorn workers,
    chrome, node = Playwright driver, other), from ``/proc/<pid>/stat`` of the
    processes listed in ``cgroup.procs``. The split is approximate: a process
    that starts and ends between two samples is missed, and one that ends loses
    up to one interval. ``split_coverage`` (split total / cgroup total) says
    how much of the cgroup's CPU the split saw. This split decides the Phase 6
    gates (is Python or Chromium the cost?).

  Run it from the HOST against the container's cgroup directory, so nothing is
  executed inside the container (``cgroup.procs`` then lists host PIDs, which
  is what ``--proc-root /proc`` on the host needs). It also works inside a
  container against ``/sys/fs/cgroup``.

  **Running it on the shared production server needs the user's approval
  (guide C.9, Q30).** Until then it is for controlled, offline use only.

``launch-bench``: the cost of starting a browser versus a new context, on
``about:blank`` only (no site, no network request by the tool)::

    python tools/resource_sample.py launch-bench [--cycles 20] [--contexts 20]

  * Cycle A, ``--cycles`` times: start Playwright, launch Chromium with the
    scrapers' own ``get_browser_args()``, open a context and a page on
    ``about:blank``, close everything, stop Playwright (today's per-job cost).
  * Cycle B: one browser stays up; ``--contexts`` times open a context and a
    page on ``about:blank`` and close them (the warm-browser cost, Stage 19).
  * Linux: CPU of this process plus all its descendants (Playwright's node
    driver, every Chromium process), from ``/proc``: live processes' own
    utime+stime plus their reaped children's cutime+cstime, before and after.
    Elsewhere only wall time is reported (cpu=unavailable).
  * Prints the effective command line of the Chromium browser process
    (``/proc/<pid>/cmdline``), which answers Stage 16f step 1.

  The figures describe the machine it runs on. A run in WSL2 on the laptop is
  labelled as such in the guide and is never presented as a production figure.

Standard library only, except ``launch-bench``, which imports Playwright and
``scrapers.common.browser`` when (and only when) that mode runs.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, TextIO

BACKEND = Path(__file__).resolve().parents[1]

MIB = 1024 * 1024
MAX_DURATION_S = 4 * 3600
CHROME_COMMS = ("chrome", "chromium", "chromium-browse", "headless_shell", "chrome_crashpad")
CATEGORIES = ("python", "chrome", "node", "other")


# ---------------------------------------------------------------------------
# Confined reading: every file this tool reads goes through here.
# ---------------------------------------------------------------------------

class OutsideAllowedRoots(Exception):
    """A read outside the directories the tool was given (a bug, never data)."""


class Reader:
    """Reads text files, but only under the given root directories."""

    def __init__(self, roots: Iterable[os.PathLike | str]) -> None:
        self.roots = [Path(os.path.abspath(r)) for r in roots]

    def _check(self, path: Path) -> Path:
        absolute = Path(os.path.abspath(path))
        for root in self.roots:
            if absolute == root or root in absolute.parents:
                return absolute
        raise OutsideAllowedRoots(str(absolute))

    def text(self, path: os.PathLike | str) -> str:
        with open(self._check(Path(path)), "r", encoding="utf-8", errors="replace") as f:
            return f.read()

    def raw(self, path: os.PathLike | str) -> bytes:
        with open(self._check(Path(path)), "rb") as f:
            return f.read()

    def listdir(self, path: os.PathLike | str) -> list[str]:
        return os.listdir(self._check(Path(path)))


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def parse_cpu_usage_usec(text: str) -> int:
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "usage_usec":
            return int(parts[1])
    raise ValueError("cpu.stat has no usage_usec line")


def parse_memory_stat_anon(text: str) -> int:
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "anon":
            return int(parts[1])
    raise ValueError("memory.stat has no anon line")


@dataclass(frozen=True)
class ProcStat:
    pid: int
    comm: str
    ppid: int
    utime: int
    stime: int
    cutime: int
    cstime: int
    starttime: int


def parse_proc_stat(text: str) -> ProcStat:
    """Parse ``/proc/<pid>/stat``. The command name (field 2) may contain
    spaces and parentheses, so the fields after it are read after the LAST
    ``)``."""
    left, right = text.index("("), text.rindex(")")
    pid = int(text[:left].strip())
    comm = text[left + 1:right]
    rest = text[right + 2:].split()          # rest[0] is field 3 (state)
    return ProcStat(pid=pid, comm=comm, ppid=int(rest[1]),
                    utime=int(rest[11]), stime=int(rest[12]),
                    cutime=int(rest[13]), cstime=int(rest[14]),
                    starttime=int(rest[19]))


def category(comm: str) -> str:
    name = comm.lower()
    if name.startswith("python"):
        return "python"
    if name in CHROME_COMMS or name.startswith("chrome"):
        return "chrome"
    if name == "node":
        return "node"
    return "other"


def clock_ticks() -> int:
    try:
        return int(os.sysconf("SC_CLK_TCK"))
    except (AttributeError, ValueError, OSError):
        return 100


# ---------------------------------------------------------------------------
# sample mode
# ---------------------------------------------------------------------------

@dataclass
class CgroupSample:
    t: float
    cpu_usec: int
    mem_bytes: int
    anon_bytes: int
    procs: dict[tuple[int, int], ProcStat] = field(default_factory=dict)


class CgroupSampler:
    def __init__(self, cgroup: os.PathLike | str, proc_root: os.PathLike | str = "/proc",
                 by_process: bool = False, ticks: int | None = None) -> None:
        self.cgroup = Path(cgroup)
        self.proc_root = Path(proc_root)
        self.by_process = by_process
        self.ticks = ticks or clock_ticks()
        roots = [self.cgroup] + ([self.proc_root] if by_process else [])
        self.reader = Reader(roots)

    def _procs(self) -> dict[tuple[int, int], ProcStat]:
        out: dict[tuple[int, int], ProcStat] = {}
        for token in self.reader.text(self.cgroup / "cgroup.procs").split():
            try:
                st = parse_proc_stat(self.reader.text(self.proc_root / token / "stat"))
            except (OSError, ValueError, IndexError):
                continue                      # the process ended between the two reads
            out[(st.pid, st.starttime)] = st  # (pid, starttime): a reused PID is a new process
        return out

    def sample(self, t: float) -> CgroupSample:
        return CgroupSample(
            t=t,
            cpu_usec=parse_cpu_usage_usec(self.reader.text(self.cgroup / "cpu.stat")),
            mem_bytes=int(self.reader.text(self.cgroup / "memory.current").strip()),
            anon_bytes=parse_memory_stat_anon(self.reader.text(self.cgroup / "memory.stat")),
            procs=self._procs() if self.by_process else {},
        )


def split_cpu_ms(samples: list[CgroupSample], ticks: int) -> dict[str, float]:
    """CPU per process category over the window, in ms. A process present at
    the first sample counts from its value there; one that appears later
    counts from 0 (it started inside the window); its last seen value is its
    end value."""
    first: dict[tuple[int, int], ProcStat] = samples[0].procs if samples else {}
    last: dict[tuple[int, int], ProcStat] = {}
    for s in samples:
        last.update(s.procs)
    totals = {c: 0.0 for c in CATEGORIES}
    for key, end in last.items():
        start = first.get(key)
        used = (end.utime + end.stime) - ((start.utime + start.stime) if start else 0)
        totals[category(end.comm)] += max(0, used) * 1000.0 / ticks
    return totals


def _mb(n: int) -> str:
    return f"{n / MIB:.1f}"


def format_sample(s: CgroupSample, base: CgroupSample) -> str:
    return (f"sample t_s={s.t - base.t:.2f} cpu_ms={(s.cpu_usec - base.cpu_usec) / 1000:.0f} "
            f"mem_mb={_mb(s.mem_bytes)} anon_mb={_mb(s.anon_bytes)}")


def summarise(samples: list[CgroupSample], ticks: int, by_process: bool) -> str:
    a, b = samples[0], samples[-1]
    duration = b.t - a.t
    cpu_ms = (b.cpu_usec - a.cpu_usec) / 1000.0
    parts = [
        "summary",
        f"samples={len(samples)}",
        f"duration_s={duration:.2f}",
        f"cpu_ms={cpu_ms:.0f}",
        f"cpu_per_s={(cpu_ms / 1000.0 / duration) if duration > 0 else 0:.3f}",
        f"mem_start_mb={_mb(a.mem_bytes)}",
        f"mem_max_mb={_mb(max(s.mem_bytes for s in samples))}",
        f"anon_start_mb={_mb(a.anon_bytes)}",
        f"anon_max_mb={_mb(max(s.anon_bytes for s in samples))}",
    ]
    if by_process:
        split = split_cpu_ms(samples, ticks)
        parts += [f"cpu_{c}_ms={split[c]:.0f}" for c in CATEGORIES]
        seen = sum(split.values())
        parts.append(f"split_coverage={(seen / cpu_ms) if cpu_ms > 0 else 0:.2f}")
    return " ".join(parts)


def run_sample(sampler: CgroupSampler, duration_s: float, interval_s: float, out: TextIO,
               clock: Callable[[], float] = time.monotonic,
               sleep: Callable[[float], None] = time.sleep) -> list[CgroupSample]:
    start = clock()
    samples = [sampler.sample(start)]
    print(format_sample(samples[0], samples[0]), file=out, flush=True)
    while True:
        now = clock()
        if now - start >= duration_s:
            break
        sleep(min(interval_s, max(0.0, duration_s - (now - start))))
        s = sampler.sample(clock())
        samples.append(s)
        print(format_sample(s, samples[0]), file=out, flush=True)
    print(summarise(samples, sampler.ticks, sampler.by_process), file=out, flush=True)
    return samples


# ---------------------------------------------------------------------------
# launch-bench mode
# ---------------------------------------------------------------------------

class ProcessTree:
    """CPU of one process and all its descendants, read from /proc (Linux)."""

    def __init__(self, root_pid: int, proc_root: os.PathLike | str = "/proc",
                 ticks: int | None = None) -> None:
        self.root_pid = root_pid
        self.proc_root = Path(proc_root)
        self.ticks = ticks or clock_ticks()
        self.reader = Reader([self.proc_root])

    def _all(self) -> dict[int, ProcStat]:
        out: dict[int, ProcStat] = {}
        for name in self.reader.listdir(self.proc_root):
            if not name.isdigit():
                continue
            try:
                st = parse_proc_stat(self.reader.text(self.proc_root / name / "stat"))
            except (OSError, ValueError, IndexError):
                continue
            out[st.pid] = st
        return out

    def members(self) -> dict[int, ProcStat]:
        procs = self._all()
        children: dict[int, list[int]] = {}
        for st in procs.values():
            children.setdefault(st.ppid, []).append(st.pid)
        tree, todo = {}, [self.root_pid]
        while todo:
            pid = todo.pop()
            if pid in procs and pid not in tree:
                tree[pid] = procs[pid]
                todo.extend(children.get(pid, []))
        return tree

    def cpu_seconds(self) -> float:
        """Live members' own CPU plus what they have reaped from ended children.
        No double counting: a reaped child is no longer a live member. A process
        re-parented away from the tree before it ends is not counted."""
        ticks = sum(st.utime + st.stime + st.cutime + st.cstime for st in self.members().values())
        return ticks / self.ticks

    def browser_cmdlines(self) -> list[list[str]]:
        """argv of every Chromium *browser* process in the tree (the one without
        ``--type=``; renderers, GPU and utility processes have one)."""
        found = []
        for pid, st in self.members().items():
            if category(st.comm) != "chrome":
                continue
            try:
                argv = [a.decode("utf-8", "replace")
                        for a in self.reader.raw(self.proc_root / str(pid) / "cmdline").split(b"\0") if a]
            except OSError:
                continue
            if argv and not any(a.startswith("--type=") for a in argv):
                found.append(argv)
        return found


def _default_playwright_factory():
    from playwright.sync_api import sync_playwright
    return sync_playwright()


def _default_browser_args() -> list[str]:
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
    from scrapers.common.browser import get_browser_args
    return list(get_browser_args())


def _open_and_close_page(browser) -> None:
    context = browser.new_context()
    try:
        page = context.new_page()
        page.goto("about:blank")
    finally:
        context.close()


@dataclass
class BenchResult:
    launch_cycles: int
    launch_wall_s: float
    launch_cpu_s: float | None
    context_cycles: int
    context_wall_s: float
    context_cpu_s: float | None
    browser_cmdlines: list[list[str]]


def run_launch_bench(cycles: int, contexts: int, *,
                     playwright_factory: Callable = _default_playwright_factory,
                     browser_args: Callable[[], list[str]] = _default_browser_args,
                     tree: ProcessTree | None = None,
                     clock: Callable[[], float] = time.perf_counter) -> BenchResult:
    args = browser_args()
    cpu = tree.cpu_seconds if tree is not None else (lambda: None)

    def measure(fn: Callable[[], None]) -> tuple[float, float | None]:
        c0, t0 = cpu(), clock()
        fn()
        t1, c1 = clock(), cpu()
        return t1 - t0, (c1 - c0) if (c0 is not None and c1 is not None) else None

    def launch_cycles() -> None:
        for _ in range(cycles):
            pw = playwright_factory().start()
            try:
                browser = pw.chromium.launch(headless=True, args=args)
                try:
                    _open_and_close_page(browser)
                finally:
                    browser.close()
            finally:
                pw.stop()

    launch_wall, launch_cpu = measure(launch_cycles)

    cmdlines: list[list[str]] = []
    pw = playwright_factory().start()
    try:
        browser = pw.chromium.launch(headless=True, args=args)
        try:
            if tree is not None:
                cmdlines = tree.browser_cmdlines()

            def context_cycles() -> None:
                for _ in range(contexts):
                    _open_and_close_page(browser)

            context_wall, context_cpu = measure(context_cycles)
        finally:
            browser.close()
    finally:
        pw.stop()

    return BenchResult(cycles, launch_wall, launch_cpu, contexts, context_wall, context_cpu, cmdlines)


def format_bench(r: BenchResult, platform: str) -> list[str]:
    def per(total: float | None, n: int) -> str:
        return "unavailable" if total is None else f"{total / n:.3f}"

    lines = [
        f"bench platform={platform} launch_cycles={r.launch_cycles} "
        f"launch_wall_s_per_cycle={r.launch_wall_s / r.launch_cycles:.3f} "
        f"launch_cpu_s_per_cycle={per(r.launch_cpu_s, r.launch_cycles)}",
        f"bench platform={platform} context_cycles={r.context_cycles} "
        f"context_wall_s_per_cycle={r.context_wall_s / r.context_cycles:.3f} "
        f"context_cpu_s_per_cycle={per(r.context_cpu_s, r.context_cycles)}",
    ]
    if not r.browser_cmdlines:
        lines.append("browser_cmdline unavailable")
    for argv in r.browser_cmdlines:
        lines.append("browser_cmdline " + " ".join(argv))
        features = [a for a in argv if a.startswith("--disable-features=")]
        lines.append(f"disable_features_switches={len(features)} " + " | ".join(features))
    return lines


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _bounded(lo: float, hi: float, kind=float):
    def parse(text: str):
        value = kind(text)
        if not (lo <= value <= hi):
            raise argparse.ArgumentTypeError(f"must be between {lo:g} and {hi:g}")
        return value
    return parse


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="mode", required=True)

    s = sub.add_parser("sample", help="sample one cgroup's CPU and memory")
    s.add_argument("--cgroup", required=True, help="the container's cgroup v2 directory")
    s.add_argument("--duration", required=True, type=_bounded(1, MAX_DURATION_S), help="seconds")
    s.add_argument("--interval", default=0.5, type=_bounded(0.1, 10), help="seconds (default 0.5)")
    s.add_argument("--by-process", action="store_true", help="split CPU by process type")
    s.add_argument("--proc-root", default="/proc")

    b = sub.add_parser("launch-bench", help="browser launch vs context cost on about:blank")
    b.add_argument("--cycles", default=20, type=_bounded(1, 200, int))
    b.add_argument("--contexts", default=20, type=_bounded(1, 500, int))
    b.add_argument("--proc-root", default="/proc")
    return p


def main(argv: list[str] | None = None, out: TextIO = sys.stdout) -> int:
    args = build_parser().parse_args(argv)
    if args.mode == "sample":
        sampler = CgroupSampler(args.cgroup, args.proc_root, by_process=args.by_process)
        run_sample(sampler, args.duration, args.interval, out)
        return 0
    on_linux = sys.platform.startswith("linux")
    tree = ProcessTree(os.getpid(), args.proc_root) if on_linux else None
    result = run_launch_bench(args.cycles, args.contexts, tree=tree)
    for line in format_bench(result, sys.platform):
        print(line, file=out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
