"""The Volumes (Build: Storage - Volumes and pass-through, issue #47): the SD card
and the USB stick, their space, and the file API the firmware writes through.

The media fitted must be usable; nothing here erases them except
test_unusable_volume and test_full, which need the marker (storage_common.MARKER).
"""

import os
import subprocess
import time
import zlib

import pytest

from gte_fixtures import DIAG_KEY, TEST_ENV, openocd, reopen
from lcd import goto_page, local_operation, presses, read_state, wait_page
from storage_common import (
    MIB,
    SD,
    USB,
    VOLUMES,
    Vol,
    clean,
    each_volume,
    pattern,
    storage,
    wait_until,
)
from test_scpi_diag import check_stacks

__all__ = ["storage"]
pytestmark = [pytest.mark.hardware, pytest.mark.storage2]

LATE = r"missed its check-in"
HEAP_MARGIN = 32 * 1024  # the least the heap may get down to (issue #77)
GPIOD_MODER, GPIOD_ODR = 0x58020C00, 0x58020C14
VBUS_FAULT_PIN = 15


def check_tasks(uart):
    assert not uart.lines_matching(LATE), "a Service missed its watchdog check-in"


@pytest.mark.test_app
@each_volume
def test_detected(storage, uart, spec):
    """Boots with the Volume below and reads its size and use over SCPI and the boot
    log, then compares them with Linux's view through PC Access: the Volume is the
    board's, its block count, total size and used space match Linux's, and for the USB
    stick it shows as connected.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |

    The Volumes are from issue #47. Only test_unusable_volume and test_full erase the
    media."""
    v = storage(spec)
    v.pc_access(True)
    v.fsck(repair=True)  # whatever an earlier test's removals and restarts left
    v.take()
    used, total = v.used, v.total
    uart.wait_for(rf"\[STORAGE\].*{spec.label}: .*blocks x 512 B = \d+ MiB", 1)
    if spec is USB:
        assert v.s.status("STORAGE", "usbStickConnected") == "1"
        uart.wait_for(r"\[USB_HOST\].*USB stick connected", 1)
    m = uart.wait_for(rf"{spec.label}: .*?(\d+) blocks x 512 B", 1)
    blocks = int(m.group(1))
    where = v.give()
    st = os.statvfs(where)
    assert v.sectors() == blocks
    assert total == st.f_blocks * st.f_frsize
    assert abs(used - (st.f_blocks - st.f_bfree) * st.f_frsize) <= 2 * st.f_frsize
    v.take()


@pytest.mark.test_app
@each_volume
def test_bytes_used_follows_writes(storage, spec):
    """Writes a 1 MiB file to the Volume below through the test Application, then
    removes it: bytes used over SCPI rises by 1 MiB (to the cluster) and falls back, and
    the LCD's Storage page shows the size to within 5 %.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec)
    before = v.used
    assert v.create("T-used.bin", MIB).error == "OK"
    # It may rise part way first: the Volume task counts it while the job writes.
    wait_until("bytes used rises by 1 MiB", lambda: v.used - before >= MIB, 5)
    assert v.used - before <= MIB + 256 * 1024
    assert v.remove("T-used.bin") == "OK"
    wait_until("bytes used falls", lambda: v.used == before, 5)
    wait_page()
    local_operation(v.s)
    goto_page("Storage")
    shown = read_state().row(f"{spec.label} size")
    value, unit = shown.split()
    scale = {"MiB": MIB, "GiB": 1024 * MIB, "TiB": 1024 * 1024 * MIB}[unit]
    assert abs(float(value) * scale - v.total) <= 0.051 * scale


@pytest.mark.test_app
@each_volume
def test_file_api(storage, spec, uart):
    """Creates, appends to, reads back and lists a 4 MiB file on the Volume below
    through the test Application, and makes, uses and removes a folder: the content and
    sizes are right, a second create of the same name is refused, and no task misses its
    watchdog check-in.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec)
    data = pattern(4 * MIB, 7) + pattern(100_001, 9)
    j = v.create("T-api.bin", 4 * MIB, 7)
    assert (j.error, j.bytes, j.crc) == ("OK", 4 * MIB, zlib.crc32(pattern(4 * MIB, 7)))
    assert v.append("T-api.bin", 100_001, 9).error == "OK"
    j = v.read("T-api.bin")
    assert (j.error, j.bytes, j.crc) == ("OK", len(data), zlib.crc32(data))
    assert v.listing()["T-api.bin"] == len(data)
    assert v.create("T-api.bin", 10).error == "Exists"
    assert v.call("MKD", "T-dir") == "OK"
    assert v.create("T-dir/a.txt", 5).error == "OK"
    assert v.listing("T-dir") == {"a.txt": 5}
    assert v.remove("T-dir/a.txt") == "OK" and v.remove("T-dir") == "OK"
    check_tasks(uart)


@pytest.mark.test_app
@each_volume
def test_files_seen_by_pc(storage, spec):
    """Writes a file on the Volume below through the test Application and reads it on
    Linux, then writes one on Linux and reads it through the Application: both have the
    right content.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec)
    assert v.create("T-gte.bin", MIB + 3, 11).error == "OK"
    where = v.give()
    assert (where / "T-gte.bin").read_bytes() == pattern(MIB + 3, 11)
    data = pattern(MIB + 77, 13)
    (where / "T-pc.bin").write_bytes(data)
    v.take()
    j = v.read("T-pc.bin")
    assert (j.error, j.bytes, j.crc) == ("OK", len(data), zlib.crc32(data))


@pytest.mark.test_app
def test_both_volumes_at_once(storage, uart):
    """Writes a 4 MiB file to both Volumes at the same time: both are right, no task
    misses its watchdog check-in, every task's stack still has room to spare, and the
    heap never came within 32 KiB of running out.

    The stack and heap measurements are from issue #77."""
    sd = storage(SD)
    usb = storage(USB, sd.s)
    vols = [sd, usb]
    for i, v in enumerate(vols):
        v.start("CRE", "T-both.bin", 4 * MIB, 21 + i)
    for i, v in enumerate(vols):
        assert v.wait_job(120).error == "OK"
    for i, v in enumerate(vols):
        assert v.read("T-both.bin").crc == zlib.crc32(pattern(4 * MIB, 21 + i))
    check_tasks(uart)
    sd.s.ok(f'DIAG:UNL "{DIAG_KEY}"')
    check_stacks(sd.s)
    lowest = int(sd.s.status("CORE", "heapLowest"))
    assert lowest >= HEAP_MARGIN, f"the heap came within {lowest} B of running out"


@pytest.mark.test_app
def test_heap_lowest_follows_storage_jobs(storage):
    """Resets CORE's lowest free heap (DIAG:MEM:RES), then writes a file to both Volumes
    at once: the lowest starts again near the free heap, falls by at least 20 KiB (each
    job's stack and buffer), never rises, and stays below the free heap afterwards."""
    sd = storage(SD)
    usb = storage(USB, sd.s)
    s = sd.s
    s.ok(f'DIAG:UNL "{DIAG_KEY}"')
    s.ok("DIAG:MEM:RES")
    free = int(s.status("CORE", "heapFree"))
    assert int(s.status("CORE", "heapLowest")) > free - 4096
    for i, v in enumerate([sd, usb]):
        v.start("CRE", "T-heap.bin", 1 * MIB, 31 + i)
    for v in [sd, usb]:
        assert v.wait_job(60).error == "OK"
    lowest = int(s.status("CORE", "heapLowest"))
    assert lowest <= free - 20 * 1024
    assert int(s.status("CORE", "heapLowest")) <= lowest
    assert int(s.status("CORE", "heapFree")) > lowest


@pytest.mark.test_app
@each_volume
def test_file_names_refused(storage, spec):
    """Asks the test Application for files on the Volume below by names that can't work:
    a "?" or a drive number gives "Bad name", 256 characters "Name too long", and a
    missing file or folder "Not found".

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |

    One test, not one per name: each name is a single request, and the message says
    which failed (issue #83).
    """
    v = storage(spec)
    assert v.create("T-?.bin", 1).error == "Bad name"
    assert v.create("1:/T-x.bin", 1).error == "Bad name"
    assert v.create("@256", 1).error == "Name too long"
    assert v.create("T-no-such-dir/x.bin", 1).error == "Not found"
    assert v.read("T-missing.bin").error == "Not found"
    assert v.remove("T-missing.bin") == "Not found"
    assert v.s.errors() == []


@pytest.mark.test_app
@each_volume
def test_open_file_limit(storage, spec):
    """Opens 11 files at once on the Volume below through the test Application, then a
    12th: the 11 open, and the 12th is refused with "Too many open files" until they are
    closed.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec)
    for i in range(11):
        assert v.call("HOLD", f"T-{i}.txt") == "OK"
    assert v.call("HOLD", "T-11.txt") == "Too many open files"
    assert v.call("HOLD:CLOS") == "OK"
    assert v.call("HOLD", "T-11.txt") == "OK"
    assert v.call("HOLD:CLOS") == "OK"
    assert v.s.errors() == []


@pytest.mark.test_app
@each_volume
def test_open_file_protected(storage, spec):
    """Opens T-0.txt for writing on the Volume below through the test Application, then
    tries to remove it and to open it again as t-0.TXT and //T-0.txt: each is refused,
    as a file has one writer at a time.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec)
    assert v.call("HOLD", "T-0.txt") == "OK"
    assert v.remove("T-0.txt") == "Refused"
    assert v.call("HOLD", "t-0.TXT") == "Refused"
    assert v.call("HOLD", "//T-0.txt") == "Refused"
    assert v.call("HOLD:CLOS") == "OK"
    assert v.s.errors() == []


@pytest.mark.test_app
@each_volume
def test_pc_access_closes_files(storage, spec):
    """Turns PC Access on for the Volume below while the test Application has a file
    open: writing to it and creating another give "PC Access is on"; with PC Access off
    again the file is closed, and has what was written before.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec)
    assert v.call("HOLD", "T-0.txt") == "OK"
    assert v.call("HOLD:WRIT") == "OK"
    v.give()
    assert v.call("HOLD:WRIT") == "PC Access is on"
    assert v.create("T-pc.bin", 1).error == "PC Access is on"
    v.take()
    assert v.call("HOLD:WRIT") == "Closed"
    v.call("HOLD:CLOS")
    assert v.listing()["T-0.txt"] == 5
    assert v.s.errors() == []


@pytest.mark.test_app
@each_volume
def test_create_while_absent(storage, spec):
    """Removes the Volume below, then creates a file on it through the test Application:
    it is refused with "Absent", and the error queue stays empty.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec)
    v.detect(False)
    v.wait_state("Absent")
    assert v.create("T-x.bin", 1).error == "Absent"
    v.detect(True)
    v.ready()
    assert v.s.errors() == []


@pytest.mark.test_app
def test_longest_name(storage):
    """Creates, lists and removes a file with a 200-character name on the SD card: each
    works.

    A name over FAT's 255 can't be sent, as SCPI lines end at 255 characters."""
    v = storage(SD)
    name = "T-" + "x" * 194 + ".bin"
    assert v.create(name, 10, 3).error == "OK"
    assert v.listing()[name] == 10
    assert v.remove(name) == "OK"


@pytest.mark.test_app
@each_volume
def test_long_and_unicode_names(storage, spec):
    """Writes a long name with spaces and a non-ASCII name on the Volume below on Linux:
    both list with the right sizes and read back right through the test Application.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec)
    where = v.give()
    names = ["T-a fairly long name, with spaces and more than 8.3.txt", "T-µÅ温度.txt"]
    for i, name in enumerate(names):
        (where / name).write_bytes(pattern(1000 + i, 31 + i))
    v.take()
    listing = v.listing()
    for i, name in enumerate(names):
        assert listing[name] == 1000 + i
        assert v.read(name).crc == zlib.crc32(pattern(1000 + i, 31 + i))


@pytest.mark.test_app
@each_volume
def test_removed_and_inserted(storage, spec, uart):
    """Removes and refits the Volume below 10 times with a file open: removed, it is
    Absent with 0 bytes, and the open file's next write fails cleanly; refitted, it is
    usable without a restart and the file has what was written. There is no Warning, and
    the USB stick really disconnects (VBUS off).

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec)
    for i in range(10):
        assert v.call("HOLD", f"T-held{i}.txt") == "OK"
        assert v.call("HOLD:WRIT") == "OK"
        v.detect(False)
        v.wait_state("Absent")
        assert (v.used, v.total) == (0, 0)
        if spec is USB:
            assert v.s.status("STORAGE", "usbStickConnected") == "0"
        assert v.call("HOLD:WRIT") == "Absent"
        assert v.call("HOLD:CLOS") == "Absent"
        v.detect(True)
        v.ready()
        assert v.listing()[f"T-held{i}.txt"] == 5
    assert not v.s.warnings_active()
    check_tasks(uart)


@pytest.mark.test_app
@each_volume
def test_removal_during_write(storage, spec, uart):
    """Removes the Volume below part-way through writing a 64 MiB file: the writer gets
    one error, SCPI goes on answering, there is no Fatal Error, reset or Warning, and
    once refitted the Volume works.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec)
    v.start("CRE", "T-cut.bin", 64 * MIB, 5)
    wait_until("some written", lambda: v.job().bytes > MIB, 20)
    v.detect(False)
    assert v.s.query("*IDN?").startswith("M0WUT,")
    j = v.wait_job(20)
    assert j.error in ("Absent", "I/O error") and j.bytes < 64 * MIB
    v.wait_state("Absent")
    v.detect(True)
    v.ready()
    assert v.remove("T-cut.bin") in ("OK", "Not found")
    assert v.create("T-after.bin", MIB, 6).error == "OK"
    assert v.read("T-after.bin").crc == zlib.crc32(pattern(MIB, 6))
    check_tasks(uart)
    assert not v.s.warnings_active() and v.s.errors() == []


def force_vbus_fault(s, uart):
    """Holds the USB power switch's fault pin low, and waits for its Warning."""
    bit = 1 << VBUS_FAULT_PIN
    mode = 3 << (2 * VBUS_FAULT_PIN)
    output = 1 << (2 * VBUS_FAULT_PIN)
    openocd(
        f"init; mmw {GPIOD_ODR:#x} 0 {bit:#x}; "
        f"mmw {GPIOD_MODER:#x} {output:#x} {mode:#x}; shutdown"
    )
    uart.wait_for(r"\[USB_HOST\].*WARNING\t1001\t", 3)
    assert s.warnings_active()
    assert [e[0] for e in s.errors()] == [1001]


def release_vbus_fault():
    openocd(f"init; mmw {GPIOD_MODER:#x} 0 {3 << (2 * VBUS_FAULT_PIN):#x}; shutdown")


def test_vbus_fault(scpi_diag, uart):
    """Forces the USB power switch's fault pin low over SWD, then releases it: Warning
    1001 is raised and the Status Value vbusFault reads 1 while the pin is low, and the
    Warning clears once it is released."""
    s = scpi_diag
    force_vbus_fault(s, uart)
    assert s.status("USB_HOST", "vbusFault") == "1"
    release_vbus_fault()
    wait_until("Warning 1001 clears", lambda: not s.warnings_active(), 3)
    assert s.errors() == []


def test_vbus_fault_raised_again(scpi_diag, uart):
    """Forces the USB power switch's fault pin low over SWD and clears Warning 1001 from
    the LCD's Warnings page: it is raised again within 3 s, as the fault is still
    there."""
    s = scpi_diag
    force_vbus_fault(s, uart)
    wait_page()
    local_operation(s)
    goto_page("Warnings")
    presses([4, 3])  # Edit, Clear
    wait_until("raised again", lambda: 1001 in [e[0] for e in s.errors()], 3)


def test_vbus_fault_with_vbus_off(scpi_diag, uart):
    """Forces the USB power switch's fault pin low over SWD, then turns the USB stick's
    5 V supply (VBUS) off and on: Warning 1001 clears with it off, and returns with it
    on."""
    s = scpi_diag
    force_vbus_fault(s, uart)
    s.write("DIAG:USBH:VBUS 0")
    wait_until("Warning 1001 clears", lambda: not s.warnings_active(), 3)
    s.write("DIAG:USBH:VBUS 1")
    wait_until("Warning 1001 returns", s.warnings_active, 3)
    assert [e[0] for e in s.errors()] == [1001]


@pytest.mark.test_app
def test_boot_without_media(scpi_board, uart):
    """Boots with neither Volume fitted: both are Absent with no Warning and SCPI works
    as usual; fitted afterwards, both become the board's."""
    s = scpi_board(scenario="no_media", unlock=True)
    time.sleep(3)
    assert [Vol(s, spec).state for spec in VOLUMES] == ["Absent", "Absent"]
    assert s.status("STORAGE", "usbStickConnected") == "0"
    assert not s.warnings_active()
    assert s.query("*IDN?").startswith("M0WUT,")
    for spec in VOLUMES:
        s.ok(f"{spec.detect} 1")
        Vol(s, spec).ready()
    check_tasks(uart)


@pytest.mark.test_app
@each_volume
def test_unusable_volume(storage, spec):
    """Erases the filesystem of the Volume below: it becomes "Unusable: no filesystem"
    with one Warning (raised again if cleared), files are refused, PC Access still
    works, and a Format makes it usable and clears the Warning.

    | Case | Volume | Warning |
    |---|---|---|
    | sd | the SD card | 801 |
    | usb | the USB stick | 802 |
    """
    v = storage(spec)
    v.require_test_media()
    s = v.s
    v.pc_access(True)
    dev = v.raw()
    v.unmount()
    with open(dev, "r+b", buffering=0) as f:
        f.write(bytes(MIB))
        os.fsync(f.fileno())
    v.pc_access(False)
    v.wait_state("Unusable: no filesystem")
    code = 801 if spec is SD else 802
    assert [e[0] for e in s.errors()] == [code]
    assert s.warnings_active()
    assert v.create("T-x.bin", 1).error == "Unusable"
    wait_page()
    local_operation(s)
    goto_page("Warnings")
    presses([4, 3])  # Edit, Clear: raised again, as it's still unusable
    wait_until("raised again", lambda: code in [e[0] for e in s.errors()], 3)
    v.wait_medium(False)
    v.pc_access(True)
    v.wait_medium(True)
    v.pc_access(False)
    v.wait_state("Releasing")
    v.wait_state("Unusable: no filesystem")
    assert [e[0] for e in s.errors()] == [code]
    v.start_format()
    v.wait_format()
    v.restore_marker()
    v.wait_state("GTE")
    assert not s.warnings_active()


@pytest.mark.test_app
@each_volume
def test_full(storage, spec):
    """Puts a 16 MiB filesystem on the Volume below and writes a 32 MiB file: the write
    stops with "Volume full", keeping what fitted; a further write is refused the same
    way; and once the file is removed a new one can be written. The Volume is formatted
    afterwards.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec)
    v.require_test_media()
    v.needs_format = True
    v.pc_access(True)
    dev = v.raw()
    v.unmount()
    with open(dev, "r+b", buffering=0) as f:
        f.write(bytes(MIB))
    r = subprocess.run(
        ["/usr/sbin/mkfs.fat", "-I", "-F", "16", dev, str(16 * 1024)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    subprocess.run(["sync"], check=False)
    v.pc_access(False)
    v.wait_state("GTE")
    v.start("CRE", "T-full.bin", 32 * MIB, 3)
    j = v.wait_job(300)
    assert j.error == "Volume full" and j.bytes < 17 * MIB
    v.start("CRE", "T-more.bin", MIB, 4)
    assert v.wait_job(60).error == "Volume full"
    assert v.remove("T-full.bin") == "OK"
    v.remove("T-more.bin")
    assert v.create("T-again.bin", MIB).error == "OK"
    v.start_format()
    v.wait_format()
    v.needs_format = False
    v.restore_marker()


@pytest.mark.test_app
@each_volume
def test_restart_keeps_files(storage, spec, uart, scpi_board):
    """With the real EEPROM, writes to a file on the Volume below and restarts
    (SYST:REB) with it still open: what was written is there after the restart.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = storage(spec, env=TEST_ENV)
    assert v.call("HOLD", "T-reb.txt") == "OK"
    assert v.call("HOLD:WRIT") == "OK"
    v.s.check_queue_at_end = False
    uart.clear()
    v.s.write("SYST:REB")
    v.s = reopen(uart, v.s)
    v.ready()
    assert v.listing()["T-reb.txt"] == 5
    clean(v)
    v.s.close()
