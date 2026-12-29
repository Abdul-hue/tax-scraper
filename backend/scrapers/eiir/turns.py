"""When an EIIR search may visit the register, and when it tries again.

The register stops answering a visitor who comes too often: on 2026-12-29,
after about five searches in 26s, every visit got its error page (HTTP 404) for
30s, while our searches kept trying every ~2s, each holding a browser. So:

- searches start at least ``EIIR_GAP_SECONDS`` apart, across both workers;
- when one is refused, ALL wait ``REFUSED_PAUSE_SECONDS``;
- waiting happens here, before a browser slot is asked for, so waiting EIIR
  searches never keep other scrapers from a browser.

Everything ends inside CAT's 60s, counted from the request's arrival.
"""
from __future__ import annotations

import asyncio
import logging
import random
import time
from pathlib import Path
from typing import Awaitable, Callable

from app.core.concurrency import REASON_STOPPING, REASON_TIMEOUT, CapacityBusy

from ..common.env_settings import IntSetting
from ..mouseprice_pace import Pace
from .models import EiirResult
from .scraper import TOTAL_TIME_BUDGET_SECONDS

logger = logging.getLogger(__name__)

GAP = IntSetting("EIIR_GAP_SECONDS", default=4, minimum=0, maximum=10, unit="seconds")
PACE = Pace(Path(__file__).resolve().parents[2] / "output" / "eiir", gap=GAP, site="EIIR")

#: How long nobody visits after the register refused a search.
REFUSED_PAUSE_SECONDS = 12
#: No search starts later than this after its request arrived: 10s are left
#: for it (a normal one takes 2 to 3).
LAST_START_SECONDS = TOTAL_TIME_BUDGET_SECONDS - 10
#: Tries when no search page comes at all (each waits FORM_WAIT_SECONDS). When
#: the register sends its error page, only the time above limits the tries.
NO_PAGE_TRIES = 2

InThread = Callable[..., Awaitable]


async def _wait_for_turn(last_start: float, stopping: Callable[[], bool], in_thread: InThread) -> bool:
    """True when this search may start; False when its turn would come after
    ``last_start``. A problem with the shared file never stops a search."""
    while True:
        if stopping():
            raise CapacityBusy("eiir", REASON_STOPPING)
        try:
            wait = await in_thread(PACE.take_turn)
        except Exception as exc:
            logger.warning("EIIR: gap between searches not kept (%s)", type(exc).__name__)
            return True
        if wait <= 0:
            return True
        if time.monotonic() + wait > last_start:
            return False
        await asyncio.sleep(min(wait, 1.0) + random.uniform(0, 0.1))


async def search(run_once: Callable[[], Awaitable[EiirResult]], arrival: float,
                 stopping: Callable[[], bool], in_thread: InThread) -> EiirResult:
    """``run_once`` in turn, again after a pause while the register refuses it
    and time is left. Raises ``CapacityBusy`` if no turn came in time; whatever
    ``run_once`` raises goes to the caller."""
    last_start = arrival + LAST_START_SECONDS
    result, tries = None, 0
    while await _wait_for_turn(last_start, stopping, in_thread):
        result = await run_once()
        if not result.refused:
            return result
        tries += 1
        logger.warning("EIIR: the register refused a search (%s, try %d): all searches wait %ds",
                       result.refused, tries, REFUSED_PAUSE_SECONDS)
        try:
            await in_thread(PACE.pause, REFUSED_PAUSE_SECONDS)
        except Exception as exc:
            logger.warning("EIIR: pause not kept (%s)", type(exc).__name__)
            return result
        if result.refused == "no page" and tries >= NO_PAGE_TRIES:
            return result
    if result is not None:
        return result
    waited = time.monotonic() - arrival
    raise CapacityBusy("eiir", REASON_TIMEOUT, waited, timeout_s=max(1, round(waited)))
