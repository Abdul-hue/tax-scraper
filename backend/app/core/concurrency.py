"""Concurrency control for scraper jobs (performance guide, Stage 5).

Built and tested in Stage 5; wired in Phase 2: ``main.py``'s lifespan calls
``start()`` / ``shutdown()``, and every service function in
``app/scrapers/service.py`` runs its work through ``run_browser_job`` or
``run_api_job``. Phase 3 added the IDU browser paths (``run_idu_scraper`` and
``/idu/start`` under ``IDU_BROWSER_SLOTS``, option A), ``FILE_EXECUTOR`` for
``/idu/start`` result-file work, the owner record / liveness check for those
files, and shutdown step 3 (``shutdown(before_executors=...)``).

Two kinds of work (guide section 2):

- **Browser jobs** (Chromium) run on ``BROWSER_EXECUTOR`` and need one of
  ``SCRAPER_BROWSER_MAX_GLOBAL`` global slots. The slots are OS file locks in
  ``SCRAPER_LOCK_DIR``, shared by both Uvicorn workers; the kernel releases them
  when a process dies, so there are no stale slots. Some scrapers also need a
  scraper limiter first (IDU browser, LR portal, Parkers).
- **API jobs** run on ``API_EXECUTOR`` and need one of
  ``SCRAPER_API_MAX_PER_WORKER`` per-worker permits, after their provider's
  global pool (IDU API, PropertyData, LR Business Gateway).

Rules (guide sections 2.5, 2.7, 2.9):

- Admission happens on the event loop, before any thread is used: stopping
  check, waiting-room check, then limiter/provider slot, then global slot/API
  permit, all under one deadline. Threads never wait for capacity.
- Waiting is bounded in time (queue timeout) and in number (waiting room per
  worker). Fairness is best-effort, not FIFO: waiters poll every 0.25-0.5 s
  with jitter, and whoever polls first after a release gets the slot.
- A slot belongs to the running work: after submit, the executor Future's
  done-callback is the only release path, so a cancelled request never frees a
  slot while its thread still runs.
- Job results and exceptions pass through unchanged. Only ``CapacityBusy`` is
  raised by admission.
- Settings are validated once at ``start()``; a bad value logs an ERROR and
  uses its bounded default. Never unlimited, never a crash.
- A pool whose lock files or configuration cannot be trusted refuses work
  (fail closed); other pools keep working.

Nothing here logs request data: job names, pool names, counts and timings only.
"""
from __future__ import annotations

import asyncio
import contextvars
import functools
import inspect
import json
import logging
import math
import os
import random
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping

from scrapers.common import locks
from scrapers.common.atomic import atomic_write_json

logger = logging.getLogger(__name__)
job_logger = logging.getLogger("app.job_timing")

BACKEND_ROOT = Path(__file__).resolve().parents[2]

# ---------------------------------------------------------------------------
# Busy results
# ---------------------------------------------------------------------------

REASON_TIMEOUT = "timeout"
REASON_WAITING_ROOM_FULL = "waiting_room_full"
REASON_STOPPING = "stopping"
REASON_LOCK_DIR_UNUSABLE = "lock_dir_unusable"

MSG_BROWSER_TIMEOUT = "Service busy: no capacity became free within {N}s. Please retry."
MSG_API_TIMEOUT = "Service busy: no API capacity became free within {N}s. Please retry."
MSG_WAITING_ROOM_FULL = "Service busy: too many requests are already waiting. Please retry."
MSG_STOPPING = "Service restarting. Please retry."
MSG_UNUSABLE = "Service busy: capacity control is unavailable on this server. Please retry later."


class CapacityBusy(Exception):
    """Admission failed: no capacity, the waiting room is full, the worker is
    stopping, or the pool refuses work because it cannot be enforced.

    ``kind`` is the pool or job kind that refused ("browser", "lr_portal",
    "idu_browser", "parkers", "mouseprice", "api", or a provider pool name), ``reason`` one
    of ``timeout | waiting_room_full | stopping | lock_dir_unusable`` and
    ``waited_s`` how long admission waited. ``job_kind`` ("browser" or "api")
    and ``timeout_s`` (the queue timeout in force) pick the busy message.
    """

    def __init__(self, kind: str, reason: str, waited_s: float = 0.0, *,
                 job_kind: str | None = None, timeout_s: float | None = None) -> None:
        self.kind = kind
        self.reason = reason
        self.waited_s = waited_s
        self.job_kind = job_kind or ("api" if kind == "api" else "browser")
        self.timeout_s = timeout_s
        super().__init__(f"{kind} capacity busy: {reason} after {waited_s:.2f}s")


def busy_message(exc: CapacityBusy) -> str:
    """The stable, human-readable text for a busy result (guide section 2.6)."""
    if exc.reason == REASON_STOPPING:
        return MSG_STOPPING
    if exc.reason == REASON_WAITING_ROOM_FULL:
        return MSG_WAITING_ROOM_FULL
    if exc.reason == REASON_LOCK_DIR_UNUSABLE:
        return MSG_UNUSABLE
    seconds = exc.timeout_s if exc.timeout_s is not None else exc.waited_s
    n = f"{seconds:g}"
    template = MSG_API_TIMEOUT if exc.job_kind == "api" else MSG_BROWSER_TIMEOUT
    return template.replace("{N}", n)


# ---------------------------------------------------------------------------
# Settings (guide sections 2.5 and 2.12)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Spec:
    env: str
    default: float
    minimum: float          # smallest allowed value
    maximum: float          # largest allowed value
    integer: bool = True    # whole numbers only
    zero_ok: bool = False   # 0 accepted (only where documented)


# Ranges are the documented "valid range" in .env.example. Timeouts accept
# decimals; capacities and counts are whole numbers. Zero is a configuration
# error everywhere except the waiting rooms and the stats interval.
_SPECS: tuple[_Spec, ...] = (
    _Spec("SCRAPER_BROWSER_MAX_GLOBAL", 4, 1, 32),
    _Spec("SCRAPER_BROWSER_QUEUE_TIMEOUT", 60, 0, 300, integer=False),
    _Spec("EIIR_QUEUE_TIMEOUT", 10, 0, 300, integer=False),
    _Spec("SCRAPER_API_MAX_PER_WORKER", 4, 1, 32),
    _Spec("SCRAPER_API_QUEUE_TIMEOUT", 30, 0, 300, integer=False),
    _Spec("IDU_BROWSER_MAX_GLOBAL", 1, 1, 4),
    _Spec("IDU_BROWSER_MAX_PER_WORKER", 1, 1, 4),
    _Spec("IDU_QUEUE_TIMEOUT", 60, 0, 300, integer=False),
    _Spec("LR_PORTAL_MAX_GLOBAL", 1, 1, 4),
    _Spec("PARKERS_MAX_GLOBAL", 1, 1, 1),
    _Spec("MOUSEPRICE_MAX_GLOBAL", 1, 1, 4),
    _Spec("PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT", 10, 0, 300, integer=False),
    _Spec("IDU_API_MAX_GLOBAL", 8, 1, 64),
    _Spec("PROPERTYDATA_MAX_GLOBAL", 8, 1, 64),
    _Spec("LR_BG_MAX_GLOBAL", 8, 1, 64),
    _Spec("IDU_RESULT_RETENTION_SECONDS", 3600, 1, 604800),
    _Spec("IDU_RESULT_ORPHAN_SECONDS", 1800, 1, 604800),
    _Spec("SCRAPER_STATS_LOG_SECONDS", 60, 0, 3600, zero_ok=True),
    _Spec("SCRAPER_BROWSER_MAX_WAITING_PER_WORKER", 8, 0, 256, zero_ok=True),
    _Spec("SCRAPER_API_MAX_WAITING_PER_WORKER", 16, 0, 256, zero_ok=True),
    _Spec("IDU_START_MAX_PENDING_PER_WORKER", 4, 1, 64),
    _Spec("SCRAPER_JOB_WARN_SECONDS", 180, 1, 86400),
    _Spec("SCRAPER_SHUTDOWN_GRACE_SECONDS", 8, 0, 9, integer=False),
)
SETTING_SPECS: dict[str, _Spec] = {s.env: s for s in _SPECS}

LOCK_DIR_ENV = "SCRAPER_LOCK_DIR"
DEFAULT_LOCK_DIR = "output/locks"


@dataclass(frozen=True)
class Settings:
    browser_max_global: int
    browser_queue_timeout: float
    eiir_queue_timeout: float
    api_max_per_worker: int
    api_queue_timeout: float
    idu_browser_max_global: int
    idu_browser_max_per_worker: int
    idu_queue_timeout: float
    lr_portal_max_global: int
    parkers_max_global: int
    mouseprice_max_global: int
    propertydata_evidence_queue_timeout: float
    idu_api_max_global: int
    propertydata_max_global: int
    lr_bg_max_global: int
    idu_result_retention_seconds: int
    idu_result_orphan_seconds: int
    stats_log_seconds: int
    browser_max_waiting_per_worker: int
    api_max_waiting_per_worker: int
    idu_start_max_pending_per_worker: int
    job_warn_seconds: int
    shutdown_grace_seconds: float
    lock_dir: Path


_FIELD_FOR_ENV = {
    "SCRAPER_BROWSER_MAX_GLOBAL": "browser_max_global",
    "SCRAPER_BROWSER_QUEUE_TIMEOUT": "browser_queue_timeout",
    "EIIR_QUEUE_TIMEOUT": "eiir_queue_timeout",
    "SCRAPER_API_MAX_PER_WORKER": "api_max_per_worker",
    "SCRAPER_API_QUEUE_TIMEOUT": "api_queue_timeout",
    "IDU_BROWSER_MAX_GLOBAL": "idu_browser_max_global",
    "IDU_BROWSER_MAX_PER_WORKER": "idu_browser_max_per_worker",
    "IDU_QUEUE_TIMEOUT": "idu_queue_timeout",
    "LR_PORTAL_MAX_GLOBAL": "lr_portal_max_global",
    "PARKERS_MAX_GLOBAL": "parkers_max_global",
    "MOUSEPRICE_MAX_GLOBAL": "mouseprice_max_global",
    "PROPERTYDATA_EVIDENCE_QUEUE_TIMEOUT": "propertydata_evidence_queue_timeout",
    "IDU_API_MAX_GLOBAL": "idu_api_max_global",
    "PROPERTYDATA_MAX_GLOBAL": "propertydata_max_global",
    "LR_BG_MAX_GLOBAL": "lr_bg_max_global",
    "IDU_RESULT_RETENTION_SECONDS": "idu_result_retention_seconds",
    "IDU_RESULT_ORPHAN_SECONDS": "idu_result_orphan_seconds",
    "SCRAPER_STATS_LOG_SECONDS": "stats_log_seconds",
    "SCRAPER_BROWSER_MAX_WAITING_PER_WORKER": "browser_max_waiting_per_worker",
    "SCRAPER_API_MAX_WAITING_PER_WORKER": "api_max_waiting_per_worker",
    "IDU_START_MAX_PENDING_PER_WORKER": "idu_start_max_pending_per_worker",
    "SCRAPER_JOB_WARN_SECONDS": "job_warn_seconds",
    "SCRAPER_SHUTDOWN_GRACE_SECONDS": "shutdown_grace_seconds",
}


def _shown(raw: str) -> str:
    """A rejected value as logged: repr (no raw newlines), at most 40 chars."""
    text = repr(raw)
    return text if len(text) <= 40 else text[:37] + "..."


def _parse_setting(spec: _Spec, raw: str | None) -> tuple[float, str | None]:
    """Return (value, problem). ``problem`` is None when ``raw`` is valid or
    unset; the value is then the parsed value or the default."""
    if raw is None or raw.strip() == "":
        return spec.default, None
    text = raw.strip()
    try:
        value = float(text)
    except ValueError:
        return spec.default, "not a number"
    if not math.isfinite(value):
        return spec.default, "not a finite number"
    if spec.integer:
        if value != int(value) or not text.lstrip("+-").isdigit():
            return spec.default, "not a whole number"
        value = int(value)
    if value < 0:
        return spec.default, "negative"
    if value == 0 and not spec.zero_ok:
        return spec.default, "zero is not allowed"
    if value < spec.minimum:
        return spec.default, f"below the minimum {spec.minimum:g}"
    if value > spec.maximum:
        return spec.default, f"above the maximum {spec.maximum:g}"
    return value, None


def resolve_lock_dir(raw: str | None) -> Path:
    """``SCRAPER_LOCK_DIR`` resolved like ``otp_guard._SESSIONS_DIR``: a relative
    path is relative to the backend package root, not the working directory."""
    text = (raw or "").strip() or DEFAULT_LOCK_DIR
    path = Path(text)
    if not path.is_absolute():
        path = BACKEND_ROOT / path
    return path


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """Read and validate every setting. Each invalid value logs one ERROR
    (variable name, rejected value, default used) and takes its default."""
    env = os.environ if environ is None else environ
    values: dict[str, Any] = {}
    for spec in _SPECS:
        raw = env.get(spec.env)
        value, problem = _parse_setting(spec, raw)
        if problem is not None:
            logger.error(
                "Configuration error: %s=%s is invalid (%s; valid range %g..%g); using the default %g",
                spec.env, _shown(raw), problem, spec.minimum, spec.maximum, spec.default,
            )
        if spec.integer:
            value = int(value)
        else:
            value = float(value)
        values[_FIELD_FOR_ENV[spec.env]] = value
    values["lock_dir"] = resolve_lock_dir(env.get(LOCK_DIR_ENV))
    return Settings(**values)


# ---------------------------------------------------------------------------
# Slots and pools
# ---------------------------------------------------------------------------

POLL_BASE_S = 0.25
POLL_JITTER_S = 0.25


def _poll_delay() -> float:
    return POLL_BASE_S + random.uniform(0, POLL_JITTER_S)


class Slot:
    """One held unit of a pool. ``release()`` is idempotent and thread-safe:
    it runs in executor done-callbacks on worker threads."""

    __slots__ = ("index", "_pool", "_fd", "_lock", "_released")

    def __init__(self, pool: "_Pool", index: int, fd: int | None = None) -> None:
        self.index = index
        self._pool = pool
        self._fd = fd
        self._lock = threading.Lock()
        self._released = False

    @property
    def pool_name(self) -> str:
        return self._pool.name

    @property
    def released(self) -> bool:
        return self._released

    def release(self) -> None:
        with self._lock:
            if self._released:
                return
            self._released = True
        self._pool._release_slot(self)


class _Pool:
    """Shared behaviour of the file pool and the local pool."""

    def __init__(self, name: str, capacity: int) -> None:
        self.name = name
        self.capacity = int(capacity)
        self._lock = threading.Lock()   # guards _held (and the local pool's free list)
        self._held = 0
        self.waiting = 0                # requests waiting on this pool; event-loop thread only
        self.unusable_reason: str | None = None

    # -- state -------------------------------------------------------------
    @property
    def held(self) -> int:
        """Slots of this pool held by this process."""
        with self._lock:
            return self._held

    @property
    def usable(self) -> bool:
        return self.unusable_reason is None

    def mark_unusable(self, reason: str) -> None:
        """Make the pool refuse work (fail closed) and say why, once."""
        if self.unusable_reason is None:
            self.unusable_reason = reason
            logger.error("Concurrency pool %s refuses work (fail closed): %s", self.name, reason)

    def try_acquire(self) -> Slot | None:  # pragma: no cover - overridden
        raise NotImplementedError

    def _release_slot(self, slot: Slot) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    # -- waiting -----------------------------------------------------------
    async def acquire(self, timeout_s: float) -> Slot:
        """Wait up to ``timeout_s`` for a slot (polling with jitter). Raises
        ``CapacityBusy`` on timeout, when stopping, or when the pool is unusable."""
        start = time.monotonic()
        return await self._acquire_by(start + timeout_s, start, job_kind=None, timeout_s=timeout_s)

    async def _acquire_by(self, deadline: float, started: float, *, job_kind: str | None,
                          timeout_s: float | None) -> Slot:
        self.waiting += 1
        try:
            while True:
                # Re-checked before every attempt, i.e. also after every sleep.
                if _state.stopping:
                    _note_stop_seen()
                    raise CapacityBusy(self.name, REASON_STOPPING, time.monotonic() - started,
                                       job_kind=job_kind, timeout_s=timeout_s)
                if self.unusable_reason is not None:
                    raise CapacityBusy(self.name, REASON_LOCK_DIR_UNUSABLE, time.monotonic() - started,
                                       job_kind=job_kind, timeout_s=timeout_s)
                slot = self.try_acquire()
                if slot is not None:
                    if _state.stopping:      # seen in the same iteration: give it back
                        slot.release()
                        _note_stop_seen()
                        raise CapacityBusy(self.name, REASON_STOPPING, time.monotonic() - started,
                                           job_kind=job_kind, timeout_s=timeout_s)
                    return slot
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CapacityBusy(self.name, REASON_TIMEOUT, time.monotonic() - started,
                                       job_kind=job_kind, timeout_s=timeout_s)
                await asyncio.sleep(min(remaining, _poll_delay()))
        finally:
            self.waiting -= 1


class FileSlotPool(_Pool):
    """``capacity`` cross-process slots backed by lock files
    ``{name}_slot_{i}.lock`` in ``lock_dir``. Shared by every process that uses
    the same directory and capacity. Creating the pool touches no file."""

    _ERROR_LOG_INTERVAL_S = 60.0

    def __init__(self, name: str, capacity: int, lock_dir: Path) -> None:
        super().__init__(name, capacity)
        self.lock_dir = Path(lock_dir)
        self._last_error_log = -math.inf

    def slot_path(self, index: int) -> Path:
        return self.lock_dir / f"{self.name}_slot_{index}.lock"

    def lock_paths(self) -> list[Path]:
        return [self.slot_path(i) for i in range(self.capacity)]

    def _log_unexpected(self, index: int, exc: OSError) -> None:
        now = time.monotonic()
        if now - self._last_error_log >= self._ERROR_LOG_INTERVAL_S:
            self._last_error_log = now
            logger.warning("Concurrency pool %s: slot %d unavailable (%s: errno %s)",
                           self.name, index, type(exc).__name__, exc.errno)

    def try_acquire(self) -> Slot | None:
        """Take a free slot without waiting, or return None. Starts at a random
        slot to spread use. An unexpected error makes that slot unavailable,
        never acquired."""
        if self.unusable_reason is not None or self.capacity <= 0:
            return None
        offset = random.randrange(self.capacity)
        for step in range(self.capacity):
            index = (offset + step) % self.capacity
            try:
                fd = locks.open_lock_file(self.slot_path(index))
            except OSError as exc:
                self._log_unexpected(index, exc)
                continue
            try:
                locked = locks.try_lock(fd)
            except OSError as exc:
                os.close(fd)
                self._log_unexpected(index, exc)
                continue
            except BaseException:
                os.close(fd)
                raise
            if not locked:
                os.close(fd)
                continue
            with self._lock:
                self._held += 1
            return Slot(self, index, fd)
        return None

    def _release_slot(self, slot: Slot) -> None:
        fd = slot._fd
        slot._fd = None
        try:
            if fd is not None:
                try:
                    locks.unlock(fd)
                except OSError as exc:
                    # Closing the fd below releases the lock anyway.
                    logger.warning("Concurrency pool %s: unlock of slot %d failed (errno %s)",
                                   self.name, slot.index, exc.errno)
                finally:
                    try:
                        os.close(fd)
                    except OSError as exc:
                        logger.warning("Concurrency pool %s: close of slot %d failed (errno %s)",
                                       self.name, slot.index, exc.errno)
        finally:
            with self._lock:
                self._held -= 1


class LocalSlotPool(_Pool):
    """``capacity`` slots within ONE process: a ``threading.Lock``-protected
    free list, polled like the file pools. No asyncio primitive (guide 2.7):
    release runs on worker threads and must work after the loop has closed."""

    def __init__(self, name: str, capacity: int) -> None:
        super().__init__(name, capacity)
        self._free = list(range(self.capacity - 1, -1, -1))

    def try_acquire(self) -> Slot | None:
        if self.unusable_reason is not None:
            return None
        with self._lock:
            if not self._free:
                return None
            index = self._free.pop()
            self._held += 1
        return Slot(self, index)

    def free_count(self) -> int:
        with self._lock:
            return len(self._free)

    def _release_slot(self, slot: Slot) -> None:
        with self._lock:
            self._free.append(slot.index)
            self._held -= 1


# ---------------------------------------------------------------------------
# Module state
# ---------------------------------------------------------------------------

BROWSER_SLOTS: FileSlotPool | None = None
LR_PORTAL_SLOTS: FileSlotPool | None = None
IDU_BROWSER_SLOTS: FileSlotPool | None = None
PARKERS_SLOTS: FileSlotPool | None = None
MOUSEPRICE_SLOTS: FileSlotPool | None = None
IDU_API_SLOTS: FileSlotPool | None = None
PROPERTYDATA_SLOTS: FileSlotPool | None = None
LR_BG_SLOTS: FileSlotPool | None = None
API_PERMITS: LocalSlotPool | None = None
IDU_BROWSER_LOCAL_SLOTS: LocalSlotPool | None = None   # option B of section 2.11 only
BROWSER_EXECUTOR: ThreadPoolExecutor | None = None
API_EXECUTOR: ThreadPoolExecutor | None = None
#: One thread for short file work that must not run on the event loop:
#: ``/idu/start`` result writes made from the loop and result cleanup
#: (guide 2.11, L5). Never used for browser or API jobs.
FILE_EXECUTOR: ThreadPoolExecutor | None = None

# name -> settings field, in the order of the configuration record.
CROSS_PROCESS_POOLS: tuple[tuple[str, str, str], ...] = (
    ("BROWSER_SLOTS", "browser", "browser_max_global"),
    ("LR_PORTAL_SLOTS", "lr_portal", "lr_portal_max_global"),
    ("IDU_BROWSER_SLOTS", "idu_browser", "idu_browser_max_global"),
    ("PARKERS_SLOTS", "parkers", "parkers_max_global"),
    ("MOUSEPRICE_SLOTS", "mouseprice", "mouseprice_max_global"),
    ("IDU_API_SLOTS", "idu_api", "idu_api_max_global"),
    ("PROPERTYDATA_SLOTS", "propertydata", "propertydata_max_global"),
    ("LR_BG_SLOTS", "lr_bg", "lr_bg_max_global"),
)

PER_WORKER_RECORD_FIELDS = (
    "api_max_per_worker", "browser_queue_timeout", "eiir_queue_timeout", "api_queue_timeout",
    "idu_queue_timeout", "idu_browser_max_per_worker", "propertydata_evidence_queue_timeout",
    "browser_max_waiting_per_worker", "api_max_waiting_per_worker",
    "idu_start_max_pending_per_worker", "job_warn_seconds", "shutdown_grace_seconds",
    "stats_log_seconds", "idu_result_retention_seconds", "idu_result_orphan_seconds",
)


class _WaitingRoom:
    """Per-worker count of requests waiting for capacity. Touched only on the
    event-loop thread (no lock needed, guide 2.5)."""

    def __init__(self, kind: str, limit: int) -> None:
        self.kind = kind
        self.limit = limit
        self.count = 0


class _State:
    def __init__(self) -> None:
        self.stopping = False          # set by request_stop(); plain bool, signal-safe
        self.stop_logged = False
        self.settings: Settings | None = None
        self.rooms: dict[str, _WaitingRoom] = {}
        self.lock = threading.Lock()   # guards running
        self.running: dict[int, "_JobRecord"] = {}
        self.stats_task: asyncio.Task | None = None
        self.hooks: dict[int, tuple[Callable, Any]] = {}
        self.not_started_logged = False
        self.generation: dict | None = None   # this master run's key (2.12), for owner records


_state = _State()


def _note_stop_seen() -> None:
    """Log "stop requested" once, from the event loop (never from the handler)."""
    if not _state.stop_logged:
        _state.stop_logged = True
        logger.info("Stop requested: this worker refuses new jobs and releases waiting requests")


def request_stop() -> None:
    """Mark this worker as stopping. Only sets a boolean: no I/O, no logging,
    no locks, no asyncio, so it is safe inside a signal handler (guide H1)."""
    _state.stopping = True


def is_stopping() -> bool:
    return _state.stopping


def settings() -> Settings | None:
    """The validated settings of the last ``start()``, or None before it."""
    return _state.settings


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

class _JobRecord:
    __slots__ = ("name", "kind", "slot", "arrival", "queue_wait", "run_start", "run_end",
                 "lock", "request_gone", "finished", "warned", "logged")

    def __init__(self, name: str, kind: str, slot: int | None, arrival: float, queue_wait: float) -> None:
        self.name = name
        self.kind = kind
        self.slot = slot
        self.arrival = arrival
        self.queue_wait = queue_wait
        self.run_start: float | None = None
        self.run_end: float | None = None
        self.lock = threading.Lock()
        self.request_gone = False
        self.finished = False
        self.warned = False
        self.logged = False


def _safe_token(text: str) -> str:
    """A job name as one log token (job names come from code, never from requests)."""
    return "".join("_" if ch.isspace() or ch == "=" else ch for ch in str(text)) or "-"


def _ms(seconds: float | None) -> int | None:
    if seconds is None:
        return None
    return max(0, int(round(seconds * 1000)))


def _log_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return _safe_token(value)


def _extra_fields(log_fields: Callable[[Any], Mapping[str, Any]] | None, result: Any) -> list[str]:
    """``key=value`` tokens from a job's ``log_fields(result)`` (guide Phase 2,
    EIIR step 5). Keys and values come from code (counts, flags), never from
    the request. A failing ``log_fields`` adds nothing. Never raises."""
    if log_fields is None:
        return []
    try:
        return [f"{_safe_token(k)}={_log_value(v)}" for k, v in dict(log_fields(result)).items()]
    except Exception:
        return []


def _log_job(name: str, kind: str, *, queue_wait_s: float | None, run_s: float | None,
             total_s: float | None, outcome: str, slot: int | None,
             extra: list[str] | None = None) -> None:
    """``job=<name> kind=<browser|api> queue_wait_ms=… run_ms=… total_ms=…
    outcome=<…> slot=<i>`` (guide Stage 4 step 2), then any ``extra``
    ``key=value`` tokens. A timer that does not apply (no run for a busy job)
    and an absent slot are left out. Never raises."""
    try:
        parts = [f"job={_safe_token(name)}", f"kind={kind}"]
        for key, value in (("queue_wait_ms", _ms(queue_wait_s)), ("run_ms", _ms(run_s)),
                           ("total_ms", _ms(total_s))):
            if value is not None:
                parts.append(f"{key}={value}")
        parts.append(f"outcome={outcome}")
        if slot is not None:
            parts.append(f"slot={slot}")
        parts.extend(extra or ())
        job_logger.info(" ".join(parts))
    except Exception:
        pass


def _result_has_error(result: Any) -> bool:
    """True when the job's result carries a non-empty ``error``."""
    try:
        if isinstance(result, Mapping):
            return bool(result.get("error"))
        return bool(getattr(result, "error", None))
    except Exception:
        return False


def _release_all(slots: list[Slot]) -> None:
    """Release slots in reverse acquisition order. Never raises: an error is
    logged and the remaining slots are still released."""
    for slot in reversed(slots):
        try:
            slot.release()
        except BaseException as exc:   # a done-callback must not stop half-way
            try:
                logger.error("Concurrency: releasing a %s slot failed (%s); continuing",
                             getattr(slot, "pool_name", "?"), type(exc).__name__)
            except Exception:
                pass


def _after_admission() -> None:
    """Called between admission and submit. A test seam (cancellation injected
    here must leak nothing); does nothing in production."""


def _call_timed(record: _JobRecord, fn: Callable, args: tuple, kwargs: dict) -> Any:
    record.run_start = time.monotonic()
    try:
        return fn(*args, **kwargs)
    finally:
        record.run_end = time.monotonic()


def _run_seconds(record: _JobRecord) -> float | None:
    if record.run_start is None:
        return None
    end = record.run_end if record.run_end is not None else time.monotonic()
    return end - record.run_start


def _on_job_done(record: _JobRecord, slots: list[Slot], future) -> None:
    """Executor done-callback: the only release path after submit. Runs on
    the worker thread (or wherever the Future completes). Never raises."""
    try:
        _release_all(slots)
    finally:
        try:
            with _state.lock:
                _state.running.pop(id(record), None)
            with record.lock:
                record.finished = True
                log_now = record.request_gone and not record.logged and not future.cancelled()
                if log_now:
                    record.logged = True
            if log_now:
                end = record.run_end if record.run_end is not None else time.monotonic()
                _log_job(record.name, record.kind,
                         queue_wait_s=record.queue_wait,
                         run_s=_run_seconds(record), total_s=end - record.arrival,
                         outcome="cancelled_while_running", slot=record.slot)
        except Exception:
            pass


def _warn_if_still_running(record: _JobRecord, warn_s: int) -> None:
    try:
        with record.lock:
            if record.finished or record.warned:
                return
            record.warned = True
        logger.warning("Job %s has been running for more than %ds (slot %s); it keeps its slot",
                       _safe_token(record.name), warn_s, record.slot)
    except Exception:
        pass


def _current_task_cancelling() -> bool:
    task = asyncio.current_task()
    cancelling = getattr(task, "cancelling", None)
    return bool(cancelling and cancelling())


async def _admit(job_kind: str, pools: list[_Pool], timeout_s: float) -> tuple[list[Slot], float]:
    """Admission: stopping check, waiting room, then every pool in order under
    one deadline. On any failure or cancellation, every slot taken is released,
    the waiting count is restored, and the exception propagates."""
    started = time.monotonic()
    deadline = started + timeout_s
    room = _state.rooms[job_kind]
    taken: list[Slot] = []
    counted = False
    try:
        if _state.stopping:
            _note_stop_seen()
            raise CapacityBusy(job_kind, REASON_STOPPING, 0.0, job_kind=job_kind, timeout_s=timeout_s)
        if room.count >= room.limit:
            # Waiting room full: admitted only if every slot is free right now.
            for pool in pools:
                if pool.unusable_reason is not None:
                    raise CapacityBusy(pool.name, REASON_LOCK_DIR_UNUSABLE, 0.0,
                                       job_kind=job_kind, timeout_s=timeout_s)
                slot = pool.try_acquire()
                if slot is None:
                    raise CapacityBusy(job_kind, REASON_WAITING_ROOM_FULL,
                                       time.monotonic() - started, job_kind=job_kind,
                                       timeout_s=timeout_s)
                taken.append(slot)
        else:
            room.count += 1
            counted = True
            for pool in pools:
                taken.append(await pool._acquire_by(deadline, started, job_kind=job_kind,
                                                    timeout_s=timeout_s))
        if _state.stopping:
            _note_stop_seen()
            raise CapacityBusy(job_kind, REASON_STOPPING, time.monotonic() - started,
                               job_kind=job_kind, timeout_s=timeout_s)
        return taken, started
    except BaseException:
        _release_all(taken)
        raise
    finally:
        if counted:
            room.count -= 1


def _not_started(job_kind: str) -> CapacityBusy:
    if not _state.not_started_logged:
        _state.not_started_logged = True
        logger.warning("Concurrency module not started: %s job refused as busy", job_kind)
    return CapacityBusy(job_kind, REASON_STOPPING, 0.0, job_kind=job_kind)


async def _run_job(job_kind: str, name: str, fn: Callable, args: tuple, kwargs: dict, *,
                   arrival: float | None, queue_timeout_s: float | None,
                   limiters: list[_Pool],
                   log_fields: Callable[[Any], Mapping[str, Any]] | None = None) -> Any:
    arrival = time.monotonic() if arrival is None else arrival
    s = _state.settings
    if job_kind == "browser":
        global_pool: _Pool | None = BROWSER_SLOTS
        default_timeout = s.browser_queue_timeout if s else None
    else:
        global_pool = API_PERMITS
        default_timeout = s.api_queue_timeout if s else None
    timeout_s = queue_timeout_s if queue_timeout_s is not None else default_timeout

    def busy_line(exc: CapacityBusy) -> None:
        now = time.monotonic()
        _log_job(name, job_kind, queue_wait_s=exc.waited_s, run_s=None, total_s=now - arrival,
                 outcome="timeout" if exc.reason == REASON_TIMEOUT else "busy", slot=None)

    if s is None or global_pool is None or job_kind not in _state.rooms or timeout_s is None:
        exc = _not_started(job_kind)
        busy_line(exc)
        raise exc

    try:
        taken, started = await _admit(job_kind, [*limiters, global_pool], timeout_s)
    except CapacityBusy as exc:
        busy_line(exc)
        raise

    admitted = time.monotonic()
    queue_wait_s = admitted - started
    record = _JobRecord(name, job_kind, taken[-1].index, arrival, queue_wait_s)
    future = None
    try:
        _after_admission()
        executor = BROWSER_EXECUTOR if job_kind == "browser" else API_EXECUTOR
        # Registered before submit, so a job that ends at once is never left in it.
        with _state.lock:
            _state.running[id(record)] = record
        try:
            if executor is None:
                raise RuntimeError("executor not started")
            # In a copy of the request's context: the job's log lines carry the
            # request ID and the request's inputs are masked in them (RR4,
            # app/core/log_privacy.py). A fresh copy per job, so two jobs
            # never share one context object.
            future = executor.submit(contextvars.copy_context().run,
                                     _call_timed, record, fn, args, kwargs)
        except RuntimeError as exc:
            # Shut down or never started: the worker is stopping (guide 2.7).
            raise CapacityBusy(job_kind, REASON_STOPPING, queue_wait_s,
                               job_kind=job_kind, timeout_s=timeout_s) from exc
        # No await between submit and add_done_callback.
        # In its own copy of the request's context too (RR4): the callback may
        # log cancelled_while_running from the worker thread.
        future.add_done_callback(functools.partial(contextvars.copy_context().run,
                                                   _on_job_done, record, taken))
    except BaseException as exc:
        if future is None:
            with _state.lock:
                _state.running.pop(id(record), None)
            _release_all(taken)
        if isinstance(exc, CapacityBusy):
            busy_line(exc)
        raise

    warn_handle = None
    try:
        warn_s = s.job_warn_seconds
        warn_handle = asyncio.get_running_loop().call_later(warn_s, _warn_if_still_running, record, warn_s)
    except Exception:
        pass

    try:
        result = await asyncio.wrap_future(future)
    except asyncio.CancelledError:
        if future.done() and not future.cancelled() and not _current_task_cancelling():
            # The job itself raised a CancelledError-type exception: pass it on as is.
            if warn_handle is not None:
                warn_handle.cancel()
            _log_job(name, job_kind, queue_wait_s=queue_wait_s, run_s=_run_seconds(record),
                     total_s=time.monotonic() - arrival, outcome="error", slot=record.slot)
            raise future.exception()
        # The request went away. A job that had started keeps running and keeps
        # its slot; the done-callback logs cancelled_while_running when it ends.
        with record.lock:
            record.request_gone = True
            log_now = record.finished and not record.logged and record.run_start is not None
            if log_now:
                record.logged = True
        if log_now:
            _log_job(name, job_kind, queue_wait_s=queue_wait_s, run_s=_run_seconds(record),
                     total_s=time.monotonic() - arrival, outcome="cancelled_while_running",
                     slot=record.slot)
        raise
    except BaseException:
        if warn_handle is not None:
            warn_handle.cancel()
        with record.lock:
            record.logged = True
        _log_job(name, job_kind, queue_wait_s=queue_wait_s, run_s=_run_seconds(record),
                 total_s=time.monotonic() - arrival, outcome="error", slot=record.slot)
        if future.done() and not future.cancelled():
            original = future.exception()
            if original is not None:
                raise original     # the job's own exception object, unchanged
        raise
    if warn_handle is not None:
        warn_handle.cancel()
    with record.lock:
        record.logged = True
    _log_job(name, job_kind, queue_wait_s=queue_wait_s, run_s=_run_seconds(record),
             total_s=time.monotonic() - arrival,
             outcome="error" if _result_has_error(result) else "ok", slot=record.slot,
             extra=_extra_fields(log_fields, result))
    return result


async def run_browser_job(name: str, fn: Callable, *args: Any,
                          arrival: float | None = None,
                          queue_timeout_s: float | None = None,
                          extra_pool: FileSlotPool | None = None,
                          local_pool: LocalSlotPool | None = None,
                          log_fields: Callable[[Any], Mapping[str, Any]] | None = None,
                          **kwargs: Any) -> Any:
    """Run ``fn(*args, **kwargs)`` on ``BROWSER_EXECUTOR`` under a global
    browser slot (after ``extra_pool`` and/or ``local_pool`` if given).

    Returns the job's result unchanged and re-raises its exception unchanged.
    Raises ``CapacityBusy`` when not admitted. ``arrival`` is
    ``time.monotonic()`` at request entry (default: now). ``log_fields``, if
    given, maps the job's result to extra ``key=value`` fields for its job
    line (counts and flags only, never request data)."""
    limiters = [p for p in (extra_pool, local_pool) if p is not None]
    return await _run_job("browser", name, fn, args, kwargs, arrival=arrival,
                          queue_timeout_s=queue_timeout_s, limiters=limiters,
                          log_fields=log_fields)


async def run_api_job(name: str, fn: Callable, *args: Any,
                      arrival: float | None = None,
                      queue_timeout_s: float | None = None,
                      provider_pool: FileSlotPool | None = None,
                      **kwargs: Any) -> Any:
    """Run ``fn(*args, **kwargs)`` on ``API_EXECUTOR`` under a per-worker API
    permit (after the provider's global pool if given). Same contract as
    :func:`run_browser_job`."""
    limiters = [provider_pool] if provider_pool is not None else []
    return await _run_job("api", name, fn, args, kwargs, arrival=arrival,
                          queue_timeout_s=queue_timeout_s, limiters=limiters)


@asynccontextmanager
async def browser_slot(name: str, queue_timeout_s: float | None = None):
    """Hold a global browser slot around browser work that runs ON THE EVENT
    LOOP ITSELF. Never wrap an ``await`` that hands work to another thread:
    cancelling the request would free the slot while that thread still runs
    (guide 2.3, 2.9). No current caller."""
    s = _state.settings
    if s is None or BROWSER_SLOTS is None or "browser" not in _state.rooms:
        raise _not_started("browser")
    timeout_s = queue_timeout_s if queue_timeout_s is not None else s.browser_queue_timeout
    taken, _started = await _admit("browser", [BROWSER_SLOTS], timeout_s)
    try:
        yield taken[-1]
    finally:
        _release_all(taken)


# ---------------------------------------------------------------------------
# Stop-signal hook (guide 2.10, H1)
# ---------------------------------------------------------------------------

_HOOK_MARK = "_scraper_stop_hook"


def _hook_signals() -> list[int]:
    sigs = [signal.SIGTERM, signal.SIGINT]
    if hasattr(signal, "SIGBREAK"):
        sigs.append(signal.SIGBREAK)
    return sigs


def _is_uvicorn_handler(handler: Any) -> bool:
    """Uvicorn's handler is the bound method ``Server.handle_exit``."""
    return inspect.ismethod(handler) and getattr(handler, "__name__", None) == "handle_exit"


def _make_stop_wrapper(prev: Callable) -> Callable:
    def _on_stop_signal(signum, frame):
        request_stop()
        return prev(signum, frame)

    setattr(_on_stop_signal, _HOOK_MARK, True)
    _on_stop_signal.__wrapped__ = prev
    return _on_stop_signal


def _install_stop_hook() -> None:
    on_main = threading.current_thread() is threading.main_thread()
    for sig in _hook_signals():
        name = signal.Signals(sig).name
        try:
            prev = signal.getsignal(sig)
        except (ValueError, OSError) as exc:
            logger.warning("stop-signal hook not installed for %s: cannot read the handler (%s)",
                           name, type(exc).__name__)
            continue
        if getattr(prev, _HOOK_MARK, False):
            continue        # already wrapped by an earlier start(): never wrap twice
        if not on_main:
            logger.warning("stop-signal hook not installed for %s: not on the main thread", name)
            continue
        if not _is_uvicorn_handler(prev):
            logger.warning("stop-signal hook not installed for %s: the current handler is not "
                           "Uvicorn's handle_exit", name)
            continue
        wrapper = _make_stop_wrapper(prev)
        try:
            signal.signal(sig, wrapper)
        except (ValueError, OSError) as exc:
            logger.warning("stop-signal hook not installed for %s: %s", name, type(exc).__name__)
            continue
        _state.hooks[sig] = (wrapper, prev)


def _remove_stop_hook() -> None:
    hooks, _state.hooks = _state.hooks, {}
    if threading.current_thread() is not threading.main_thread():
        return
    for sig, (wrapper, prev) in hooks.items():
        try:
            if signal.getsignal(sig) is wrapper:
                signal.signal(sig, prev)
        except (ValueError, OSError):
            pass


# ---------------------------------------------------------------------------
# Generation key and configuration record (guide 2.12, H2)
# ---------------------------------------------------------------------------

RECORD_NAME = "pool_config.json"
RECORD_LOCK_NAME = "pool_config.lock"
PROBE_LOCK_NAME = "lock_probe.lock"
RECORD_LOCK_TIMEOUT_S = 10.0
RECORD_VERSION = 1


class GenerationKeyError(Exception):
    """The generation key cannot be determined."""


def parse_proc_stat_starttime(text: str) -> int:
    """Field 22 (starttime) of ``/proc/<pid>/stat``. Parsed after the LAST ``)``,
    because field 2 (the command name) may contain spaces and parentheses."""
    end = text.rindex(")")
    rest = text[end + 1:].split()
    # rest[0] is field 3 (state), so field 22 is rest[19].
    return int(rest[19])


def _read_text(path: str) -> str:
    with open(path, "r", encoding="ascii", errors="replace") as fh:
        return fh.read()


def linux_generation_key(ppid: int, read_text: Callable[[str], str] = _read_text) -> dict:
    """(master PID, master start time, boot id). Raises ``GenerationKeyError``."""
    try:
        start = parse_proc_stat_starttime(read_text(f"/proc/{ppid}/stat"))
        boot_id = read_text("/proc/sys/kernel/random/boot_id").strip()
    except (OSError, ValueError, IndexError) as exc:
        raise GenerationKeyError(f"cannot read /proc ({type(exc).__name__})") from exc
    if not boot_id:
        raise GenerationKeyError("empty boot_id")
    return {"master_pid": ppid, "master_start": start, "boot_id": boot_id}


def windows_process_creation_time(pid: int) -> int:
    """Creation time of ``pid`` (FILETIME, 100 ns units) via ``GetProcessTimes``."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        raise GenerationKeyError(f"OpenProcess failed (error {ctypes.get_last_error()})")
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            raise GenerationKeyError(f"GetProcessTimes failed (error {ctypes.get_last_error()})")
        created = times[0]
        return (created.dwHighDateTime << 32) | created.dwLowDateTime
    finally:
        kernel32.CloseHandle(handle)


def generation_key(platform: str | None = None, ppid: int | None = None,
                   read_text: Callable[[str], str] = _read_text) -> dict | None:
    """The key of this Uvicorn master run.

    Linux: raises ``GenerationKeyError`` when ``/proc`` cannot be read (the
    caller fails closed). Elsewhere (Windows dev): parent PID and creation
    time, no boot id; returns None (record treated as stale) if unreadable.
    """
    platform = sys.platform if platform is None else platform
    ppid = os.getppid() if ppid is None else ppid
    if platform.startswith("linux"):
        return linux_generation_key(ppid, read_text)
    try:
        if platform == "win32":
            return {"master_pid": ppid, "master_start": windows_process_creation_time(ppid),
                    "boot_id": None}
        raise GenerationKeyError(f"unsupported platform {platform}")
    except (GenerationKeyError, OSError, AttributeError) as exc:
        logger.warning("Concurrency: generation key unavailable (%s); the configuration "
                       "record will be treated as stale", exc)
        return None


# ---------------------------------------------------------------------------
# Owner records for /idu/start result files (guide 2.11, M6)
# ---------------------------------------------------------------------------

_OWN_START: list = []      # cached start time of this process ([] = not read yet)


def _process_start(pid: int, platform: str, read_text: Callable[[str], str]) -> int | None:
    """Start time of ``pid`` (Linux ``/proc/<pid>/stat`` field 22), else None."""
    if not platform.startswith("linux"):
        return None
    return parse_proc_stat_starttime(read_text(f"/proc/{pid}/stat"))


def owner_record() -> dict:
    """``{"generation", "pid", "pid_start"}`` for the current worker: stored in
    every ``/idu/start`` result write so a later cleanup can tell whether the
    writing worker is still alive. No request data."""
    if not _OWN_START:
        try:
            _OWN_START.append(_process_start(os.getpid(), sys.platform, _read_text))
        except (OSError, ValueError, IndexError):
            _OWN_START.append(None)
    return {"generation": _state.generation, "pid": os.getpid(), "pid_start": _OWN_START[0]}


def owner_alive(owner: Any, platform: str | None = None,
                read_text: Callable[[str], str] = _read_text) -> bool | None:
    """Is the worker that wrote ``owner`` (an ``owner_record()``) still alive?

    False when provably gone: another master run (generation key), or on Linux
    its PID no longer exists or now has a different start time. True when it
    is alive. None when it cannot be told (no record, or no ``/proc``, e.g.
    Windows dev): the caller then falls back to the file's age.
    """
    platform = sys.platform if platform is None else platform
    if not isinstance(owner, dict):
        return None
    generation = owner.get("generation")
    if generation is not None and _state.generation is not None and generation != _state.generation:
        return False
    if not platform.startswith("linux"):
        return None
    pid, start = owner.get("pid"), owner.get("pid_start")
    if type(pid) is not int or type(start) is not int:
        return None
    try:
        now_start = _process_start(pid, platform, read_text)
    except FileNotFoundError:
        try:
            read_text("/proc/self/stat")        # is /proc readable at all?
        except OSError:
            return None
        return False                            # the PID no longer exists
    except (OSError, ValueError, IndexError):
        return None
    return now_start == start


def _record_for(s: Settings, key: dict | None) -> dict:
    return {
        "version": RECORD_VERSION,
        "generation": key,
        "lock_dir": str(s.lock_dir),
        "pools": {pool: getattr(s, field) for _attr, pool, field in CROSS_PROCESS_POOLS},
        "per_worker": {field: getattr(s, field) for field in PER_WORKER_RECORD_FIELDS},
    }


async def _take_record_lock(lock_dir: Path, timeout_s: float) -> int | None:
    """Non-blocking attempts with asyncio sleeps (never blocks the loop)."""
    deadline = time.monotonic() + timeout_s
    path = lock_dir / RECORD_LOCK_NAME
    while True:
        fd = locks.try_lock_path(path)
        if fd is not None:
            return fd
        if time.monotonic() >= deadline:
            return None
        await asyncio.sleep(0.05 + random.uniform(0, 0.05))


def _read_record(path: Path) -> dict | None:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


async def _check_configuration_record(s: Settings, pools: dict[str, FileSlotPool],
                                      key: dict | None) -> None:
    lock_dir = s.lock_dir
    try:
        fd = await _take_record_lock(lock_dir, RECORD_LOCK_TIMEOUT_S)
    except OSError as exc:
        _fail_all(pools, f"configuration record lock unusable ({type(exc).__name__}: errno {exc.errno})")
        return
    if fd is None:
        _fail_all(pools, f"configuration record lock not acquired within {RECORD_LOCK_TIMEOUT_S:g}s")
        return
    try:
        mine = _record_for(s, key)
        path = lock_dir / RECORD_NAME
        record = _read_record(path)
        stale = (
            key is None
            or record is None
            or "generation" not in record
            or record.get("generation") != key
            or not isinstance(record.get("pools"), dict)
        )
        if stale:
            try:
                atomic_write_json(path, mine, indent=2, sort_keys=True)
            except (OSError, TypeError, ValueError) as exc:
                _fail_all(pools, f"configuration record not writable ({type(exc).__name__})")
            return
        theirs = record["pools"]
        for _attr, pool_name, field in CROSS_PROCESS_POOLS:
            mine_value = getattr(s, field)
            their_value = theirs.get(pool_name)
            if their_value != mine_value:
                logger.error("Configuration mismatch for pool %s: this worker has %s, the "
                             "configuration record has %s. Restart with consistent settings.",
                             pool_name, mine_value, their_value)
                pools[pool_name].mark_unusable(
                    f"capacity {mine_value} differs from the configuration record ({their_value})")
        their_worker = record.get("per_worker") if isinstance(record.get("per_worker"), dict) else {}
        for field in PER_WORKER_RECORD_FIELDS:
            if their_worker.get(field) != getattr(s, field):
                logger.warning("Per-worker setting %s differs between workers (%s here, %s in the "
                               "configuration record)", field, getattr(s, field), their_worker.get(field))
    finally:
        try:
            locks.unlock_and_close(fd)
        except OSError:
            pass


def _fail_all(pools: dict[str, FileSlotPool], reason: str) -> None:
    for pool in pools.values():
        pool.mark_unusable(reason)


def _prepare_lock_dir(s: Settings, pools: dict[str, FileSlotPool]) -> bool:
    """Create the directory, every pool's lock files and the stripe files, and
    probe one lock. Returns False when the directory itself is unusable."""
    lock_dir = s.lock_dir
    try:
        lock_dir.mkdir(parents=True, exist_ok=True)
        probe = locks.open_lock_file(lock_dir / PROBE_LOCK_NAME)
        try:
            # Held by another worker's probe also proves locking works.
            if locks.try_lock(probe):
                locks.unlock(probe)
        finally:
            os.close(probe)
    except OSError as exc:
        _fail_all(pools, f"lock directory unusable ({type(exc).__name__}: errno {exc.errno})")
        return False
    for pool in pools.values():
        try:
            for path in pool.lock_paths():
                locks.create_lock_file(path)
        except OSError as exc:
            pool.mark_unusable(f"lock files unusable ({type(exc).__name__}: errno {exc.errno})")
    try:
        locks.create_stripe_files(lock_dir)
    except OSError as exc:
        logger.warning("Concurrency: striped lock files not created (errno %s)", exc.errno)
    return True


# ---------------------------------------------------------------------------
# Stats (guide Stage 4 step 4)
# ---------------------------------------------------------------------------

def _all_pools() -> list[_Pool]:
    names = ("BROWSER_SLOTS", "LR_PORTAL_SLOTS", "IDU_BROWSER_SLOTS", "PARKERS_SLOTS", "MOUSEPRICE_SLOTS",
             "IDU_API_SLOTS", "PROPERTYDATA_SLOTS", "LR_BG_SLOTS", "API_PERMITS",
             "IDU_BROWSER_LOCAL_SLOTS")
    module = sys.modules[__name__]
    return [p for p in (getattr(module, n) for n in names) if p is not None]


def running_jobs() -> int:
    with _state.lock:
        return len(_state.running)


def stats() -> dict:
    """Running and waiting counts per pool and job kind (no request data)."""
    with _state.lock:
        running = list(_state.running.values())
    jobs = {}
    for kind in ("browser", "api"):
        room = _state.rooms.get(kind)
        jobs[kind] = {
            "running": sum(1 for r in running if r.kind == kind),
            "waiting": room.count if room else 0,
            "max_waiting": room.limit if room else 0,
        }
    pools = {
        p.name: {"capacity": p.capacity, "held": p.held, "waiting": p.waiting, "usable": p.usable}
        for p in _all_pools()
    }
    return {"started": _state.settings is not None, "stopping": _state.stopping,
            "jobs": jobs, "pools": pools}


def count_chromium_processes(proc_root: str = "/proc", platform: str | None = None) -> int | None:
    """Chromium processes in the container, from ``/proc/*/comm`` (Linux only)."""
    platform = sys.platform if platform is None else platform
    if not platform.startswith("linux"):
        return None
    count = 0
    try:
        entries = os.listdir(proc_root)
    except OSError:
        return None
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            with open(os.path.join(proc_root, entry, "comm"), "r", encoding="ascii",
                      errors="replace") as fh:
                comm = fh.read().strip()
        except OSError:
            continue
        if comm.startswith(("chrome", "chromium")) or comm == "headless_shell":
            count += 1
    return count


def stats_line() -> str:
    data = stats()
    parts = ["concurrency stats", f"stopping={int(data['stopping'])}"]
    for kind, counts in data["jobs"].items():
        parts.append(f"{kind}_running={counts['running']}")
        parts.append(f"{kind}_waiting={counts['waiting']}")
    for name, counts in data["pools"].items():
        state = "" if counts["usable"] else ",refusing"
        parts.append(f"pool_{name}={counts['held']}/{counts['capacity']}"
                     f",waiting={counts['waiting']}{state}")
    chromium = count_chromium_processes()
    if chromium is not None:
        parts.append(f"chromium={chromium}")
    return " ".join(parts)


async def _stats_loop(interval_s: float) -> None:
    while True:
        await asyncio.sleep(interval_s)
        try:
            if _state.stopping:
                _note_stop_seen()
            logger.info(stats_line())
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Lifecycle (guide 2.10)
# ---------------------------------------------------------------------------

def _shutdown_executors() -> None:
    for executor in (BROWSER_EXECUTOR, API_EXECUTOR, FILE_EXECUTOR):
        if executor is not None:
            executor.shutdown(wait=False, cancel_futures=True)


async def start(*, environ: Mapping[str, str] | None = None,
                overrides: Mapping[str, Any] | None = None) -> None:
    """Lifespan startup: stop-signal hook, settings, executors, lock directory
    and lock files, configuration record, stats task.

    ``environ`` replaces ``os.environ`` and ``overrides`` (env-var name ->
    value, including ``SCRAPER_LOCK_DIR``) are applied on top: for tests.
    Never raises because of configuration or the lock directory: affected
    pools refuse work instead.
    """
    global BROWSER_SLOTS, LR_PORTAL_SLOTS, IDU_BROWSER_SLOTS, PARKERS_SLOTS, MOUSEPRICE_SLOTS
    global IDU_API_SLOTS, PROPERTYDATA_SLOTS, LR_BG_SLOTS, API_PERMITS, IDU_BROWSER_LOCAL_SLOTS
    global BROWSER_EXECUTOR, API_EXECUTOR, FILE_EXECUTOR

    _install_stop_hook()

    env: dict[str, str] = dict(os.environ if environ is None else environ)
    for key, value in (overrides or {}).items():
        env[key] = str(value)
    s = load_settings(env)

    # A repeated start() (tests) replaces the previous state.
    old_task, _state.stats_task = _state.stats_task, None
    if old_task is not None:
        try:
            old_task.cancel()
        except RuntimeError:        # its loop is already closed
            pass
    _shutdown_executors()
    _state.stopping = False
    _state.stop_logged = False
    _state.not_started_logged = False

    pools = {
        "browser": FileSlotPool("browser", s.browser_max_global, s.lock_dir),
        "lr_portal": FileSlotPool("lr_portal", s.lr_portal_max_global, s.lock_dir),
        "idu_browser": FileSlotPool("idu_browser", s.idu_browser_max_global, s.lock_dir),
        "parkers": FileSlotPool("parkers", s.parkers_max_global, s.lock_dir),
        "mouseprice": FileSlotPool("mouseprice", s.mouseprice_max_global, s.lock_dir),
        "idu_api": FileSlotPool("idu_api", s.idu_api_max_global, s.lock_dir),
        "propertydata": FileSlotPool("propertydata", s.propertydata_max_global, s.lock_dir),
        "lr_bg": FileSlotPool("lr_bg", s.lr_bg_max_global, s.lock_dir),
    }
    BROWSER_SLOTS = pools["browser"]
    LR_PORTAL_SLOTS = pools["lr_portal"]
    IDU_BROWSER_SLOTS = pools["idu_browser"]
    PARKERS_SLOTS = pools["parkers"]
    MOUSEPRICE_SLOTS = pools["mouseprice"]
    IDU_API_SLOTS = pools["idu_api"]
    PROPERTYDATA_SLOTS = pools["propertydata"]
    LR_BG_SLOTS = pools["lr_bg"]
    API_PERMITS = LocalSlotPool("api", s.api_max_per_worker)
    IDU_BROWSER_LOCAL_SLOTS = LocalSlotPool("idu_browser_local", s.idu_browser_max_per_worker)

    _state.rooms = {
        "browser": _WaitingRoom("browser", s.browser_max_waiting_per_worker),
        "api": _WaitingRoom("api", s.api_max_waiting_per_worker),
    }
    BROWSER_EXECUTOR = ThreadPoolExecutor(max_workers=s.browser_max_global, thread_name_prefix="browser")
    API_EXECUTOR = ThreadPoolExecutor(max_workers=s.api_max_per_worker, thread_name_prefix="api")
    FILE_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="files")
    _state.settings = s
    _state.generation = None

    if _prepare_lock_dir(s, pools):
        try:
            key = generation_key()
        except GenerationKeyError as exc:
            _fail_all(pools, f"generation key unavailable on Linux: {exc}")
        else:
            _state.generation = key
            await _check_configuration_record(s, pools, key)

    if s.stats_log_seconds > 0:
        _state.stats_task = asyncio.get_running_loop().create_task(_stats_loop(s.stats_log_seconds))
    logger.info("Concurrency started: browser slots %d, API permits %d per worker, lock dir %s",
                s.browser_max_global, s.api_max_per_worker, s.lock_dir)


async def shutdown(grace_s: float,
                   before_executors: Callable[[], Awaitable[None]] | None = None) -> None:
    """Lifespan shutdown: refuse new work, wait up to ``grace_s`` for running
    jobs, run ``before_executors`` (step 3 of guide 2.10: the ``/idu/start``
    sessions still pending), shut the executors down without waiting, stop the
    stats task and restore the signal handlers. Running threads cannot be
    stopped; their slots are released when they end or when the process exits.
    An exception from ``before_executors`` is logged, never raised."""
    request_stop()
    _note_stop_seen()
    deadline = time.monotonic() + max(0.0, grace_s)
    next_log = 0.0
    while running_jobs() and time.monotonic() < deadline:
        now = time.monotonic()
        if now >= next_log:
            logger.info("Shutdown: waiting for %d running job(s)", running_jobs())
            next_log = now + 1.0
        await asyncio.sleep(min(0.1, max(0.0, deadline - now)))
    still = running_jobs()
    if still:
        logger.warning("Shutdown: %d job(s) still running after %gs; not waiting longer", still, grace_s)
    if before_executors is not None:
        try:
            await before_executors()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Shutdown: the pending-session step failed")
    _shutdown_executors()
    task, _state.stats_task = _state.stats_task, None
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            if _current_task_cancelling():
                raise
        except Exception:
            pass
    _remove_stop_hook()
