"""The ``SCRAPER_DEBUG_ARTIFACTS`` switch (Phase 5, 16e and 16g; Q19b).

Diagnostic-only output: files and screenshots that are never returned to a
caller and only help someone investigate a failed parse:

- ``debug/eiir_last.html`` and ``debug/counciltax_last.html`` (overwritten on
  every run);
- the LR portal's progress screenshots on the normal path (initial page, after
  the human-like pause, before and after the sign-in click), which are uploaded
  to S3 and only logged.

**Default on: today's behaviour.** Only an explicit off value (``0``, ``false``,
``no``, ``off``, any case) turns it off; anything else, including an unset or
mistyped value, keeps it on. Evidence screenshots, error-path screenshots and
every result are unaffected either way. No existing file is deleted.

Read on every call (one environment lookup), so a change in the environment
applies to the next job.
"""
from __future__ import annotations

import os

ENV_NAME = "SCRAPER_DEBUG_ARTIFACTS"
_OFF = {"0", "false", "no", "off"}


def debug_artifacts_enabled() -> bool:
    return os.getenv(ENV_NAME, "true").strip().lower() not in _OFF
