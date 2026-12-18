"""The files the firmware writes by itself (issue #48), as a PC reads them: through PC
Access, parsed with Python's csv module."""

from __future__ import annotations

import csv
import io
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from gte_fixtures import Scpi
from storage_common import MARKER, VOLUMES, Vol, VolumeSpec, wait_until

SERVICE = "STORAGE"
LOG_COLUMNS = ["Timestamp", "Service", "Severity", "Error Code", "Message"]
LATE = r"missed its check-in"
OPER_LOGGING = 1 << 8
NO_VOLUME, SD_LOST, USB_LOST, ROWS_LOST, SD_NO_ROOM, USB_NO_ROOM = range(820, 826)
# As the UART prints a line of the log
UART_LINE = re.compile(
    r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}[+-]\d\d:\d\d)"
    r"\t\[(\w+)\] *\t(\w+)\t(\d*)\t(.*)$"
)


@dataclass
class CsvFile:
    header: list[tuple[str, str]]
    columns: list[str]
    rows: list[list[str]]
    raw: bytes

    def value(self, key: str) -> str:
        found = [v for k, v in self.header if k == key]
        assert len(found) == 1, f"{key}: {found}"
        return found[0]


def parse(raw: bytes) -> CsvFile:
    assert raw.endswith(b"\r\n"), raw[-80:]
    rows = list(csv.reader(io.StringIO(raw.decode(), newline="")))
    header = []
    while rows and rows[0][0].startswith("#"):
        key, value = rows.pop(0)
        header.append((key[1:], value))
    columns = rows.pop(0)
    for row in rows:
        assert len(row) == len(columns), row
    return CsvFile(header, columns, rows, raw)


def uart_rows(uart) -> list[list[str]]:
    """Every log line the UART has printed since the last boot, as log.csv should have
    it. (Flashing boots the board once more, and some of that may be captured too.)"""
    with uart._lock:
        lines = [line for _, line in uart.lines]
    boots = [i for i, line in enumerate(lines) if line.startswith("GTE boot ")]
    if boots:
        lines = lines[boots[-1] :]  # noqa: E203
    return [list(m.groups()) for line in lines if (m := UART_LINE.match(line))]


class Logs:
    """One board's logging, over SCPI."""

    def __init__(self, s: Scpi):
        self.s = s

    def set(self, name: str, value: str):
        self.s.set_parameter(SERVICE, name, value)

    def debug_to(self, *specs: VolumeSpec):
        for spec in VOLUMES:
            self.set(debug_id(spec), "ON" if spec in specs else "OFF")

    def data_to(self, *specs: VolumeSpec):
        for spec in VOLUMES:
            self.set(data_id(spec), "ON" if spec in specs else "OFF")

    def warn(self, n: int, text: str):
        """A line in the log, as a test Warning (taken from the error queue)."""
        self.s.warn(n, text=text)

    def running(self) -> bool:
        """By the Status Value and the OPERation bit, which agree (but for a moment
        when it is just stopping)."""

        def both() -> tuple[bool, bool]:
            condition = int(self.s.query("STAT:OPER:COND?"))
            on = self.s.status(SERVICE, "applicationLogging") == "1"
            return bool(condition & OPER_LOGGING), on

        wait_until("bit and status agree", lambda: len(set(both())) == 1, 2)
        return both()[1]

    def start(self, columns: int = 4):
        self.s.ok(f"TEST:DATA:STAR {columns}")

    def refused(self, command: str, *words: str, code: int = -221):
        self.s.write(command)
        got, text = self.s.error()
        assert got == code, text
        for word in words:
            assert word in text

    def stop(self):
        self.s.ok("TEST:DATA:STOP")

    def rate(self, per_second: int, count: int):
        self.s.ok(f"TEST:DATA:RATE {per_second},{count}")

    def wait_rate(self, timeout: float) -> tuple[int, int]:
        end = time.time() + timeout
        while time.time() < end:
            on, pushed, refused = self.s.query("TEST:DATA:RATE?").split(",")
            if on == "0":
                return int(pushed), int(refused)
            time.sleep(0.2)
        pytest.fail("TEST:DATA:RATE still running")

    def folder(self, spec: VolumeSpec) -> str:
        return self.s.status(SERVICE, f"{spec.prefix}LogFolder").strip('"')

    def wait_folder(self, spec: VolumeSpec) -> str:
        wait_until(f"{spec.label} folder", lambda: self.folder(spec), 15)
        return self.folder(spec)

    def number(self, spec: VolumeSpec) -> int:
        return int(self.wait_folder(spec).split("/")[1])


def debug_id(spec: VolumeSpec) -> str:
    return "debugLogTo" + spec.prefix.capitalize()


def data_id(spec: VolumeSpec) -> str:
    return "applicationLoggingTo" + spec.prefix.capitalize()


def lost_code(spec: VolumeSpec) -> int:
    return SD_LOST if spec is VOLUMES[0] else USB_LOST


def no_room_code(spec: VolumeSpec) -> int:
    return SD_NO_ROOM if spec is VOLUMES[0] else USB_NO_ROOM


def names(v: Vol, folder: str) -> set[str]:
    return set(v.listing(folder))


def fetch(v: Vol, *paths: str) -> list[CsvFile]:
    """Files of a Volume, read by this PC; GTE has the Volume back afterwards."""
    where = v.give()
    raw = [(where / p).read_bytes() for p in paths]
    v.take()
    return [parse(r) for r in raw]


def small_volume(v: Vol):
    """An 8 MB filesystem on the Volume (which must be test media), so the file limit
    is 256 KB: everything on it is lost. The fixture formats it afterwards."""
    v.require_test_media()
    v.needs_format = True
    v.pc_access(True)
    dev = v.raw()
    v.unmount()
    with open(dev, "r+b", buffering=0) as f:
        f.write(bytes(1024 * 1024))
    r = subprocess.run(
        # 1 KiB clusters: mkfs.fat would choose them by the whole card's size
        ["/usr/sbin/mkfs.fat", "-I", "-F", "16", "-s", "2", dev, str(8 * 1024)],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    subprocess.run(["sync"], check=False)
    v.take()


def rate_row(i: int) -> list[str]:
    """Row i of TEST:DATA:RATE, without its timestamp."""
    numbers = [f"{i % 1000 * 0.5 + k:.6f}" for k in range(1, 7)]
    return [str(i), *numbers, str(i * 7 % 1000)]


def check_tasks(uart):
    assert not uart.lines_matching(LATE), "a Service missed its watchdog check-in"


@pytest.fixture
def logging(scpi_board):
    """start(*specs, **scpi_board's) -> (Logs, Vol...): the test Application, with each
    Volume GTE's (skips if it isn't fitted). Volumes are put right at the end."""
    vols: list[Vol] = []

    def _start(*specs: VolumeSpec, **kw):
        s = scpi_board(unlock=True, **kw)
        mine = [Vol(s, spec).ready().full_size() for spec in specs]
        vols[:] = mine
        return (Logs(s), *mine)

    yield _start
    for v in vols:
        if not v.s.port.is_open:
            continue
        v.s.write("TEST:DATA:STOP")
        time.sleep(3)  # whatever the test left unread or unfinished
        v.s.port.reset_input_buffer()
        v.s.errors()
        v.recover()


def gte_folder(where: Path) -> Path:
    return where / "GTE"


__all__ = ["MARKER", "logging"]
