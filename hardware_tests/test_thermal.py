"""The THERMAL Service (Build: Thermal and Power, issue #52): temperature Sensors, the
warning and critical temperatures, the temperature unit, fans and the Application's
fan mapping.

The rigs have no IO Board, so the LCD Board's TMP102 (I2C4, 0x48) is the only Sensor;
tests that need fans are xfail (needs_boards). DIAG:THERmal:FAKE stands in for heat:
THERMAL uses the faked value, but the critical temperature's restart check always
reads the real TMP102.
"""

import re
import time

import pytest

from gte_fixtures import TEST_ENV, TEST_RAM_ENV
from lcd import FATAL, goto_page, hold_sampling, open_lcd, read_state, wait_state

pytestmark = [pytest.mark.hardware, pytest.mark.thermal1]

TMP102 = 0x48
MSB = 0  # TEST:BUS byte order: MSB first
SENSOR = "lcdTemperature"
WARNING, CRITICAL = 50.0, 60.0  # LCD Board v1's defaults (issue #52)


def tmp102_celsius(s) -> float:
    """The TMP102's temperature register, read directly over TEST:BUS."""
    word = int(s.query(f"TEST:BUS:WORD? 4,{TMP102},1,0,{MSB}"))
    signed = word - 0x10000 if word & 0x8000 else word
    return (signed >> 4) * 0.0625


def reading(s) -> float:
    return float(s.status("THERMAL", SENSOR))


@pytest.mark.test_app
def test_tmp102_sensor(scpi):
    """Reads THERMAL's Status Value for the LCD Board's TMP102 over SCPI and the chip
    itself over I2C: the Status Value is in °C, within 0.5 °C of the chip, and plausible
    for a bench (10 to 50 °C).

    The THERMAL Service is from issue #52."""
    assert SENSOR in scpi.query('SYST:GTE:STAT:CAT? "THERMAL"')
    t = reading(scpi)
    direct = tmp102_celsius(scpi)
    assert abs(t - direct) <= 0.5, f"Status Value {t}, chip {direct}"
    assert 10 <= t <= 50


def param(s, name: str) -> str:
    return s.parameter("THERMAL", name)


def wait_status(s, name: str, want: str, timeout: float = 3.0) -> None:
    """THERMAL reads its Sensors once a second: wait for a Status Value."""
    end = time.time() + timeout
    while (got := s.status("THERMAL", name)) != want:
        assert time.time() < end, f"{name} is {got}, not {want}, after {timeout} s"
        time.sleep(0.2)


def fake(s, celsius: float) -> None:
    s.ok(f'DIAG:THER:FAKE "{SENSOR}",{celsius}')


def test_threshold_parameters(scpi):
    """Reads and sets the TMP102's thresholds over SCPI: they default to 50 °C (warning)
    and 60 °C (critical), with a 5 °C hysteresis, in °C; a warning temperature at or
    above the critical one, or a critical one at or below the warning one, is refused
    with -221 and changes nothing; and 45.5 °C is accepted as the warning temperature.
    """
    assert param(scpi, "temperatureUnit") == "CELSIUS"
    assert param(scpi, f"{SENSOR}Warning") == "50.0"
    assert param(scpi, f"{SENSOR}Critical") == "60.0"
    assert param(scpi, "hysteresis") == "5.0"
    for name, bad in (("Warning", "60"), ("Warning", "75.5"), ("Critical", "50")):
        scpi.write(f'SYST:GTE:PAR "THERMAL","{SENSOR}{name}",{bad}')
        code, text = scpi.expect_error(-221)
        assert "warning temperature" in text or "critical temperature" in text
    assert param(scpi, f"{SENSOR}Warning") == "50.0"
    assert param(scpi, f"{SENSOR}Critical") == "60.0"
    scpi.set_parameter("THERMAL", f"{SENSOR}Warning", "45.5")
    assert param(scpi, f"{SENSOR}Warning") == "45.5"


@pytest.mark.test_app
def test_warning_temperature(scpi_diag):
    """Fakes the TMP102's reading over SCPI (DIAG:THERmal:FAKE): at 52 °C Warning 601 is
    raised, giving the Sensor, its reading and the warning temperature; at 48 °C it
    stays (within the 5 °C hysteresis); at 44 °C it clears; and clearing the fake brings
    back the real reading."""
    s = scpi_diag
    assert s.status("THERMAL", "warningTemperature") == "0"
    fake(s, 52)
    wait_status(s, "warningTemperature", "1")
    assert s.errors() == [
        (601, "Warning temperature: LCD Board 52.0 °C (warning 50.0 °C)")
    ]
    assert s.warnings_active()
    fake(s, 48)
    time.sleep(2.5)
    assert s.status("THERMAL", "warningTemperature") == "1", "cleared within hysteresis"
    fake(s, 44)
    wait_status(s, "warningTemperature", "0")
    assert not s.warnings_active()
    s.ok("DIAG:THER:FAKE:CLE")
    time.sleep(1.5)
    assert abs(reading(s) - tmp102_celsius(s)) <= 0.5, "fake not cleared"


def test_fake_refused(scpi_diag):
    """Fakes a reading for a Sensor that doesn't exist, and 151 °C, more than a TMP102
    can read: they are refused with -224 and -222, and no Warning is raised."""
    s = scpi_diag
    s.write('DIAG:THER:FAKE "noSuchSensor",30')
    s.expect_error(-224)
    s.write(f'DIAG:THER:FAKE "{SENSOR}",151')
    s.expect_error(-222)
    assert s.status("THERMAL", "warningTemperature") == "0"


CRITICAL_TEXT = "LCD Board 65.0 °C (critical 60.0 °C)"


def go_critical(s) -> None:
    """Fake the TMP102 above its critical temperature and wait for the Fatal Error."""
    s.check_queue_at_end = False  # SCPI stops with the Fatal Error
    s.write(f'DIAG:THER:FAKE "{SENSOR}",65')
    wait_state(lambda st: st.screen == FATAL, 5, "the Fatal Error screen")


@pytest.fixture
def lcd(scpi_board):
    """lcd(env=TEST_RAM_ENV) -> Scpi with DIAG unlocked, once the first page shows."""
    return lambda env=None, **kw: open_lcd(
        scpi_board, unlock=True, **({"env": env} if env else {}), **kw
    )


def test_critical_temperature(lcd, uart):
    """Fakes the TMP102 at 65 °C, above its 60 °C critical temperature: the board stops
    with Fatal Error 602, showing the Sensor, its reading and the critical temperature
    on the LCD and the UART."""
    go_critical(lcd())
    st = read_state()
    assert st.fatal == ["Fatal Error 602", "Critical temperature", CRITICAL_TEXT]
    uart.wait_for(rf"\t602\tCritical temperature: {re.escape(CRITICAL_TEXT)}", 2)


def test_critical_restart_allowed(lcd, uart):
    """With the real TMP102 below its 50 °C warning temperature, fakes 65 °C to cause
    the critical temperature's Fatal Error: restarting is allowed, as the check reads
    the real chip; Soft Key 4 reads "Restart" and a 3 s hold restarts, reporting Fatal
    Error 602."""
    s = lcd(env=TEST_ENV)
    assert reading(s) < WARNING, "the bench is too warm for this test"
    go_critical(s)
    st = wait_state(lambda st: st.legend[3] == "Restart", 2.5, "Restart")
    assert st.status_text == ""
    uart.clear()
    hold_sampling(4, 3500, [3600])
    uart.wait_for(r"^GTE reset reason=software", 5)
    uart.wait_for(r"Last Fatal Error: 602 Critical temperature", 5)


@pytest.mark.test_app
def test_critical_restart_blocked(lcd, uart):
    """Sets the warning temperature to 5 °C, below the room's, then causes the critical
    temperature's Fatal Error: restarting is blocked; Soft Key 4 reads "Blocked", the
    reason gives the real TMP102's reading (within 1 °C of a direct read) against 5 °C,
    and a 4 s hold doesn't restart."""
    s = lcd()
    s.set_parameter("THERMAL", f"{SENSOR}Warning", "5")
    wait_status(s, "warningTemperature", "1")
    assert [e[0] for e in s.errors()] == [601]
    before = tmp102_celsius(s)
    go_critical(s)
    st = wait_state(lambda st: st.legend[3] == "Blocked", 2.5, "Blocked")
    m = re.fullmatch(
        r"Restart blocked: (-?\d+\.\d) °C, must be below 5\.0 °C", st.status_text
    )
    assert m, st.status_text
    assert abs(float(m.group(1)) - before) <= 1.0
    uart.clear()
    (held,) = hold_sampling(4, 4000, [2000])
    assert held.hold_progress == 0, "progress shown while blocked"
    time.sleep(1)
    assert "GTE boot" not in uart.text, "restarted while blocked"
    assert read_state().screen == FATAL


def test_temperature_unit(lcd):
    """Sets the temperature unit to FAHRENHEIT: readings, thresholds, hysteresis and the
    Warning text are in °F over SCPI and on the LCD's Thermal page, and thresholds are
    entered in °F (303 °F is refused). Set back to CELSIUS, a threshold entered as 113
    °F reads 45.0 °C."""
    s = lcd()
    celsius = reading(s)
    s.set_parameter("THERMAL", "temperatureUnit", "FAHRENHEIT")
    assert abs(reading(s) - (celsius * 1.8 + 32)) <= 1.0
    assert param(s, f"{SENSOR}Warning") == "122.0"
    assert param(s, f"{SENSOR}Critical") == "140.0"
    assert param(s, "hysteresis") == "9.0"
    s.write(f'SYST:GTE:PAR "THERMAL","{SENSOR}Warning",303')  # 150.6 °C
    s.expect_error(-222)
    s.set_parameter("THERMAL", f"{SENSOR}Warning", "113")
    fake(s, 52)
    wait_status(s, "warningTemperature", "1")
    assert s.errors() == [
        (601, "Warning temperature: LCD Board 125.6 °F (warning 113.0 °F)")
    ]
    st = goto_page("Thermal")
    assert re.fullmatch(r"\d+\.\d °F", st.row("LCD Board")), st.row("LCD Board")
    assert st.row("Warning temperature") == "Yes"
    s.set_parameter("THERMAL", "temperatureUnit", "CELSIUS")
    assert param(s, f"{SENSOR}Warning") == "45.0"
    assert param(s, "hysteresis") == "5.0"


@pytest.mark.test_app
def test_no_fans_without_io_board(scpi, uart):
    """With no IO Board fitted, reads THERMAL over SCPI and the UART: there are 0 fans,
    no fan Status Values or curve parameters, and the test Application's optional fan
    mapping is applied without an error."""
    if scpi.status("CORE", "ioBoard") != '"not fitted"':
        pytest.skip("an IO Board is fitted")
    assert scpi.status("THERMAL", "fans") == "0"
    assert "fan" not in scpi.query('SYST:GTE:STAT:CAT? "THERMAL"').replace('"fans"', "")
    assert "fan" not in scpi.query('SYST:GTE:PAR:CAT? "THERMAL"')
    uart.wait_for(r"\[THERMAL\].*\tFan mapping applied: 1 fan\(s\), optional$", 3)


@pytest.mark.test_app
@pytest.mark.parametrize(
    "scenario, code, text",
    [
        ("fans_required", 603, "Required fan not detected: fan 1"),
        (
            "mapped_sensor_missing",
            604,
            "Fan mapped to a Sensor that isn't present: fan 1: noSuchSensor",
        ),
    ],
    ids=["fans-required", "sensor-missing"],
)
def test_fan_mapping_fatal(scenario, code, text, run_scenario):
    """Boots a test scenario whose fan mapping can't be met, with no IO Board fitted: in
    the Application's first tick, the board stops with the Fatal Error below.

    | Case | The scenario's fan mapping | Fatal Error |
    |---|---|---|
    | fans-required | requires fan 1, not detected | 603 Required fan not detected |
    | sensor-missing | fan 1 follows a missing Sensor | 604 Fan mapped to a Sensor... |
    """
    uart = run_scenario(scenario, env=TEST_RAM_ENV)
    uart.wait_for(rf"\t{code}\t{re.escape(text)}$", 5)


# ------------------------------------------------------- with an IO Board (xfail)

EXPANDER = 0x30
FAN_DUTY, INT_STATUS = 0x30, 0x04


def need_fans(s) -> int:
    """The number of fans, failing (so xfail) if there are none to test."""
    n = int(s.status("THERMAL", "fans"))
    if n == 0:
        pytest.fail("no fans: no IO Board fitted, or its model defines none")
    return n


def fan_duty(s, fan: int = 0) -> int:
    """What the IO Expander holds in FAN_DUTY[fan]."""
    return int(s.query(f"TEST:BUS:BYTE? 4,{EXPANDER},1,{FAN_DUTY + fan}"))


def wait_duty(s, want: int, tolerance: int = 0, timeout: float = 3.0) -> None:
    end = time.time() + timeout
    while abs((got := fan_duty(s)) - want) > tolerance:
        assert time.time() < end, f"FAN_DUTY[0] is {got}, not {want}"
        time.sleep(0.2)


@pytest.mark.test_app
@pytest.mark.needs_boards("io")
def test_fan_detection(scpi):
    """With an IO Board fitted, reads THERMAL's fan Status Values over SCPI: every fan
    in the IO Board model's definition is detected and turning."""
    s = scpi
    for n in range(1, need_fans(s) + 1):
        assert s.status("THERMAL", f"fan{n}Detected") == "1"
        assert int(s.status("THERMAL", f"fan{n}Speed")) > 0


@pytest.mark.test_app
@pytest.mark.needs_boards("io")
def test_fan_curve(scpi_diag):
    """With an IO Board fitted, fakes the TMP102's reading and reads fan 1's duty from
    the IO Expander: it follows the default curve (25 °C 20 % up to 50 °C 100 %), held
    at 20 % below the first point and linear between points; with a 10 s filter, a step
    goes about 63 % of the way in 10 s."""
    s = scpi_diag
    need_fans(s)
    s.set_parameter("THERMAL", "fanFilter", "0")
    for celsius, duty in ((15, 20), (28.5, 28), (42.5, 68), (49, 95)):
        fake(s, celsius)
        wait_duty(s, duty, tolerance=1)
    fake(s, 15)
    wait_duty(s, 20)
    s.set_parameter("THERMAL", "fanFilter", "10")
    fake(s, 49)  # a step from 20 % to 95 %
    time.sleep(10)
    assert abs(fan_duty(s) - (20 + 0.63 * 75)) <= 6


@pytest.mark.test_app
@pytest.mark.needs_boards("io")
def test_curve_ascending(scpi):
    """With an IO Board fitted, sets a fan curve temperature that would put the points
    out of order over SCPI: it is refused with -221 and nothing changes."""
    s = scpi
    need_fans(s)
    s.write('SYST:GTE:PAR "THERMAL","fan1Temp2",40')  # above point 3's 39 °C
    s.expect_error(-221)
    assert param(s, "fan1Temp2") == "32.0"


@pytest.mark.test_app
@pytest.mark.needs_boards("io")
def test_warning_fans_full(scpi_diag):
    """With an IO Board fitted and a 120 s fan filter, fakes the TMP102 above its
    warning temperature: every fan goes to 100 % at once."""
    s = scpi_diag
    fans = need_fans(s)
    s.set_parameter("THERMAL", "fanFilter", "120")
    fake(s, 52)
    wait_status(s, "warningTemperature", "1")
    assert [fan_duty(s, f) for f in range(fans)] == [100] * fans
    s.errors()


@pytest.mark.test_app
@pytest.mark.needs_boards("io")
def test_critical_fans_full(lcd, uart):
    """With an IO Board fitted, causes the critical temperature's Fatal Error: before
    it, every fan is set to 100 % and read back, as the UART shows."""
    s = lcd()
    fans = need_fans(s)
    go_critical(s)
    for n in range(1, fans + 1):
        uart.wait_for(rf"\tFan {n} set to 100 %: read back$", 2)
    uart.wait_for(r"\t602\tCritical temperature", 2)


@pytest.mark.test_app
@pytest.mark.needs_boards("io")
def test_watchdog_kept(scpi):
    """With an IO Board fitted, waits 15 s, then reads the IO Expander's interrupt
    status: its 10 s watchdog hasn't expired (bit 7 clear), as THERMAL writes it every
    second."""
    s = scpi
    if s.status("CORE", "ioBoard") == '"not fitted"':
        pytest.fail("no IO Board fitted")
    time.sleep(15)
    status = int(s.query(f"TEST:BUS:BYTE? 4,{EXPANDER},1,{INT_STATUS}"))
    assert not status & 0x80
