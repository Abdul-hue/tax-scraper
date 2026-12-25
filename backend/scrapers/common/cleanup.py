"""Closing browser objects without hiding the real error (guide Stage 11f, Phase 4).

``close_quietly_on_error(obj, what, log)`` is for ``finally:`` and
``except BaseException:`` blocks that close a Playwright browser or context:

- when the block runs because of an error, a close error is logged and the
  original error carries on (before, the close error replaced it);
- when nothing failed, ``obj.close()`` behaves exactly as a plain call: a
  close error is raised, as it was before.

"Because of an error" is read from ``sys.exc_info()``, which inside a
``finally:`` or ``except`` block is the exception on its way out. The scraper
code that uses this is never itself called from inside an ``except`` block;
if it were, a close error after a success would be logged instead of raised.

``obj`` may be ``None`` (nothing was opened yet): then nothing happens.
"""
from __future__ import annotations

import logging
import sys


def close_quietly_on_error(obj, what: str, log: logging.Logger) -> None:
    if obj is None:
        return
    in_flight = sys.exc_info()[1]
    try:
        obj.close()
    except Exception as exc:
        if in_flight is None:
            raise
        log.warning("Error closing the %s after an earlier error (%s: %s); "
                    "the earlier error is kept", what, type(exc).__name__, exc)
