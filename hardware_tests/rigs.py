"""The test rigs attached to this PC, and which one a pytest run has (issue #67).

A rig is one USB hub and everything below it: an STLINK-V3, the LCD Board's USB device
port, and the Ethernet adapter that leads to that LCD Board. Linux shows a USB 3 hub as
two hubs on two buses, so both halves count.

A run takes a rig at random from those that are free (nobody chooses one), waiting for
one if they are all busy, before its first test if any of its tests is marked
`hardware`. Whatever reaches the board calls take() too, so an unmarked test can't get
past it. A rig is held by one claim file and nothing else (see "taking one" below). A
run's claim records its process, so the rig is free again as soon as the run ends,
however it ends. Loaded as a pytest plugin by conftest.py.

A suite of runs (the chunks of a whole test run) holds one rig from start to end:
`rigs.py claim` takes a rig and prints GTE_RIG_CLAIM=<token>; runs given that token
use that rig, one at a time, and nobody else gets it until `rigs.py release`, or
until it lapses: 2 h after its last run ended (GTE_RIG_LAPSE_S).

By hand, with no pytest:   python hardware_tests/rigs.py list
                           python hardware_tests/rigs.py run -- <command>
                           python hardware_tests/rigs.py claim
                           python hardware_tests/rigs.py release [TOKEN]
`run` takes a rig the same way and gives the command GTE_STLINK, its STLINK's serial
number (for OpenOCD: -c "adapter serial $GTE_STLINK"); a pytest started by it uses
that rig. `list` says who holds each rig. `release` takes the token, or GTE_RIG_CLAIM.

  GTE_RIG_CLAIM=<token>        use the rig of that suite claim (and only that one)
  GTE_RIG_CLAIMS=<dir>         where the claim files are, in place of /tmp
  GTE_BENCH_WAIT_S=<seconds>   how long to wait for a rig (default 3600)
  GTE_RIG_LAPSE_S=<seconds>    how long an unused suite claim is kept (default 7200)
  GTE_SYSFS=<dir>              in place of /sys (test_harness.py's made-up rigs)
"""

from __future__ import annotations

import atexit
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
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
#
# A rig is held by its claim file, gte-rig-<STLINK>.claim, and by nothing else. The
# file is created atomically (O_EXCL), and holds a JSON record:
#   token    who holds it: a suite's token, or one made up for a single run
#   suite    true for a suite claim (rigs.py claim)
#   pid      the process using the rig now, with its start time (pid_start), or null
#   updated  when the record was last written (time.time())
# A claim is in use while its process is alive. A single run's claim with its process
# gone is free at once, however the run ended. A suite claim with no process alive is
# kept for its token's runs until LAPSE_S after it was last written (a run under it
# rewrites it every FRESH_S or so), then is free.
# A free claim is taken over by renaming it aside and checking that what was renamed
# is the record that was judged free (its inode), so two takers can't both win.

_held: list["Claim"] = []  # this run's claim, released when pytest ends
waited_s = 0.0  # how long this run waited for its rig
LAPSE_S = 2 * 3600  # a suite claim with no run under it is kept this long
FRESH_S = 60  # a run under a suite claim rewrites it this often (at most a quarter
# of the lapse), so the lapse counts from when the run ended, however it ended


def claim_path(rig: Rig) -> Path:
    directory = os.environ.get("GTE_RIG_CLAIMS", "/tmp")
    return Path(directory) / f"gte-rig-{rig.stlink}.claim"


def _stat(pid: int) -> list[str] | None:
    """The fields of /proc/<pid>/stat after the command name, or None if the process
    has gone."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    return stat.rpartition(")")[2].split()


def _start_time(pid: int) -> str | None:
    """The process's start time (in clock ticks since boot), or None if it's gone."""
    fields = _stat(pid)
    return fields[19] if fields else None


def _alive(record: dict) -> bool:
    pid = record.get("pid")
    return bool(pid) and _start_time(pid) == record.get("pid_start")


def _ancestors() -> set[int]:
    """This process and its ancestors."""
    found, pid = set(), os.getpid()
    while pid > 1 and pid not in found:
        found.add(pid)
        fields = _stat(pid)
        if not fields:
            break
        pid = int(fields[1])
    return found


def _lapse_s() -> float:
    return float(os.environ.get("GTE_RIG_LAPSE_S", str(LAPSE_S)))


def _read(path: Path) -> tuple[dict, int] | None:
    """The claim and its file's inode, or None if there is none (or it is being
    replaced)."""
    try:
        with open(path) as f:
            return json.loads(f.read() or "{}"), os.fstat(f.fileno()).st_ino
    except (OSError, ValueError):
        return None


def _free(record: dict, token: str | None) -> bool:
    """Whether a claim may be taken over: by its own suite's run (token) once no run
    is using it, and otherwise (no token) once it is free for anyone."""
    if _alive(record):
        return False
    if token:
        return bool(record.get("suite")) and record.get("token") == token
    if record.get("suite"):
        return time.time() - record.get("updated", 0) > _lapse_s()
    return True


@dataclass
class Claim:
    rig: Rig
    token: str
    suite: bool
    path: Path
    _stop: threading.Event = field(default_factory=threading.Event)

    def record(self, pid: int | None) -> dict:
        return {
            "token": self.token,
            "suite": self.suite,
            "pid": pid,
            "pid_start": _start_time(pid) if pid else None,
            "updated": time.time(),
        }

    def write(self, pid: int | None):
        """Rewrite the record of a claim this process holds."""
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(self.record(pid)))
        tmp.replace(self.path)

    def keep_fresh(self):
        """For a run under a suite claim: rewrite the record every FRESH_S until
        release, so that if the run is killed the claim lapses LAPSE_S after."""

        def loop():
            while not self._stop.wait(min(FRESH_S, _lapse_s() / 4)):
                self.write(os.getpid())

        if self.suite:
            threading.Thread(target=loop, daemon=True).start()

    def release(self):
        """A single run's claim goes; a suite's is kept for its next run."""
        self._stop.set()
        if self.suite:
            self.write(None)
        else:
            self.path.unlink(missing_ok=True)


def _take_over(rig: Rig, token: str | None, suite: bool) -> Claim | None:
    """Take the rig if it is free for this suite token (or none), creating its claim
    or taking over a free one; the claim, or None. With suite (rigs.py claim), the
    claim is a suite's with no run yet."""
    path = claim_path(rig)
    claim = Claim(rig, token or uuid.uuid4().hex, suite or bool(token), path)
    pid = None if suite else os.getpid()
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(claim.record(pid)))
    try:
        found = _read(path)
        if found is None:
            if token:
                return None  # a suite's runs only take their suite's claim
        else:
            record, inode = found
            if not _free(record, token):
                return None
            aside = path.with_name(f"{path.name}.{os.getpid()}.aside")
            try:
                os.rename(path, aside)
            except FileNotFoundError:
                return None  # someone else is taking it over
            if os.stat(aside).st_ino != inode:
                # Another taker got there first: put back what it made.
                try:
                    os.link(aside, path)
                except FileExistsError:
                    pass
                aside.unlink()
                return None
            aside.unlink()
        try:
            os.link(tmp, path)  # fails if someone else made one meanwhile
        except FileExistsError:
            return None
        return claim
    finally:
        tmp.unlink(missing_ok=True)


def holders(rig: Rig) -> str:
    """Who holds the rig, as its claim says."""
    found = _read(claim_path(rig))
    if found is None:
        return f"{rig.stlink}: nobody"
    r = found[0]
    what = "a suite" if r.get("suite") else "a run"
    if _alive(r):
        pid = r["pid"]
        try:
            command = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ")
            where = os.readlink(f"/proc/{pid}/cwd")
            using = f"pid {pid} in {where}: {command.decode().strip()[:120]}"
        except OSError:
            using = f"pid {pid}"
    else:
        left = _lapse_s() - (time.time() - r.get("updated", 0))
        using = f"no run now, lapses in {max(left, 0) / 60:.0f} min"
    return f"{rig.stlink}: {what} ({using})"


class Busy(Exception):
    """Every rig stayed in use."""


def holds(rig: Rig) -> bool:
    """Whether this process or an ancestor of it (rigs.py run, a parent pytest) holds
    the rig's claim now."""
    found = _read(claim_path(rig))
    return bool(found) and _alive(found[0]) and found[0]["pid"] in _ancestors()


def _mine(rigs: list[Rig]) -> Claim | None:
    """The claim this process or an ancestor holds, if any: its rig is this
    process's too."""
    for rig in rigs:
        found = _read(claim_path(rig))
        if found and holds(rig):
            r = found[0]
            return Claim(rig, r["token"], bool(r.get("suite")), claim_path(rig))
    return None


def _suite_rig(token: str, rigs: list[Rig]) -> Rig | None:
    """The rig whose claim is this suite's, if any."""
    for rig in rigs:
        found = _read(claim_path(rig))
        if found and found[0].get("suite") and found[0].get("token") == token:
            return rig
    return None


def _acquire(suite: bool = False) -> tuple[Claim, bool] | None:
    """A free rig at random, as a claim, and whether this process took it (rather than
    an ancestor). With GTE_RIG_CLAIM, only that suite's rig, once its last run has
    ended. None if no rig is attached."""
    rigs = find_rigs()
    if not suite:
        inherited = _mine(rigs)
        if inherited:
            return inherited, False
    token = None if suite else os.environ.get("GTE_RIG_CLAIM") or None
    if token and not _suite_rig(token, rigs):
        raise RuntimeError(
            f"GTE_RIG_CLAIM={token}: no rig has that claim (released, or it lapsed)"
        )
    wait = float(os.environ.get("GTE_BENCH_WAIT_S", str(WAIT_S)))
    end = time.time() + wait
    said = False
    while rigs:
        random.shuffle(rigs)
        for rig in rigs:
            got = _take_over(rig, token, suite)
            if got:
                return got, True
        if token and not _suite_rig(token, rigs):
            raise RuntimeError(f"GTE_RIG_CLAIM={token}: the claim has gone")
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
        claim, taken = got
        waited_s = time.time() - start
        _held.append(claim)
        if taken:
            claim.keep_fresh()
            atexit.register(claim.release)
    return _held[0].rig


def current() -> Rig | None:
    """The rig this run has taken, if it has."""
    return _held[0].rig if _held else None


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
            print(f"    {holders(r)}")
        return 0
    if args == ["claim"]:
        try:
            got = _acquire(suite=True)
        except (Busy, RuntimeError) as e:
            print(e, file=sys.stderr)
            return BUSY_EXIT if isinstance(e, Busy) else 1
        if got is None:
            print("no rig attached", file=sys.stderr)
            return 1
        print(f"GTE_RIG_CLAIM={got[0].token}")
        return 0
    if args[:1] == ["release"] and len(args) <= 2:
        token = args[1] if len(args) == 2 else os.environ.get("GTE_RIG_CLAIM", "")
        r = _suite_rig(token, find_rigs()) if token else None
        if r is None:
            print(f"no rig has the claim {token or '(none given)'}", file=sys.stderr)
            return 1
        found = _read(claim_path(r))
        if found and _alive(found[0]):
            print(f"a run still uses it: {holders(r)}", file=sys.stderr)
            return 1
        claim_path(r).unlink(missing_ok=True)
        print(f"released {r.stlink}")
        return 0
    if args[:2] != ["run", "--"] or not args[2:]:
        print(
            "usage: rigs.py list | claim | release [TOKEN] | run -- <command>",
            file=sys.stderr,
        )
        return 2
    try:
        got = _acquire()
    except (Busy, RuntimeError) as e:
        print(e, file=sys.stderr)
        return BUSY_EXIT if isinstance(e, Busy) else 1
    if got is None:
        print("no rig attached", file=sys.stderr)
        return 1
    claim, taken = got
    env = {**os.environ, "GTE_STLINK": claim.rig.stlink}
    if taken:
        claim.keep_fresh()
    try:
        return subprocess.run(args[2:], env=env).returncode
    finally:
        if taken:
            claim.release()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
