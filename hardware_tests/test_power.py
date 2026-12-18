"""The POWER Service (Build: Thermal and Power, issue #52): power sources and Source
LEDs through the IO Expander, and INA3221 voltage, current and power Sensors.

LCD Board v1 has no INA3221 and the rigs have no IO Board, so only the "nothing
fitted" behaviour passes today. The rest is xfail (needs_boards)."""

import re

import pytest

pytestmark = [pytest.mark.hardware, pytest.mark.power1]

EXPANDER = 0x30
SOURCE_VALID, SOURCE_LED, SOURCE_LED_OVERRIDE = 0x10, 0x20, 0x24
SOURCES = ("barrel", "Powerpole", "USB-PD", "PoE")
SOURCE_STATUS = [
    ("validSources", "Valid sources"),
    ("selectedSource", "Selected source"),
    ("usbPdState", "USB-PD state"),
    ("usbPdContract", "USB-PD contract"),
    ("poeState", "PoE state"),
    ("poeClass", "PoE class"),
]


def expander(s, reg: int, n: int = 1) -> bytes:
    return bytes.fromhex(s.query(f"TEST:BUS:DATA? 4,{EXPANDER},1,{reg},{n}"))


def need_io_board(s) -> None:
    if s.status("CORE", "ioBoard") == '"not fitted"':
        pytest.fail("no IO Board fitted")


def test_no_io_board(scpi_diag):
    """With no IO Board fitted, reads POWER's Status Values over SCPI and tries a Source
    LED override: every power source Status Value reads "not fitted", there are no
    voltage or current Sensors (LCD Board v1 has no INA3221), and the override is
    refused (-221)."""
    s = scpi_diag
    if s.status("CORE", "ioBoard") != '"not fitted"':
        pytest.skip("an IO Board is fitted")
    ids = re.findall(r'"([^"]*)"', s.query('SYST:GTE:STAT:CAT? "POWER"'))
    assert ids == [i for i, _ in SOURCE_STATUS]
    for i, _ in SOURCE_STATUS:
        assert s.status("POWER", i) == '"not fitted"'
    s.write("DIAG:POW:LED 0,2")
    s.expect_error(-221)


@pytest.mark.test_app
@pytest.mark.needs_boards("io")
def test_sources(scpi):
    """With an IO Board fitted, reads POWER's Status Values over SCPI and the IO
    Expander's registers over I2C: the valid and selected power sources, the USB-PD
    state and contract, and the PoE state and class all match the registers."""
    s = scpi
    need_io_board(s)
    valid, selected, pd, mv0, mv1, ma0, ma1, poe, poe_class = expander(
        s, SOURCE_VALID, 9
    )
    names = [n for b, n in enumerate(SOURCES) if valid & (1 << b)]
    assert s.status("POWER", "validSources") == f'"{", ".join(names) or "none"}"'
    want = SOURCES[selected] if selected < len(SOURCES) else "none"
    assert s.status("POWER", "selectedSource") == f'"{want}"'
    states = ("no VBUS", "negotiating", "failed", "contract")
    assert s.status("POWER", "usbPdState") == f'"{states[pd]}"'
    volts, amps = (mv0 | mv1 << 8) / 1000, (ma0 | ma1 << 8) / 1000
    contract = f"{volts:.2f} V {amps:.2f} A" if pd == 3 else "none"
    assert s.status("POWER", "usbPdContract") == f'"{contract}"'
    poe_states = ("not present", "detecting", "failed", "powered")
    assert s.status("POWER", "poeState") == f'"{poe_states[poe]}"'
    assert s.status("POWER", "poeClass") == f'"{poe_class}"'


@pytest.mark.test_app
@pytest.mark.needs_boards("io")
def test_ina3221_sensors(scpi):
    """With an IO Board fitted, reads each INA3221 channel's Sensors over SCPI: every
    channel the Boards' definitions list has a voltage, current and power Sensor, and
    power equals voltage times current to within 1 %."""
    s = scpi
    need_io_board(s)
    ids = re.findall(r'"([^"]*)"', s.query('SYST:GTE:STAT:CAT? "POWER"'))
    channels = [i[: -len("Voltage")] for i in ids if i.endswith("Voltage")]
    if not channels:
        pytest.fail("no INA3221 channel defined")
    for c in channels:
        v = float(s.status("POWER", f"{c}Voltage"))
        a = float(s.status("POWER", f"{c}Current"))
        w = float(s.status("POWER", f"{c}Power"))
        assert abs(w - v * a) <= 0.01 * abs(v * a) + 0.001


@pytest.mark.test_app
@pytest.mark.needs_boards("io")
def test_source_led_override(scpi_diag):
    """With an IO Board fitted, overrides Source LED 3 over SCPI (DIAG:POWer:LED 3,20)
    and then clears the override: the IO Expander shows the override and the LED's new
    setting, and after clearing, the LED is the IO Expander's again."""
    s = scpi_diag
    need_io_board(s)
    s.ok("DIAG:POW:LED 3,20")  # 0x14: blue, slow blink
    assert expander(s, SOURCE_LED_OVERRIDE)[0] & 0x08
    assert expander(s, SOURCE_LED + 3)[0] == 0x14
    s.ok("DIAG:POW:LED:CLE 3")
    assert not expander(s, SOURCE_LED_OVERRIDE)[0] & 0x08
