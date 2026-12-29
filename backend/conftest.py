"""Test isolation for capacity control (guide Q36, approved 2026-12-24).

Test infrastructure only; no production code reads this file.

- Each test module that starts capacity control (``app/core/concurrency.py``)
  leaves its recorded settings behind after shutdown, pointing at a temporary
  lock directory the test has since deleted. The next module would inherit
  them. ``_restore_capacity_control_state`` puts the recorded settings and the
  ``stopping`` flag back as they were before each module.
- Code that resolves ``SCRAPER_LOCK_DIR`` itself when capacity control is not
  running (the LR BG result writer) gets an isolated temporary lock directory
  for the whole session, never ``backend/output/locks``. Tests that start
  capacity control pass their own lock directory and are unaffected.
- The gap between EIIR searches is off, and its file is never written under
  ``backend/output``. Tests of the gap set it themselves.
"""
from __future__ import annotations

import os
import shutil
import tempfile

import pytest


@pytest.fixture(autouse=True, scope="session")
def _isolated_lock_dir():
    saved = os.environ.get("SCRAPER_LOCK_DIR")
    tmp = tempfile.mkdtemp(prefix="pytest_scraper_locks_")
    os.environ["SCRAPER_LOCK_DIR"] = tmp
    yield tmp
    if saved is None:
        os.environ.pop("SCRAPER_LOCK_DIR", None)
    else:
        os.environ["SCRAPER_LOCK_DIR"] = saved
    shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture(autouse=True, scope="session")
def _no_eiir_gap(tmp_path_factory):
    from scrapers.eiir import scraper
    from scrapers.mouseprice_pace import Pace
    patch = pytest.MonkeyPatch()
    patch.setenv("EIIR_GAP_SECONDS", "0")
    patch.setattr(scraper, "PACE", Pace(tmp_path_factory.mktemp("eiir_pace"), gap=scraper.GAP, site="EIIR"))
    yield
    patch.undo()


@pytest.fixture(autouse=True, scope="module")
def _restore_capacity_control_state():
    from app.core import concurrency
    saved = (concurrency._state.settings, concurrency._state.stopping)
    yield
    concurrency._state.settings, concurrency._state.stopping = saved
