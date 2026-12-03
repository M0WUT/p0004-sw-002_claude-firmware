"""The CORE Service (issue #45): its Status Values and the power-on count, on the real
EEPROM where the count has to survive a restart."""

import pytest

from conftest import (
    BOOT_RE,
    TEST_ENV,
    build_cached,
    hold_keys,
    read_config_image,
    reopen,
    reset_with,
)
from test_config_storage import CORE, KEY1, KEY4, le16, parse
from test_scpi_gte import quoted

pytestmark = [pytest.mark.hardware, pytest.mark.core1]

# Status Value ids and labels, in order
STATUS = [
    ("version", "Version"),
    ("built", "Built"),
    ("environment", "Environment"),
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
    ("activeWarnings", "Active Warnings"),
]
COUNT = "powerOnCount"
MAX = 2147483647


def count(s) -> str:
    return s.parameter("CORE", COUNT)


def restart(s, uart):
    uart.clear()
    s.write("SYST:REB")
    return reopen(uart, s)


def test_core_status_values(scpi):
    """CORE's Status Values: ids, labels, and the LCD Board as its PCB and version."""
    ids = quoted(scpi.query('SYST:GTE:STAT:CAT? "CORE"'))
    labels = quoted(scpi.query("SYST:GTE:CORE:STAT:LAB?"))
    assert list(zip(ids, labels)) == STATUS
    assert scpi.status("CORE", "lcdBoard") == '"P0004-PCB-001 v1"'


def test_power_on_count_increments(scpi_board, uart):
    """Fresh config counts this boot: 1. A software restart and an SWD reset each add
    1."""
    s = scpi_board(env=TEST_ENV)
    assert count(s) == "1"
    s = restart(s, uart)
    assert count(s) == "2"
    s.finish()
    s = scpi_board(env=TEST_ENV, config=None)
    assert count(s) == "3"


def test_power_on_count_editable(scpi_board, uart):
    """Set to 100, it reads 100 at once and 101 after a restart. Negative, text and
    too-large values are refused and change nothing."""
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
    """At its maximum it stays there instead of wrapping."""
    s = scpi_board(env=TEST_ENV)
    s.set_parameter("CORE", COUNT, str(MAX))
    s = restart(s, uart)
    assert count(s) == str(MAX)
    s.finish()


def test_power_on_count_defaults(scpi_board, scpi_attach, uart):
    """Resetting CORE's parameters gives 0; a Factory Reset gives 1, as the restart
    after it is counted."""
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
    """Across a restart, only the count's lowest byte and its block's CRC change in the
    stored config."""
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
