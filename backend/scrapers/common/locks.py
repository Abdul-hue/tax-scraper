"""Cross-process file-lock primitives (performance guide, Stage 5, section 2.3).

One small module for the non-blocking exclusive file locks that the concurrency
pools (``app/core/concurrency.py``) are built on, plus the striped per-path lock
that later stages use to serialise writers of one file (Stage 8 guarded writer,
Stage 11b/11g). It lives under ``scrapers/common`` so scraper modules can use it
without importing anything from ``app/``.

Binding rules (guide section 2.3):

- Linux: ``fcntl.flock(fd, LOCK_EX | LOCK_NB)`` only. ``flock`` belongs to the
  open file description, so two fds opened separately exclude each other, also
  between threads of one process. Never ``fcntl.lockf``/``fcntl.fcntl`` record
  locks: those belong to the process, so threads would not exclude each other
  and closing any fd of the file would drop every lock on it.
- Windows: ``msvcrt.locking(fd, LK_NBLCK, 1)`` on byte 0. It locks from the
  current file position, so the position is moved to 0 before locking and
  again before unlocking. Locks are per handle.
- Every lock attempt opens its own fd (``os.open``); fds are never shared or
  duplicated, and stay non-inheritable (PEP 446 default; never
  ``os.set_inheritable(fd, True)``) so a Chromium child cannot keep a lock.
- Lock files are created empty and never written to (Windows byte-range locks
  are mandatory: writing a byte another process has locked would fail). They
  are never deleted either: deleting a lock file while another process has it
  open would let a third process lock a new file of the same name.
- No ``filelock`` package: its re-entrancy and singleton behaviour vary by
  version.
- The kernel releases every lock when its fd is closed or the process dies.
"""
from __future__ import annotations

import contextlib
import errno
import os
import random
import sys
import time
import zlib
from pathlib import Path
from typing import Iterator

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import msvcrt

    # msvcrt.locking reports a byte already locked by another handle as
    # EACCES (or EDEADLOCK, which is EDEADLK on Windows).
    _BUSY_ERRNOS = frozenset({errno.EACCES, errno.EDEADLK, getattr(errno, "EDEADLOCK", errno.EDEADLK)})
else:
    import fcntl

    _BUSY_ERRNOS = frozenset({errno.EWOULDBLOCK, errno.EAGAIN})

LOCK_FILE_MODE = 0o660

# Striped per-path locks: a fixed set of lock files, one picked per target path
# with a hash that is the same in every process (guide L3).
STRIPE_COUNT = 16
STRIPE_FILE_PATTERN = "file_lock_{}.lock"


def open_lock_file(path: os.PathLike | str) -> int:
    """Open (creating if needed) a lock file read-write and return a new fd.

    Each call is a new open file description (Linux) / handle (Windows). The fd
    is non-inheritable, as every fd Python creates. Nothing is written.
    """
    return os.open(os.fspath(path), os.O_RDWR | os.O_CREAT, LOCK_FILE_MODE)


def create_lock_file(path: os.PathLike | str) -> None:
    """Create a lock file if it is missing. An existing file is left as it is
    (``O_CREAT`` without ``O_TRUNC``: never truncated, never written)."""
    os.close(open_lock_file(path))


def is_busy_error(exc: OSError) -> bool:
    """True when ``exc`` only means "another holder has this lock"."""
    return exc.errno in _BUSY_ERRNOS


def try_lock(fd: int) -> bool:
    """Try to take an exclusive lock on ``fd`` without blocking.

    Returns True when locked, False when another fd/handle holds it. Any other
    ``OSError`` is raised: the caller decides how to treat it (the pools log it
    and treat the slot as unavailable, never as acquired).
    """
    try:
        if IS_WINDOWS:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if is_busy_error(exc):
            return False
        raise
    return True


def unlock(fd: int) -> None:
    """Release the lock taken with :func:`try_lock` on the same fd."""
    if IS_WINDOWS:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)


def try_lock_path(path: os.PathLike | str) -> int | None:
    """Open ``path`` and try to lock it. Returns the locked fd, or None when it
    is held elsewhere. Unexpected errors are raised (the fd is closed first)."""
    fd = open_lock_file(path)
    try:
        locked = try_lock(fd)
    except BaseException:
        os.close(fd)
        raise
    if locked:
        return fd
    os.close(fd)
    return None


def unlock_and_close(fd: int) -> None:
    """Unlock and close ``fd``. Closing releases the lock even if the explicit
    unlock fails, so the close always happens; the first error is raised."""
    try:
        unlock(fd)
    finally:
        os.close(fd)


def stripe_index(path: os.PathLike | str) -> int:
    """Stripe for ``path``: ``zlib.crc32`` of the absolute path, mod 16.

    Never Python's ``hash()``: it is salted per process, so two workers would
    pick different stripes for the same file and not exclude each other.
    """
    return zlib.crc32(os.fsencode(os.path.abspath(os.fspath(path)))) % STRIPE_COUNT


def stripe_lock_path(lock_dir: os.PathLike | str, path: os.PathLike | str) -> Path:
    """The striped lock file that guards ``path``."""
    return Path(lock_dir) / STRIPE_FILE_PATTERN.format(stripe_index(path))


def create_stripe_files(lock_dir: os.PathLike | str) -> None:
    """Create all striped lock files (empty, never truncated)."""
    for i in range(STRIPE_COUNT):
        create_lock_file(Path(lock_dir) / STRIPE_FILE_PATTERN.format(i))


@contextlib.contextmanager
def path_lock(lock_dir: os.PathLike | str, path: os.PathLike | str, timeout_s: float = 10.0,
              poll_s: float = 0.05) -> Iterator[None]:
    """Hold the striped cross-process lock for ``path`` (threads and processes).

    For short critical sections in worker threads (milliseconds: re-read and
    write one file). Polls with non-blocking attempts; raises ``TimeoutError``
    after ``timeout_s``. Not re-entrant, and two paths may share a stripe, so
    never hold one path lock while taking another.
    """
    lock_file = stripe_lock_path(lock_dir, path)
    deadline = time.monotonic() + timeout_s
    while True:
        fd = try_lock_path(lock_file)
        if fd is not None:
            break
        if time.monotonic() >= deadline:
            raise TimeoutError(f"path lock not acquired within {timeout_s:g}s")
        time.sleep(poll_s + random.uniform(0, poll_s))
    try:
        yield
    finally:
        unlock_and_close(fd)
