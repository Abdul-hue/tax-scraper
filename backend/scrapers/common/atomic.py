"""Atomic JSON file writes with unique temporary names (guide Stage 5 / 11b).

``atomic_write_json(path, data)`` writes ``data`` as JSON to a temporary file in
the same directory as ``path`` (so ``os.replace`` stays on one filesystem and is
atomic), flushes and fsyncs it, then replaces ``path`` with it. A reader sees
either the old complete file or the new complete file, never a partial one.

The temporary name is unique per process, thread and call
(``.{name}.{pid}.{thread}.{uuid4}.tmp``): a fixed temp name would let two
writers of one target replace each other's half-written data. On any failure
the temporary file is removed and the exception is raised unchanged.

Atomic is not serialised: two complete writes to one file still race (last one
wins). Where several writers can overlap, serialise them with
``scrapers.common.locks.path_lock``.

Created in Stage 5 for the concurrency configuration record; Stages 8 and 11b
reuse it. No existing writer is changed by its creation.

Windows only (local development): ``os.replace`` fails with ``PermissionError``
while another handle has the target open (a reader, or another writer's
replace). The Stage 5 concurrent-writer test hits this, so on Windows the
replace is retried for up to ``WINDOWS_REPLACE_RETRY_S`` seconds. Linux
(production) never retries: there a replace does not fail because of readers.
"""
from __future__ import annotations

import json
import os
import random
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

WINDOWS_REPLACE_RETRY_S = 2.0
_IS_WINDOWS = sys.platform == "win32"


def _replace(src: Path, dst: Path) -> None:
    if not _IS_WINDOWS:
        os.replace(src, dst)
        return
    deadline = time.monotonic() + WINDOWS_REPLACE_RETRY_S
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.001 + random.uniform(0, 0.004))


def temp_path_for(path: os.PathLike | str) -> Path:
    """A new unique temporary path next to ``path``."""
    target = Path(path)
    return target.parent / (
        f".{target.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex}.tmp"
    )


def atomic_write_json(path: os.PathLike | str, data: Any, **json_kwargs: Any) -> None:
    """Write ``data`` as JSON to ``path`` atomically.

    ``json_kwargs`` are passed to ``json.dumps`` (e.g. ``indent=2``). The data is
    serialised before any file is created, so unserialisable data leaves no
    file behind.
    """
    target = Path(path)
    text = json.dumps(data, **json_kwargs)
    tmp = temp_path_for(target)
    try:
        # "x": the temp file must not exist (its name is unique).
        with open(tmp, "x", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        _replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
