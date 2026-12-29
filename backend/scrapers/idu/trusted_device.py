"""IDU's "Trust this device (30 days)" (IDU_TRUST_DEVICE, off by default).

When it is on, a login that needs a one-time code ticks that box, and IDU then
asks this device for no code until the trust ends. IDU keeps the trust in the
browser's cookies. They are saved here, apart from the session file, because an
expired session file is deleted before the new login: a login that then failed
would lose the trust with it.

⚠️ Whoever has this file AND the IDU password can sign in without a code. It
sits next to the session file (output/sessions, not served) and is never logged.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path

from ..common.atomic import atomic_write_json

logger = logging.getLogger(__name__)

FILE_NAME = "idu_trusted_device.json"
_LABEL = re.compile(r"trust this device", re.IGNORECASE)
#: Only cookies that outlive a session can carry a 30-day trust.
_MIN_LIFE_S = 24 * 3600


def enabled() -> bool:
    return os.getenv("IDU_TRUST_DEVICE", "false").strip().lower() in ("1", "true", "yes", "on")


def tick(page) -> bool:
    """Tick the box on the code page. Never raises: a login without the trust
    is still a login."""
    try:
        box = page.get_by_label(_LABEL).first
        try:
            box.check(timeout=2000)
        except Exception:
            # A styled box can hide the real one: click its text instead.
            if not box.is_checked(timeout=1000):
                page.get_by_text(_LABEL).first.click(timeout=2000)
        if box.is_checked(timeout=1000):
            logger.info("[TrustedDevice] 'Trust this device' ticked")
            return True
    except Exception as exc:
        logger.debug("[TrustedDevice] %s", type(exc).__name__)
    logger.warning("[TrustedDevice] 'Trust this device' could not be ticked; logging in without it")
    return False


def save(context, session_file) -> None:
    """Keep the trust after a login that ticked the box. Never raises."""
    try:
        soonest = time.time() + _MIN_LIFE_S
        cookies = [c for c in context.cookies()
                   if c.get("domain", "").lstrip(".").endswith("tracesmart.co.uk")
                   and c.get("expires", -1) > soonest]
        if not cookies:
            logger.warning("[TrustedDevice] IDU set no lasting cookie: the trust may not be kept")
            return
        atomic_write_json(Path(session_file).with_name(FILE_NAME), cookies)
        logger.info("[TrustedDevice] Trust saved (%d cookies)", len(cookies))
    except Exception as exc:
        logger.warning("[TrustedDevice] Trust not saved (%s)", type(exc).__name__)


def apply(context, session_file) -> None:
    """Before a login: give the browser the saved trust. With the setting off,
    take it out of the browser and delete it instead. Never raises."""
    path = Path(session_file).with_name(FILE_NAME)
    try:
        if not path.exists():
            return
        if enabled():
            context.add_cookies(json.loads(path.read_text(encoding="utf-8")))
            return
        try:
            for cookie in json.loads(path.read_text(encoding="utf-8")):
                context.clear_cookies(name=cookie["name"], domain=cookie["domain"])
        finally:
            path.unlink()
        logger.info("[TrustedDevice] Switched off: saved trust removed")
    except Exception as exc:
        logger.warning("[TrustedDevice] Saved trust not used (%s)", type(exc).__name__)
