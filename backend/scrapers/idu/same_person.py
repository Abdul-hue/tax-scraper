"""Is this report about the person who was searched for?

ONLY LOGS for now (``IDU_PERSON_CHECK``, default 1; 0 = off): we do not yet know
how TraceSmart writes the name and date of birth on every report, and a wrong
"no" must not lose a good, paid result. The line holds yes/no only, never the
name, date or search number (RR4).
"""
from __future__ import annotations

import io
import logging
import re
import unicodedata
from datetime import date
from typing import Optional

from ..common.env_settings import IntSetting, env_int

logger = logging.getLogger(__name__)

CHECK = IntSetting("IDU_PERSON_CHECK", default=1, minimum=0, maximum=1)


def _plain(text) -> str:
    """Lower case, no accents, single spaces instead of punctuation."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower().replace("'", "").replace("\u2019", "")
    return " ".join(re.findall(r"[a-z0-9]+", text))


def _has(text: str, words) -> bool:
    return f" {_plain(words)} " in f" {text} "


def _dob_on_page(text: str, config) -> Optional[bool]:
    try:
        d = date(int(config.yyyy), int(config.mm), int(config.dd))
    except (TypeError, ValueError):
        return None
    month = d.strftime("%B")
    ways = [f"{d.day:02d} {d.month:02d} {d.year}", f"{d.day} {d.month} {d.year}",
            f"{d.year} {d.month:02d} {d.day:02d}"]
    for day in (f"{d.day}", f"{d.day:02d}"):
        ways += [f"{day} {month} {d.year}", f"{day} {month[:3]} {d.year}"]
    return any(_has(text, w) for w in ways)


def _pdf_number(pdf: Optional[bytes], search_id: str) -> Optional[bool]:
    """Does the PDF's own title carry this search's number? None: cannot tell."""
    if not pdf or not search_id:
        return None
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(pdf)) as doc:
            title = str((doc.metadata or {}).get("Title") or "")
    except Exception:
        return None
    return search_id in re.findall(r"\d+", title) if re.search(r"\d", title) else None


def _word(value: Optional[bool]) -> str:
    return "unknown" if value is None else "yes" if value else "NO"


def check(soup, config, search_id: str = "", pdf: Optional[bytes] = None) -> None:
    """Log one line. Never raises and never changes the result."""
    try:
        if env_int(CHECK) != 1:
            return
        text = _plain(" ".join(
            s for s in soup.find_all(string=True) if s.parent.name not in ("script", "style")))
        name = _has(text, config.forename) and _has(text, config.surname)
        dob, number = _dob_on_page(text, config), _pdf_number(pdf, search_id)
        level = logging.WARNING if not name or dob is False or number is False else logging.INFO
        logger.log(level, "IDU person check: name on page=%s, date of birth on page=%s, "
                   "PDF has this search's number=%s", _word(name), _word(dob), _word(number))
    except Exception as exc:
        logger.warning("IDU person check not done (%s)", type(exc).__name__)
