"""Stage 5: atomic_write_json (scrapers/common/atomic.py).

Rules from the guide (Stage 11b, created in Stage 5): unique temp file in the
target's directory, write + flush + fsync + os.replace, temp removed on any
failure, no partial file ever visible. Local temp dirs only.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent
for p in (str(BACKEND), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from scrapers.common import atomic  # noqa: E402
from scrapers.common.atomic import atomic_write_json, temp_path_for  # noqa: E402

import _concurrency_child as child  # noqa: E402


def leftovers(directory: Path) -> list[str]:
    return sorted(n for n in os.listdir(directory) if n.endswith(".tmp"))


class AtomicWriteTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="atomic_"))
        self.target = self.dir / "record.json"

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_writes_complete_json(self):
        atomic_write_json(self.target, {"a": 1, "b": [1, 2]}, indent=2)
        self.assertEqual(json.loads(self.target.read_text(encoding="utf-8")), {"a": 1, "b": [1, 2]})
        self.assertEqual(leftovers(self.dir), [])

    def test_replaces_existing_file(self):
        self.target.write_text('{"old": true}', encoding="utf-8")
        atomic_write_json(self.target, {"new": True})
        self.assertEqual(json.loads(self.target.read_text(encoding="utf-8")), {"new": True})

    def test_temp_names_unique_in_same_thread_and_instant(self):
        # Same process, same thread, back to back (same microsecond in practice).
        names = {temp_path_for(self.target).name for _ in range(1000)}
        self.assertEqual(len(names), 1000)
        one = temp_path_for(self.target)
        self.assertEqual(one.parent, self.target.parent)       # same directory
        self.assertTrue(one.name.startswith(f".record.json.{os.getpid()}.{threading.get_ident()}."))
        self.assertTrue(one.name.endswith(".tmp"))

    def test_temp_names_differ_even_with_a_frozen_clock(self):
        with mock.patch("time.time", return_value=1.0), mock.patch("time.time_ns", return_value=1):
            self.assertNotEqual(temp_path_for(self.target), temp_path_for(self.target))

    def test_replace_failure_leaves_no_partial_and_no_temp(self):
        self.target.write_text('{"old": true}', encoding="utf-8")
        with mock.patch.object(atomic.os, "replace", side_effect=OSError("disk gone")):
            with self.assertRaises(OSError):
                atomic_write_json(self.target, {"new": True})
        self.assertEqual(json.loads(self.target.read_text(encoding="utf-8")), {"old": True})
        self.assertEqual(leftovers(self.dir), [])

    def test_replace_failure_with_no_existing_file_creates_nothing(self):
        with mock.patch.object(atomic.os, "replace", side_effect=OSError("disk gone")):
            with self.assertRaises(OSError):
                atomic_write_json(self.target, {"new": True})
        self.assertEqual(os.listdir(self.dir), [])

    def test_fsync_failure_leaves_no_temp(self):
        with mock.patch.object(atomic.os, "fsync", side_effect=OSError("io")):
            with self.assertRaises(OSError):
                atomic_write_json(self.target, {"x": 1})
        self.assertEqual(os.listdir(self.dir), [])

    def test_unserialisable_data_creates_no_file(self):
        with self.assertRaises(TypeError):
            atomic_write_json(self.target, {"x": object()})
        self.assertEqual(os.listdir(self.dir), [])

    def test_interrupt_during_write_removes_temp(self):
        with mock.patch.object(atomic.os, "fsync", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                atomic_write_json(self.target, {"x": 1})
        self.assertEqual(os.listdir(self.dir), [])

    def test_windows_replace_retry_is_bounded_and_cleans_up(self):
        calls = []

        def denied(src, dst):
            calls.append(1)
            raise PermissionError(13, "Access is denied")

        with mock.patch.object(atomic, "_IS_WINDOWS", True), \
                mock.patch.object(atomic, "WINDOWS_REPLACE_RETRY_S", 0.2), \
                mock.patch.object(atomic.os, "replace", side_effect=denied):
            with self.assertRaises(PermissionError):
                atomic_write_json(self.target, {"x": 1})
        self.assertGreater(len(calls), 1)
        self.assertEqual(os.listdir(self.dir), [])

    def test_no_replace_retry_off_windows(self):
        calls = []

        def denied(src, dst):
            calls.append(1)
            raise PermissionError(13, "denied")

        with mock.patch.object(atomic, "_IS_WINDOWS", False), \
                mock.patch.object(atomic.os, "replace", side_effect=denied):
            with self.assertRaises(PermissionError):
                atomic_write_json(self.target, {"x": 1})
        self.assertEqual(len(calls), 1)
        self.assertEqual(os.listdir(self.dir), [])

    def test_concurrent_writers_never_expose_a_partial_file(self):
        """8 threads and 2 spawned processes write different payloads to one
        target 200 times each while a reader loops json.load."""
        big = "x" * 20000   # large enough that a torn write would be visible
        payloads = [{"writer": i, "pad": big} for i in range(10)]
        atomic_write_json(self.target, payloads[0])
        stop = threading.Event()
        bad: list[str] = []
        reads = [0]

        def reader():
            while not stop.is_set():
                try:
                    with open(self.target, "r", encoding="utf-8") as fh:
                        data = json.load(fh)
                except (PermissionError, FileNotFoundError):
                    continue        # Windows: target briefly being replaced
                except ValueError as exc:
                    bad.append(repr(exc)[:80])
                    continue
                reads[0] += 1
                if data not in payloads:
                    bad.append("unexpected content")

        thread_errors: list[BaseException] = []
        refused = [0]      # Windows only: replace refused by the OS (see below)

        def writer(payload):
            for _ in range(200):
                try:
                    atomic_write_json(self.target, payload)
                except PermissionError as exc:
                    # Windows cannot replace a file another handle has open; a
                    # virus scanner can hold it past the 2 s retry. That write is
                    # lost (nothing partial is left); Linux never refuses.
                    if sys.platform != "win32":
                        thread_errors.append(exc)
                    refused[0] += 1
                except BaseException as exc:   # reported below
                    thread_errors.append(exc)

        ctx = mp.get_context("spawn")
        go = ctx.Event()
        queue = ctx.Queue()
        procs = [ctx.Process(target=child.write_many, args=(str(self.target), payloads[8 + i], 200, go, queue))
                 for i in range(2)]
        for proc in procs:
            proc.start()
        read_thread = threading.Thread(target=reader)
        read_thread.start()
        threads = [threading.Thread(target=writer, args=(payloads[i],)) for i in range(8)]
        go.set()
        for t in threads:
            t.start()
        try:
            for t in threads:
                t.join(120)
            proc_errors = [queue.get(timeout=120) for _ in procs]
        finally:
            stop.set()
            read_thread.join(30)
            for proc in procs:
                proc.join(30)
                if proc.is_alive():
                    proc.kill()
        self.assertEqual(thread_errors, [])
        if sys.platform == "win32":
            total_refused = refused[0] + sum(proc_errors)
            self.assertLess(total_refused, 1000, "most of the 2000 writes must succeed")
        else:
            self.assertEqual(proc_errors, [0, 0])
        self.assertEqual(bad, [])
        self.assertGreater(reads[0], 0)
        final = json.loads(self.target.read_text(encoding="utf-8"))
        self.assertIn(final, payloads)
        self.assertEqual(leftovers(self.dir), [])


if __name__ == "__main__":
    unittest.main()
