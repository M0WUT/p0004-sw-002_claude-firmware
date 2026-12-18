"""The Connected PC's two drives (issue #47): PC Access, medium changes, and reading
and writing the SD card and the USB stick through the LCD Board.

Everything on the PC side is Linux (Windows: see the manual tests)."""

import ctypes
import fcntl
import os
import struct
import subprocess
import threading
import time
import zlib
from pathlib import Path

import pytest

from gte_fixtures import (
    CONFIGURED_RE,
    ENUM_TIMEOUT,
    TEST_ENV,
    product,
    Scpi,
    board_uid,
    cdc_path,
    reopen,
    reset_board,
    wait_gone,
)
from net_common import needs_network, start_net
from storage_common import (
    MIB,
    SD,
    SERVICE,
    USB,
    VOLUMES,
    Vol,
    drop_caches,
    each_volume,
    pattern,
    storage,
    wait_until,
)
from test_storage import check_tasks

__all__ = ["storage"]
pytestmark = [pytest.mark.hardware, pytest.mark.storage2]

# usbfs (linux/usbdevice_fs.h)
USBDEVFS_SETCONFIGURATION = 0x80045505
USBDEVFS_IOCTL = 0xC0105512
USBDEVFS_DISCONNECT = 0x5516


def set_configuration(number: int):
    """Configure the GTE's USB device (1), or deconfigure it (0), through usbfs."""
    for dev in Path("/sys/bus/usb/devices").iterdir():
        serial = dev / "serial"
        if serial.exists() and serial.read_text().strip() == board_uid():
            bus, device = (int((dev / f).read_text()) for f in ("busnum", "devnum"))
            break
    else:
        pytest.fail("the GTE isn't on USB")
    node = f"/dev/bus/usb/{bus:03d}/{device:03d}"
    if not os.access(node, os.W_OK):
        pytest.skip(f"no access to {node}")
    fd = os.open(node, os.O_RDWR)
    try:
        for interface in range(3):
            request = struct.pack("iiP", interface, USBDEVFS_DISCONNECT, 0)
            try:
                fcntl.ioctl(fd, USBDEVFS_IOCTL, request)
            except OSError:
                pass  # no driver on that one
        value = number if number else -1
        fcntl.ioctl(fd, USBDEVFS_SETCONFIGURATION, struct.pack("i", value))
    finally:
        os.close(fd)


@pytest.fixture
def both(storage):
    sd = storage(SD)
    return [sd, storage(USB, sd.s)]


def sysfs(v: Vol, name: str) -> str:
    return Path(f"/sys/block/{v.disk}/{name}").read_text().strip()


@pytest.mark.test_app
def test_descriptors(both):
    """Reads the board's two USB drives on Linux while the Volumes are the board's, the
    PC's, then absent: both are always removable drives named "GTE", drive 0 the SD card
    and drive 1 the USB stick.

    The PC's drives are from issue #47."""

    def check():
        for v in both:
            assert sysfs(v, "removable") == "1"
            assert sysfs(v, "device/vendor") == "GTE"
            assert sysfs(v, "device/model") == v.spec.label

    check()
    for v in both:
        v.pc_access(True)
    for v in both:
        v.wait_medium(True)
    check()
    for v in both:
        v.unmount()
        v.detect(False)
    for v in both:
        v.wait_state("Absent")
        v.wait_medium(False)
    check()


@pytest.mark.test_app
@each_volume
def test_no_medium_by_default(storage, spec):
    """After a restart, reads the Volume below on Linux and over SCPI: it is the
    board's, PC Access is off, and the drive shows no medium.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    assert v.state == "GTE" and v.sectors() == 0
    assert v.s.parameter(SERVICE, spec.id("PcAccess")) == "0"
    assert v.status("PcAccessActive") == "0"


@pytest.mark.test_app
@each_volume
def test_pc_access_on(storage, spec):
    """Turns PC Access on for the Volume below: Linux sees its medium within 5 s and can
    write to it, the other drive stays empty, and the board refuses to touch its files.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    t0 = time.time()
    v.pc_access(True)
    v.wait_medium(True, 5)
    print(f"medium seen after {time.time() - t0:.1f} s")
    assert v.state == "PC" and v.status("PcAccessActive") == "1"
    assert sysfs(v, "ro") == "0"
    other = Vol(v.s, USB if spec is SD else SD)
    assert other.sectors() == 0
    assert v.create("T-x.bin", 1).error == "PC Access is on"
    where = v.mount()
    (where / "T-rw.txt").write_text("from the PC")
    assert (v.remount() / "T-rw.txt").read_text() == "from the PC"
    v.take()


@pytest.mark.test_app
@each_volume
def test_pc_access_off(storage, spec, uart):
    """Writes a file on the Volume below as a PC, then turns PC Access off: the drive
    has no medium again, the board mounts the Volume no sooner than 2 s after the PC's
    last write, and reads the file right.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    where = v.give()
    (where / "T-off.bin").write_bytes(pattern(50_000, 3))
    v.unmount()
    last_write = time.time()
    v.pc_access(False)
    v.wait_state("GTE")
    assert time.time() - last_write >= 1.9
    v.wait_medium(False)
    assert v.read("T-off.bin").crc == zlib.crc32(pattern(50_000, 3))


@pytest.mark.test_app
@each_volume
def test_pc_access_off_waits_for_writes(storage, spec):
    """Turns PC Access off for the Volume below while the PC is still writing 3 MiB: the
    board waits for the PC to finish, the whole file is there, and Linux finds nothing
    wrong with the filesystem (fsck).

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    v.pc_access(True)
    v.fsck(repair=True)
    where = v.mount()
    data = pattern(3 * MIB, 17)

    def write():
        with open(where / "T-late.bin", "wb", buffering=0) as f:
            for i in range(0, len(data), 64 * 1024):
                end = i + 64 * 1024
                f.write(data[i:end])
                os.fsync(f.fileno())

    t = threading.Thread(target=write)
    t.start()
    time.sleep(1)
    assert t.is_alive(), "the write was over before PC Access was switched off"
    v.pc_access(False)
    v.wait_state("Releasing", 1)
    t.join(60)
    v.unmount()
    v.wait_state("GTE", 40)
    assert v.read("T-late.bin").crc == zlib.crc32(data)
    v.give()
    v.fsck()
    v.take()


@pytest.mark.test_app
@each_volume
def test_release_has_a_limit(storage, spec):
    """Turns PC Access off for the Volume below while the PC keeps writing every 0.2 s:
    the board takes the Volume back 28 to 35 s later.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    where = v.give()
    stop = threading.Event()

    def write():
        with open(where / "T-on.bin", "wb", buffering=0) as f:
            try:
                while not stop.is_set():
                    f.seek(0)
                    f.write(os.urandom(4096))
                    os.fsync(f.fileno())
                    time.sleep(0.2)
            except OSError:
                pass

    t = threading.Thread(target=write)
    t.start()
    try:
        time.sleep(1)
        v.pc_access(False)
        t0 = time.time()
        v.wait_state("GTE", 40)
        assert 28 <= time.time() - t0 <= 35
    finally:
        stop.set()
        t.join(60)
    v.unmount()


@pytest.mark.test_app
@each_volume
def test_pc_access_back_on_while_releasing(storage, spec):
    """Turns PC Access off for the Volume below, then straight back on while it is being
    released: the PC keeps its medium and can still write to it.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    where = v.give()
    v.pc_access(False)
    v.wait_state("Releasing", 1)
    v.pc_access(True)
    time.sleep(3)
    assert v.state == "PC" and v.sectors() > 0
    (where / "T-still.txt").write_text("still the PC's")
    assert (v.remount() / "T-still.txt").read_text() == "still the PC's"
    v.take()


@pytest.mark.test_app
@each_volume
def test_medium_changed_seen(storage, spec):
    """Five times, changes a file on the Volume below through the board with PC Access
    off, then turns it on and reads the file on Linux: Linux reads the new content each
    time, not what it had cached.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    for i in range(5):
        v.remove("T-seen.bin")
        assert v.create("T-seen.bin", 20_000, 100 + i).error == "OK"
        where = v.give()
        assert (where / "T-seen.bin").read_bytes() == pattern(20_000, 100 + i), i
        v.take()


def test_pc_access_resets_at_start(scpi_board, uart):
    """With the real EEPROM, turns PC Access on for both Volumes, then restarts
    (SYST:REB), turns it on again and resets the board through SWD: after each, PC
    Access is off and the drives show no medium."""
    s = scpi_board(env=TEST_ENV, unlock=True)
    vols = [Vol(s, spec) for spec in VOLUMES]
    for v in vols:
        v.pc_access(True)
    uart.clear()
    s.write("SYST:REB")
    s = reopen(uart, s)
    try:
        for spec in VOLUMES:
            assert s.parameter(SERVICE, spec.id("PcAccess")) == "0"
            Vol(s, spec).pc_access(True)
    finally:
        s.close()
    uart.clear()
    reset_board()
    wait_gone(cdc_path(product(), board_uid()))
    uart.wait_for(CONFIGURED_RE, ENUM_TIMEOUT)
    wait_until("CDC port", lambda: Path(cdc_path(product(), board_uid())).exists(), 10)
    s = Scpi(cdc_path(product(), board_uid()))
    for spec in VOLUMES:
        assert s.parameter(SERVICE, spec.id("PcAccess")) == "0"
        assert Vol(s, spec).sectors() == 0
    s.close()


@pytest.mark.test_app
@each_volume
def test_pc_access_survives_removal(storage, spec):
    """With PC Access on for the Volume below, removes and refits the medium: PC Access
    stays on and the PC gets the medium back and can write to it.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    v.pc_access(True)
    v.wait_medium(True)
    v.unmount()
    v.detect(False)
    v.wait_state("Absent")
    v.wait_medium(False)
    v.detect(True)
    v.wait_state("PC")
    v.wait_medium(True)
    assert v.s.parameter(SERVICE, spec.id("PcAccess")) == "1"
    (v.mount() / "T-back.txt").write_text("back")
    v.take()


@pytest.mark.test_app
@each_volume
def test_pc_eject(storage, spec):
    """Ejects the Volume below on the PC: the drive has no medium, PC Access stays on
    and the board doesn't take it back. Turning PC Access off then gives it to the board
    at once, with the PC's file there; on again, the PC has it.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    where = v.give()
    (where / "T-eject.txt").write_text("x" * 100)
    v.unmount()
    subprocess.run(["sync"], check=False)
    r = subprocess.run(["eject", v.raw()], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    v.wait_medium(False)
    time.sleep(3)
    assert v.state == "PC" and v.status("PcAccessActive") == "1"
    assert v.create("T-x.bin", 1).error == "PC Access is on"
    v.pc_access(False)
    v.wait_state("GTE", 3)
    assert v.listing()["T-eject.txt"] == 100
    v.pc_access(True)
    v.wait_medium(True)
    v.take()


@pytest.mark.test_app
@each_volume
def test_bytes_used_while_pc_owns(storage, spec):
    """Writes an 8 MiB file to the Volume below as a PC: bytes used over SCPI follows
    within 70 s, and the board's looking writes nothing (the drive's first 4 MiB, which
    hold the start of the FATs, are unchanged).

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    where = v.give()
    before = v.used
    (where / "T-pcused.bin").write_bytes(pattern(8 * MIB, 5))
    v.unmount()
    dev = v.raw()
    with open(dev, "rb") as f:
        image = f.read(4 * MIB)
    wait_until("bytes used follows", lambda: v.used >= before + 8 * MIB, 70, 1)
    with open(dev, "rb") as f:
        os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        assert f.read(4 * MIB) == image
    v.take()


@pytest.mark.test_app
@each_volume
def test_pc_writes(storage, spec):
    """Writes 16 MiB of random data to the Volume below on Linux, remounts and reads it
    back, then reads it through the board: both reads are the same as what was written.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    where = v.give()
    data = os.urandom(16 * MIB)
    (where / "T-16m.bin").write_bytes(data)
    where = v.remount()
    assert (where / "T-16m.bin").read_bytes() == data
    v.take()
    assert v.read("T-16m.bin").crc == zlib.crc32(data)


def write_speed(path: Path, data: bytes) -> float:
    """KiB/s, with everything on the drive before the clock stops."""
    t0 = time.time()
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return len(data) / 1024 / (time.time() - t0)


@pytest.mark.test_app
@each_volume
def test_throughput_write(storage, spec):
    """Writes 8 MiB to the Volume below from the PC, with fsync: at least 400 KiB/s.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    where = v.give()
    speed = write_speed(where / "T-speed.bin", os.urandom(8 * MIB))
    v.take()
    print(f"write {speed:.0f} KiB/s")
    assert speed >= 400


@pytest.mark.test_app
@each_volume
def test_throughput_read(storage, spec):
    """Reads an 8 MiB file the board wrote from the Volume below on the PC: it is right,
    at the speed below or more.

    | Case | Volume | Speed |
    |---|---|---|
    | sd | the SD card | 500 KiB/s |
    | usb | the USB stick | 450 KiB/s |
    """
    v = storage(spec)
    assert v.create("T-speed.bin", 8 * MIB, 3).error == "OK"
    where = v.give()
    t0 = time.time()
    data = (where / "T-speed.bin").read_bytes()
    speed = len(data) / 1024 / (time.time() - t0)
    v.take()
    print(f"read {speed:.0f} KiB/s")
    assert data == pattern(8 * MIB, 3)
    assert speed >= spec.read_kib


class Busy:
    """Reads and writes files on both drives until stopped."""

    def __init__(self, vols: list[Vol]):
        self.wheres = [v.give() for v in vols]
        self.stop = False
        self.errors: list[str] = []
        self.bytes = [0] * len(vols)
        self.threads = [
            threading.Thread(target=self._run, args=(i,)) for i in range(len(vols))
        ]
        for t in self.threads:
            t.start()

    def _run(self, i: int):
        path = self.wheres[i] / "T-busy.bin"
        try:
            while not self.stop:
                data = os.urandom(MIB)
                with open(path, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                drop_caches(path)
                if path.read_bytes() != data:
                    self.errors.append(f"drive {i}: read back wrong")
                self.bytes[i] += 2 * MIB
        except OSError as e:
            self.errors.append(f"drive {i}: {e}")

    def finish(self):
        self.stop = True
        for t in self.threads:
            t.join(60)
        assert self.errors == []
        print(f"bytes moved: {self.bytes}")
        assert all(b > 0 for b in self.bytes)


@pytest.mark.test_app
def test_both_drives_at_once(both, uart):
    """Reads and writes both drives from the PC for 60 s: no errors or Warnings, and no
    task misses its watchdog check-in."""
    busy = Busy(both)
    time.sleep(60)
    busy.finish()
    for v in both:
        v.take()
    assert not both[0].s.warnings_active()
    check_tasks(uart)


@pytest.mark.test_app
@needs_network
def test_pc_connected_status(scpi_board, uart):
    """Reads STORAGE's pcConnected over TCP while the PC deconfigures and configures the
    board's USB device: it is 1 while configured and 0 once deconfigured."""
    n = start_net(scpi_board, uart)
    assert n.usb.status(SERVICE, "pcConnected") == "1"
    n.free_session()
    c = n.tcp()
    set_configuration(0)
    try:
        wait_until("pcConnected 0", lambda: c.status(SERVICE, "pcConnected") == "0", 5)
    finally:
        set_configuration(1)
    wait_until("pcConnected 1", lambda: c.status(SERVICE, "pcConnected") == "1", 15)
    c.close()


@pytest.mark.test_app
@each_volume
def test_restart_during_transfer(storage, spec, uart):
    """Restarts the board (SYST:REB) while the PC is writing to the Volume below: the
    PC's write fails, the board comes back with the Volume usable, and Linux can check
    it and write to it again.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    where = v.give()
    failed: list[OSError] = []

    def write():
        try:
            with open(where / "T-reb.bin", "wb", buffering=0) as f:
                for _ in range(400):
                    f.write(os.urandom(64 * 1024))
                    os.fsync(f.fileno())
        except OSError as e:
            failed.append(e)

    t = threading.Thread(target=write)
    t.start()
    time.sleep(1)
    uart.clear()
    v.s.write("SYST:REB")
    t.join(60)
    assert failed, "the PC's write didn't fail"
    old = v.s
    for line in Path("/proc/self/mounts").read_text().splitlines():
        if line.split()[1] == str(where):
            subprocess.run(["udisksctl", "unmount", "-b", line.split()[0], "--force"])
    v.s = reopen(uart, old)
    v.s.ok('DIAG:UNL "GTE-ENGINEERING"')
    wait_until("mounted or unusable", lambda: v.state != "Absent", 15)
    assert v.state == "GTE", v.state
    v.pc_access(True)
    v.fsck(repair=True)
    where = v.mount()
    (where / "T-again.txt").write_text("again")
    v.take()
    assert v.listing()["T-again.txt"] == 5
    v.s.close()


def scsi_read10(dev: str, block: int, count: int) -> int:
    """READ(10) straight to the drive (SG_IO), past Linux's own size check. Returns
    the SCSI status."""
    cdb = ctypes.create_string_buffer(
        struct.pack(">BBIBHB", 0x28, 0, block, 0, count, 0)
    )
    data = ctypes.create_string_buffer(512 * count)
    sense = ctypes.create_string_buffer(32)
    header = struct.pack(
        "iiBBHIPPPIIiPBBBBHHiII",
        ord("S"),
        -3,  # from the device
        10,
        32,
        0,
        512 * count,
        ctypes.addressof(data),
        ctypes.addressof(cdb),
        ctypes.addressof(sense),
        10000,
        0,
        0,
        0,
        *([0] * 9),
    )
    buffer = bytearray(header)
    with open(dev, "rb", buffering=0) as f:
        fcntl.ioctl(f, 0x2285, buffer)
    return buffer[struct.calcsize("iiBBHIPPPIIiP")]


@pytest.mark.test_app
@each_volume
def test_read_past_the_end(storage, spec):
    """With PC Access on, sends SCSI reads straight to the Volume below: reading the
    block after the last, or two blocks from the last, fails; reading the last and the
    first block works; and there is no Warning and the medium stays.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    v.pc_access(True)
    dev = v.raw()
    blocks = v.sectors()
    assert scsi_read10(dev, blocks - 1, 1) == 0
    assert scsi_read10(dev, blocks, 1) != 0
    assert scsi_read10(dev, blocks - 1, 2) != 0
    assert scsi_read10(dev, 0, 1) == 0
    assert v.state == "PC" and v.sectors() == blocks
    assert not v.s.warnings_active()
    v.take()


# ------------------------------------------------------------------- manual


@pytest.mark.test_app
@pytest.mark.manual
@each_volume
def test_real_removal(storage, spec, uart):
    """A person pulls out the real Volume below, then refits it: it goes Absent, then is
    the board's again, with no Warning.

    | Case | Volume |
    |---|---|
    | sd | the SD card (drive 0) |
    | usb | the USB stick (drive 1) |
    """
    v = storage(spec)
    print(f"\n>>> Remove the {spec.label}")
    v.wait_state("Absent", 60)
    print(f">>> Refit the {spec.label}")
    v.wait_state("GTE", 60)
    assert not v.s.warnings_active()
