"""Holds the bench (LCD Board, STLINK-V3, debug UART, USB device port) for a pytest run,
so two checkouts never use it at once. Loaded as a pytest plugin by conftest.py.

A run takes the lock before its first test if any of its tests is marked `hardware`,
and lets go when pytest ends. Whatever reaches the board (OpenOCD, the serial ports)
calls take() too, so an unmarked test can't get past it. Started by something that
already holds the lock and passed it on (the pre-commit hook, flock(1)), a run uses
that.

  GTE_BENCH_LOCK=<path>        lock file in place of /tmp/gte-bench.lock
  GTE_BENCH_WAIT_S=<seconds>   how long to wait for it (default 900)
"""

from __future__ import annotations

import fcntl
import os
import sys
import time
from pathlib import Path

import pytest

_held: list[int] = []  # the file descriptor, kept open to the end


def lock_path() -> Path:
    return Path(os.environ.get("GTE_BENCH_LOCK", "/tmp/gte-bench.lock"))


def _try(fd: int) -> bool:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _inherited(path: Path) -> int | None:
    """A descriptor for the lock file this process was started with, if it holds the
    lock. (Locking a descriptor again that already holds the lock succeeds.)"""
    for entry in os.listdir("/proc/self/fd"):
        fd = int(entry)
        try:
            if fd > 2 and os.path.samestat(os.fstat(fd), os.stat(path)) and _try(fd):
                return fd
        except OSError:
            continue
    return None


def holders(path: Path) -> str:
    """Who holds the lock, as far as the kernel says."""
    inode = path.stat().st_ino
    found = []
    for line in Path("/proc/locks").read_text().splitlines():
        fields = line.split()
        if "->" in fields or fields[1] != "FLOCK":
            continue
        pid, device = fields[4], fields[5]
        if int(device.rsplit(":", 1)[1]) != inode:
            continue
        try:
            command = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
            where = os.readlink(f"/proc/{pid}/cwd")
            found.append(f"pid {pid} in {where}: {command.decode().strip()[:120]}")
        except OSError:
            found.append(f"pid {pid} (gone; a child of it has the lock)")
    return "; ".join(found) or "unknown"


def take():
    """Hold the bench until pytest ends. Ends the run if it stays busy."""
    if _held:
        return
    path = lock_path()
    path.touch()
    fd = _inherited(path)
    if fd is not None:
        _held.append(fd)
        return
    fd = os.open(path, os.O_RDWR)
    wait = float(os.environ.get("GTE_BENCH_WAIT_S", "900"))
    end = time.time() + wait
    said = False
    while not _try(fd):
        if time.time() >= end:
            os.close(fd)
            pytest.exit(
                f"the bench is busy ({path}, waited {wait:g} s): {holders(path)}",
                returncode=pytest.ExitCode.USAGE_ERROR,
            )
        if not said:
            said = True
            print(f"Waiting for the bench: {holders(path)}", file=sys.stderr)
        time.sleep(0.5)
    _held.append(fd)


def pytest_collection_finish(session: pytest.Session):
    if session.config.option.collectonly:
        return
    for item in session.items:
        if item.get_closest_marker("hardware") and not item.get_closest_marker("skip"):
            take()
            return
