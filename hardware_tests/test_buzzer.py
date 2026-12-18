"""The Buzzer (Build: on-device editing and Buzzer, issue #51; decided in #19, with
the #51 plan's answers).

One tone, 600 Hz, on PB0 (TIM3 CH3, AF2). The UI Service owns it and its five
Config Parameters, all ON by default: keyBeep (a 30 ms blip for each Soft Key press
that does something), startupBeep (the startup Morse "?" at 24 WPM, #82),
warningBeep (a 250 ms blip for each new Warning), errorBeep (on a Fatal Error, the
tone for the whole second the red LED is lit) and remoteBeep (remote operation
starting and stopping, sounded and tested by #68).

A test run is silent unless --gte-sound is given (#82): every reset switches the five
OFF. The tests here are marked sound, so they keep them as configured.

The tests read the buzzer log over SWD (lcd.read_buzzer: every tone the driver
played, timed in firmware ms) and TIM3's registers. The bring-up in bringup/buzzer/
showed by ear that the pin does what these registers say.
"""

import time
from functools import partial

import pytest

from gte_fixtures import TEST_ENV, Scpi, log_dir, openocd
from lcd import (
    APP_PAGE,
    FATAL,
    KEY_SOUND,
    MORSE_SOUND,
    SELECT,
    WARNING_SOUND,
    beeps_since,
    goto_page,
    hold_sampling,
    open_editor,
    open_lcd,
    press,
    presses,
    read_buzzer,
    read_state,
    read_words,
    wait_state,
)
from test_display import ahb_div, apb_div, sysclk

pytestmark = [pytest.mark.hardware, pytest.mark.ui1]

UI = "UI"
PARAMS = ["keyBeep", "warningBeep", "errorBeep", "remoteBeep", "startupBeep"]
TONE_HZ = 600
KEY_MS, WARNING_MS = 30, 250
DOT_MS = 50  # 24 WPM
TOL_MS = 2  # every tone's length, and Morse gaps (the log is in whole ms)

RCC = 0x58024400
GPIOA = 0x58020000
GPIOB = 0x58020400
TIM3 = 0x40000400
OC3M_PWM1, OC3M_FORCED_LOW = 6, 4


@pytest.fixture
def lcd(scpi_board):
    """lcd(scenario="normal", ...) -> Scpi, once the first page shows (open_lcd)."""
    return partial(open_lcd, scpi_board)


def lengths(beeps) -> list[int]:
    return [b.length_ms for b in beeps]


def assert_lengths(beeps, want: int, n: int) -> None:
    assert len(beeps) == n, f"{len(beeps)} tones, wanted {n}: {beeps}"
    for b in beeps:
        assert abs(b.length_ms - want) <= TOL_MS, f"{lengths(beeps)} ms, wanted {want}"


def decode_oc3m(ccmr2: int) -> int:
    """TIM3 CH3's output compare mode, from CCMR2."""
    return ((ccmr2 >> 4) & 7) | (((ccmr2 >> 16) & 1) << 3)


def oc3m() -> int:
    return decode_oc3m(read_words(TIM3 + 0x1C)[0])


# ------------------------------------------------------------------ the settings


@pytest.mark.sound
def test_buzzer_params(lcd):
    """After a Factory Reset, reads the UI Service's five Buzzer Config Parameters over
    SCPI and on the LCD's User Interface page: all are ON. Sets one OFF over SCPI and
    another OFF in the LCD editor: both read OFF, and stay OFF after a reset.

    The Buzzer is from issue #51 (decided in #19)."""
    s = lcd(env=TEST_ENV)
    for p in PARAMS:
        assert s.parameter(UI, p) == "1", p  # SCPI's ON
    st = goto_page("User Interface")
    for label in [
        "Beep on key press",
        "Beep on Warning",
        "Beep on Fatal Error",
        "Beep on remote operation",
        "Beep on startup",
    ]:
        assert st.row(label) == "ON", label
    s.set_parameter(UI, "warningBeep", "OFF")
    open_editor("Beep on remote operation", page="User Interface")
    presses([1, 3])  # toggle, Save
    st = read_state()
    assert st.mode == SELECT and st.row("Beep on remote operation") == "OFF"
    s = lcd(env=TEST_ENV, config=None)  # reset, keeping the stored config
    assert [s.parameter(UI, p) for p in PARAMS] == ["1", "0", "1", "0", "1"]
    s.set_parameter(UI, "warningBeep", "ON")
    s.set_parameter(UI, "remoteBeep", "ON")


# ------------------------------------------------------------------ the hardware


@pytest.mark.test_app
@pytest.mark.sound
def test_buzzer_pwm(lcd, uart):
    """Reads the pin and TIM3's registers over SWD while idle and on a Fatal Error: PB0
    is TIM3 channel 3 (AF2); idle, the output is forced low so no current flows through
    the Buzzer; while the Fatal Error's tone sounds it is 600 Hz to within 1 % at 50 %
    duty."""
    s = lcd(env=TEST_ENV)
    moder = read_words(GPIOB)[0]
    afrl = read_words(GPIOB + 0x20)[0]
    assert moder & 3 == 2 and afrl & 0xF == 2, "PB0 not TIM3_CH3 (AF2)"
    assert oc3m() == OC3M_FORCED_LOW, "idle, but TIM3 CH3 not forced low"
    ccer = read_words(TIM3 + 0x20)[0]
    assert (ccer >> 8) & 0b11 == 0b01, "CC3 not enabled, active high"
    assert read_words(GPIOB + 0x10)[0] & 1 == 0, "PB0 high while idle"
    s.check_queue_at_end = False
    s.write("TEST:FAT")
    wait_state(lambda st: st.screen == FATAL, 5, "the Fatal Error screen")
    psc, arr = read_words(TIM3 + 0x28, 2)
    ccr3 = read_words(TIM3 + 0x3C)[0]
    d1cfgr, d2cfgr = read_words(RCC + 0x18, 2)
    hclk = sysclk(uart) / ahb_div((d1cfgr >> 8) & 0xF) / ahb_div(d1cfgr & 0xF)
    ppre1 = apb_div((d2cfgr >> 4) & 7)
    assert not (read_words(RCC + 0x10)[0] >> 15) & 1, "TIMPRE set"
    timclk = hclk if ppre1 == 1 else hclk / ppre1 * 2  # RCC TIMPRE = 0
    freq = timclk / ((psc + 1) * (arr + 1))
    assert abs(freq - TONE_HZ) <= TONE_HZ * 0.01, f"tone {freq:.1f} Hz"
    assert abs(ccr3 / (arr + 1) - 0.5) <= 0.01, f"duty {ccr3 / (arr + 1):.3f}"
    for _ in range(40):  # catch it sounding (on for 1 s of every 2)
        if oc3m() == OC3M_PWM1:
            break
        time.sleep(0.05)
    else:
        pytest.fail("TIM3 CH3 never in PWM mode on the Fatal Error screen")


# ------------------------------------------------------------------ the sounds


@pytest.mark.sound
def test_startup_morse(lcd):
    """Resets the board and reads the Buzzer log over SWD: it sends Morse "?" (..--..)
    at 24 WPM, with 50 ms dots, 150 ms dashes and 50 ms between them (each to within 2
    ms), starting within 100 ms of the UI Service starting, which doesn't wait for it.
    """
    lcd(env=TEST_ENV)
    _, log = read_buzzer()
    morse = [b for b in log if b.sound == MORSE_SOUND]
    assert len(morse) == 6, f"Morse: {morse}"
    want = [DOT_MS, DOT_MS, 3 * DOT_MS, 3 * DOT_MS, DOT_MS, DOT_MS]
    for b, w in zip(morse, want):
        assert abs(b.length_ms - w) <= TOL_MS, f"{lengths(morse)} ms, wanted {want}"
    for a, b in zip(morse, morse[1:]):
        gap = b.start_ms - (a.start_ms + a.length_ms)
        assert abs(gap - DOT_MS) <= TOL_MS, f"gap {gap} ms between {a} and {b}"
    lines = read_state().boot_lines
    ui = [i for i, (_, line) in enumerate(lines) if "User Interface" in line]
    assert ui and ui[0] + 1 < len(lines), lines
    started, next_started = lines[ui[0]][0], lines[ui[0] + 1][0]
    assert 0 <= morse[0].start_ms - started <= 100, (started, morse[0])
    assert next_started - started < 100, "the UI Service waited for the Morse"


@pytest.mark.sound
def test_startup_morse_off(lcd):
    """Resets the board with keyBeep OFF and startupBeep ON, then with startupBeep OFF,
    reading the Buzzer log each time: the startup Morse sounds the first time and not
    the second."""
    s = lcd(env=TEST_ENV)
    s.set_parameter(UI, "keyBeep", "OFF")
    s = lcd(env=TEST_ENV, config=None)
    _, log = read_buzzer()
    assert len([b for b in log if b.sound == MORSE_SOUND]) == 6
    s.set_parameter(UI, "keyBeep", "ON")
    s.set_parameter(UI, "startupBeep", "OFF")
    s = lcd(env=TEST_ENV, config=None)
    _, log = read_buzzer()
    assert [b for b in log if b.sound == MORSE_SOUND] == []
    s.set_parameter(UI, "startupBeep", "ON")


@pytest.mark.test_app
def test_silent_by_default(lcd):
    """Starts a test without --gte-sound or the sound mark, reads the five Buzzer Config
    Parameters and the Buzzer log, then presses keys and raises a Warning: all five are
    OFF, nothing has sounded since the reset (no startup Morse), and nothing sounds
    after.

    Test runs are silent unless asked (#82)."""
    s = lcd(env=TEST_ENV)
    assert [s.parameter(UI, p) for p in PARAMS] == ["0"] * len(PARAMS)
    count, _ = read_buzzer()
    assert count == 0, f"{count} tones since the reset"
    presses([1, 1])  # Next, Next
    s.warn(1)
    time.sleep(0.5)
    assert read_buzzer()[0] == 0


@pytest.fixture
def quiet_lcd(lcd) -> Scpi:
    """The first page, past the startup Morse."""
    s = lcd(env=TEST_ENV)
    time.sleep(0.5)
    return s


@pytest.mark.sound
def test_key_blip(quiet_lcd):
    """Presses Edit, then Back, on the LCD's Display page, reading the Buzzer log over
    SWD: each press plays one 30 ms blip."""
    goto_page("Display")
    count, _ = read_buzzer()
    presses([4, 4])  # Edit, Back
    assert_lengths(beeps_since(count), KEY_MS, 2)


@pytest.mark.sound
def test_key_blip_blank_cell(quiet_lcd):
    """Presses Soft Keys 2 and 3 on the LCD's Display page, where the legend has nothing
    for them: the Buzzer makes no sound."""
    st = goto_page("Display")
    # A page that fits: Soft Keys 2 and 3 are blank
    assert st.legend[1] == "" and st.legend[2] == "", st.legend
    count, _ = read_buzzer()
    presses([2, 3])
    assert beeps_since(count) == [], "a blank cell made a sound"


@pytest.mark.test_app
@pytest.mark.sound
def test_key_blip_hold(quiet_lcd):
    """Holds Del for 2.5 s in Name's editor on the LCD, which goes Back at 2 s: one
    30 ms blip plays, at the press, and none when the hold acts."""
    open_editor("Name")
    count, _ = read_buzzer()
    hold_sampling(4, 2500, [2600])
    assert read_state().mode == SELECT
    assert_lengths(beeps_since(count), KEY_MS, 1)


@pytest.mark.test_app
@pytest.mark.sound
def test_key_blip_waking_legend(quiet_lcd):
    """Waits for the Soft Key Legend to hide on an Application page, then presses a key:
    the press that brings the legend back plays one 30 ms blip."""
    goto_page("Test page A")
    wait_state(lambda st: not st.legend_visible, 7, "the legend hiding")
    count, _ = read_buzzer()
    press(2)
    st = read_state()
    assert st.page_kind == APP_PAGE and st.legend_visible
    assert_lengths(beeps_since(count), KEY_MS, 1)


@pytest.mark.sound
def test_key_blip_off(quiet_lcd):
    """Sets keyBeep OFF and presses Next twice, which changes the LCD's page each time:
    the Buzzer makes no sound."""
    quiet_lcd.set_parameter(UI, "keyBeep", "OFF")
    before = read_state()
    count, _ = read_buzzer()
    presses([1, 1])
    assert read_state().page_index == (before.page_index + 2) % before.page_count
    assert beeps_since(count) == []


@pytest.mark.test_app
@pytest.mark.sound
def test_warning_blip(lcd):
    """Raises Warnings over SCPI, reading the Buzzer log over SWD: a new Warning plays
    one 250 ms blip, the same code raised again plays nothing, and three raised together
    play three separate blips. With warningBeep OFF a Warning is silent, but still pops
    up.

    Not repeating a Warning's blip was decided in #19."""
    s = lcd(env=TEST_ENV)
    time.sleep(0.5)  # past the startup Morse
    count, _ = read_buzzer()
    s.warn(1)
    time.sleep(0.5)
    beeps = beeps_since(count)
    assert [b.sound for b in beeps] == [WARNING_SOUND]
    assert_lengths(beeps, WARNING_MS, 1)
    count, _ = read_buzzer()
    s.warn(1)
    time.sleep(0.5)
    assert beeps_since(count) == [], "a Warning raised again beeped"
    count, _ = read_buzzer()
    s.warn(2, 3, 4)
    time.sleep(1.5)
    beeps = beeps_since(count)
    assert_lengths(beeps, WARNING_MS, 3)
    for a, b in zip(beeps, beeps[1:]):
        assert b.start_ms >= a.start_ms + a.length_ms + 20, f"run together: {beeps}"
    s.set_parameter(UI, "warningBeep", "OFF")
    count, _ = read_buzzer()
    s.warn(5)
    # Behind the popups of 1401-1404, 2 s each
    wait_state(lambda st: st.popup_code == 1405, 10, "the Warning 1405 popup")
    time.sleep(0.5)
    assert beeps_since(count) == []
    s.set_parameter(UI, "warningBeep", "ON")


def fatal_samples(n: int = 100, every_ms: int = 50) -> list[tuple[bool, bool]]:
    """(tone on, red LED lit) about every `every_ms`, each pair read together."""
    cmds = ["init"]
    for _ in range(n):
        cmds.append(
            f'echo "S=[read_memory {TIM3 + 0x1C:#x} 32 1] '
            f'[read_memory {GPIOA + 0x14:#x} 32 1]"'
        )
        cmds.append(f"sleep {every_ms}")
    cmds.append("shutdown")
    out = openocd("; ".join(cmds), timeout=30 + n * every_ms / 1000)
    (log_dir() / "fatal_samples.txt").write_text(out)
    samples = []
    for line in out.splitlines():
        if line.startswith("S="):
            ccmr2, odr = (int(w, 0) for w in line[2:].split())
            samples.append((decode_oc3m(ccmr2) == OC3M_PWM1, not odr & (1 << 10)))
    assert len(samples) == n, out[-1500:]
    return samples


@pytest.mark.test_app
@pytest.mark.parametrize("context", ["running", "config-load"])
@pytest.mark.sound
def test_fatal_beep(context, lcd, run_scenario, uart):
    """Causes a Fatal Error as below and samples the tone and the red LED over SWD every
    50 ms for 5 s: the tone is on exactly while the red LED is lit (1 s on, 1 s off),
    and holding Soft Key 4 still restarts the board.

    | Case | When the Fatal Error happens |
    |---|---|
    | running | while running (TEST:FAT over SCPI) |
    | config-load | at boot, before the scheduler starts (the EEPROM is full) |
    """
    if context == "running":
        s = lcd(env=TEST_ENV)
        s.check_queue_at_end = False
        s.write("TEST:FAT")
    else:
        with pytest.raises(pytest.fail.Exception):
            run_scenario("eeprom_full")
    wait_state(lambda st: st.screen == FATAL, 15, "the Fatal Error screen")
    samples = fatal_samples()
    mismatched = [i for i, (tone, led) in enumerate(samples) if tone != led]
    assert len(mismatched) <= 2, f"tone and LED differ at samples {mismatched}"
    changes = sum(1 for a, b in zip(samples, samples[1:]) if a[0] != b[0])
    assert changes >= 3, f"the tone changed {changes} times in 5 s"
    uart.clear()
    hold_sampling(4, 3500, [3600])
    uart.wait_for(r"^GTE reset reason=software", 10)


@pytest.mark.test_app
@pytest.mark.sound
def test_fatal_beep_off(lcd):
    """Sets errorBeep OFF, causes a Fatal Error and samples the tone and the red LED
    over SWD for 3 s: nothing sounds, the red LED still flashes, holding Soft Key 4
    still restarts, and errorBeep is still OFF afterwards."""
    s = lcd(env=TEST_ENV)
    s.set_parameter(UI, "errorBeep", "OFF")
    s.check_queue_at_end = False
    s.write("TEST:FAT")
    wait_state(lambda st: st.screen == FATAL, 5, "the Fatal Error screen")
    samples = fatal_samples(60)
    assert not any(tone for tone, _ in samples), "sounded with errorBeep OFF"
    leds = [led for _, led in samples]
    assert any(leds) and not all(leds), "the red LED isn't flashing"
    hold_sampling(4, 3500, [3600])
    s = lcd(env=TEST_ENV, config=None)
    assert s.parameter(UI, "errorBeep") == "0"
    s.set_parameter(UI, "errorBeep", "ON")


@pytest.mark.test_app
@pytest.mark.sound
def test_beep_overlap(lcd):
    """Raises a Warning over SCPI while pressing a Soft Key, reading the Buzzer log: the
    key blip and the Warning blip each play whole, one after the other, never
    overlapping."""
    s = lcd(env=TEST_ENV)
    time.sleep(0.5)
    count, _ = read_buzzer()
    s.write('TEST:WARN 6,"bench"')
    press(1, ms=40, gap_ms=600)  # Next, while the Warning is being raised
    assert s.errors() == [(1406, "Test warning 6: bench")]
    beeps = sorted(beeps_since(count), key=lambda x: x.start_ms)
    assert sorted(b.sound for b in beeps) == [KEY_SOUND, WARNING_SOUND], beeps
    a, b = beeps
    assert b.start_ms >= a.start_ms + a.length_ms, f"overlapping: {beeps}"
    want = {KEY_SOUND: KEY_MS, WARNING_SOUND: WARNING_MS}
    for x in beeps:
        assert abs(x.length_ms - want[x.sound]) <= TOL_MS, beeps


@pytest.mark.test_app
@pytest.mark.manual
@pytest.mark.sound
def test_manual_buzzer_sounds(lcd):
    """A person listens to the startup Morse, a key blip, a Warning blip and the Fatal
    Error beeping with the red LED, pressing the real Soft Key 1 after each if it
    sounded right and Soft Key 4 if not: all four sounded right."""
    from test_navigation import wait_real_key

    verdicts = {}
    print('\nListen: Morse "?" (di-di-dah-dah-di-dit) as the board starts')
    s = lcd(env=TEST_ENV)
    verdicts["morse"] = wait_real_key()
    time.sleep(1)
    print("Listen: one short key blip")
    press(1)
    verdicts["key"] = wait_real_key()
    time.sleep(1)
    print("Listen: one longer Warning blip")
    s.warn(1)
    verdicts["warning"] = wait_real_key()
    print("Listen and look: beeping exactly while the red LED is lit")
    s.check_queue_at_end = False
    s.write("TEST:FAT")
    verdicts["fatal"] = wait_real_key()
    bad = [k for k, v in verdicts.items() if v != 1]
    assert not bad, f"sounded wrong: {bad}"
