"""The TFT, startup screen, colours, config prompts on the LCD and the Fatal Error
screen (Build: Display and navigation, issue #50).

Soft Key presses (the override word) and the screen (the UI state block and the shadow
framebuffer) go over SWD (see lcd.py); settings, test Warnings and Fatal Errors are
made over SCPI. The panel itself has no
read-back path (issue #50, Q1), so only the manual test shows that the glass works:
these prove the MCU side (SPI, DMA, backlight, and what was sent).
"""

import re
import time
from functools import partial

import pytest

from conftest import (
    PROMPT_RE,
    REPO,
    SCENARIOS,
    APP,
    TEST_ENV,
    TEST_RAM_ENV,
    build_cached,
    disturb_cycle_counter,
    hold_keys,
    put_on_board,
    reset_with,
)
from lcd import (
    AMBER,
    BACKGROUND,
    FACTORY_RESET,
    FATAL,
    ORANGE,
    PROMPT,
    RED,
    RESTART_BLOCK_ADDR,
    RESTART_BLOCKED,
    STARTUP,
    WHITE,
    goto_page,
    hold_sampling,
    open_lcd,
    press,
    presses,
    read_state,
    read_words,
    rgb565,
    snapshot,
    wait_page,
    wait_state,
    write_word,
)

pytestmark = pytest.mark.hardware

RCC = 0x58024400
SPI4 = 0x40013400
TIM15 = 0x40014000
GPIOE = 0x58021000
DMA1_S0 = 0x40020010
DMAMUX1_C0 = 0x40020800
DMA_REQUEST_SPI4_TX = 84
ST7789_MAX_SCK = 62.5e6  # TSCYCW 16 ns (ST7789V3 datasheet)
KEY1, KEY4 = 1 << 0, 1 << 3

# Friendly names, in registration order (Core's, then TEST_AUX, then the Application)
SERVICES = [
    "Core",
    "Display",
    "User Interface",
    "Network",
    "Storage",
    "USB Host",
    "Web",
    "USB Device",
    "SCPI",
    "OSS Licences",
    "Test Aux",
    "Test Application",
]


@pytest.fixture
def lcd(scpi_board):
    """lcd(scenario="normal", ...) -> Scpi, once the first page shows (open_lcd)."""
    return partial(open_lcd, scpi_board)


def sysclk(uart) -> int:
    m = uart.wait_for(r"GTE clocks .*sysclk=(\d+)", 2)
    return int(m.group(1))


def ahb_div(hpre: int) -> int:
    return 1 if hpre < 8 else [2, 4, 8, 16, 64, 128, 256, 512][hpre - 8]


def apb_div(ppre: int) -> int:
    return 1 if ppre < 4 else [2, 4, 8, 16][ppre - 4]


def pclk2(uart) -> float:
    """APB2 clock, worked out from SYSCLK and the RCC dividers."""
    d1cfgr, d2cfgr = read_words(RCC + 0x18, 2)
    hclk = sysclk(uart) / ahb_div((d1cfgr >> 8) & 0xF) / ahb_div(d1cfgr & 0xF)
    return hclk / apb_div((d2cfgr >> 8) & 0x7)


def backlight_duty() -> float:
    """TIM15 CH1 duty (0-1), or 0 if the output isn't running."""
    cr1 = read_words(TIM15)[0]
    ccer = read_words(TIM15 + 0x20)[0]
    arr = read_words(TIM15 + 0x2C)[0]
    ccr1 = read_words(TIM15 + 0x34)[0]
    bdtr = read_words(TIM15 + 0x44)[0]
    if not (cr1 & 1 and ccer & 1 and bdtr & (1 << 15)):
        return 0.0
    return ccr1 / (arr + 1)


def build_timestamp() -> str:
    h = (REPO / ".pio/build" / TEST_RAM_ENV / "generated/version.h").read_text()
    m = re.search(r'#define BUILD_TIMESTAMP "([^"]+)"', h)
    assert m, "no BUILD_TIMESTAMP in generated/version.h"
    return m.group(1)


# ------------------------------------------------------------- TFT and rendering


def test_tft_spi_setup(lcd, uart):
    """SPI4 drives the panel as master at <= 62.5 MHz on the sw-001 pins, with a
    DMA stream on its TX request."""
    lcd()
    assert read_words(RCC + 0xF0)[0] & (1 << 13), "SPI4 clock not enabled"
    cfg1, cfg2 = read_words(SPI4 + 0x08, 2)
    assert cfg2 & (1 << 22), "SPI4 is not the master"
    spi45sel = (read_words(RCC + 0x50)[0] >> 16) & 0x7
    assert spi45sel == 0, f"SPI4 kernel clock is not APB2 (SPI45SEL={spi45sel})"
    sck = pclk2(uart) / (2 ** (((cfg1 >> 28) & 0x7) + 1))
    assert 30e6 <= sck <= ST7789_MAX_SCK, f"SCK {sck / 1e6:.1f} MHz"
    moder = read_words(GPIOE)[0]
    afrl = read_words(GPIOE + 0x20)[0]
    for pin in (2, 6):  # SCK, MOSI
        assert (moder >> (2 * pin)) & 3 == 2, f"PE{pin} not alternate function"
        assert (afrl >> (4 * pin)) & 0xF == 5, f"PE{pin} not AF5 (SPI4)"
    for pin in (4, 1, 0):  # CS, DC, RST
        assert (moder >> (2 * pin)) & 3 == 1, f"PE{pin} not an output"
    assert read_words(DMAMUX1_C0)[0] & 0x7F == DMA_REQUEST_SPI4_TX
    assert read_words(DMA1_S0 + 0x08)[0] == SPI4 + 0x20, "DMA1 Stream 0 -> SPI4 TXDR"


def test_backlight_pwm(lcd, uart):
    """PE5 is TIM15 CH1 PWM at 25 kHz, on after startup, and switched on only once
    the first full frame was flushed (no garbage at power-on)."""
    lcd()
    moder = read_words(GPIOE)[0]
    afrl = read_words(GPIOE + 0x20)[0]
    assert (moder >> 10) & 3 == 2 and (afrl >> 20) & 0xF == 4, "PE5 not TIM15_CH1"
    psc = read_words(TIM15 + 0x28)[0]
    arr = read_words(TIM15 + 0x2C)[0]
    d2ppre2 = (read_words(RCC + 0x1C)[0] >> 8) & 7
    clk = pclk2(uart)
    timclk = clk if apb_div(d2ppre2) == 1 else clk * 2  # RCC TIMPRE = 0
    assert not (read_words(RCC + 0x10)[0] >> 15) & 1, "TIMPRE set"
    freq = timclk / ((psc + 1) * (arr + 1))
    assert abs(freq - 25000) <= 250, f"backlight PWM {freq:.0f} Hz"
    assert backlight_duty() > 0, "backlight off after startup"
    st = read_state()
    assert st.first_frame_ms > 0, "no full frame recorded"
    assert st.backlight_on_ms >= st.first_frame_ms, (
        f"backlight on at {st.backlight_on_ms} ms, before the first full frame "
        f"finished at {st.first_frame_ms} ms"
    )


def test_backlight_brightness_param(lcd):
    """DISPLAY's Backlight Config Parameter (5-100 %, default 100) changes the PWM
    duty within 0.5 s when set over SCPI, and survives a reset."""
    s = lcd(env=TEST_ENV)
    assert s.parameter("DISPLAY", "backlight") == "100"
    assert abs(backlight_duty() - 1.0) < 0.02, "default is not 100 %"
    s.set_parameter("DISPLAY", "backlight", "40")
    time.sleep(0.5)
    assert abs(backlight_duty() - 0.40) < 0.02
    s.write('SYST:GTE:PAR "DISPLAY","backlight",3')  # below the 5 % minimum
    s.expect_error(-222)
    assert abs(backlight_duty() - 0.40) < 0.02
    s = lcd(env=TEST_ENV, config=None)  # reset, keeping the stored config
    assert s.parameter("DISPLAY", "backlight") == "40"
    assert abs(backlight_duty() - 0.40) < 0.02, "Backlight not restored at boot"
    assert read_state().backlight_percent == 40
    s.set_parameter("DISPLAY", "backlight", "100")


def test_frames_flushed_by_dma(lcd):
    """A screen change is flushed through DMA (completed by its interrupt), with no
    transfer errors, and a full-screen redraw takes < 20 ms."""
    lcd()
    before = read_state()
    presses([1, 1])  # Next twice: Application page B, then the Core page
    after = wait_state(lambda s: s.title == "Core", 3, "the Core page")
    assert after.dma_flushes > before.dma_flushes, "no DMA flushes"
    assert after.flushes >= after.dma_flushes
    assert after.dma_errors == 0
    assert after.full_frames > before.full_frames, "no full-screen redraw recorded"
    assert 0 < after.full_frame_us < 20000, f"full frame took {after.full_frame_us} us"


def test_ui_survives_update_storm(lcd, uart):
    """Two tasks change Status Values at ~1 kHz for 20 s while keys are pressed:
    no Fatal Error, no watchdog reset, flushes keep completing, and the page shows
    the final values, as SCPI gives them."""
    s = lcd()
    goto_page("Test Application")
    before = read_state()
    uart.clear()
    s.ok("TEST:STR 20000")
    end = time.time() + 20
    flushes = []
    while time.time() < end:
        presses([3, 2])  # scroll down and back up on the long page
        flushes.append(read_state().flushes)
    end = time.time() + 5
    while s.query("TEST:STR?") == "1":
        assert time.time() < end, "the storm didn't finish"
        time.sleep(0.1)
    assert "FATAL" not in uart.text, "Fatal Error during the storm"
    assert "GTE boot" not in uart.text, "the board reset during the storm"
    assert flushes[0] > before.flushes and flushes[-1] > flushes[0], "flushes stalled"
    a, b = s.status(APP, "stormA"), s.status(APP, "stormB")
    st = wait_state(
        lambda s: s.row("Storm A") == a and s.row("Storm B") == b,
        1.5,
        "the final storm values",
    )
    assert st.dma_errors == 0
    assert int(a) > 15000 and int(b) > 15000, f"storm too slow: {a}, {b}"


# ------------------------------------------------------- startup screen, colours


def test_startup_screen(run_scenario):
    """From reset: "By Dan M0WUT", "Starting <Service> service..." for each Service
    in registration order, then "Initialisation complete", then the first page with
    no extra wait. Also the version label, both logos, and that a key pressed
    during startup does nothing.

    The slow_start scenario holds the startup screen for 6 s (inside the
    Application's Initialise) so it can be snapshotted and pressed."""
    uart = run_scenario("slow_start", env=TEST_RAM_ENV)
    st = wait_state(
        lambda s: s.screen == STARTUP and "Test Application" in s.status_text,
        3,
        "the startup screen",
    )
    assert st.status_text == "Starting Test Application service..."
    m = uart.wait_for(r"^GTE boot env=\S+ version=(\S+)", 1)
    assert st.version == f"{m.group(1)}       {build_timestamp()}"
    snap = snapshot("startup_screen")
    assert snap.count(WHITE, 7, 10, 106, 125) > 1000, "no white M0WUT logo top left"
    assert snap.count(ORANGE, 113, 10, 313, 121) > 2000, "no orange GTE logo top right"
    assert snap.count(WHITE, 0, 130, 320, 170) > 50, "no text under the logos"
    press(1)  # during startup: ignored
    assert read_state().screen == STARTUP, "startup ended before the key press"
    st = wait_page(10)
    lines = [text for _, text in st.boot_lines]
    assert lines == [
        "By Dan M0WUT",
        *[f"Starting {s} service..." for s in SERVICES],
        "Initialisation complete",
    ]
    assert st.page_index == 0 and st.page_changes == 1, "the startup key press acted"
    assert not st.actions, f"actions during startup: {st.actions}"
    complete_ms = st.boot_lines[-1][0]
    assert st.page_changed_ms - complete_ms < 100, (
        f"first page {st.page_changed_ms - complete_ms} ms after "
        "Initialisation complete"
    )


def test_colours(lcd):
    """Snapshot of a Service page: background #080808, title and legend #e1970c,
    list text white, and Config Parameter and Status Value rows the same colour."""
    lcd()
    st = goto_page("Core")
    snap = snapshot("colours_core_page")
    assert snap.at(318, 100) == rgb565(BACKGROUND), "background"
    assert snap.count(ORANGE, 0, 0, 200, 20) > 20, "title not orange"
    assert snap.count(ORANGE, 0, 150, 80, 170) > 10, "legend not orange"
    assert st.rows[0].startswith("Log level\t"), st.rows  # a Config Parameter
    assert st.rows[2].startswith("Version\t"), st.rows  # a Status Value
    for i in (0, 2):
        y0 = 22 + 18 * i
        assert snap.count(WHITE, 0, y0, 320, y0 + 18) > 20, f"row {i} not white"
        assert snap.count(ORANGE, 0, y0, 320, y0 + 18) == 0, f"row {i} has orange"


# -------------------------------------------------------- config prompts on LCD


def boot_to_prompt(request, uart, action: str) -> str:
    put_on_board(request, build_cached(TEST_ENV))
    uart.clear()
    reset_with(SCENARIOS["normal"], config_action=action)
    m = uart.wait_for(rf"\t(\S[^\t]*{PROMPT_RE}[^\n]*)\n", 6)
    return m.group(1).strip()


def test_blank_prompt_on_lcd(request, uart):
    """A blank config: the LCD shows the UART's question, with only Soft Key 4 in
    the legend and a "hold 3 s" line. Holding shows rising progress; a 1 s hold
    resets it and does nothing; a 3 s hold carries on with the boot."""
    question = boot_to_prompt(request, uart, "blank")
    st = wait_state(lambda s: s.screen == PROMPT, 2, "the prompt on the LCD")
    assert st.status_text == question
    assert st.legend[:3] == ["", "", ""] and st.legend[3] == "Confirm"
    assert st.legend_hold == ["", "", "", "hold 3 s"]
    s1, s2, s3 = hold_sampling(4, 1000, [400, 900, 1300])
    assert 0 < s1.hold_progress < s2.hold_progress <= 40, (
        s1.hold_progress,
        s2.hold_progress,
    )
    assert s2.held_key == 4
    assert s3.hold_progress == 0 and s3.screen == PROMPT and s3.held_key == 0
    hold_sampling(4, 3500, [3600])
    uart.wait_for(r"Soft Key 4 held for 3 s: re-initialising", 3)
    wait_page()


def test_corrupt_prompt_on_lcd(request, uart):
    """A corrupt block: the LCD names the Service whose config failed."""
    question = boot_to_prompt(request, uart, "corrupt_aux")
    st = wait_state(lambda s: s.screen == PROMPT, 2, "the prompt on the LCD")
    # The state block keeps the first 95 characters of what the LCD shows.
    assert len(st.status_text) >= 90 and question.startswith(st.status_text)
    assert "TEST_AUX" in st.status_text
    hold_sampling(4, 3500, [3600])
    wait_page()


def test_factory_reset_on_lcd(request, uart):
    """Soft Keys 1+4 held at power-on: the LCD shows the Factory Reset hold and its
    progress; released early, it says the Factory Reset was cancelled."""
    put_on_board(request, build_cached(TEST_ENV))
    uart.clear()
    reset_with(SCENARIOS["normal"], keys=KEY1 | KEY4, config_action="fresh")
    a = wait_state(lambda s: s.screen == FACTORY_RESET, 3, "the Factory Reset hold")
    assert a.status_text == "Factory Reset: keep holding Soft Keys 1+4"
    time.sleep(1)
    b = read_state()
    assert b.screen == FACTORY_RESET and b.hold_progress > a.hold_progress
    hold_keys(0)
    uart.wait_for(r"Factory Reset cancelled", 3)
    st = wait_page()
    assert "Factory Reset cancelled" in [t for _, t in st.boot_lines]


# ------------------------------------------------------------ Fatal Error screen


FATALS = {
    # context: (the SCPI command, or the boot scenario, that raises it; code; message;
    # supplementary text)
    "running": ("TEST:FAT", 1450, "Test fatal error", "boom"),
    "during-flush": ("TEST:FAT:FLUS", 1450, "Test fatal error", "during a flush"),
    "config-load": ("eeprom_full", 20, "Config EEPROM full", "TEST_BIG"),
    "stack-overflow": ("TEST:STAC", 102, "Task stack overflow", "TEST_AUX"),
    "ninth-warning": (
        'TEST:WARN 9,"bench"',
        101,
        "More than 8 Warnings active",
        "new Warning 1409",
    ),
}


def raise_fatal(lcd, run_scenario, how: str) -> None:
    """Real EEPROM, so the Fatal Error is recorded."""
    if how == "eeprom_full":
        with pytest.raises(pytest.fail.Exception):
            run_scenario(how)  # stops before the Application logs its scenario
        return
    s = lcd(env=TEST_ENV)
    if how.startswith("TEST:WARN"):
        s.warn(*range(1, 9))
    s.check_queue_at_end = False  # SCPI stops with the Fatal Error
    s.write(how)
    if how == "TEST:FAT:FLUS":
        assert s.query("*OPC?") == "1"
        press(1)  # a page change: the Fatal Error is raised mid-DMA


@pytest.mark.parametrize("context", list(FATALS))
def test_fatal_error_screen(context, lcd, run_scenario):
    """In every context the whole screen shows the code, message and supplementary
    text, with no popup, and the backlight stays on. The legend shows only Soft Key
    4, "Restart" (hold 3 s). Short presses, and a 1 s hold of Soft Key 4 (progress
    rises, then goes back to 0), change nothing; 10 s later it is still showing."""
    how, code, message, supp = FATALS[context]
    raise_fatal(lcd, run_scenario, how)
    st = wait_state(lambda s: s.screen == FATAL, 15, "the Fatal Error screen")
    assert st.fatal[0] == f"Fatal Error {code}"
    assert st.fatal[1] == message
    assert st.fatal[2] == supp
    assert st.popup_code == 0
    assert st.legend_visible
    assert st.legend == ["", "", "", "Restart"]
    assert st.legend_hold == ["", "", "", "hold 3 s"]
    assert backlight_duty() > 0, "backlight off on the Fatal Error screen"
    first = snapshot(f"fatal_{context}")
    assert first.count(RED, 0, 0, 320, 40) > 20, "no red code line"
    # The legend is 30 px tall; y 140 is its orange top edge, labels below
    assert first.count(ORANGE, 0, 141, 240, 170) == 0, "Soft Keys 1-3 labelled"
    assert first.count(ORANGE, 240, 141, 320, 170) > 10, "no Restart label"
    presses([1, 2, 3, 4])
    s1, s2 = hold_sampling(4, 1000, [700, 1300])
    assert 10 <= s1.hold_progress < 40 and s1.held_key == 4, s1.hold_progress
    assert s2.hold_progress == 0 and s2.held_key == 0 and s2.screen == FATAL
    time.sleep(10)
    later = snapshot(f"fatal_{context}_later")
    assert later.data == first.data, "the Fatal Error screen changed"
    assert read_state().screen == FATAL
    assert backlight_duty() > 0


@pytest.mark.parametrize("context", ["running", "config-load"])
def test_fatal_restart(context, lcd, run_scenario, uart):
    """Holding Soft Key 4 for 3 s restarts the board (progress rises while held):
    it boots again after a software reset and reports the Fatal Error. Works both
    while running and in the boot code before the scheduler starts."""
    how, code, message, _ = FATALS[context]
    raise_fatal(lcd, run_scenario, how)
    wait_state(lambda s: s.screen == FATAL, 15, "the Fatal Error screen")
    uart.clear()
    s1, s2 = hold_sampling(4, 3500, [1500, 2500])
    assert 40 <= s1.hold_progress < s2.hold_progress < 100
    uart.wait_for(r"^GTE boot env=", 5)
    uart.wait_for(r"^GTE reset reason=software", 2)
    uart.wait_for(rf"Last Fatal Error: {code} {re.escape(message)}", 5)


def test_fatal_hold_ignores_debugger(lcd, run_scenario, uart):
    """A debugger that moves, resets and stops the cycle counter doesn't change how
    long the Restart hold takes: a 1.5 s hold shows the progress for the real time
    held, doesn't restart, and a 3.5 s hold afterwards does."""
    raise_fatal(lcd, run_scenario, "TEST:FAT")
    wait_state(lambda s: s.screen == FATAL, 15, "the Fatal Error screen")
    uart.clear()
    held, after = hold_sampling(
        4,
        1500,
        [1200, 1800],
        after_press=disturb_cycle_counter(1000),
        after_press_ms=1000,
    )
    time.sleep(1)
    assert "GTE boot" not in uart.text, "restarted by a 1.5 s hold"
    assert 30 <= held.hold_progress <= 50, f"{held.hold_progress} % after 1.2 s of 3 s"
    assert after.hold_progress == 0 and after.held_key == 0
    s1, s2 = hold_sampling(4, 3500, [1500, 2500])
    assert 40 <= s1.hold_progress < s2.hold_progress < 100
    uart.wait_for(r"^GTE reset reason=software", 5)


def test_fatal_restart_blocked(lcd, uart):
    """A Service can block the restart while a condition holds (the Thermal Service
    will, above the warning temperature, #52). Blocked: the cell reads "Blocked",
    the screen gives the reason, and a 4 s hold doesn't restart. Once the condition
    clears, the cell reads "Restart" within about 1 s and a 3 s hold restarts."""
    s = lcd(env=TEST_ENV)
    write_word(RESTART_BLOCK_ADDR, RESTART_BLOCKED)
    s.check_queue_at_end = False
    s.write("TEST:FAT:BLOC")
    st = wait_state(lambda s: s.screen == FATAL, 5, "the Fatal Error screen")
    assert st.fatal[0] == "Fatal Error 1451"
    st = wait_state(lambda s: s.legend[3] == "Blocked", 2, "Blocked")
    assert st.status_text == "Restart blocked: Test condition present"
    snap = snapshot("fatal_restart_blocked")
    assert snap.count(AMBER, 0, 100, 320, 140) > 10, "no blocked reason drawn"
    uart.clear()
    (held,) = hold_sampling(4, 4000, [2000])
    assert held.hold_progress == 0, "progress shown while blocked"
    time.sleep(1)
    assert "GTE boot" not in uart.text, "restarted while blocked"
    assert read_state().screen == FATAL
    write_word(RESTART_BLOCK_ADDR, 0)
    st = wait_state(lambda s: s.legend[3] == "Restart", 2.5, "Restart again")
    assert st.status_text == ""
    hold_sampling(4, 3500, [3600])
    uart.wait_for(r"^GTE reset reason=software", 5)
    uart.wait_for(r"Last Fatal Error: 1451 ", 5)
