"""Faster IDU searches (2026-12-29): one took 24 s, much of it fixed waits.

``IDU_FAST_WAITS`` (default 1): a fixed wait ends as soon as the page is still.
The old wait stays as the limit, so a page that never settles, or one that
cannot be read, is waited for exactly as long as before.

``IDU_SKIP_DASHBOARD`` (default 1): a saved login is checked by opening the
search page itself, not the dashboard first (`session.opens_search_form`).

``IDU_BACKGROUND_UPLOAD`` (default 1): the screenshot uploads while the PDF is
fetched. The search still waits for both links before it answers, so nothing
is left unfinished when the browser slot is given back.

0 turns any of them off. `StepTimes` logs how long each step of a search took.
"""
from __future__ import annotations

import contextvars
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from ..common.env_settings import IntSetting, env_int

logger = logging.getLogger(__name__)

FAST_WAITS = IntSetting("IDU_FAST_WAITS", default=1, minimum=0, maximum=1)
SKIP_DASHBOARD = IntSetting("IDU_SKIP_DASHBOARD", default=1, minimum=0, maximum=1)

BACKGROUND_UPLOAD = IntSetting("IDU_BACKGROUND_UPLOAD", default=1, minimum=0, maximum=1)

#: The page must be still for this long, looked at every POLL_MS.
QUIET_MS = 400
POLL_MS = 100

COLLAPSED = ".res-profile-heading.hide-show-trigger .icon-collapsed"

# Counts every change to the page from the first call on. Endless animations
# (a spinner) and pictures that load only when scrolled to are not waited for.
_STATE_JS = """
(needs) => {
    let seen = window.__iduChanges;
    if (!seen) {
        seen = window.__iduChanges = {n: 0};
        new MutationObserver(() => { seen.n++; }).observe(document,
            {subtree: true, childList: true, attributes: true, characterData: true});
    }
    const moving = document.getAnimations().filter(a => a.playState === 'running' && a.effect
        && a.effect.getComputedTiming().iterations !== Infinity).length;
    const pictures = [...document.images].filter(i => !i.complete && i.loading !== 'lazy').length;
    const collapsed = [...document.querySelectorAll('%s')].filter(e => e.getClientRects().length).length;
    return {changes: seen.n, height: document.documentElement.scrollHeight, busy: moving + pictures,
            collapsed, found: !needs || !!document.querySelector(needs)};
}
""" % COLLAPSED


def fast_waits() -> bool:
    return env_int(FAST_WAITS) == 1


def skip_dashboard() -> bool:
    return env_int(SKIP_DASHBOARD) == 1


def start_upload(upload: Callable[[], str]) -> Callable[[], str]:
    """Start ``upload`` in its own thread. Call what this returns to wait for
    its answer; it raises what ``upload`` raised. Switched off, or with no
    thread to be had, ``upload`` runs when the answer is asked for."""
    if env_int(BACKGROUND_UPLOAD) != 1:
        return upload
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="idu-upload")
    try:
        # The copied context keeps the request id on the upload's log lines.
        return pool.submit(contextvars.copy_context().run, upload).result
    except RuntimeError as exc:
        logger.warning("IDU: no thread for the upload (%s); uploading in turn", type(exc).__name__)
        return upload
    finally:
        pool.shutdown(wait=False)               # what was submitted still finishes


class Settler:
    """Waits for one page to be still. Create it before the page starts loading
    what is to be waited for: it also follows the page's open requests."""

    def __init__(self, page) -> None:
        self.page = page
        self.fast = fast_waits()
        self._open: set = set()
        if self.fast:
            try:
                # A "ping" (sendBeacon) is a report to a tracker, not page content.
                page.on("request", lambda request: request.resource_type != "ping" and self._open.add(request))
                page.on("requestfinished", lambda request: self._open.discard(request))
                page.on("requestfailed", lambda request: self._open.discard(request))
            except Exception as exc:
                logger.warning("IDU: fast waits not set up (%s); using the fixed waits", type(exc).__name__)
                self.fast = False

    def network_was_idle(self) -> None:
        """The browser itself just said nothing is loading. What still looks
        open was sent by a page as it closed: Playwright never reports the end
        of those, and on 2026-12-29 one kept every wait at its full length."""
        self._open.clear()

    def wait(self, most_ms: int, *, needs: str = "", sections_open: bool = False) -> None:
        """Return once the page is still, or after ``most_ms``. ``needs``: a
        selector that must be on the page; ``sections_open``: no section may
        still show as collapsed. Never raises for a page it cannot read."""
        ends = time.monotonic() + most_ms / 1000

        def left() -> int:
            return max(0, int((ends - time.monotonic()) * 1000))

        if not self.fast:
            self.page.wait_for_timeout(most_ms)
            return
        last, quiet_since, state = None, 0.0, {}
        for _ in range(max(1, most_ms // POLL_MS)):
            try:
                state = self.page.evaluate(_STATE_JS, needs)
                still = (not self._open and state["busy"] == 0 and state["found"] is True
                         and not (sections_open and state["collapsed"]))
                now = (state["changes"], state["height"])
            except Exception as exc:
                logger.info("IDU: page state not readable (%s); waiting the full time", type(exc).__name__)
                self.page.wait_for_timeout(left())
                return
            if not still or now != last:
                last, quiet_since = now, time.monotonic()
            elif (time.monotonic() - quiet_since) * 1000 >= QUIET_MS:
                return
            if not left():
                break
            self.page.wait_for_timeout(min(POLL_MS, left()))
        logger.info("IDU: page not still within %d ms (open requests=%d, moving or loading=%s, "
                    "closed sections=%s, changes=%s)", most_ms, len(self._open), state.get("busy"),
                    state.get("collapsed"), state.get("changes"))


class StepTimes:
    """How long each step of a search took: names and numbers only (RR4)."""

    def __init__(self) -> None:
        self._last = time.monotonic()
        self._steps: list[str] = []

    def done(self, step: str) -> None:
        now = time.monotonic()
        self._steps.append(f"{step}={round((now - self._last) * 1000)}")
        self._last = now

    def log(self) -> None:
        logger.info("IDU step times (ms): %s", " ".join(self._steps))
