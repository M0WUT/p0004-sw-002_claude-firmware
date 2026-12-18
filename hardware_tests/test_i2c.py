"""The I2C driver (issue #45): probing, reads, writes and failures on the LCD Board's
own devices (the config EEPROM at 0x50 and the TMP102 at 0x48), and the boot scan of
the internal bus and the user connectors CN7 and CN8.

The test Application's TEST:BUS commands call the driver. Buses: 4 = I2C4 (internal),
1 = I2C1 (CN7), 2 = I2C2 (CN8). Expected values come from the chips' datasheets."""

import re
import time

import pytest

from gte_fixtures import BOOT_RE, TEST_ENV, reset_with, Scpi

pytestmark = [pytest.mark.hardware, pytest.mark.core1]

EEPROM, TMP102 = 0x50, 0x48
ABSENT = 0x10  # used by nothing, now or with Boards fitted
T_LOW, T_HIGH = 2, 3  # TMP102 registers; power-on values 75 and 80 degC, MSB first
MSB, LSB = 0, 1
SPARE = 0x6000  # an EEPROM byte outside the config area (docs/eeprom.md)
SCAN_RE = r"\[CORE\].*\tI2C scan: internal (.*); CN7 (.*); CN8 (.*); (\d+) ms$"


def probe(s: Scpi, addr: int, bus: int = 4) -> bool:
    return s.query(f"TEST:BUS:PROB? {bus},{addr}") == "1"


def data(s: Scpi, addr: int, reg_bytes: int, reg: int, n: int) -> str:
    return s.query(f"TEST:BUS:DATA? 4,{addr},{reg_bytes},{reg},{n}")


def word(s: Scpi, reg: int, order: int = MSB) -> int:
    return int(s.query(f"TEST:BUS:WORD? 4,{TMP102},1,{reg},{order}"))


def power_on_limits(s: Scpi):
    """The TMP102's limits as at power-on: a reset of the board doesn't restore them."""
    s.ok(f"TEST:BUS:WORD 4,{TMP102},1,{T_LOW},{MSB},{0x4B00}")
    s.ok(f"TEST:BUS:WORD 4,{TMP102},1,{T_HIGH},{MSB},{0x5000}")


@pytest.mark.test_app
def test_probe(scpi):
    """Probes I2C addresses on the LCD Board's internal bus through the test
    Application: the config EEPROM (0x50) and the TMP102 (0x48) answer, the Board and IO
    Expander addresses don't (nothing is fitted), and 500 probes of an unused address
    don't disturb the next EEPROM read.

    The I2C driver is from issue #45. TEST:BUS commands call it; bus 4 is the internal
    bus, 1 is CN7 and 2 is CN8."""
    assert probe(scpi, EEPROM) and probe(scpi, TMP102)
    for addr in (0x51, 0x52, 0x30):
        assert not probe(scpi, addr), f"something ACKs at {addr:#x}"
    for _ in range(500):
        assert not probe(scpi, ABSENT)
    assert data(scpi, EEPROM, 2, 0x7FFA, 2) == "2948"


@pytest.mark.test_app
def test_read_known_registers(scpi):
    """Reads registers whose values the datasheets give: the TMP102's temperature limits
    read their power-on values (75 and 80 °C) in both byte orders, by byte, by word and
    as a block, and the EEPROM's factory ID reads through 2-byte addressing."""
    power_on_limits(scpi)
    assert word(scpi, T_LOW) == 0x4B00
    assert word(scpi, T_HIGH) == 0x5000
    assert word(scpi, T_HIGH, LSB) == 0x0050
    assert scpi.query(f"TEST:BUS:BYTE? 4,{TMP102},1,{T_LOW}") == str(0x4B)
    assert data(scpi, TMP102, 1, T_LOW, 2) == "4B00"
    assert data(scpi, EEPROM, 2, 0x7FFA, 2) == "2948"


@pytest.mark.test_app
def test_write_read_back(scpi):
    """Writes a 16-bit value to the TMP102's high limit in each byte order, and a byte
    to a spare EEPROM address: each reads back as written, the other limit is unchanged,
    and both are put back afterwards."""
    power_on_limits(scpi)
    try:
        scpi.ok(f"TEST:BUS:WORD 4,{TMP102},1,{T_HIGH},{MSB},{0x5120}")
        assert data(scpi, TMP102, 1, T_HIGH, 2) == "5120"
        assert word(scpi, T_LOW) == 0x4B00, "the other limit changed"
        scpi.ok(f"TEST:BUS:WORD 4,{TMP102},1,{T_HIGH},{LSB},{0x3052}")
        assert data(scpi, TMP102, 1, T_HIGH, 2) == "5230"
    finally:
        scpi.ok(f"TEST:BUS:WORD 4,{TMP102},1,{T_HIGH},{MSB},{0x5000}")

    def write_byte(value: int):
        scpi.ok(f"TEST:BUS:BYTE 4,{EEPROM},2,{SPARE},{value}")
        time.sleep(0.05)  # the chip's write cycle

    old = int(data(scpi, EEPROM, 2, SPARE, 1), 16)
    try:
        write_byte(old ^ 0x5A)
        assert data(scpi, EEPROM, 2, SPARE, 1) == f"{old ^ 0x5A:02X}"
    finally:
        write_byte(old)


@pytest.mark.test_app
def test_data_nack(scpi):
    """Reads blocks from an I2C address nothing answers at: each read gives -1, the next
    EEPROM read works, and there is no Warning."""
    assert data(scpi, ABSENT, 1, 0, 4) == "-1"
    assert data(scpi, ABSENT, 2, 0, 1) == "-1"
    assert data(scpi, EEPROM, 2, 0x7FFA, 2) == "2948"
    assert not scpi.warnings_active()


@pytest.mark.test_app
@pytest.mark.parametrize(
    "command, code, message",
    [
        (f"TEST:BUS:BYTE? 4,{ABSENT},1,7", 1, "I2C read failed"),
        (f"TEST:BUS:WORD? 4,{ABSENT},1,7,0", 1, "I2C read failed"),
        (f"TEST:BUS:BYTE 4,{ABSENT},1,7,0", 2, "I2C write failed"),
        (f"TEST:BUS:WORD 4,{ABSENT},1,7,0,0", 2, "I2C write failed"),
    ],
    ids=["read8", "read16", "write8", "write16"],
)
def test_failure_fatal(scpi, uart, command, code, message):
    """Sends a byte or word transfer to an I2C address nothing answers at, through the
    test Application: the board stops with a Fatal Error naming the bus, address and
    register ("I2C4 0x10 reg 0x07").

    | Case | Transfer | Fatal Error |
    |---|---|---|
    | read8 | read a byte | 1: I2C read failed |
    | read16 | read a word | 1: I2C read failed |
    | write8 | write a byte | 2: I2C write failed |
    | write16 | write a word | 2: I2C write failed |
    """
    scpi.check_queue_at_end = False
    scpi.write(command)
    uart.wait_for(rf"\[I2CBus\]\s*\tERROR\t{code}\t{message}: I2C4 0x10 reg 0x07$", 5)


@pytest.mark.test_app
def test_failure_recorded(scpi_board, uart):
    """With the real EEPROM, reads a byte from an I2C address nothing answers at, then
    resets the board: the Fatal Error was saved to the EEPROM, over the same bus, and
    the next boot reports it as the last Fatal Error."""
    s = scpi_board(env=TEST_ENV)
    s.check_queue_at_end = False
    s.write(f"TEST:BUS:BYTE? 4,{ABSENT},1,7")
    uart.wait_for(r"\tERROR\t1\tI2C read failed", 5)
    time.sleep(0.5)
    uart.clear()
    reset_with(0)
    uart.wait_for(r"Last Fatal Error: 1 I2C read failed: I2C4 0x10 reg 0x07", 5)


def test_scan(scpi, uart):
    """Reads the boot's I2C scan from the UART and CORE's Status Values: the internal
    bus has the TMP102 and the EEPROM (0x48, 0x50), and CN7 and CN8 have nothing
    (nothing is plugged in)."""
    m = uart.wait_for(SCAN_RE, 2)
    assert m.groups()[:3] == ("0x48,0x50", "none", "none")
    assert scpi.status("CORE", "i2cInternal") == '"0x48,0x50"'
    assert scpi.status("CORE", "i2cCn7") == '"none"'
    assert scpi.status("CORE", "i2cCn8") == '"none"'


def test_scan_once_and_quick(scpi, uart):
    """Watches the UART from boot for 5 s: the three I2C buses are scanned once, taking
    under 100 ms, and not again."""
    m = uart.wait_for(SCAN_RE, 2)
    assert int(m.group(4)) < 100
    time.sleep(5)
    assert len(uart.lines_matching(SCAN_RE)) == 1


def ask(request, text: str):
    """Has the person at the bench do something."""
    capture = request.config.pluginmanager.getplugin("capturemanager")
    with capture.global_and_fixture_disabled():
        input(f"\n{text}, then press Enter: ")


@pytest.mark.manual
@pytest.mark.parametrize("connector", ["CN7", "CN8"])
def test_manual_device_listed(connector, request, scpi_board):
    """A person plugs an I2C device into the connector below and the board restarts: the
    device's address is listed on that connector, and the other has none.

    | Case | Connector | Status Value |
    |---|---|---|
    | CN7 | CN7, the I2C1 bus | i2cCn7 |
    | CN8 | CN8, the I2C2 bus | i2cCn8 |
    """
    ids = {"CN7": "i2cCn7", "CN8": "i2cCn8"}
    other = "CN8" if connector == "CN7" else "CN7"
    ask(request, f"Plug an I2C device into {connector} only")
    s = scpi_board()
    found = s.status("CORE", ids[connector])
    assert re.fullmatch(r'"0x[0-9A-F]{2}(,0x[0-9A-F]{2})*"', found), found
    assert s.status("CORE", ids[other]) == '"none"'
    ask(request, f"Unplug it from {connector}")


@pytest.mark.manual
@pytest.mark.parametrize("connector", ["CN7", "CN8"])
def test_manual_bus_stuck(connector, request, scpi_board, uart):
    """A person shorts SDA to GND on the connector below and the board restarts: it
    still boots, with the I2C scan under 100 ms, and reports "bus stuck" for that
    connector.

    | Case | Connector |
    |---|---|
    | CN7 | CN7, the I2C1 bus |
    | CN8 | CN8, the I2C2 bus |
    """
    scpi_board().finish()
    ask(request, f"Short {connector}'s SDA to GND")
    uart.clear()
    reset_with(0)
    uart.wait_for(BOOT_RE, 5)
    m = uart.wait_for(SCAN_RE, 5)
    assert m.group(2 if connector == "CN7" else 3) == "bus stuck"
    assert int(m.group(4)) < 100
    ask(request, "Remove the short")
