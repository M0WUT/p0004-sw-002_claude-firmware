"""The I2C driver (issue #45): probing, reads, writes and failures on the LCD Board's
own devices (the config EEPROM at 0x50 and the TMP102 at 0x48), and the boot scan of
the internal bus and the user connectors CN7 and CN8.

The test Application's TEST:BUS commands call the driver. Buses: 4 = I2C4 (internal),
1 = I2C1 (CN7), 2 = I2C2 (CN8). Expected values come from the chips' datasheets."""

import re
import time

import pytest

from conftest import APP, BOOT_RE, TEST_ENV, reset_with, Scpi

pytestmark = pytest.mark.hardware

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


def test_probe(scpi):
    """The EEPROM and TMP102 ACK; the Board and IO Expander addresses don't (none are
    fitted). 500 probes of an absent address don't disturb the next read."""
    assert probe(scpi, EEPROM) and probe(scpi, TMP102)
    for addr in (0x51, 0x52, 0x30):
        assert not probe(scpi, addr), f"something ACKs at {addr:#x}"
    for _ in range(500):
        assert not probe(scpi, ABSENT)
    assert data(scpi, EEPROM, 2, 0x7FFA, 2) == "2948"


def test_read_known_registers(scpi):
    """The TMP102's limits read their power-on values in both byte orders, by byte, by
    word and as a block, and the EEPROM's factory ID reads through 2-byte addressing.
    """
    assert word(scpi, T_LOW) == 0x4B00
    assert word(scpi, T_HIGH) == 0x5000
    assert word(scpi, T_HIGH, LSB) == 0x0050
    assert scpi.query(f"TEST:BUS:BYTE? 4,{TMP102},1,{T_LOW}") == str(0x4B)
    assert data(scpi, TMP102, 1, T_LOW, 2) == "4B00"
    assert data(scpi, EEPROM, 2, 0x7FFA, 2) == "2948"


def test_write_read_back(scpi):
    """A 16-bit write to the TMP102's T_HIGH reads back in the same byte order, and a
    byte write to a spare EEPROM address reads back; both are restored."""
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


def test_data_nack(scpi):
    """Reading a block from an absent address gives -1 and nothing else happens."""
    assert data(scpi, ABSENT, 1, 0, 4) == "-1"
    assert data(scpi, ABSENT, 2, 0, 1) == "-1"
    assert data(scpi, EEPROM, 2, 0x7FFA, 2) == "2948"
    assert not scpi.warnings_active()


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
    """A failed byte or word transfer while running is a Fatal Error naming the bus,
    address and register."""
    scpi.check_queue_at_end = False
    scpi.write(command)
    uart.wait_for(rf"\[I2CBus\]\s*\tERROR\t{code}\t{message}: I2C4 0x10 reg 0x07$", 5)


def test_failure_recorded(scpi_board, uart):
    """Real EEPROM: the Fatal Error after a failed read is still saved over the same
    bus, and reported at the next boot."""
    s = scpi_board(env=TEST_ENV)
    s.check_queue_at_end = False
    s.write(f"TEST:BUS:BYTE? 4,{ABSENT},1,7")
    uart.wait_for(r"\tERROR\t1\tI2C read failed", 5)
    time.sleep(0.5)
    uart.clear()
    reset_with(0)
    uart.wait_for(r"Last Fatal Error: 1 I2C read failed: I2C4 0x10 reg 0x07", 5)


def test_bus_shared_between_tasks(scpi_board):
    """20 s of EEPROM reads and config saves in the SCPI task, with another task
    reading the TMP102 all the time: every value is right."""
    s = scpi_board(env=TEST_ENV)
    s.ok("TEST:BUS:STR 20000")
    end, n = time.time() + 19, 0
    while time.time() < end:
        assert data(s, EEPROM, 2, 0x7FFA, 2) == "2948"
        if n % 50 == 0:  # each save writes a few bytes: keep them few
            s.set_parameter(APP, "count", "20" if n % 100 else "25")
        n += 1
    time.sleep(1.5)
    running, reads, wrong = s.query("TEST:BUS:STR?").split(",")
    assert (running, wrong) == ("0", "0")
    assert int(reads) > 5000 and n > 500, (reads, n)


@pytest.mark.xfail(
    reason="blocked: the pull-ups on CN7 and CN8 (I2C1, I2C2) aren't fitted yet",
    strict=True,  # fails once they are, so this can't be left behind
)
def test_scan(scpi, uart):
    """The boot scan finds the EEPROM and TMP102 on the internal bus and nothing on
    CN7 and CN8 (nothing is plugged in), in CORE's Status Values and the boot log."""
    m = uart.wait_for(SCAN_RE, 2)
    assert m.groups()[:3] == ("0x48,0x50", "none", "none")
    assert scpi.status("CORE", "i2cInternal") == '"0x48,0x50"'
    assert scpi.status("CORE", "i2cCn7") == '"none"'
    assert scpi.status("CORE", "i2cCn8") == '"none"'


def test_scan_once_and_quick(scpi, uart):
    """All three buses are scanned once, in under 100 ms, and not again."""
    m = uart.wait_for(SCAN_RE, 2)
    assert int(m.group(4)) < 100
    time.sleep(5)
    assert len(uart.lines_matching(SCAN_RE)) == 1


@pytest.mark.manual
@pytest.mark.parametrize("connector", ["CN7", "CN8"])
def test_manual_user_bus(connector, request, scpi_board, uart):
    """A person plugs an I2C device into CN7 (then CN8): it is listed on that bus only
    after a restart. With SDA shorted to GND the board still boots, quickly, and
    reports "bus stuck"."""

    def ask(text: str):
        capture = request.config.pluginmanager.getplugin("capturemanager")
        with capture.global_and_fixture_disabled():
            input(f"\n{text}, then press Enter: ")

    ids = {"CN7": "i2cCn7", "CN8": "i2cCn8"}
    other = "CN8" if connector == "CN7" else "CN7"
    ask(f"Plug an I2C device into {connector} only")
    s = scpi_board()
    found = s.status("CORE", ids[connector])
    assert re.fullmatch(r'"0x[0-9A-F]{2}(,0x[0-9A-F]{2})*"', found), found
    assert s.status("CORE", ids[other]) == '"none"'
    s.finish()
    ask(f"Unplug it and short {connector}'s SDA to GND")
    uart.clear()
    reset_with(0)
    uart.wait_for(BOOT_RE, 5)
    m = uart.wait_for(SCAN_RE, 5)
    assert m.group(2 if connector == "CN7" else 3) == "bus stuck"
    assert int(m.group(4)) < 100
    ask("Remove the short")
