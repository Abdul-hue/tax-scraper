"""Shadow measurement for a possible result cache (guide 5h, Q29; batch 4).

It answers, from production job lines, the three questions the Stage 18 gate
(guide Phase 6) needs before any real cache can be considered:

1. **How often would a cache hit?** ``cache_shadow=hit|miss``.
2. **Would a hit have returned the right answer?** On a hit,
   ``cache_shadow_same=true|false`` says whether the fresh result's data equal
   the data first seen for that key (volatile fields such as ``scraped_at`` and
   ``screenshot_url`` excluded). ``false`` means a cache would have served a
   stale or different answer.
3. **What would it cost?** ``cache_shadow_age_s`` (seconds since the key was
   first seen, on hits) lets any TTL up to the window be evaluated offline, and
   ``cache_shadow_bytes`` (the size of the data a cache would hold) gives its
   memory per entry.

**It changes nothing a caller sees.** No result is stored or returned: only a
16-byte keyed hash of the key and one of the result's data, with a time stamp,
in a bounded in-memory map. The fields are added to the job line only through
``run_browser_job(log_fields=...)``, which never raises and adds nothing on a
failure. No key, hash or input value is ever logged.

**Off by default.** ``SCRAPER_CACHE_SHADOW`` must be ``1``, ``true``, ``yes`` or
``on`` to enable it; anything else (unset included) keeps it off, and the job
lines are then byte-identical to before. Read on every request, like
``SCRAPER_DEBUG_ARTIFACTS``.

**Privacy.** Only the R1 candidates use it: council tax and the Rightmove
address list, both keyed by postcode (postcode-level public data, §C.8 R1).
The hashes are HMAC-SHA256 under a random key made per process and never
written anywhere, so they cannot be reversed by trying every postcode, and they
mean nothing in another process or after a restart.

**Bounds.** At most ``MAX_ENTRIES`` keys per worker (oldest dropped first), each
kept for ``SCRAPER_CACHE_SHADOW_WINDOW_SECONDS`` (default 86400; 60 to 604800;
an invalid value logs one ERROR and uses the default, the Q24 rule). Measured
cost: see the guide's batch 4 record. Per worker (×2 workers, R7): a repeat
that lands on the other worker counts as a miss, so the hit rate is a lower
bound.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Mapping

logger = logging.getLogger(__name__)

ENV_ENABLED = "SCRAPER_CACHE_SHADOW"
ENV_WINDOW = "SCRAPER_CACHE_SHADOW_WINDOW_SECONDS"
DEFAULT_WINDOW_S = 86400
MIN_WINDOW_S = 60
MAX_WINDOW_S = 7 * 86400
MAX_ENTRIES = 10_000
DIGEST_BYTES = 16
_ON = {"1", "true", "yes", "on"}

#: Result fields that differ on every run and are not part of the answer.
VOLATILE_FIELDS = frozenset({"scraped_at", "screenshot_url", "error"})


def shadow_enabled() -> bool:
    return os.getenv("SCRAPER_CACHE_SHADOW", "").strip().lower() in _ON   # == ENV_ENABLED


_window_warned: set[str] = set()


def window_seconds() -> int:
    raw = os.getenv("SCRAPER_CACHE_SHADOW_WINDOW_SECONDS")   # == ENV_WINDOW
    if raw is None or raw.strip() == "":
        return DEFAULT_WINDOW_S
    try:
        value = int(raw.strip())
    except ValueError:
        value = None
    if value is None or not MIN_WINDOW_S <= value <= MAX_WINDOW_S:
        if raw not in _window_warned:
            _window_warned.add(raw)
            logger.error("%s is not an integer from %d to %d; using %d",
                         ENV_WINDOW, MIN_WINDOW_S, MAX_WINDOW_S, DEFAULT_WINDOW_S)
        return DEFAULT_WINDOW_S
    return value


def canonical_bytes(data: Any) -> bytes:
    """A stable serialisation: equal data give equal bytes."""
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      default=str).encode("utf-8")


class ShadowCache:
    """Keyed hashes and time stamps only; thread-safe; never raises from observe()."""

    def __init__(self, *, max_entries: int = MAX_ENTRIES,
                 clock: Callable[[], float] = time.monotonic,
                 secret: bytes | None = None) -> None:
        self.max_entries = int(max_entries)
        self._clock = clock
        self._secret = secret if secret is not None else secrets.token_bytes(32)
        self._lock = threading.Lock()
        # digest(namespace, key) -> (first_seen, digest(data)); insertion order = first_seen order
        self._entries: "OrderedDict[bytes, tuple[float, bytes]]" = OrderedDict()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def _digest(self, payload: bytes) -> bytes:
        return hmac.new(self._secret, payload, hashlib.sha256).digest()[:DIGEST_BYTES]

    def observe(self, namespace: str, key: str, data: Any, window_s: float) -> dict[str, Any]:
        """Record one successful result and return its job-line fields."""
        body = canonical_bytes(data)
        key_digest = self._digest(namespace.encode("utf-8") + b"\x00" + key.encode("utf-8"))
        data_digest = self._digest(body)
        now = self._clock()
        with self._lock:
            # Drop expired entries from the oldest end (first_seen is monotonic in order).
            while self._entries:
                oldest_key, (first_seen, _) = next(iter(self._entries.items()))
                if now - first_seen < window_s:
                    break
                del self._entries[oldest_key]
            found = self._entries.get(key_digest)
            if found is not None:
                first_seen, seen_digest = found
                return {"cache_shadow": "hit",
                        "cache_shadow_same": hmac.compare_digest(seen_digest, data_digest),
                        "cache_shadow_age_s": int(now - first_seen),
                        "cache_shadow_bytes": len(body)}
            self._entries[key_digest] = (now, data_digest)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)
        return {"cache_shadow": "miss", "cache_shadow_bytes": len(body)}


_SHADOW = ShadowCache()


def normalise_postcode(postcode: str) -> str:
    """Upper case, every space removed: "ls27 8rr" and "LS278RR" are one key."""
    return "".join(str(postcode or "").split()).upper()


def _as_mapping(result: Any) -> Mapping[str, Any] | None:
    if isinstance(result, Mapping):
        return result
    to_dict = getattr(result, "to_dict", None)
    if callable(to_dict):
        value = to_dict()
        return value if isinstance(value, Mapping) else None
    return None


def counciltax_data(result: Any) -> Any:
    """The answer part of a council tax result; None if it carries an error."""
    data = _as_mapping(result)
    if data is None or data.get("error"):
        return None
    return {k: v for k, v in data.items() if k not in VOLATILE_FIELDS}


def address_list_data(result: Any) -> Any:
    """The Rightmove address list (a list of dicts); None if not a list."""
    return list(result) if isinstance(result, list) else None


def log_fields_for(namespace: str, key: str,
                   extract: Callable[[Any], Any]) -> Callable[[Any], dict[str, Any]] | None:
    """The ``log_fields`` callable for one request, or None when the shadow is
    off (the job line is then exactly as before). The key must be postcode-level
    public data (R1); it is normalised, hashed and never logged."""
    if not shadow_enabled():
        return None
    norm_key = normalise_postcode(key)
    if not norm_key:
        return None
    window = window_seconds()

    def _fields(result: Any) -> dict[str, Any]:
        data = extract(result)
        if data is None:          # an error result: nothing recorded, nothing added
            return {}
        return _SHADOW.observe(namespace, norm_key, data, window)

    return _fields
