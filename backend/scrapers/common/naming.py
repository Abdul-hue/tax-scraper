"""Unique evidence file names (Stage 2 of the performance guide).

Evidence files (screenshots, PDFs, saved HTML) used to be named with a
second-resolution timestamp only, e.g. ``eiir_20261223_101500.png``. Two jobs of
the same kind finishing in the same second then wrote the SAME name, so the
second upload replaced the first in S3 (or on disk), and one case's evidence
link showed another case's page.

These helpers keep the existing name exactly as it was -- same prefix, same
``YYYYmmdd_HHMMSS`` timestamp in the same clock, same extension -- and only add
8 random hex characters after the timestamp:

    eiir_20261223_101500.png  ->  eiir_20261223_101500_3fa9c2d1.png

* :func:`evidence_name` builds ``{prefix}_{timestamp}_{random}{ext}``.
* :func:`unique_stamp` returns just ``{timestamp}_{random}``, for names where
  the timestamp sits in the middle (``BG_{title}_{kind}_{stamp}_1.pdf``) or for
  several files of ONE job that must share it (call it once per job).

``utc=True`` uses UTC, as the sites that used ``datetime.now(timezone.utc)``
did; the default is local time, as ``time.strftime`` / ``datetime.now()`` did.

Safe to call from any number of threads at once: there is no shared state, and
``uuid.uuid4`` reads the OS random source.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

#: The timestamp format every evidence name already used.
TIMESTAMP_FORMAT = "%Y%m%d_%H%M%S"

#: Random hex characters added after the timestamp.
SUFFIX_LENGTH = 8


def _now(utc: bool) -> datetime:
    return datetime.now(timezone.utc) if utc else datetime.now()


def unique_stamp(utc: bool = False) -> str:
    """``YYYYmmdd_HHMMSS_xxxxxxxx``: the timestamp the name used before, then
    8 random lowercase hex characters. Call it ONCE per job when several files
    of that job must share it."""
    return f"{_now(utc).strftime(TIMESTAMP_FORMAT)}_{uuid.uuid4().hex[:SUFFIX_LENGTH]}"


def evidence_name(prefix: str, ext: str, utc: bool = False) -> str:
    """``{prefix}_{YYYYmmdd_HHMMSS}_{xxxxxxxx}{ext}``, e.g.
    ``evidence_name("eiir", ".png")`` -> ``eiir_20261223_101500_3fa9c2d1.png``.
    `prefix` and `ext` are used exactly as given (`ext` includes its dot)."""
    return f"{prefix}_{unique_stamp(utc)}{ext}"
