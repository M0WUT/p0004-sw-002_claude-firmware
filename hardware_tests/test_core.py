"""The CORE Service (issue #45): its Status Values and the power-on count, on the real
EEPROM where the count has to survive a restart."""

import time

import pytest

from gte_fixtures import (
    BOOT_RE,
    MINIMAL_ENV,
    TEST_ENV,
    build_cached,
    hold_keys,
    read_config_image,
    reopen,
    reset_with,
)
from storage_common import wait_until
from test_config_storage import CORE, KEY1, KEY4, le16, parse
from test_scpi_gte import quoted

pytestmark = [pytest.mark.hardware, pytest.mark.core1]

# Status Value ids and labels, in order
STATUS = [
    ("instrumentVersion", "Instrument version"),
    ("coreVersion", "GTE Core version"),
    ("built", "Built"),
    ("lcdBoard", "LCD Board"),
    ("ioBoard", "IO Board"),
    ("ioBoardRevision", "IO Board revision"),
    ("ioBoardSerial", "IO Board serial"),
    ("ioBoardFirmware", "IO Board firmware"),
    ("instrumentBoard", "Instrument Board"),
    ("instrumentBoardRevision", "Inst. Board revision"),
    ("instrumentBoardSerial", "Inst. Board serial"),
    ("i2cInternal", "Internal I2C"),
    ("i2cCn7", "CN7 I2C"),
    ("i2cCn8", "CN8 I2C"),
    ("heapFree", "Free heap"),
    ("heapLowest", "Lowest free heap"),
    ("activeWarnings", "Active Warnings"),
    ("timeSource", "Time source"),
    ("lastTimeSet", "Last time set"),
    ("primaryOffset", "Primary clock offset"),
    ("updateState", "Update"),
    ("updateFile", "Update file"),
    ("rolledBackVersion", "Rolled back"),
]
COUNT = "powerOnCount"
# The free heap Core keeps at idle (issue #77): for an Instrument's Application, and
# for what allocates while running (storage jobs, FatFs, HOME_ASSISTANT's entities).
# Core alone had 215,740 B free at idle (2026-12-03, both Volumes mounted).
HEAP_BUDGET = 160 * 1024
MAX = 2147483647


def count(s) -> str:
    return s.parameter("CORE", COUNT)


def restart(s, uart):
    uart.clear()
    s.write("SYST:REB")
    return reopen(uart, s)


def test_core_status_values(scpi):
    """Reads CORE's Status Values over SCPI: the ids and labels are the expected ones,
    in order; the LCD Board reads "P0004-PCB-001 v1"; and the free heap is at least the
    lowest free heap and under 512 KiB.

    The free heap Status Values are from issue #77."""
    ids = quoted(scpi.query('SYST:GTE:STAT:CAT? "CORE"'))
    labels = quoted(scpi.query("SYST:GTE:CORE:STAT:LAB?"))
    assert list(zip(ids, labels)) == STATUS
    assert scpi.status("CORE", "lcdBoard") == '"P0004-PCB-001 v1"'
    free = int(scpi.status("CORE", "heapFree"))
    lowest = int(scpi.status("CORE", "heapLowest"))
    assert 0 < lowest <= free < 512 * 1024


@pytest.mark.test_app
def test_heap_budget(scpi_board):
    """With a minimal Application, both Volumes mounted and the board idle, reads the
    free heap over SCPI: at least 160 KiB is free, kept for an Instrument's own work.

    The budget, HEAP_BUDGET, is from issue #77. It was Core alone until #99, after
    which there is no firmware without an Application."""
    s = scpi_board(env=MINIMAL_ENV)
    for volume in ("sdState", "usbState"):
        wait_until(volume, lambda v=volume: s.status("STORAGE", v) == '"GTE"', 30)
    time.sleep(5)  # whatever mounting borrowed is back
    free = int(s.status("CORE", "heapFree"))
    assert free >= HEAP_BUDGET, f"{free} B free, under the {HEAP_BUDGET} B budget"


def test_power_on_count_increments(scpi_board, uart):
    """Boots with a fresh config, restarts over SCPI (SYST:REB), then resets the board
    through SWD, reading the power-on count after each: it reads 1, then 2, then 3."""
    s = scpi_board(env=TEST_ENV)
    assert count(s) == "1"
    s = restart(s, uart)
    assert count(s) == "2"
    s.finish()
    s = scpi_board(env=TEST_ENV, config=None)
    assert count(s) == "3"


def test_power_on_count_editable(scpi_board, uart):
    """Sets the power-on count to 100 over SCPI, then tries -1, 2147483648 and "abc": it
    reads 100 at once, with no restart needed; each bad value is refused with an error
    and changes nothing; and after a restart it reads 101."""
    s = scpi_board(env=TEST_ENV)
    s.set_parameter("CORE", COUNT, "100")
    assert count(s) == "100"
    assert s.query("SYST:GTE:RES:REQ?") == "0", "a Live parameter"
    for bad in ("-1", "2147483648", "abc"):
        s.write(f'SYST:GTE:PAR "CORE","{COUNT}",{bad}')
        errors = s.errors()
        assert len(errors) == 1 and errors[0][0] < 0, (bad, errors)
        assert count(s) == "100"
    s = restart(s, uart)
    assert count(s) == "101"
    s.finish()


def test_power_on_count_maximum(scpi_board, uart):
    """Sets the power-on count to its maximum, 2147483647, and restarts: it still reads
    2147483647 instead of wrapping round."""
    s = scpi_board(env=TEST_ENV)
    s.set_parameter("CORE", COUNT, str(MAX))
    s = restart(s, uart)
    assert count(s) == str(MAX)
    s.finish()


def test_power_on_count_defaults(scpi_board, scpi_attach, uart):
    """Sets the power-on count to 100 and resets CORE's parameters to their defaults
    over SCPI: it reads 0. Sets it to 100 again and does a Factory Reset (keys 1 and 4
    held at reset): it reads 1, as the restart after the Factory Reset is counted."""
    s = scpi_board(env=TEST_ENV)
    s.set_parameter("CORE", COUNT, "100")
    s.ok('SYST:GTE:PAR:DEF "CORE"')
    assert count(s) == "0"
    s.set_parameter("CORE", COUNT, "100")
    s.finish()
    uart.clear()
    reset_with(0, keys=KEY1 | KEY4)
    uart.wait_for(r"Factory Reset done; restarting$", 8)
    hold_keys(0)
    uart.wait_for(r"(?s)Factory Reset done.*GTE boot env=", 5)
    uart.trim_before_last(BOOT_RE)
    assert count(scpi_attach()) == "1"


def test_power_on_count_writes_little(scpi_board, uart):
    """Restarts the board and compares the stored config in the EEPROM before and after:
    only the power-on count's lowest byte (1 to 2) and its block's CRC have changed."""
    s = scpi_board(env=TEST_ENV)
    firmware = build_cached(TEST_ENV)
    before = read_config_image(firmware)
    s = restart(s, uart)
    s.finish()
    after = read_config_image(firmware)
    base = parse(before)[CORE][0]
    crc = base + le16(before, base) - 1
    changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
    assert changed == [base + 3 + 2, crc]
    assert (before[base + 5], after[base + 5]) == (1, 2)
