"""Batch 4: Q29 shadow hit-rate measurement and the Q17 / Q29 job_stats reports.

Offline only: fake scrapers (the Phase 2 harness), no browser, no network.

What is protected:
- Off by default: the job line and the response are exactly as before.
- On: results are returned unchanged; only ``cache_shadow…`` tokens are added
  to the successful job line, and no postcode, key or hash is ever logged.
- The in-memory map is bounded in size and time, thread-safe and keyed by a
  per-process secret.
- ``tools/job_stats.py`` reports the Q17 and Q29 figures, and prints groups
  without those fields exactly as before.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import sys
import tempfile
import threading
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

BACKEND = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent
for p in (str(BACKEND), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

import _phase2_harness as h  # noqa: E402
from app.core import cache_shadow as cs  # noqa: E402
from tools import job_stats  # noqa: E402

MAIN = h.import_main()
from app.scrapers import service  # noqa: E402  (after main: no real .env)

POSTCODE = "LS1 1AA"          # the harness's council tax postcode
SENTINEL_POSTCODE = "ZZ9 9ZZ"


class FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


# ── 1. the switch ─────────────────────────────────────────────────────────────

class SwitchTests(unittest.TestCase):
    def test_off_unless_explicitly_on(self):
        for value in (None, "", "0", "false", "off", "no", "garbage", "2"):
            env = {} if value is None else {cs.ENV_ENABLED: value}
            with mock.patch.dict(os.environ, env, clear=False):
                if value is None:
                    os.environ.pop(cs.ENV_ENABLED, None)
                self.assertFalse(cs.shadow_enabled(), value)
                self.assertIsNone(cs.log_fields_for("counciltax", POSTCODE, cs.counciltax_data))
        for value in ("1", "true", "TRUE", " yes ", "On"):
            with mock.patch.dict(os.environ, {cs.ENV_ENABLED: value}):
                self.assertTrue(cs.shadow_enabled(), value)
                self.assertIsNotNone(cs.log_fields_for("counciltax", POSTCODE, cs.counciltax_data))

    def test_blank_key_gives_no_fields(self):
        with mock.patch.dict(os.environ, {cs.ENV_ENABLED: "1"}):
            self.assertIsNone(cs.log_fields_for("counciltax", "   ", cs.counciltax_data))

    def test_window_setting(self):
        cases = {None: cs.DEFAULT_WINDOW_S, "": cs.DEFAULT_WINDOW_S, "3600": 3600,
                 "60": 60, str(cs.MAX_WINDOW_S): cs.MAX_WINDOW_S}
        for raw, expected in cases.items():
            with mock.patch.dict(os.environ, {} if raw is None else {cs.ENV_WINDOW: raw}):
                if raw is None:
                    os.environ.pop(cs.ENV_WINDOW, None)
                self.assertEqual(cs.window_seconds(), expected, raw)

    def test_invalid_window_logs_one_error_and_uses_default(self):
        cs._window_warned.clear()
        for raw in ("59", "604801", "1h", "-5"):
            with mock.patch.dict(os.environ, {cs.ENV_WINDOW: raw}):
                with self.assertLogs("app.core.cache_shadow", "ERROR") as logs:
                    self.assertEqual(cs.window_seconds(), cs.DEFAULT_WINDOW_S)
                self.assertEqual(len(logs.records), 1)
                self.assertNotIn(raw, logs.output[0])          # the value is not echoed
                # Logged once per bad value, not on every request.
                with self.assertNoLogs("app.core.cache_shadow", "ERROR"):
                    cs.window_seconds()


# ── 2. the in-memory map ──────────────────────────────────────────────────────

class ShadowCacheTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.cache = cs.ShadowCache(clock=self.clock, max_entries=5)

    def test_miss_then_hit_with_age_and_size(self):
        first = self.cache.observe("ct", "LS11AA", {"properties": [1]}, 3600)
        self.assertEqual(first, {"cache_shadow": "miss",
                                 "cache_shadow_bytes": len(cs.canonical_bytes({"properties": [1]}))})
        self.clock.now += 125.9
        second = self.cache.observe("ct", "LS11AA", {"properties": [1]}, 3600)
        self.assertEqual(second, {"cache_shadow": "hit", "cache_shadow_same": True,
                                  "cache_shadow_age_s": 125,
                                  "cache_shadow_bytes": first["cache_shadow_bytes"]})

    def test_different_data_is_reported_and_first_answer_kept(self):
        self.cache.observe("ct", "K", {"band": "C"}, 3600)
        self.assertFalse(self.cache.observe("ct", "K", {"band": "D"}, 3600)["cache_shadow_same"])
        # A cache does not refresh on a hit: the first answer is still the reference.
        self.assertTrue(self.cache.observe("ct", "K", {"band": "C"}, 3600)["cache_shadow_same"])

    def test_key_order_does_not_matter(self):
        self.cache.observe("ct", "K", {"a": 1, "b": [1, 2]}, 3600)
        self.assertTrue(self.cache.observe("ct", "K", {"b": [1, 2], "a": 1}, 3600)["cache_shadow_same"])

    def test_window_expiry(self):
        self.cache.observe("ct", "K", {"x": 1}, 100)
        self.clock.now += 99.9
        self.assertEqual(self.cache.observe("ct", "K", {"x": 1}, 100)["cache_shadow"], "hit")
        self.clock.now += 0.2                  # 100.1 s after it was first seen
        self.assertEqual(self.cache.observe("ct", "K", {"x": 1}, 100)["cache_shadow"], "miss")
        self.assertEqual(len(self.cache), 1)
        self.clock.now += 50
        self.assertEqual(self.cache.observe("ct", "K", {"x": 1}, 100)["cache_shadow_age_s"], 50)

    def test_expired_entries_are_dropped(self):
        for i in range(4):
            self.cache.observe("ct", f"K{i}", {}, 10)
        self.clock.now += 11
        self.cache.observe("ct", "new", {}, 10)
        self.assertEqual(len(self.cache), 1)

    def test_size_bound_drops_the_oldest(self):
        for i in range(8):
            self.clock.now += 1
            self.cache.observe("ct", f"K{i}", {}, 3600)
        self.assertEqual(len(self.cache), 5)
        self.assertEqual(self.cache.observe("ct", "K7", {}, 3600)["cache_shadow"], "hit")
        self.assertEqual(self.cache.observe("ct", "K0", {}, 3600)["cache_shadow"], "miss")

    def test_namespaces_are_separate(self):
        self.cache.observe("counciltax", "K", {}, 3600)
        self.assertEqual(self.cache.observe("rightmove_addresses", "K", {}, 3600)["cache_shadow"], "miss")

    def test_only_keyed_hashes_are_held(self):
        cache = cs.ShadowCache(secret=b"s" * 32)
        cache.observe("counciltax", SENTINEL_POSTCODE, {"address": "1 Sentinel Road"}, 3600)
        held = repr(list(cache._entries.items()))
        for text in (SENTINEL_POSTCODE, "Sentinel"):
            self.assertNotIn(text, held)
        for digest, (_, data_digest) in cache._entries.items():
            self.assertEqual((len(digest), len(data_digest)), (cs.DIGEST_BYTES, cs.DIGEST_BYTES))

    def test_secret_is_per_instance(self):
        a, b = cs.ShadowCache(), cs.ShadowCache()
        a.observe("ct", "K", {}, 3600)
        b.observe("ct", "K", {}, 3600)
        self.assertNotEqual(list(a._entries), list(b._entries))
        self.assertNotEqual(cs._SHADOW._secret, b"\x00" * 32)

    def test_thread_safe_and_bounded(self):
        cache = cs.ShadowCache(max_entries=200)
        errors = []

        def work(n):
            try:
                for i in range(2000):
                    cache.observe("ct", f"K{(n * 7919 + i) % 500}", {"i": i % 3}, 3600)
            except Exception as exc:          # pragma: no cover - the failure itself
                errors.append(exc)
        threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        self.assertLessEqual(len(cache), 200)

    def test_memory_at_full_bound(self):
        """10,000 entries (the bound) stay well under 4 MB per worker."""
        tracemalloc.start()
        try:
            before = tracemalloc.get_traced_memory()[0]
            cache = cs.ShadowCache()
            for i in range(cs.MAX_ENTRIES + 500):
                cache.observe("counciltax", f"AB{i}CD", {"properties": [{"band": "C"}]}, 3600)
            held = tracemalloc.get_traced_memory()[0] - before
        finally:
            tracemalloc.stop()
        self.assertEqual(len(cache), cs.MAX_ENTRIES)
        self.assertLess(held, 4 * 1024 * 1024, held)


class ExtractorTests(unittest.TestCase):
    def test_counciltax_data_drops_volatile_fields_and_errors(self):
        from scrapers.counciltax.models import CouncilTaxResult, PropertyRecord
        ok = CouncilTaxResult(postcode="LS1 1AA", scraped_at="t1", screenshot_url="u1",
                              properties=[PropertyRecord(address="1 A St", band="C", annual_amount="£1")])
        later = CouncilTaxResult(postcode="LS1 1AA", scraped_at="t2", screenshot_url="u2",
                                 properties=list(ok.properties))
        self.assertEqual(cs.counciltax_data(ok), cs.counciltax_data(later))
        self.assertNotIn("scraped_at", cs.counciltax_data(ok))
        self.assertEqual(cs.counciltax_data(ok.to_dict()), cs.counciltax_data(ok))
        self.assertIsNone(cs.counciltax_data(CouncilTaxResult(postcode="x", scraped_at="t",
                                                              error="boom")))
        self.assertIsNone(cs.counciltax_data(object()))

    def test_address_list_data(self):
        rows = [{"address": "1 A St", "details_url": "u"}]
        self.assertEqual(cs.address_list_data(rows), rows)
        self.assertEqual(cs.address_list_data([]), [])
        self.assertIsNone(cs.address_list_data({"error": "x"}))

    def test_postcode_normalisation(self):
        self.assertEqual(cs.normalise_postcode(" ls1  1aa "), "LS11AA")
        self.assertEqual(cs.normalise_postcode(None), "")

    def test_error_result_adds_nothing_and_records_nothing(self):
        with mock.patch.dict(os.environ, {cs.ENV_ENABLED: "1"}), \
                mock.patch.object(cs, "_SHADOW", cs.ShadowCache()) as shadow:
            fields = cs.log_fields_for("rightmove_addresses", POSTCODE, cs.address_list_data)
            self.assertEqual(fields({"error": "x"}), {})
            self.assertEqual(len(shadow), 0)


# ── 3. the routes (Phase 2 harness) ───────────────────────────────────────────

class RouteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lock_dir = str(Path(tmp.name) / "locks")
        h.B.reset()
        self.addCleanup(h.B.reset)
        patcher = mock.patch.object(cs, "_SHADOW", cs.ShadowCache())
        self.shadow = patcher.start()
        self.addCleanup(patcher.stop)

    def run_routes(self, route, queries, **env):
        """Run each query on ``route`` in the real lifespan; return (job lines, bodies, all logs)."""
        settings = h.test_environment(self.lock_dir, **env)
        if "SCRAPER_CACHE_SHADOW" not in env:
            settings.pop("SCRAPER_CACHE_SHADOW", None)

        async def go():
            with mock.patch.dict(os.environ, settings):
                if "SCRAPER_CACHE_SHADOW" not in env:
                    os.environ.pop("SCRAPER_CACHE_SHADOW", None)
                with h.fakes():
                    async with h.lifespan(MAIN.app):
                        return [await h.request(MAIN.app, route, query=q) for q in queries]

        root = logging.getLogger()
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setLevel(logging.DEBUG)
        root.addHandler(handler)
        old_level = root.level
        root.setLevel(logging.DEBUG)
        try:
            with self.assertLogs("app.job_timing", "INFO") as logs:
                responses = asyncio.run(go())
        finally:
            root.removeHandler(handler)
            root.setLevel(old_level)
        lines = [r.getMessage() for r in logs.records if r.getMessage().startswith(f"job={route} ")]
        return lines, [r.json() for r in responses], stream.getvalue() + "\n".join(logs.output)

    def test_off_by_default_job_line_and_result_unchanged(self):
        lines, bodies, _ = self.run_routes("counciltax", [{}, {}])
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertNotIn("cache_shadow", line)
            self.assertRegex(line, r"outcome=ok slot=\d+$")
        self.assertEqual(len(self.shadow), 0)
        self.assertIsNone(bodies[0]["error"])

    def test_counciltax_miss_then_hit_and_results_identical(self):
        off_lines, off_bodies, _ = self.run_routes("counciltax", [{}, {}])
        lines, bodies, _ = self.run_routes("counciltax", [{}, {"postcode": "ls11aa"}],
                                           SCRAPER_CACHE_SHADOW="1")
        self.assertEqual(bodies[0], off_bodies[0])            # the response is unchanged
        self.assertRegex(lines[0], r"outcome=ok slot=\d+ cache_shadow=miss cache_shadow_bytes=\d+$")
        # The age is whole seconds since the first request (0 unless the machine is slow).
        self.assertRegex(lines[1], r"cache_shadow=hit cache_shadow_same=false cache_shadow_age_s=\d+ "
                                   r"cache_shadow_bytes=\d+$")
        # The fake echoes the postcode as typed into its result, so the data
        # differ: exactly what `same` exists to catch.
        self.assertEqual(bodies[1]["properties"][0]["postcode"], "ls11aa")
        # The prefix of each line is the line without the shadow (the same format).
        for off, on in zip(off_lines, lines):
            self.assertEqual(off.split(" total_ms=")[0].split(" run_ms=")[0],
                             on.split(" total_ms=")[0].split(" run_ms=")[0])
        record = job_stats.parse_line(lines[1])
        self.assertEqual(record["flags"]["cache_shadow"], "hit")

    def test_same_postcode_twice_is_same(self):
        lines, _, _ = self.run_routes("counciltax", [{}, {}], SCRAPER_CACHE_SHADOW="1")
        self.assertIn("cache_shadow=hit cache_shadow_same=true", lines[1])

    def test_error_and_busy_add_nothing(self):
        h.B.outcome = "error"
        lines, bodies, _ = self.run_routes("counciltax", [{}], SCRAPER_CACHE_SHADOW="1")
        self.assertEqual(bodies[0]["error"], "fake error")
        self.assertNotIn("cache_shadow", lines[0])
        self.assertEqual(len(self.shadow), 0)

    def test_rightmove_addresses(self):
        lines, bodies, _ = self.run_routes("rightmove_addresses", [{}, {}], SCRAPER_CACHE_SHADOW="on")
        self.assertEqual(bodies[0], bodies[1])
        self.assertIsNone(bodies[0]["error"])
        self.assertIn("cache_shadow=miss", lines[0])
        self.assertIn("cache_shadow=hit cache_shadow_same=true", lines[1])

    def test_rightmove_addresses_exception_unchanged(self):
        h.B.outcome = "error"
        _, bodies, _ = self.run_routes("rightmove_addresses", [{}], SCRAPER_CACHE_SHADOW="1")
        self.assertEqual(bodies[0]["error"], "fake error")
        self.assertEqual(len(self.shadow), 0)

    def test_no_postcode_or_hash_in_any_log(self):
        _, _, text = self.run_routes("counciltax", [{"postcode": SENTINEL_POSTCODE}] * 2,
                                     SCRAPER_CACHE_SHADOW="1")
        job_lines = [l for l in text.splitlines() if "cache_shadow" in l]
        self.assertTrue(job_lines)
        for line in job_lines:
            for value in (SENTINEL_POSTCODE, SENTINEL_POSTCODE.replace(" ", ""), "ZZ9"):
                self.assertNotIn(value, line)
        held_hex = [d.hex() for d in self.shadow._entries] + \
                   [v[1].hex() for v in self.shadow._entries.values()]
        for digest in held_hex:
            self.assertNotIn(digest, text)
            self.assertNotIn(digest[:8], text)


# ── 4. job_stats: Q17 and Q29 reports ─────────────────────────────────────────

def job(name, *, q=0, run=1000, total=None, outcome="ok", extra=""):
    total = q + run if total is None else total
    line = (f"2026-12-25 10:00:00,000 - app.job_timing - INFO - job={name} kind=browser "
            f"queue_wait_ms={q} run_ms={run} total_ms={total} outcome={outcome} slot=0")
    return f"{line} {extra}".rstrip()


class JobStatsTests(unittest.TestCase):
    def report(self, lines, **kw):
        return job_stats.format_report(job_stats.summarise(lines, **kw))

    def test_flags_are_typed_and_garbage_ignored(self):
        rec = job_stats.parse_line(job("eiir", extra="truncated=true pages_read=7 x=y"))
        self.assertEqual(rec["flags"], {"truncated": True, "pages_read": 7})
        self.assertEqual(rec["metrics"], {"queue_wait_ms": 0, "run_ms": 1000, "total_ms": 1000})
        rec = job_stats.parse_line(job("eiir", extra="truncated=maybe pages_read=-1 cache_shadow=x"))
        self.assertEqual(rec["flags"], {})
        rec = job_stats.parse_line(job("counciltax", extra="cache_shadow=hit cache_shadow_same=false "
                                                           "cache_shadow_age_s=12 cache_shadow_bytes=300"))
        self.assertEqual(rec["flags"], {"cache_shadow": "hit", "cache_shadow_same": False,
                                        "cache_shadow_age_s": 12, "cache_shadow_bytes": 300})

    def test_groups_without_flags_print_as_before(self):
        lines = [job("lps", run=5), job("lps", run=7)]
        report = self.report(lines)
        self.assertEqual(report.splitlines()[2:], [
            "job lps  (kind: browser)",
            "  count=2  outcomes: ok=2",
            "  queue_wait_ms  n=2      p50=0        p95=0        p99=0        max=0",
            "  run_ms         n=2      p50=5        p95=7        p99=7        max=7",
            "  total_ms       n=2      p50=5        p95=7        p99=7        max=7"])

    def test_q17_report(self):
        lines = [job("eiir", q=0, run=9000, extra="truncated=false pages_read=4"),
                 job("eiir", q=2500, run=58000, extra="truncated=true pages_read=22"),
                 job("eiir", q=1200, run=3000, extra="truncated=false pages_read=1"),
                 job("eiir", q=999, run=3000, extra="truncated=false pages_read=6"),
                 job("eiir", q=4000, total=4000, outcome="busy")]
        report = self.report(lines, caller_timeout_ms=60000)
        self.assertIn("  over caller timeout (60000 ms total): 1 of 5", report)
        self.assertIn("  truncated: 1 of 4 (25.0%)", report)
        self.assertRegex(report, r"pages_read\s+n=4\s+p50=4\s+p95=22")
        self.assertIn("  queued >= 1000 ms: 2 (multi-page: 1, truncated: 1)", report)
        self.assertNotIn("over caller timeout", self.report(lines))

    def test_q29_report(self):
        lines = [job("counciltax", extra="cache_shadow=miss cache_shadow_bytes=800"),
                 job("counciltax", extra="cache_shadow=hit cache_shadow_same=true "
                                         "cache_shadow_age_s=100 cache_shadow_bytes=800"),
                 job("counciltax", extra="cache_shadow=hit cache_shadow_same=false "
                                         "cache_shadow_age_s=30000 cache_shadow_bytes=900"),
                 job("counciltax", extra="cache_shadow=miss cache_shadow_bytes=700")]
        report = self.report(lines)
        self.assertIn("  cache_shadow: hit=2 miss=2 hit rate 50.0%; same=1 different=1", report)
        self.assertIn("  cache_shadow hit rate by TTL (approx.): 1h=25.0% 6h=25.0% 24h=50.0%", report)
        self.assertRegex(report, r"cache_bytes\s+n=4\s+p50=800\s+p95=900")

    def test_cli_option(self):
        out = io.StringIO()
        text = "\n".join([job("eiir", run=61000, extra="truncated=false pages_read=3")]) + "\n"
        self.assertEqual(job_stats.main(["--caller-timeout-ms", "60000"],
                                        stdin=io.StringIO(text), stdout=out), 0)
        self.assertIn("over caller timeout (60000 ms total): 1 of 1", out.getvalue())
        with self.assertRaises(SystemExit), mock.patch("sys.stderr", io.StringIO()):
            job_stats.main(["--caller-timeout-ms", "-1"], stdin=io.StringIO(""), stdout=io.StringIO())

    def test_real_route_line_round_trips(self):
        """A line written by the real job logger parses with its flags."""
        from app.core import concurrency as c
        fields = c._extra_fields(lambda r: {"cache_shadow": "hit", "cache_shadow_same": True,
                                            "cache_shadow_age_s": 5, "cache_shadow_bytes": 10}, None)
        line = "job=counciltax kind=browser run_ms=1 outcome=ok slot=0 " + " ".join(fields)
        self.assertEqual(job_stats.parse_line(line)["flags"]["cache_shadow_same"], True)


if __name__ == "__main__":
    unittest.main()
