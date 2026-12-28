"""Good Mouseprice answers, kept on disk for a few days.

Mouseprice makes the browser solve a proof-of-work check, so one search keeps
about two CPUs busy for up to a minute or more. The figures are area averages
that change slowly, so a repeat of the same postcode is answered from here.

Only a complete answer is kept: figures read AND an evidence screenshot. An
error, a "no results" page or a missing screenshot is always tried again.

``MOUSEPRICE_CACHE_DAYS`` (default 7, 0..60; 0 = off). Files live under
``output/``, a volume in the container, so they survive a deploy. The file name
is a hash and nothing here logs the postcode (RR4).
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from .common.atomic import atomic_write_json
from .common.env_settings import IntSetting, env_int

logger = logging.getLogger(__name__)

CACHE_DIR = Path(__file__).resolve().parents[1] / "output" / "mouseprice" / "cache"
CACHE_DAYS = IntSetting("MOUSEPRICE_CACHE_DAYS", default=7, minimum=0, maximum=60, unit="days")


def _path(postcode: str) -> Path:
    # "LN6 9XY" and "LN69XY" give the same Mouseprice page.
    key = "".join(postcode.split()).upper()
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
    return CACHE_DIR / f"{digest}.json"


def _is_complete(result: Any) -> bool:
    return (isinstance(result, dict)
            and result.get("parse_success") is True
            and not result.get("error")
            and not result.get("no_results")
            and result.get("average_price") not in (None, "", "N/A")
            and bool(result.get("screenshot_url")))


def read(postcode: str) -> Optional[Dict[str, Any]]:
    """The saved answer with ``cached: true`` and ``retrieved_at``, or None.
    Never raises: an unreadable file is the same as no file."""
    days = env_int(CACHE_DAYS)
    if days <= 0:
        return None
    try:
        saved = json.loads(_path(postcode).read_text(encoding="utf-8"))
        saved_at, result = float(saved["saved_at"]), saved["result"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not 0 <= time.time() - saved_at <= days * 86400 or not _is_complete(result):
        return None
    logger.info("Mouseprice: answered from a saved result")
    return {**result, "postcode": postcode, "cached": True,
            "retrieved_at": datetime.fromtimestamp(saved_at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def write(postcode: str, result: Any) -> None:
    """Keep a complete answer. Never raises: the search itself worked."""
    if env_int(CACHE_DAYS) <= 0 or not _is_complete(result):
        return
    try:
        path = _path(postcode)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(path, {"saved_at": time.time(), "result": result})
    except (OSError, TypeError, ValueError) as exc:
        logger.warning("Mouseprice: result not saved (%s)", type(exc).__name__)
