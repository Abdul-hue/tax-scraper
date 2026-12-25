"""Minimal ASGI app for the stop-signal integration test (guide Part C, Phase 1
step 1; section 2.10, H1).

It wires the concurrency module exactly as Phase 2 will wire ``main.py``: the
FastAPI lifespan awaits ``concurrency.start()`` (which installs the stop-signal
hook over Uvicorn's ``handle_exit``) and ``concurrency.shutdown(grace)``. It has
no scraper, no browser, no network client and does not load ``backend/.env``:
every setting comes from the environment the test passes in.

Routes:
  /ready  the worker's pid and which signals carry the stop hook (diagnostics)
  /wait   one browser job; with every slot held it waits for admission, and
          answers the busy result (reason and message) instead of raising
  /slow   an in-flight request that does not use the pools, so Uvicorn's
          graceful drain has something to wait for (force-exit test)

Not collected by pytest (no ``test_`` prefix).
"""
from __future__ import annotations

import asyncio
import os
import signal
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core import concurrency


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await concurrency.start()
    try:
        yield
    finally:
        s = concurrency.settings()
        await concurrency.shutdown(s.shutdown_grace_seconds if s is not None else 8.0)


app = FastAPI(lifespan=lifespan)


def _job() -> dict:
    return {"error": None, "ran": True}


@app.get("/ready")
async def ready() -> dict:
    # _state.hooks is internal; read here only so a failing test can show
    # whether the hook was installed in the worker that answered.
    hooked = sorted(signal.Signals(sig).name for sig in concurrency._state.hooks)
    return {"pid": os.getpid(), "hooked": hooked}


@app.get("/wait")
async def wait() -> dict:
    started = time.monotonic()
    try:
        return await concurrency.run_browser_job("stop_signal_probe", _job)
    except concurrency.CapacityBusy as exc:
        return {"error": concurrency.busy_message(exc), "reason": exc.reason,
                "waited_s": round(time.monotonic() - started, 3)}


@app.get("/slow")
async def slow(seconds: float = 60.0) -> dict:
    await asyncio.sleep(seconds)
    return {"slept": seconds}
