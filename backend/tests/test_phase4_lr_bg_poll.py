"""Phase 4, checkpoint 4 (4c, Stage 11g): LR Business Gateway poll() check-and-mark.

Before: an EPD poll read the stored result for ``<base>``, decided, then wrote
``in_progress`` in separate steps, so two concurrent polls of one EPD (two
workers, or two threads of one) could both pass the check and both poll, and
an EPD reply resolving to one title places a paid OC1 order.

Now the read, the decision and the ``in_progress`` write happen under one hold
of the striped per-path lock for ``<base>``'s result. The lock is never held
across the HMLR call. ``order()`` is unchanged (Q14).

Checks (guide 11g tests a–d):
  a. 8 threads, and separately 2 spawn processes, poll one EPD at once with a
     fake HMLR poll that takes 0.5 s: exactly one poll runs; every other caller
     gets the stored ``in_progress`` marker.
  b. During the fake HMLR call the lock is free and a stored_result read
     answers within 0.2 s with ``in_progress``.
  c. The existing LR BG tests (tests/test_landregistry_bg_service.py) are
     unchanged; run them alongside this file.
  d. Sequential results, writes and HMLR calls equal the pre-11g logic (a
     verbatim copy kept below as the reference) across a scenario matrix.
Plus: if the lock cannot be established, nothing is read, written or sent,
and the reply is the approved Business Gateway busy reply (Q26/Q25).

Fakes and temporary directories only: no HMLR, no network.

Run from backend/:
    pytest tests/test_phase4_lr_bg_poll.py tests/test_landregistry_bg_service.py -v
"""
from __future__ import annotations

import inspect
import logging
import multiprocessing as mp
import shutil
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scrapers.common import locks  # noqa: E402
from scrapers.landregistry_bg import service as s  # noqa: E402
from tests import _phase4_child  # noqa: E402

SPAWN = mp.get_context("spawn")
BASE = "CASE123"
FIXED = datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc)


class _Frozen(datetime):
    @classmethod
    def now(cls, tz=None):
        return FIXED


def _reference_poll(service, message_id, customer_reference, title_number="",
                    order_register=True, order_title_plan=False, client=None):
    """poll() exactly as it was before 11g (pre-checkpoint 4), for comparison."""
    base = message_id[:-4] if (message_id or "").endswith(("-EPD", "-OC1")) else ""
    if not s._result_path(base):
        base = ""
    if service == "epd" and base:
        prior = s.stored_result(base)
        if prior.get("stage") == "oc1" or prior.get("code") in ("ok", "no_document", "in_progress"):
            return prior
    if base:
        s._store_result(base, {**s._empty_result(customer_reference), "code": "in_progress"})
    res = s._poll(service, message_id, customer_reference, title_number, order_register,
                  order_title_plan, client, base)
    if base:
        s._store_result(base, res)
    return res


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="phase4_poll_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.results = self.tmp / "results"
        self.lock_dir = self.tmp / "locks"
        self.lock_dir.mkdir()
        for p in (mock.patch.object(s, "RESULTS_DIR", str(self.results)),
                  mock.patch.object(s, "_lock_dir", return_value=str(self.lock_dir))):
            p.start()
            self.addCleanup(p.stop)

    def path(self, base=BASE):
        return self.results / f"{base}.json"

    def store(self, data, base=BASE):
        self.results.mkdir(exist_ok=True)
        s._store_result(base, data)

    def seed_queued_search(self, base=BASE):
        """What order() stores for a queued address search -- the record an EPD
        poll starts from. Since F10 (batch 3) an EPD poll with no record at all
        is refused: no record never proves that nothing was ordered."""
        self.store({**s._empty_result("REF"), "code": "pending", "stage": "epd"}, base)


# ── a. concurrent polls of one EPD: exactly one goes on ──────────────────────
class ConcurrentPollTests(_Base):

    def setUp(self):
        super().setUp()
        self.seed_queued_search()

    def test_eight_threads_poll_one_epd_and_exactly_one_polls(self):
        ran, lock = [], threading.Lock()
        barrier = threading.Barrier(8, timeout=30)

        def fake_poll(service, message_id, customer_reference, *a, **kw):
            with lock:
                ran.append(threading.get_ident())
            time.sleep(0.5)
            return {**s._empty_result(customer_reference), "code": "ok", "stage": "oc1"}

        def caller(_):
            barrier.wait()
            return s.poll("epd", f"{BASE}-EPD", "REF")

        with mock.patch.object(s, "_poll", fake_poll):
            with ThreadPoolExecutor(max_workers=8) as pool:
                outs = list(pool.map(caller, range(8)))
        self.assertEqual(len(ran), 1)
        codes = sorted(o["code"] for o in outs)
        self.assertEqual(codes, ["in_progress"] * 7 + ["ok"])
        for o in outs:                                   # today's shape
            self.assertEqual(set(o), set(s._empty_result("REF")))
        self.assertEqual(s.stored_result(BASE)["code"], "ok")

    def test_two_processes_poll_one_epd_and_exactly_one_polls(self):
        self.results.mkdir(exist_ok=True)
        start, done = SPAWN.Event(), SPAWN.Queue()
        procs = [SPAWN.Process(target=_phase4_child.lr_bg_poll_same_epd,
                               args=(str(self.results), str(self.lock_dir), BASE, tag, start, done))
                 for tag in ("p1", "p2")]
        for p in procs:
            p.start()
        time.sleep(1.0)                          # both children imported and waiting
        start.set()
        got = sorted(done.get(timeout=120) for _ in procs)
        for p in procs:
            p.join(60)
        self.assertEqual([p.exitcode for p in procs], [0, 0])
        self.assertEqual(sum(n for _, n, _ in got), 1)            # one HMLR poll in total
        self.assertEqual(sorted(code for _, _, code in got), ["in_progress", "ok"])
        final = s.stored_result(BASE)
        self.assertEqual(final["code"], "ok")
        self.assertIn(final["writer"], ("p1", "p2"))


# ── b. the lock is not held during the HMLR call ─────────────────────────────
class LockScopeTests(_Base):

    def setUp(self):
        super().setUp()
        self.seed_queued_search()

    def test_during_the_hmlr_call_the_lock_is_free_and_reads_answer_quickly(self):
        seen = {}

        def fake_poll(service, message_id, customer_reference, *a, **kw):
            t0 = time.monotonic()
            with locks.path_lock(self.lock_dir, str(self.path()), timeout_s=0.2):
                seen["lock_free"] = True
            seen["read"] = s.stored_result(BASE)["code"]
            seen["read_s"] = time.monotonic() - t0
            time.sleep(0.3)
            return {**s._empty_result(customer_reference), "code": "ok", "stage": "oc1"}

        with mock.patch.object(s, "_poll", fake_poll):
            out = s.poll("epd", f"{BASE}-EPD", "REF")
        self.assertTrue(seen["lock_free"])
        self.assertEqual(seen["read"], "in_progress")
        self.assertLess(seen["read_s"], 0.2)
        self.assertEqual(out["code"], "ok")

    def test_the_check_and_mark_takes_the_lock_for_base_only_once(self):
        held = []
        real = locks.path_lock

        def rec(lock_dir, path, timeout_s=10.0, **kw):
            held.append(Path(path).name)
            return real(lock_dir, path, timeout_s=timeout_s, **kw)
        fake = mock.Mock(return_value={**s._empty_result("REF"), "code": "ok", "stage": "oc1"})
        with mock.patch.object(s.locks, "path_lock", rec), mock.patch.object(s, "_poll", fake):
            s.poll("epd", f"{BASE}-EPD", "REF")
        # once for the check-and-mark, once for the final store
        self.assertEqual(held, [f"{BASE}.json", f"{BASE}.json"])

    def test_a_poll_waits_for_a_held_lock_then_decides(self):
        self.store({**s._empty_result("REF"), "code": "ok", "stage": "oc1"})
        fake = mock.Mock()
        with mock.patch.object(s, "_poll", fake):
            with locks.path_lock(self.lock_dir, str(self.path())):
                out = {}
                t = threading.Thread(target=lambda: out.update(r=s.poll("epd", f"{BASE}-EPD", "REF")))
                t.start()
                time.sleep(0.3)
                self.assertTrue(t.is_alive())                   # waiting for the lock
            t.join(10)
        self.assertEqual(out["r"]["code"], "ok")
        fake.assert_not_called()


# ── lock failure: fail closed with the approved busy reply ───────────────────
class LockFailureTests(_Base):

    def test_no_read_no_write_no_hmlr_call_and_the_busy_reply(self):
        fake = mock.Mock()
        writes = mock.Mock(side_effect=AssertionError("must not write"))
        with mock.patch.object(s, "_lock_dir", return_value=str(self.tmp / "missing")), \
                mock.patch.object(s, "_poll", fake), \
                mock.patch.object(s, "atomic_write_json", writes), \
                mock.patch.object(s, "stored_result", side_effect=AssertionError("must not read")), \
                self.assertLogs(s.logger, logging.WARNING) as logs:
            out = s.poll("epd", f"{BASE}-EPD", "REF")
        fake.assert_not_called()
        writes.assert_not_called()
        from app.core import concurrency
        self.assertEqual(out["code"], "unreachable")
        self.assertEqual(out["stage"], "")
        self.assertEqual(out["error"], concurrency.MSG_UNUSABLE)
        self.assertEqual(set(out), set(s._empty_result("REF")))
        self.assertIn(f"LR BG poll for {BASE} not started: result lock not acquired", logs.output[0])
        self.assertNotIn(str(self.tmp), logs.output[0])

    def test_the_busy_reply_equals_the_routes_unusable_lock_dir_reply(self):
        from app.core import concurrency
        from app.scrapers import service as app_service
        exc = concurrency.CapacityBusy("lr_bg_poll", concurrency.REASON_LOCK_DIR_UNUSABLE, 0.0,
                                       job_kind="api", timeout_s=0)
        with mock.patch.object(s, "datetime", _Frozen):
            ours = s._lock_unavailable_result("REF")
            route = app_service._lr_bg_busy("REF", exc)
        self.assertEqual(ours, route)

    def test_a_lock_timeout_also_fails_closed(self):
        fake = mock.Mock()
        with mock.patch.object(s, "RESULT_LOCK_TIMEOUT_S", 0.2), mock.patch.object(s, "_poll", fake):
            with locks.path_lock(self.lock_dir, str(self.path())):
                out = s.poll("epd", f"{BASE}-EPD", "REF")
        fake.assert_not_called()
        self.assertEqual(out["code"], "unreachable")
        self.assertFalse(self.path().exists())


# ── d. sequential behaviour equals the pre-11g logic ─────────────────────────
class SequentialEquivalenceTests(_Base):
    PRIORS = {
        "none": None,
        "in_progress": {"code": "in_progress"},
        "ok": {"code": "ok", "stage": "oc1"},
        "no_document": {"code": "no_document", "stage": "oc1"},
        "stage_oc1_pending": {"code": "pending", "stage": "oc1"},
        "epd_pending": {"code": "pending", "stage": "epd"},
        "fault": {"code": "fault", "stage": "epd"},
        "transport": {"code": "transport", "stage": "epd"},
        "unreadable": "not json",
    }
    CALLS = [("epd", f"{BASE}-EPD"), ("oc1", f"{BASE}-OC1"), ("epd", f"{BASE}-OC1"),
             ("oc1", f"{BASE}-EPD"), ("epd", "NOSUFFIX123"), ("epd", "bad id!-EPD"), ("epd", "")]

    def _run(self, fn, service, message_id, prior):
        if self.results.exists():
            shutil.rmtree(self.results)
        self.results.mkdir()
        if isinstance(prior, dict):
            self.path().write_text(__import__("json").dumps(prior), encoding="utf-8")
        elif isinstance(prior, str):
            self.path().write_text(prior, encoding="utf-8")
        writes, polls = [], []
        real_write = s.atomic_write_json

        def spy_write(path, data, **kw):
            writes.append((Path(path).name, dict(data)))
            return real_write(path, data, **kw)

        def fake_poll(service_name, mid, ref, *a, **kw):
            polls.append((service_name, mid))
            return {**s._empty_result(ref), "code": "ok", "stage": service_name}

        with mock.patch.object(s, "datetime", _Frozen), \
                mock.patch.object(s, "atomic_write_json", spy_write), \
                mock.patch.object(s, "_poll", fake_poll):
            out = fn(service, message_id, "REF")
        final = self.path().read_text(encoding="utf-8") if self.path().exists() else None
        return out, writes, polls, final

    #: F10 (batch 3, approved 2026-12-24) deliberately changes these: with no
    #: record, or an unreadable one, an EPD poll that may go on to order is
    #: refused (no record never proves nothing was ordered). Checked below.
    F10_CHANGED = ("none", "unreadable")

    @staticmethod
    def _epd_with_base(service, mid):
        base = mid[:-4] if mid.endswith(("-EPD", "-OC1")) else ""
        return service == "epd" and bool(s._result_path(base))

    def test_every_scenario_matches_the_pre_11g_logic(self):
        for name, prior in self.PRIORS.items():
            for service, mid in self.CALLS:
                if name in self.F10_CHANGED and self._epd_with_base(service, mid):
                    continue
                with self.subTest(prior=name, service=service, message_id=mid):
                    self.assertEqual(self._run(s.poll, service, mid, prior),
                                     self._run(_reference_poll, service, mid, prior))

    def test_f10_an_epd_poll_without_a_readable_record_is_refused(self):
        for name in self.F10_CHANGED:
            for service, mid in self.CALLS:
                if not self._epd_with_base(service, mid):
                    continue
                with self.subTest(prior=name, service=service, message_id=mid):
                    out, writes, polls, final = self._run(s.poll, service, mid, self.PRIORS[name])
                    self.assertEqual((out["code"], out["stage"]), ("transport", "unknown"))
                    self.assertEqual((writes, polls), ([], []))     # nothing written, nothing sent

    def test_the_reference_is_a_faithful_copy(self):
        # Guards the comparison: the reference must stay the pre-11g body.
        src = inspect.getsource(_reference_poll)
        for line in ('prior = s.stored_result(base)',
                     'if prior.get("stage") == "oc1" or prior.get("code") in ("ok", "no_document", "in_progress"):',
                     's._store_result(base, {**s._empty_result(customer_reference), "code": "in_progress"})'):
            self.assertIn(line, src)


# ── order() is unchanged ─────────────────────────────────────────────────────
class OrderUnchangedTests(unittest.TestCase):
    def test_order_does_not_use_the_check_and_mark(self):
        src = inspect.getsource(s.order)
        self.assertNotIn("_check_and_mark", src)
        self.assertIn('_store_result(message_id, {**_empty_result(customer_reference), "code": "in_progress"})', src)


if __name__ == "__main__":
    unittest.main()
