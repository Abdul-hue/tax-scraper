"""What is checked before an IDU browser search opens a browser.

A search with no postcode, or a date that does not exist, can only fail: on
2026-12-28 one with no postcode took 134 s (TraceSmart lists no address, so
none is selected and Search does nothing) and one with gender "M" took 198 s
(the form has no such option). Only what can never work is refused here. An
empty date of birth or gender is left to TraceSmart, as before.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Optional

from .models import IDUConfig

_POSTCODE = re.compile(r"[A-Z]{1,2}[0-9][0-9A-Z]?\s*[0-9][A-Z]{2}", re.IGNORECASE)
_GENDERS = {"m": "Male", "male": "Male", "f": "Female", "female": "Female"}


class InvalidSearchError(Exception):
    """The search cannot work as given; the same data fails the same way."""


def normal_gender(gender: Optional[str]) -> str:
    """"m" / "MALE" -> "Male", as the form writes it. Anything else is only trimmed."""
    text = (gender or "").strip()
    return _GENDERS.get(text.lower(), text)


def problem(config: IDUConfig) -> Optional[str]:
    """Why this search can never work, or None. Never repeats the details given."""
    for name in ("forename", "surname"):
        if not (getattr(config, name) or "").strip():
            return f"IDU search not started: {name} is required"
    postcode = (config.postcode or "").strip()
    if not postcode:
        return "IDU search not started: postcode is required"
    if not _POSTCODE.fullmatch(postcode):
        return "IDU search not started: the postcode is not a full UK postcode"
    parts = [(p or "").strip() for p in (config.dd, config.mm, config.yyyy)]
    if any(parts):
        try:
            born = date(int(parts[2]), int(parts[1]), int(parts[0]))
        except ValueError:
            return "IDU search not started: the date of birth is not a real date (dd, mm, yyyy)"
        if not date(1900, 1, 1) <= born <= date.today():
            return "IDU search not started: the date of birth is out of range"
    return None
