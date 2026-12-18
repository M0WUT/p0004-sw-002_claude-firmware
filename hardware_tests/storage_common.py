"""The Volumes as the tests see them (issue #47): over SCPI, through the test
Application's calls to Storage's file API, and as the two drives Linux sees.

File contents are checked by two independent FAT implementations: FatFs in the
firmware and Linux's. Mounting goes through udisks, so nothing needs sudo; raw block
access needs the udev rule in the README.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pytest

from gte_fixtures import DIAG_KEY, ENUM_TIMEOUT, Scpi, board_uid

SERVICE = "STORAGE"
MARKER = "GTE-TEST-MEDIA"  # in the root of media the tests may erase
MIB = 1024 * 1024
# A test-media filesystem smaller than this is one log_common.small_volume made (8 MB)
# and a test that was cut short left: no real medium is so small.
SMALL_LEFTOVER = 64 * MIB


def pattern(size: int, seed: int) -> bytes:
    """What TEST:STORage:CREate writes: xorshift32, as little-endian words."""
    out = bytearray()
    x = seed
    for _ in range((size + 3) // 4):
        x ^= x << 13 & 0xFFFFFFFF
        x ^= x >> 17
        x ^= x << 5 & 0xFFFFFFFF
        out += x.to_bytes(4, "little")
    return bytes(out[:size])


def wait_until(what: str, condition, timeout: float, interval: float = 0.1):
    end = time.time() + timeout
    while True:
        result = condition()
        if result:
            return result
        if time.time() > end:
            pytest.fail(f"{what}: not within {timeout} s")
        time.sleep(interval)


def udisks(*args: str, timeout: float = 60) -> str:
    r = subprocess.run(
        ["udisksctl", *args, "--no-user-interaction"],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    assert r.returncode == 0, f"udisksctl {' '.join(args)}: {r.stderr}"
    return r.stdout


@dataclass
class Job:
    error: str
    bytes: int
    crc: int
    ms: int


@dataclass(frozen=True)
class VolumeSpec:
    name: str  # in SCPI
    prefix: str  # of its ids
    label: str
    drive: int
    model: str  # in udev's by-id name
    read_kib: int  # the throughput required, KiB/s
    detect: str  # the DIAG command that takes it away (0) and puts it back (1)

    def id(self, what: str) -> str:
        return self.prefix + what


SD = VolumeSpec("SD", "sd", "SD card", 0, "SD_card", 500, "DIAG:STOR:DET")
USB = VolumeSpec("USB", "usb", "USB stick", 1, "USB_stick", 450, "DIAG:USBH:VBUS")
VOLUMES = [SD, USB]
each_volume = pytest.mark.parametrize("spec", VOLUMES, ids=["sd", "usb"])


class Vol:
    """One Volume of the board a SCPI session is on."""

    def __init__(self, s: Scpi, spec: VolumeSpec):
        self.s, self.spec = s, spec
        self.erasing = False  # it had the marker, which must be put back
        self.needs_format = False  # whatever state it's in

    # ---- SCPI
    def status(self, what: str) -> str:
        return self.s.status(SERVICE, self.spec.id(what)).strip('"')

    @property
    def state(self) -> str:
        return self.status("State")

    @property
    def used(self) -> int:
        return int(self.status("BytesUsed"))

    @property
    def total(self) -> int:
        return int(self.status("BytesTotal"))

    def wait_state(self, state: str, timeout: float = 15):
        wait_until(
            f"{self.spec.label} {state!r} (now {self.state!r})",
            lambda: self.state == state,
            timeout,
        )

    def ready(self):
        """Wait until GTE has it mounted; skips if there is nothing fitted."""
        end = time.time() + 15
        while time.time() < end:
            state = self.state
            if state == "GTE":
                return self
            if state.startswith("Unusable"):
                pytest.fail(f"{self.spec.label} is {state}")
            time.sleep(0.2)
        if self.state == "Absent":
            pytest.skip(f"no {self.spec.label} fitted")
        pytest.fail(f"{self.spec.label} is {self.state}")

    def pc_access(self, on: bool):
        self.s.set_parameter(SERVICE, self.spec.id("PcAccess"), "ON" if on else "OFF")

    def detect(self, present: bool):
        self.s.ok(f"{self.spec.detect} {int(present)}")

    def start_format(self):
        self.s.ok(f'SYST:GTE:STOR:FORM {self.spec.name},"ERASE"')

    def progress(self) -> tuple[str, int]:
        result, percent = self.s.query(f"SYST:GTE:STOR:FORM? {self.spec.name}").split(
            ","
        )
        return result, int(percent)

    def wait_format(self, timeout: float = 120) -> list[int]:
        """Wait until a Format ends well; the percentages seen."""
        seen: list[int] = []
        end = time.time() + timeout
        while time.time() < end:
            result, percent = self.progress()
            seen.append(percent)
            if result != "RUNNING":
                assert result == "OK", f"Format {result} at {percent} %"
                return seen
            time.sleep(0.02)
        pytest.fail(f"Format still running after {timeout} s: {seen[-1]} %")

    # ---- Storage's file API, through the test Application
    def start(self, verb: str, path: str, *args: int):
        extra = "".join(f",{a}" for a in args)
        self.s.ok(f'TEST:STOR:{verb} {self.spec.name},"{path}"{extra}')

    def job(self) -> Job:
        reply = self.s.query(f"TEST:STOR:JOB? {self.spec.name}", timeout=10)
        m = re.fullmatch(r'"([^"]*)",(\d+),(\d+),(\d+)', reply)
        assert m, reply
        return Job(m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)))

    def wait_job(self, timeout: float = 60) -> Job:
        end = time.time() + timeout
        while time.time() < end:
            j = self.job()
            if j.error != "Running":
                return j
            time.sleep(0.05)
        pytest.fail(f"file job still running after {timeout} s")

    def create(self, path: str, size: int, seed: int = 1) -> Job:
        self.start("CRE", path, size, seed)
        return self.wait_job()

    def append(self, path: str, size: int, seed: int = 1) -> Job:
        self.start("APP", path, size, seed)
        return self.wait_job()

    def read(self, path: str) -> Job:
        self.start("READ", path)
        return self.wait_job()

    def call(self, verb: str, path: str | None = None) -> str:
        arg = "" if path is None else f',"{path}"'
        return self.s.query(
            f"TEST:STOR:{verb}? {self.spec.name}{arg}", timeout=20
        ).strip('"')

    def remove(self, path: str) -> str:
        return self.call("DEL", path)

    def listing(self, path: str = "") -> dict[str, int]:
        reply = self.s.query(f'TEST:STOR:LIST? {self.spec.name},"{path}"', timeout=20)
        items = re.findall(r'"([^"]+)",(-?\d+)', reply)
        return {name: int(size) for name, size in items}

    def fail(self, error: Literal["BUSY", "IO"], count: int):
        """The next `count` calls of List() and FreeSpace() on the Volume, counted
        together and the firmware's own included, fail with `error`."""
        self.s.ok(f"TEST:STOR:FAIL {self.spec.name},{error},{count}")

    def failing(self) -> int:
        """How many of those calls are still to come."""
        return int(self.s.query(f"TEST:STOR:FAIL? {self.spec.name}"))

    # ---- The drive on this PC
    @property
    def disk(self) -> str:
        """The kernel's name for the drive, e.g. "sdb"."""
        path = (
            f"/dev/disk/by-id/usb-GTE_{self.spec.model}_{board_uid()}"
            f"-0:{self.spec.drive}"
        )
        wait_until(f"{path} exists", lambda: Path(path).exists(), ENUM_TIMEOUT)
        return os.path.basename(os.path.realpath(path))

    def sectors(self) -> int:
        """The medium's size as Linux has it, in 512 B sectors (0: no medium)."""
        return int(Path(f"/sys/block/{self.disk}/size").read_text())

    def wait_medium(self, present: bool, timeout: float = 10):
        wait_until(
            f"{self.spec.label} drive {'has a' if present else 'has no'} medium",
            lambda: (self.sectors() > 0) == present,
            timeout,
        )

    @property
    def node(self) -> str:
        """The device holding the filesystem: the first partition, or the disk."""
        disk = self.disk
        parts = sorted(Path(f"/sys/block/{disk}").glob(f"{disk}[0-9]*"))
        return f"/dev/{parts[0].name}" if parts else f"/dev/{disk}"

    def mounted(self) -> Path | None:
        """Where Linux has it mounted, if it does."""
        node = os.path.realpath(self.node)
        for line in Path("/proc/self/mounts").read_text().splitlines():
            device, where, *_ = line.split()
            if device == node:
                return Path(where.encode().decode("unicode_escape"))
        return None

    def mount(self) -> Path:
        self.wait_medium(True)
        subprocess.run(["udevadm", "settle", "--timeout=10"], check=False)
        deadline = time.time() + 10
        while True:
            where = self.mounted()
            if where:
                return where
            try:
                udisks("mount", "-b", self.node)
            except AssertionError:
                if time.time() > deadline:
                    raise
                time.sleep(0.3)

    def unmount(self):
        if self.mounted():
            udisks("unmount", "-b", self.node)

    def remount(self) -> Path:
        """So what's read next comes from the drive, not Linux's cache."""
        self.unmount()
        return self.mount()

    def give(self) -> Path:
        """PC Access on, and mounted on this PC."""
        self.pc_access(True)
        return self.mount()

    def take(self):
        """Unmounted on this PC, PC Access off, and GTE has it mounted again."""
        self.unmount()
        self.pc_access(False)
        self.wait_state("GTE")

    def raw(self) -> str:
        """The whole drive's device, if this user may write to it."""
        self.wait_medium(True)
        dev = f"/dev/{self.disk}"
        subprocess.run(["udevadm", "settle", "--timeout=10"], check=False)
        if not os.access(dev, os.R_OK | os.W_OK):
            pytest.skip(f"no access to {dev}: install the udev rule in the README")
        return dev

    def fsck(self, repair: bool = False):
        """Linux finds nothing wrong (read-only; skipped without raw access). With
        `repair`, put right whatever earlier tests' removals and restarts left."""
        self.unmount()
        self.raw()
        node = self.node
        kind = subprocess.run(
            ["lsblk", "-no", "FSTYPE", node], capture_output=True, text=True
        ).stdout.strip()
        tool = "fsck.exfat" if kind == "exfat" else "fsck.fat"
        r = subprocess.run(
            [f"/usr/sbin/{tool}", "-a" if repair else "-n", node],
            capture_output=True,
            text=True,
            timeout=300,
        )
        if repair:
            assert r.returncode in (0, 1), f"{tool}:\n{r.stdout}{r.stderr}"
            return
        assert r.returncode == 0, f"{tool}:\n{r.stdout}{r.stderr}"

    # ---- Erasing
    def require_test_media(self):
        """Skips unless the Volume says it may be erased."""
        self.ready()
        if MARKER not in self.listing():
            pytest.skip(f"{self.spec.label} has no {MARKER} file: not erasing it")
        self.erasing = True

    def full_size(self) -> "Vol":
        """A Volume of test media that an earlier test left as a small filesystem
        (small_volume, then cut short) is formatted back to its whole size, with the
        marker, so this test doesn't run into its file limit."""
        if self.total < SMALL_LEFTOVER and MARKER in self.listing():
            self.start_format()
            self.wait_format()
            self.ready()
            self.restore_marker()
        return self

    def recover(self):
        """Back to GTE, usable and (if it was there) with the marker, however the
        test left it."""
        self.detect(True)
        self.unmount()
        self.pc_access(False)
        wait_until(
            f"{self.spec.label} settles",
            lambda: self.state == "GTE" or self.state.startswith("Unusable"),
            120,
        )
        if self.erasing and (self.needs_format or self.state.startswith("Unusable")):
            self.start_format()
            self.wait_format()
        self.ready()
        if self.erasing and MARKER not in self.listing():
            self.restore_marker()

    def restore_marker(self):
        """After a Format of a Volume that had the marker."""
        assert self.create(MARKER, 0).error == "OK"


@pytest.fixture
def storage(scpi_board):
    """start(spec, **scpi_board's) -> Vol, with GTE owning the Volume; and back with
    GTE, no files of the tests' left, at the end."""
    vols: list[Vol] = []

    def _start(spec: VolumeSpec, s: Scpi | None = None, **kw) -> Vol:
        session: Scpi = s if s is not None else scpi_board(unlock=True, **kw)
        # The Debug log would write to the Volumes under test
        session.set_parameter(SERVICE, f"debugLogTo{spec.prefix.capitalize()}", "OFF")
        v = Vol(session, spec).ready().full_size()
        time.sleep(0.5)
        vols.append(v)
        clean(v)
        return v

    yield _start
    problems = []
    for v in vols:
        try:
            if not v.s.port.is_open:
                # The test closed or lost its session: a new one, same firmware
                v.s = Scpi(v.s.path)
                v.s.ok(f'DIAG:UNL "{DIAG_KEY}"')
            v.recover()
            clean(v)
        except BaseException as e:
            problems.append(e)
    if problems:
        raise problems[0]


@pytest.fixture
def erasable(storage):
    """erasable(spec, ...) -> a Vol the test may erase (it has the marker; skips if
    not)."""

    def _start(spec, *args, **kw) -> Vol:
        v = storage(spec, *args, **kw)
        v.require_test_media()
        return v

    return _start


def clean(v: Vol):
    """Remove what earlier tests left (T-*, in the root), then wait until bytes used
    has settled, so that a test reading it next doesn't see an old figure."""
    files = [n for n, size in v.listing().items() if n.startswith("T-") and size >= 0]
    for name in files:
        assert v.remove(name) == "OK", f"can't remove {name} left by an earlier test"
    if files:
        used_settles(v)


SPACE_S = 1.0  # the Volume recounts bytes used at most this often after a change


def used_settles(v: Vol, timeout: float = 15):
    """Wait until bytes used has stayed the same for twice the Volume's recount time:
    every change made before this call is then counted."""
    end = time.time() + timeout
    last, since = v.used, time.time()
    while time.time() < end:
        time.sleep(0.2)
        now = v.used
        if now != last:
            last, since = now, time.time()
        elif time.time() - since >= 2 * SPACE_S:
            return
    pytest.fail(f"{v.spec.label}: bytes used still changing after {timeout} s")


def drop_caches(path: Path):
    """Read `path` from its drive next time."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    finally:
        os.close(fd)
