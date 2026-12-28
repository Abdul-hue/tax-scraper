"""Process entry points for the Stage 5 cross-process tests.

Kept out of the test module so ``multiprocessing`` (spawn) children import only
this file and the code under test, not pytest. Not collected by pytest (no
``test_`` prefix). Nothing here touches the network, a browser or a mailbox.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path


def _quiet() -> None:
    logging.disable(logging.CRITICAL)


def generation_key(queue) -> None:
    _quiet()
    from app.core import concurrency as c
    queue.put(c.generation_key())


def _grandchild_key(queue) -> None:
    _quiet()
    from app.core import concurrency as c
    queue.put(c.generation_key())


def generation_key_of_grandchild(queue) -> None:
    """Start a child of THIS process and report the key it computes (a new
    parent, so a different key)."""
    _quiet()
    import multiprocessing as mp
    ctx = mp.get_context("spawn")
    inner = ctx.Queue()
    proc = ctx.Process(target=_grandchild_key, args=(inner,))
    proc.start()
    try:
        queue.put({"key": inner.get(timeout=60), "parent_pid": os.getpid()})
    finally:
        proc.join(30)


def stripe(path: str, queue) -> None:
    _quiet()
    from scrapers.common import locks
    queue.put(locks.stripe_index(path))


def start_and_probe(lock_dir: str, overrides: dict, go, queue) -> None:
    """Run ``start()`` (waiting for ``go`` so two processes start together),
    then try one browser job, one API job and one provider API job."""
    _quiet()
    from app.core import concurrency as c

    async def main() -> dict:
        go.wait(60)
        await c.start(environ={}, overrides={"SCRAPER_LOCK_DIR": lock_dir,
                                             "SCRAPER_STATS_LOG_SECONDS": 0, **overrides})
        out = {"pid": os.getpid(),
               "unusable": sorted(p.name for p in c._all_pools() if not p.usable)}
        for label, call in (
            ("browser", lambda: c.run_browser_job("probe", lambda: "ran", queue_timeout_s=5)),
            ("api", lambda: c.run_api_job("probe", lambda: "ran", queue_timeout_s=5)),
            ("provider", lambda: c.run_api_job("probe", lambda: "ran", queue_timeout_s=5,
                                               provider_pool=c.IDU_API_SLOTS)),
        ):
            try:
                out[label] = await call()
            except c.CapacityBusy as exc:
                out[label] = f"busy:{exc.reason}:{exc.kind}"
        await c.shutdown(1)
        return out

    queue.put(asyncio.run(main()))


def run_jobs(lock_dir: str, capacity: int, jobs: int, current, peak, queue) -> None:
    """Run ``jobs`` browser jobs at once through the real module and record the
    container-wide peak of concurrently running jobs in shared values."""
    _quiet()
    from app.core import concurrency as c

    def job() -> None:
        with current.get_lock():
            current.value += 1
            if current.value > peak.value:
                peak.value = current.value
        try:
            time.sleep(0.05)
        finally:
            with current.get_lock():
                current.value -= 1

    async def main() -> int:
        await c.start(environ={}, overrides={"SCRAPER_LOCK_DIR": lock_dir,
                                             "SCRAPER_STATS_LOG_SECONDS": 0,
                                             "SCRAPER_BROWSER_MAX_GLOBAL": capacity,
                                             "SCRAPER_BROWSER_MAX_WAITING_PER_WORKER": 256})
        results = await asyncio.gather(*[c.run_browser_job("xproc", job, queue_timeout_s=60)
                                         for _ in range(jobs)], return_exceptions=True)
        await c.shutdown(1)
        return sum(1 for r in results if r is None)

    queue.put(asyncio.run(main()))


def hold_slot(lock_dir: str, pool_name: str, ready) -> None:
    """Take slot 0 of a capacity-1 pool, report it, then wait to be killed."""
    _quiet()
    from app.core import concurrency as c
    pool = c.FileSlotPool(pool_name, 1, Path(lock_dir))
    slot = pool.try_acquire()
    if slot is not None:
        ready.set()
    time.sleep(120)


def write_many(path: str, payload: dict, count: int, go, queue) -> None:
    """Atomically write ``payload`` to ``path`` ``count`` times."""
    _quiet()
    from scrapers.common.atomic import atomic_write_json
    go.wait(60)
    errors = 0
    for _ in range(count):
        try:
            atomic_write_json(path, payload)
        except OSError:
            errors += 1
    queue.put(errors)


# ── Phase 2: real service functions, fake scrapers, two processes ─────────────
_PHASE2_CALLS = {
    "taxman": lambda s: s.run_tax_scraper(salary=30000),
    "counciltax": lambda s: s.run_counciltax_scraper(postcode="LS1 1AA"),
    "parkers": lambda s: s.run_parkers_scraper(plate="AB12CDE"),
    "mouseprice": lambda s: s.run_mouseprice_scraper(postcode="LS1 1AA"),
    "lr_portal": lambda s: s.run_landregistry_scraper(customer_reference="r1", username="u",
                                                      password="p", title_number="T1"),
    "idu_api": lambda s: s.run_idu_api_search(forename="Ann", surname="Example"),
}


def phase2_route_jobs(lock_dir: str, overrides: dict, routes: list, current, peak,
                      barrier, queue) -> None:
    """Start the concurrency module against ``lock_dir``, wait for the other
    process, then run every route in ``routes`` at once through the REAL
    service functions with the harness fakes. Each fake job counts itself in
    the shared ``current`` / ``peak`` values while it runs (0.3 s)."""
    _quiet()
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False      # never the real .env in a test child
    import _phase2_harness as h
    from app.core import concurrency as c
    from app.scrapers import service

    def work() -> None:
        with current.get_lock():
            current.value += 1
            if current.value > peak.value:
                peak.value = current.value
        try:
            time.sleep(0.3)
        finally:
            with current.get_lock():
                current.value -= 1

    async def main() -> list:
        await c.start(environ={}, overrides={"SCRAPER_LOCK_DIR": lock_dir,
                                             "SCRAPER_STATS_LOG_SECONDS": 0,
                                             "SCRAPER_BROWSER_QUEUE_TIMEOUT": 60,
                                             "SCRAPER_API_QUEUE_TIMEOUT": 60,
                                             "SCRAPER_BROWSER_MAX_WAITING_PER_WORKER": 256,
                                             "SCRAPER_API_MAX_WAITING_PER_WORKER": 256,
                                             **overrides})
        barrier.wait(60)
        try:
            results = await asyncio.gather(*[_PHASE2_CALLS[r](service) for r in routes],
                                           return_exceptions=True)
        finally:
            await c.shutdown(1)
        return ["error" if isinstance(r, BaseException) else ("busy" if r.get("error") else "ok")
                for r in results]

    with h.fakes():
        h.B.reset()
        h.B.work = work
        queue.put(asyncio.run(main()))


# ── Phase 3: IDU browser limiter and /idu/start result files ──────────────────

def idu_jobs(lock_dir: str, results_dir: str, overrides: dict, routes: list, current, peak,
             barrier, queue) -> None:
    """Start the concurrency module against ``lock_dir``, wait for the other
    process, then run ``routes`` at once through the REAL IDU service paths
    ("sync" = ``run_idu_scraper``, "start" = ``/idu/start`` polled to its end)
    with a fake ``_run_idu_task`` (0.3 s, counted in ``current`` / ``peak``).
    No browser, no login."""
    _quiet()
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False
    from app.core import concurrency as c
    from app.scrapers import service

    class _Result:
        def to_dict(self):
            return {"status": "complete", "search_id": "S1"}

    class _Scraper:
        def search(self, conf, screenshot=False):
            return _Result()

    def fake_task(user, pwd, task_fn):
        with current.get_lock():
            current.value += 1
            if current.value > peak.value:
                peak.value = current.value
        try:
            time.sleep(0.3)
        finally:
            with current.get_lock():
                current.value -= 1
        return task_fn(_Scraper())

    service._run_idu_task = fake_task
    service.SESSION_RESULT_DIR = Path(results_dir)

    async def one(route: str) -> str:
        if route == "sync":
            out = await service.run_idu_scraper(forename="A", surname="B", postcode="LS1 1AA")
            return "busy" if out.get("status") == "error" else "ok"
        started = await service.run_idu_scraper_start(forename="A", surname="B", postcode="LS1 1AA")
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            polled = await service.run_idu_scraper_get_result(started["session_id"])
            if polled.get("status") != "processing":
                return "ok" if polled.get("status") == "complete" else "busy"
            await asyncio.sleep(0.05)
        return "stuck"

    async def main() -> list:
        await c.start(environ={}, overrides={"SCRAPER_LOCK_DIR": lock_dir,
                                             "SCRAPER_STATS_LOG_SECONDS": 0,
                                             "IDU_QUEUE_TIMEOUT": 60,
                                             "SCRAPER_BROWSER_MAX_WAITING_PER_WORKER": 64,
                                             **overrides})
        barrier.wait(60)
        try:
            return list(await asyncio.gather(*[one(r) for r in routes]))
        finally:
            await c.shutdown(1, before_executors=service.idu_start_shutdown_step)

    queue.put(asyncio.run(main()))


def idu_terminal_writes(lock_dir: str, results_dir: str, session_ids: list, status: str,
                        barrier, queue) -> None:
    """Wait for the other process, then write ``status`` (a terminal status)
    over every session through the guarded writer. Reports how many writes
    this process won."""
    _quiet()
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False
    from app.core import concurrency as c
    from app.scrapers import service
    service.SESSION_RESULT_DIR = Path(results_dir)

    async def main() -> int:
        await c.start(environ={}, overrides={"SCRAPER_LOCK_DIR": lock_dir,
                                             "SCRAPER_STATS_LOG_SECONDS": 0})
        try:
            barrier.wait(60)
            data = ({"status": "complete", "result": {"by": os.getpid()}} if status == "complete"
                    else {"status": "error", "message": c.MSG_STOPPING})
            return sum(1 for sid in session_ids if service._write_idu_result(sid, data, "update"))
        finally:
            await c.shutdown(1)

    queue.put(asyncio.run(main()))
