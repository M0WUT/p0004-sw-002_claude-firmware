"""The test rigs attached to this PC, and which one a pytest run has (issue #67).

A rig is one USB hub and everything below it: an STLINK-V3, the LCD Board's USB device
port, and the Ethernet adapter that leads to that LCD Board. Linux shows a USB 3 hub as
two hubs on two buses, so both halves count.

A run takes a rig at random from those that are free (nobody chooses one), waiting for
one if they are all busy, before its first test if any of its tests is marked
`hardware`. Whatever reaches the board calls take() too, so an unmarked test can't get
past it. The kernel holds a lock on one file per rig, so a rig is free again as soon as
the run ends, however it ends. Loaded as a pytest plugin by conftest.py.

By hand, with no pytest:   python hardware_tests/rigs.py list
                           python hardware_tests/rigs.py run -- <command>
`run` takes a rig the same way and gives the command GTE_STLINK, its STLINK's serial
number (for OpenOCD: -c "adapter serial $GTE_STLINK"); a pytest started by it uses
that rig.

  GTE_RIG_LOCKS=<dir>          where the lock files are, in place of /tmp
  GTE_BENCH_WAIT_S=<seconds>   how long to wait for a rig (default 3600)
  GTE_SYSFS=<dir>              in place of /sys (test_harness.py's made-up rigs)
"""

from __future__ import annotations

import fcntl
import os
import random
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

WAIT_S = 3600  # a whole chunk by someone else (see gte_chunks.LIMIT_MIN)
BUSY_EXIT = 75  # pytest's exit status when no rig became free
STLINK_VID = "0483"
STLINK_PIDS = ("374d", "374e", "374f", "3753", "3754", "3757")


@dataclass(frozen=True)
class Rig:
    stlink: str  # the STLINK's serial number, the rig's identity
    hub: str  # the hub's sysfs name, e.g. "1-2.1"
    network: str | None  # the Ethernet adapter's interface

    @property
    def vcp(self) -> str:
        """The debug UART's port."""
        return (
            "/dev/serial/by-id/usb-STMicroelectronics_STLINK-V3_" f"{self.stlink}-if02"
        )


@dataclass(frozen=True)
class _Device:
    path: Path
    controller: str  # the host controller, shared by a USB 3 port's two buses
    ports: str  # e.g. "2.1.3"

    def read(self, name: str) -> str:
        try:
            return (self.path / name).read_text().strip()
        except OSError:
            return ""

    @property
    def hub_ports(self) -> str:
        return self.ports.rpartition(".")[0]


def _devices(sysfs: Path) -> list[_Device]:
    devices = sysfs / "bus/usb/devices"
    found = []
    for path in sorted(devices.iterdir()) if devices.is_dir() else []:
        m = re.fullmatch(r"(\d+)-([\d.]+)", path.name)
        if m:
            root = (devices / f"usb{m.group(1)}").resolve()
            found.append(_Device(path, str(root.parent), m.group(2)))
    return found


def find_rigs(sysfs: Path | None = None) -> list[Rig]:
    """Every rig attached: one for each STLINK."""
    devices = _devices(sysfs or Path(os.environ.get("GTE_SYSFS", "/sys")))
    stlinks = [
        d
        for d in devices
        if d.read("idVendor") == STLINK_VID and d.read("idProduct") in STLINK_PIDS
    ]
    rigs = []
    for s in stlinks:
        below = [
            d
            for d in devices
            if d.controller == s.controller
            and (not s.hub_ports or d.ports.startswith(s.hub_ports + "."))
        ]
        if len([d for d in below if d in stlinks]) > 1:
            raise RuntimeError(f"more than one STLINK on the hub of {s.path.name}")
        nets = sorted(n.name for d in below for n in d.path.glob("*:*/net/*"))
        if len(nets) > 1:
            raise RuntimeError(f"more than one Ethernet adapter on a rig's hub: {nets}")
        bus = s.path.name.partition("-")[0]
        hub = f"{bus}-{s.hub_ports}" if s.hub_ports else f"usb{bus}"
        rigs.append(Rig(s.read("serial"), hub, nets[0] if nets else None))
    return rigs


# ------------------------------------------------------------------ taking one

_held: list[tuple[Rig, int]] = []  # with the lock's descriptor, kept open to the end
waited_s = 0.0  # how long this run waited for its rig


def lock_path(rig: Rig) -> Path:
    directory = os.environ.get("GTE_RIG_LOCKS", "/tmp")
    return Path(directory) / f"gte-rig-{rig.stlink}.lock"


def _try(fd: int) -> bool:
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _inherited(rig: Rig) -> int | None:
    """A descriptor for the rig's lock file this process was started with, if it holds
    the lock. (Locking a descriptor again that already holds the lock succeeds.)"""
    path = lock_path(rig)
    if not path.exists():
        return None
    for entry in os.listdir("/proc/self/fd"):
        fd = int(entry)
        try:
            if fd > 2 and os.path.samestat(os.fstat(fd), os.stat(path)) and _try(fd):
                return fd
        except OSError:
            continue
    return None


def holders(rig: Rig) -> str:
    """Who holds the rig, as far as the kernel says."""
    inode = lock_path(rig).stat().st_ino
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
    return f"{rig.stlink}: " + ("; ".join(found) or "unknown")


class Busy(Exception):
    """Every rig stayed in use."""


def _acquire() -> tuple[Rig, int] | None:
    """A free rig at random, and its lock's descriptor. None if no rig is attached."""
    rigs = find_rigs()
    for rig in rigs:
        fd = _inherited(rig)
        if fd is not None:
            return rig, fd
    wait = float(os.environ.get("GTE_BENCH_WAIT_S", str(WAIT_S)))
    end = time.time() + wait
    said = False
    while rigs:
        random.shuffle(rigs)
        for rig in rigs:
            fd = os.open(lock_path(rig), os.O_RDWR | os.O_CREAT, 0o666)
            if _try(fd):
                return rig, fd
            os.close(fd)
        who = " | ".join(holders(r) for r in rigs)
        if time.time() >= end:
            raise Busy(f"all rigs are busy (waited {wait:g} s): {who}")
        if not said:
            said = True
            print(f"Waiting for a rig: {who}", file=sys.stderr)
        time.sleep(0.5)
        rigs = find_rigs() or rigs
    return None


def take() -> Rig:
    """This run's rig, held until pytest ends. Ends the run if none becomes free."""
    global waited_s
    if not _held:
        start = time.time()
        try:
            got = _acquire()
        except Busy as e:
            pytest.exit(str(e), returncode=BUSY_EXIT)
        except RuntimeError as e:
            pytest.fail(str(e))
        if got is None:
            pytest.fail("no rig: STLINK-V3 not found - is it attached?")
        waited_s = time.time() - start
        _held.append(got)
    return _held[0][0]


def current() -> Rig | None:
    """The rig this run has taken, if it has."""
    return _held[0][0] if _held else None


# ------------------------------------------------------------------- the plugin


@pytest.fixture(scope="session", autouse=True)
def rig(request) -> Rig | None:
    """The rig this run has, if any of its tests needs one and one is attached."""
    for item in request.session.items:
        if item.get_closest_marker("hardware") and not item.get_closest_marker("skip"):
            return take() if find_rigs() else None
    return None


def main(args: list[str]) -> int:
    if args == ["list"]:
        for r in find_rigs():
            print(f"{r.stlink}  hub {r.hub}  network {r.network or 'none'}")
        return 0
    if args[:2] != ["run", "--"] or not args[2:]:
        print("usage: rigs.py list | rigs.py run -- <command>", file=sys.stderr)
        return 2
    try:
        got = _acquire()
    except (Busy, RuntimeError) as e:
        print(e, file=sys.stderr)
        return BUSY_EXIT if isinstance(e, Busy) else 1
    if got is None:
        print("no rig attached", file=sys.stderr)
        return 1
    taken, fd = got
    env = {**os.environ, "GTE_STLINK": taken.stlink}
    return subprocess.run(args[2:], pass_fds=[fd], env=env).returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
