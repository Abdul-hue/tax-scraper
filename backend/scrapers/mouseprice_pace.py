"""The gap between two page visits to Mouseprice, shared by both workers.

Mouseprice refuses a visitor who asks too quickly (HTTP 429, seen on the server
on 2026-12-28 with three searches at a time). So visits take turns: one starts
at least ``MOUSEPRICE_GAP_SECONDS`` after the one before (default 3, 0..30,
0 = no gap), and after a refusal nobody asks again until the time Mouseprice
gave, or ``REFUSED_WAIT_S`` when it gave none.

The next allowed time is one small file under ``output/mouseprice``, changed
under a file lock that is held for milliseconds, never while waiting. If the
file or the lock cannot be used the visit goes ahead: this is manners, not a
safety check. Nothing here knows or logs a postcode (RR4).

The Insolvency Register scraper keeps its own gap with the same class
(``EIIR_GAP_SECONDS``, `eiir/turns.py`), in its own folder.
"""
from __future__ import annotations

import json
import logging
import math
import random
import time
from pathlib import Path
from typing import Optional

from .common import locks
from .common.atomic import atomic_write_json
from .common.env_settings import IntSetting, env_int

logger = logging.getLogger(__name__)

GAP = IntSetting("MOUSEPRICE_GAP_SECONDS", default=3, minimum=0, maximum=30, unit="seconds")
REFUSED_WAIT_S = 20
#: The longest pause kept after a refusal, whatever Mouseprice asks for.
LONGEST_PAUSE_S = 300
#: The longest one visit waits for its turn. CAT waits 180 s for a search, which
#: may already have queued for 60 s.
MAX_WAIT_S = 30
LOCK_WAIT_S = 2


class TooManyRequestsError(Exception):
    """Mouseprice answered HTTP 429, or its pause is longer than a search can wait."""

    def __init__(self) -> None:
        super().__init__("Mouseprice is limiting how many searches we can make. "
                         "Please try again in a few minutes.")


class Pace:
    def __init__(self, folder: Path, gap: IntSetting = GAP, site: str = "Mouseprice") -> None:
        self.gap, self.site = gap, site
        self.file = Path(folder) / "pace.json"
        self.lock = Path(folder) / "pace.lock"

    def _locked(self, change):
        """``change(next_at)`` -> (new next_at or None, answer), under the lock."""
        self.file.parent.mkdir(parents=True, exist_ok=True)
        give_up = time.monotonic() + LOCK_WAIT_S
        while (fd := locks.try_lock_path(self.lock)) is None:
            if time.monotonic() >= give_up:
                raise TimeoutError("pace lock is busy")
            time.sleep(random.uniform(0.02, 0.06))
        try:
            new, answer = change(self._next_at())
            if new is not None:
                atomic_write_json(self.file, {"next_at": new})
            return answer
        finally:
            locks.unlock_and_close(fd)

    def _next_at(self) -> float:
        try:
            value = float(json.loads(self.file.read_text(encoding="utf-8"))["next_at"])
        except (OSError, ValueError, KeyError, TypeError):
            return 0.0
        # Further ahead than any pause we write: the clock was changed.
        return value if value <= time.time() + LONGEST_PAUSE_S + 1 else 0.0

    def take_turn(self) -> float:
        """0 when a visit may start now (the turn is then taken), else the
        seconds until the next one may. Raises OSError or ValueError when the
        file or lock cannot be used."""
        gap = env_int(self.gap)

        def take(next_at):
            now = time.time()
            return (None, next_at - now) if next_at > now else (now + gap, 0.0)

        return self._locked(take)

    def pause(self, seconds: float) -> None:
        """Nobody visits for this long. Raises like `take_turn`."""
        self._locked(lambda next_at: (max(next_at, time.time() + seconds), None))

    def wait_turn(self) -> None:
        """Return when a visit may start. Raises ``TooManyRequestsError`` when
        that is further away than a search can wait."""
        give_up = time.monotonic() + MAX_WAIT_S
        while True:
            try:
                wait = self.take_turn()
            except (OSError, ValueError) as exc:        # TimeoutError is an OSError
                logger.warning("%s: gap between searches not kept (%s)", self.site, type(exc).__name__)
                return
            if wait <= 0:
                return
            if time.monotonic() + wait > give_up:
                raise TooManyRequestsError()
            time.sleep(min(wait, 1.0) + random.uniform(0, 0.1))

    def refused(self, retry_after: Optional[str]) -> None:
        """Mouseprice answered HTTP 429: nobody asks again for a while. Never raises."""
        try:
            seconds = float(retry_after)
            if not math.isfinite(seconds) or seconds < 1:
                raise ValueError
        except (TypeError, ValueError):                 # absent, or an HTTP date
            seconds = REFUSED_WAIT_S
        seconds = min(seconds, LONGEST_PAUSE_S)
        logger.warning("Mouseprice refused a visit (HTTP 429): pausing searches for %ds", seconds)
        try:
            self.pause(seconds)
        except (OSError, ValueError) as exc:
            logger.warning("Mouseprice: pause not kept (%s)", type(exc).__name__)
