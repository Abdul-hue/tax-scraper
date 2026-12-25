"""Whole-number settings from the environment, validated in one place (RR6).

Used by the IDU login-safety and session-keeper settings, which used to be read
with a bare ``int(os.getenv(...))`` at import: a typo (``90s``) then stopped
``scrapers.idu`` importing, so every IDU browser route failed until the value
was corrected, while a ``0`` or a negative number was taken as given and
switched the guard off.

Rules (the Q24 rule, as ``app/core/concurrency.py`` applies it to its own
settings):

* unset, or empty / only spaces -> the default, silently;
* a whole number (spaces around it and a leading ``+`` allowed) within
  ``minimum..maximum`` -> that number;
* anything else -- not a whole number (``90s``, ``1.5``, ``ninety``) or
  outside the range -> the default, and ONE ERROR line naming the variable,
  the problem, the valid range and the default used.

The rejected value itself is never logged or put in an exception: a mistyped
line in ``.env`` can hold anything (a pasted password included). Nothing here
raises, so an invalid value can never stop a module importing.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Mapping

logger = logging.getLogger(__name__)

_WHOLE = re.compile(r"[+-]?\d+")


@dataclass(frozen=True)
class IntSetting:
    env: str
    default: int
    minimum: int
    maximum: int
    unit: str = ""

    def __post_init__(self):
        if not (self.minimum <= self.default <= self.maximum):
            raise ValueError(f"{self.env}: default outside its own range")


def parse_int_setting(spec: IntSetting, raw: str | None) -> tuple[int, str | None]:
    """(value, problem). ``problem`` is None for a valid or unset value."""
    if raw is None or raw.strip() == "":
        return spec.default, None
    text = raw.strip()
    if not _WHOLE.fullmatch(text):
        return spec.default, "not a whole number"
    value = int(text)
    if value < spec.minimum:
        return spec.default, "below the minimum"
    if value > spec.maximum:
        return spec.default, "above the maximum"
    return value, None


def env_int(spec: IntSetting, environ: Mapping[str, str] | None = None,
            log: logging.Logger | None = None) -> int:
    """The setting's value from ``environ`` (default ``os.environ``); see the
    module docstring for the rules. Never raises."""
    env = os.environ if environ is None else environ
    try:
        raw = env.get(spec.env)
    except Exception:
        raw = None
    value, problem = parse_int_setting(spec, raw)
    if problem is not None:
        unit = f" {spec.unit}" if spec.unit else ""
        try:
            (log or logger).error(
                "Configuration error: %s is invalid (%s; valid range %d..%d%s); "
                "using the default %d%s",
                spec.env, problem, spec.minimum, spec.maximum, unit, spec.default, unit,
            )
        except Exception:
            pass
    return value
