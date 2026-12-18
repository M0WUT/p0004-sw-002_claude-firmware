"""Fuzzing the USB device port: SCPI on the CDC port, control requests, and the mass
storage interface's Bulk-Only Transport. How it works, and how to repeat a failure, is
in fuzz_common.py.

The control and storage tests talk to the interfaces directly (pyusb, over usbfs), with
Linux's own drivers detached, as those would never send most of this. No WRITE (10) is
ever sent while a drive has a medium.
"""

from __future__ import annotations

import contextlib
import os
import random
import struct
import subprocess
import threading
import time
from collections.abc import Iterator

import pytest
import serial
import usb.core
import usb.util

from gte_fixtures import USB_PID, USB_VID, Scpi, board_uid
from fuzz_common import (
    BAD_COMMANDS,
    Fuzz,
    Memory,
    core_headers,
    fuzz,
    mangled_line,
    random_bytes,
    resync,
    run_bad_commands,
)
from storage_common import SD, erasable, storage, wait_until

__all__ = ["erasable", "fuzz", "storage"]
pytestmark = pytest.mark.hardware

WARM_UP = 50  # cases before the heap is first read (fuzz_common.Memory)


# ------------------------------------------------------------------------ SCPI


def run_lines(f: Fuzz, s: Scpi, make, count: int):
    """`count` inputs on the CDC port, each followed by a plain query."""
    s.check_queue_at_end = False
    memory = None
    for i, rng in f.cases(count):
        data = make(rng)
        f.sent(data)
        s.port.write(data)
        resync(f, s, rng)
        if i == WARM_UP:
            memory = Memory.of(s)
    if memory:
        memory.check(s)


@pytest.mark.scpi1
def test_usb_random_bytes(scpi, fuzz: Fuzz):
    """Sends 1,000 bursts of up to 800 random bytes to the SCPI port over USB: after
    each one a plain query still gets the right answer, and the board doesn't restart,
    log an error or lose memory."""
    run_lines(fuzz, scpi, random_bytes, 1000)


@pytest.mark.scpi1
def test_usb_mangled_commands(scpi, fuzz: Fuzz):
    """Sends 2,000 lines of real SCPI commands over USB with random arguments, most then
    damaged (characters changed, lost, repeated or added): after each one a plain query
    still gets the right answer, and the board doesn't restart, log an error or lose
    memory.

    Commands that restart the board, erase a medium or make a sound are left out."""
    headers = core_headers()
    run_lines(fuzz, scpi, lambda rng: mangled_line(rng, headers), 2000)


@pytest.mark.test_app
@pytest.mark.scpi1
@pytest.mark.parametrize("kind", list(BAD_COMMANDS))
def test_usb_bad_commands(scpi, fuzz: Fuzz, kind):
    """Sends 100 real SCPI commands over USB, each wrong in the way below: every one
    gives the error below and no reply, and no setting changes.

    | Case | What is wrong | Example | Error |
    |---|---|---|---|
    | missing | too few arguments, or none | *ESE | -109 |
    | too-many | 1 to 12 arguments more than it takes | *ESE 17,1 | -108 |
    | delimiter | the wrong separator | *ESE:17 | -113, -109, -104 or -224 |
    | negative | a negative number where none is possible | *ESE -5 | -222 |
    | letters | letters in a number, or instead of one | *ESE 1g7 | -104 |
    | range | a number too big, by 1 up to 2^62 | *ESE 256 | -222 |
    | step | a number between two steps | count 12 (its step is 5) | -224 |
    | quoting | quotes missing, not closed, or not wanted | *ESE "17" | -104 |
    | choice | a word that isn't one of the choices | mode FASTER | -224 or -104 |
    | colour | not # and six hex digits | "#E1X70C" | -224 |
    | address | not an IPv4 address | 10.1.256.3 | -104 |
    | text | text too long, or with a character not allowed | "Fu(zz" | -222 or -224 |
    | channel | a channel that isn't there | TEST:CHAN5:VAL? | -114 or -113 |
    | name | an unknown Service, parameter or Status Value | "counX" | -224 |
    | command | an unknown keyword | *ESEgg 17 | -113 |
    | too-long | a line of 256 to 20,000 characters | *ESE 1;*WAI;*WAI... | -363 |
    | query-only | setting what is only read, or the reverse | *IDN 1 | -113 or -224 |
    """
    run_bad_commands(fuzz, scpi, kind)


# ------------------------------------------------------------------- raw access


class Raw:
    """Some of the board's USB interfaces, taken from Linux's drivers."""

    def __init__(self, interfaces: tuple[int, ...]):
        self.interfaces = interfaces
        found = usb.core.find(
            idVendor=USB_VID,
            idProduct=USB_PID,
            custom_match=lambda d: d.serial_number == board_uid(),
        )
        assert isinstance(found, usb.core.Device), "the board isn't on USB"
        self.dev = found
        for n in interfaces:
            if self.dev.is_kernel_driver_active(n):
                self.dev.detach_kernel_driver(n)
        for n in interfaces:
            usb.util.claim_interface(self.dev, n)

    def give_back(self):
        for n in self.interfaces:
            usb.util.release_interface(self.dev, n)
        for n in self.interfaces:
            # The CDC driver takes both of its interfaces with the first.
            with contextlib.suppress(usb.core.USBError):
                self.dev.attach_kernel_driver(n)
        usb.util.dispose_resources(self.dev)

    def control(
        self, kind: int, request: int, value: int, index: int, data, timeout: int = 1000
    ) -> bytes | None:
        """One control transfer (data: what to send, or how much to ask for): what was
        read, or None if the board refused it (STALL)."""
        try:
            got = self.dev.ctrl_transfer(kind, request, value, index, data, timeout)
        except usb.core.USBError as e:
            if e.errno == 32:  # EPIPE
                return None
            raise
        return b"" if isinstance(got, int) else bytes(got)

    def read(self, endpoint: int, size: int, timeout: int) -> bytes | None:
        """None for a STALL; b"" if nothing came."""
        try:
            return bytes(self.dev.read(endpoint, size, timeout))
        except usb.core.USBTimeoutError:
            return b""
        except usb.core.USBError as e:
            if e.errno in (32, 75):  # EPIPE; EOVERFLOW: more than was asked for
                return None
            raise

    def write(self, endpoint: int, data: bytes, timeout: int) -> bool:
        try:
            return self.dev.write(endpoint, data, timeout) == len(data)
        except usb.core.USBTimeoutError:
            return False
        except usb.core.USBError as e:
            if e.errno == 32:
                return False
            raise


@contextlib.contextmanager
def raw_usb(*interfaces: int) -> Iterator[Raw]:
    raw = Raw(interfaces)
    try:
        yield raw
    finally:
        raw.give_back()


CDC, CDC_DATA, MSC = 0, 1, 2
CDC_OUT, CDC_IN, MSC_OUT, MSC_IN = 0x02, 0x82, 0x03, 0x83


# ------------------------------------------------------------- control requests

GET_DESCRIPTOR = 6
DEVICE_DESCRIPTOR = (0x80, GET_DESCRIPTOR, 0x0100, 0, 18)


def control_request(rng: random.Random) -> tuple[int, int, int, int, bytes | int]:
    """(bmRequestType, bRequest, wValue, wIndex, data or length). Never SET_ADDRESS,
    SET_CONFIGURATION or a device SET_FEATURE (its test modes): those do what they say,
    and Linux, which didn't send them, then loses the board."""
    while True:
        kind = rng.randrange(256)
        if rng.random() < 0.7:  # a kind of request there is, to something there is
            kind = rng.choice((0x80, 0)) | rng.choice((0, 0x20)) | rng.randrange(3)
        request = rng.choice((rng.randrange(256), rng.randrange(13), 0x20, 0x22, 0xFE))
        value = rng.choice(
            (
                rng.randrange(65536),
                rng.randrange(16) << 8 | rng.randrange(8),  # a descriptor
                rng.randrange(4),
            )
        )
        index = rng.choice(
            (rng.randrange(65536), rng.randrange(4), rng.choice((2, 3, 0x81, 0x82)))
        )
        if kind & 0x7F == 0 and request in (3, 5, 9):
            continue
        size = rng.choice((0, 1, 2, 7, 8, 18, 63, 64, 65, 255, 512, 4096))
        return kind, request, value, index, size if kind & 0x80 else rng.randbytes(size)


@pytest.mark.test_app
@pytest.mark.usb_device1
def test_usb_control_requests(scpi, fuzz: Fuzz):
    """Sends 2,000 random USB control requests, real and invented, to the board, its
    interfaces and its endpoints: after each it still gives its device descriptor
    within 1 s, and afterwards Linux's serial driver and SCPI work as before.

    A standard request that takes no data but is sent with some may go unanswered:
    the USB specification leaves that to the device."""
    path = scpi.path
    scpi.check_queue_at_end = False
    scpi.close()
    with raw_usb(CDC, CDC_DATA, MSC) as raw:
        want = raw.control(*DEVICE_DESCRIPTOR)
        assert want and len(want) == 18
        for _, rng in fuzz.cases(2000):
            request = control_request(rng)
            kind, *rest, data = request
            shown = data if isinstance(data, int) else data.hex()
            fuzz.sent(f"{kind:#04x} {[hex(r) for r in rest]} {shown}")
            try:
                try:
                    raw.control(*request, timeout=300)
                except usb.core.USBTimeoutError:
                    # A standard request that takes no data, sent with some: what a
                    # device does then is not specified (USB 2.0 9.4). The board
                    # ignores the data, and must answer the next request.
                    pass
                except usb.core.USBError as e:
                    # Linux won't send one to an interface or endpoint the board
                    # doesn't have
                    if e.errno not in (2, 5, 22):  # ENOENT, EIO, EINVAL
                        raise
                got = raw.control(*DEVICE_DESCRIPTOR)
            except usb.core.USBError as e:
                fuzz.check_uart()
                fuzz.fail(f"the board didn't answer a control request: {e}")
            if got != want:
                fuzz.fail(f"device descriptor {got!r}, not {want!r}")
        for endpoint in (CDC_IN, CDC_OUT, MSC_IN, MSC_OUT):
            raw.dev.clear_halt(endpoint)
        raw.control(0x21, 0x22, 0, CDC, b"")  # DTR low, as the driver expects
    reopened(path, fuzz)


def reopened(path: str, f: Fuzz):
    """SCPI through Linux's driver, once that is back."""
    wait_until(f"{path} is back", lambda: os.path.exists(path), 10)
    s = Scpi(path)
    try:
        resync(f, s, random.Random(0))
        assert s.query("*IDN?").startswith("M0WUT,")
    finally:
        s.close()


# ----------------------------------------------------------------- mass storage

CBW, CSW = 0x43425355, 0x53425355
INQUIRY, READ_10, WRITE_10, START_STOP = 0x12, 0x28, 0x2A, 0x1B
KNOWN = (0x00, 0x03, 0x12, 0x15, 0x1A, 0x1B, 0x1E, 0x23, 0x25, 0x28, 0x2A, 0x2F, 0x35)


def wrapper(
    tag: int, length: int, flags: int, lun: int, command: bytes, size: int | None = None
) -> bytes:
    """A Command Block Wrapper (Bulk-Only Transport 5.1)."""
    n = len(command) if size is None else size
    head = struct.pack("<IIIBBB", CBW, tag, length, flags, lun, n)
    return head + command[:16].ljust(16, b"\0")


def storage_command(rng: random.Random, refused: tuple[int, ...]) -> tuple[bytes, int]:
    """A wrapper, and how many bytes of data its sender then has (or expects, if
    negative). Never one of the `refused` commands."""
    code = rng.choice((rng.choice(KNOWN), READ_10, READ_10, rng.randrange(256)))
    if code in refused:
        code = READ_10
    blocks = rng.choice((0, 1, 2, 31, 32, 33, 128, 65535, rng.randrange(65536)))
    block = rng.choice(
        (0, 1, 2**31, 2**32 - 1, rng.randrange(2**32), rng.randrange(99))
    )
    command = struct.pack(">BBIBHB", code, 0, block, 0, blocks, 0)
    if rng.random() < 0.3:
        command = bytes([code]) + rng.randbytes(15)
    length = rng.choice(
        (blocks * 512, 0, 1, 36, 511, 513, 65536, 2**32 - 1, rng.randrange(2**32))
    )
    flags = rng.choice((0x80, 0x80, 0x80, 0, rng.randrange(256)))
    lun = rng.choice((0, 0, 0, 1, 2, 15, 255))
    data = wrapper(
        rng.randrange(2**32), length, flags, lun, command, rng.choice((None, 0, 6, 255))
    )
    what = rng.random()
    if what < 0.1:  # not a wrapper's length
        data = rng.choice(
            (data[: rng.randrange(31)], data + rng.randbytes(rng.choice((1, 33, 500))))
        )
    elif what < 0.2:  # not a wrapper's signature
        data = rng.randbytes(4) + data[4:]
    elif what < 0.25:
        data = rng.randbytes(rng.choice((1, 31, 63, 64, 512)))
    return data, length if flags & 0x80 == 0 else -length


def recover(raw: Raw):
    """Reset Recovery (Bulk-Only Transport 5.3.4), and whatever was on its way."""
    raw.control(0x21, 0xFF, 0, MSC, b"")
    raw.dev.clear_halt(MSC_IN)
    raw.dev.clear_halt(MSC_OUT)
    while raw.read(MSC_IN, 16384, 30):
        pass


def inquiry(raw: Raw, tag: int) -> str:
    """Ask for the SD card drive's identity: "" if all of the answer is right."""
    if not raw.write(
        MSC_OUT, wrapper(tag, 36, 0x80, 0, bytes([INQUIRY, 0, 0, 0, 36])), 1000
    ):
        return "INQUIRY not taken"
    got = raw.read(MSC_IN, 512, 1000)
    if not got or got[8:32] != b"GTE     SD card         ":
        return f"INQUIRY gave {got!r}"
    status = raw.read(MSC_IN, 512, 1000)
    if status != struct.pack("<IIIB", CSW, tag, 0, 0):
        return f"INQUIRY's status was {status!r}"
    return ""


def run_storage(f: Fuzz, s: Scpi, raw: Raw, count: int, refused: tuple[int, ...]):
    for i, rng in f.cases(count):
        data, length = storage_command(rng, refused)
        f.sent(f"{data.hex()} then {length} bytes")
        # The same in what the board would see, whatever was done to the wrapper
        assert data[:4] != struct.pack("<I", CBW) or data[15:16][0:1] not in [
            bytes([c]) for c in refused
        ]
        try:
            raw.write(MSC_OUT, data, 200)
            if length > 0 and rng.random() < 0.8:
                raw.write(
                    MSC_OUT, rng.randbytes(min(length, rng.choice((64, 40000)))), 100
                )
            elif length < 0 and rng.random() < 0.8:
                raw.read(MSC_IN, min(-length, rng.choice((64, 16384, 65536))), 100)
            if rng.random() < 0.5:
                raw.read(MSC_IN, 512, 100)
            recover(raw)
            why = inquiry(raw, i + 1)
        except usb.core.USBError as e:
            why = f"USB failed: {e}"
        if why:
            f.check_uart()
            f.fail(f"the drive didn't work after a reset recovery: {why}")
        if i % 20 == 0:
            resync(f, s, rng)


@pytest.mark.test_app
@pytest.mark.usb_device1
def test_usb_storage_commands(scpi, fuzz: Fuzz):
    """Sends 400 random mass storage commands over USB to drives with no medium, writes
    among them, with wrong lengths, signatures, directions, drives and data: after each
    one and a reset recovery, the SD card drive still identifies itself, and SCPI goes
    on working.

    PC Access is off, so the board refuses to read or write either medium."""
    scpi.check_queue_at_end = False
    for name in ("sdPcAccess", "usbPcAccess"):
        assert scpi.parameter("STORAGE", name) == "0"
    with raw_usb(MSC) as raw:
        run_storage(fuzz, scpi, raw, 400, refused=())


@pytest.mark.test_app
@pytest.mark.usb_device1
def test_usb_storage_reads(erasable, fuzz: Fuzz):
    """Passes the SD card through to the PC and sends 400 random mass storage commands
    over USB, mostly reads, of any block, count and length: after each one and a reset
    recovery, the SD card drive still identifies itself, and SCPI goes on working.

    Needs a card that may be erased, though no write is sent."""
    vol = erasable(SD)
    vol.s.check_queue_at_end = False
    vol.pc_access(True)
    vol.wait_state("PC")
    with raw_usb(MSC) as raw:
        recover(raw)
        # The first TEST UNIT READY says the medium is new, and reads work after it.
        raw.write(MSC_OUT, wrapper(1, 0, 0, 0, bytes(6)), 1000)
        raw.read(MSC_IN, 13, 1000)
        assert inquiry(raw, 2) == ""
        # 4: FORMAT UNIT. The board knows neither it nor a write by another name.
        run_storage(fuzz, vol.s, raw, 400, refused=(0x04, START_STOP, WRITE_10))


@pytest.mark.test_app
@pytest.mark.usb_device1
def test_usb_storage_writes(erasable, fuzz: Fuzz):
    """Passes an SD card that may be erased through to the PC and sends 400 random mass
    storage commands over USB, writes among them, of any block, count, length and data:
    after each one and a reset recovery, the SD card drive still identifies itself and
    SCPI goes on working; afterwards the card is Formatted back.

    Needs a card that may be erased."""
    vol = erasable(SD)
    vol.needs_format = True  # whatever the writes did to it
    vol.s.check_queue_at_end = False
    vol.pc_access(True)
    vol.wait_state("PC")
    with raw_usb(MSC) as raw:
        recover(raw)
        raw.write(MSC_OUT, wrapper(1, 0, 0, 0, bytes(6)), 1000)
        raw.read(MSC_IN, 13, 1000)
        assert inquiry(raw, 2) == ""
        # 4: FORMAT UNIT, and START STOP, which ejects: neither is a write to fuzz
        run_storage(fuzz, vol.s, raw, 400, refused=(0x04, START_STOP))


# ------------------------------------------------------- damaged filesystems

SECTOR = 512


def damage(rng: random.Random, dev: str):
    """Spoil a few of the sectors a FAT or exFAT filesystem lives by: the boot sector
    and its backup, the FATs, the root directory, and some anywhere in the first
    64 MiB."""
    fd = os.open(dev, os.O_RDWR | os.O_SYNC)
    try:
        for _ in range(rng.randint(1, 12)):
            sector = rng.choice(
                (
                    0,
                    rng.randrange(1, 12),  # exFAT's boot region, FAT32's backup
                    rng.randrange(12, 64),  # reserved sectors
                    rng.randrange(64, 32768),  # FATs, directories
                    rng.randrange(32768, 131072),  # data
                )
            )
            old = os.pread(fd, SECTOR, sector * SECTOR)
            how = rng.randrange(5)
            if how == 0:
                new = rng.randbytes(SECTOR)
            elif how == 1:
                new = bytes(SECTOR)
            elif how == 2:
                new = b"\xff" * SECTOR
            elif how == 3:  # a few bytes
                b = bytearray(old)
                for _ in range(rng.randint(1, 8)):
                    b[rng.randrange(SECTOR)] = rng.randrange(256)
                new = bytes(b)
            else:  # a 32-bit field at a random place: sizes, clusters, counts
                b = bytearray(old)
                at = rng.randrange(0, SECTOR - 4, 4)
                b[at : at + 4] = struct.pack(  # noqa: E203
                    "<I", rng.choice((0, 1, 2, 0xFFFFFFF, 0xFFFFFFFF, 0x80000000))
                )
                new = bytes(b)
            os.pwrite(fd, new, sector * SECTOR)
    finally:
        os.close(fd)


@pytest.mark.test_app
@pytest.mark.storage3
def test_damaged_filesystems(erasable, fuzz: Fuzz):
    """Gives an SD card that may be erased to the PC 30 times, spoils a few sectors of
    its filesystem each time (boot sector, FATs, directories, data; random bytes,
    zeros, all ones, odd sizes and cluster numbers), and gives it back: the board
    mounts it or calls it unusable, lists, writes, reads and removes a file on it if it
    can, and doesn't restart, hang or log an ERROR; afterwards the card is Formatted
    back.

    Needs a card that may be erased."""
    vol = erasable(SD)
    vol.needs_format = True
    vol.s.check_queue_at_end = False
    for i, rng in fuzz.cases(30):
        vol.pc_access(True)
        vol.wait_state("PC")
        dev = vol.raw()
        fuzz.sent(f"damage with seed {fuzz.seed}/{fuzz.name}/{i}")
        damage(rng, dev)
        subprocess.run(["sync"], check=False)
        vol.pc_access(False)
        wait_until(
            "the card is back with GTE, or unusable",
            lambda: vol.state == "GTE" or vol.state.startswith("Unusable"),
            60,
        )
        if vol.state == "GTE":
            with contextlib.suppress(AssertionError, ValueError):
                vol.listing()
                vol.create("T-DAMAGE", 5000, i)
                vol.read("T-DAMAGE")
                vol.remove("T-DAMAGE")
        resync(fuzz, vol.s, rng, timeout=30)
        fuzz.check_uart()


# ------------------------------------------------------------ bus and port


def usb_device() -> usb.core.Device:
    found = usb.core.find(
        idVendor=USB_VID,
        idProduct=USB_PID,
        custom_match=lambda d: d.serial_number == board_uid(),
    )
    assert isinstance(found, usb.core.Device), "the board isn't on USB"
    return found


@pytest.mark.usb_device1
def test_usb_bus_resets(scpi, fuzz: Fuzz):
    """Resets the board's USB port 60 times, at a random moment while SCPI lines are
    being sent (some half sent): each time the board is back on USB within 10 s and
    answers SCPI, and it doesn't restart, log an error or lose memory."""
    path = scpi.path
    scpi.check_queue_at_end = False
    memory = Memory.of(scpi)
    scpi.close()
    headers = core_headers()
    for i, rng in fuzz.cases(60):
        s = Scpi(path)
        s.port.write_timeout = 0.5
        stop = threading.Event()

        def chatter():
            with contextlib.suppress(Exception):
                while not stop.is_set():
                    line = mangled_line(rng, headers)
                    s.port.write(line[: rng.randint(0, len(line))])
                    if rng.random() < 0.7:
                        s.port.write(b"\n")

        t = threading.Thread(target=chatter, daemon=True)
        t.start()
        wait = rng.choice((0, 0.001, 0.01, 0.1, 0.5))
        fuzz.sent(f"reset after {wait} s of chatter")
        time.sleep(wait)
        with contextlib.suppress(usb.core.USBError):
            usb_device().reset()
        stop.set()
        t.join(5)
        with contextlib.suppress(Exception):
            s.close()
        wait_until(f"{path} is back", lambda: os.path.exists(path), 10)
        s = Scpi(path)
        resync(fuzz, s, rng, timeout=10)
        s.close()
    s = Scpi(path)
    resync(fuzz, s, random.Random(0))
    memory.check(s)
    s.close()


@pytest.mark.usb_device1
def test_usb_port_storm(scpi, fuzz: Fuzz):
    """Opens and closes the board's serial port 400 times with random DTR and RTS, line
    settings (baud rate, bits, parity, stop bits), breaks, and half-sent lines, as a
    terminal program might: the board answers SCPI afterwards each time it is asked,
    and doesn't restart, log an error or lose memory."""
    path = scpi.path
    scpi.check_queue_at_end = False
    memory = Memory.of(scpi)
    scpi.close()
    for i, rng in fuzz.cases(400):
        fuzz.sent(f"storm {i}")
        port = serial.Serial()
        port.port = path
        port.baudrate = rng.choice((300, 9600, 115200, 921600, 4000000))
        port.bytesize = rng.choice((5, 6, 7, 8))
        port.parity = rng.choice(("N", "E", "O", "M", "S"))
        port.stopbits = rng.choice((1, 1.5, 2))
        port.dtr = rng.random() < 0.5
        port.rts = rng.random() < 0.5
        port.write_timeout = 0.5
        port.timeout = 0.05
        with contextlib.suppress(serial.SerialException, ValueError):
            port.open()
            for _ in range(rng.randint(0, 6)):
                what = rng.randrange(5)
                if what == 0:
                    port.dtr = not port.dtr
                elif what == 1:
                    port.rts = not port.rts
                elif what == 2:
                    port.send_break(rng.choice((0.001, 0.05)))
                elif what == 3:
                    port.baudrate = rng.choice((1200, 57600, 230400))
                else:
                    port.write(b"*IDN?;*ES"[: rng.randint(0, 9)])
                port.read(64)
        with contextlib.suppress(Exception):
            port.close()
        if i % 25 == 24:
            s = Scpi(path)
            resync(fuzz, s, rng)
            s.close()
    s = Scpi(path)
    resync(fuzz, s, random.Random(0))
    memory.check(s)
    s.close()
