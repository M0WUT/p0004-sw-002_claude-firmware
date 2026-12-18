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

from gte_fixtures import (
    BOOT_RE,
    PROMPT_RE,
    RESTART_BLOCK_ADDR,
    SCENARIOS,
    SERVICE_NAMES,
    TEST_ENV,
    TEST_RAM_ENV,
    build_cached,
    disturb_cycle_counter,
    fresh_config,
    hold_keys,
    put_on_board,
    reset_with,
)
from lcd import (
    AMBER,
    BACKGROUND,
    CHANNEL_COLOURS,
    FACTORY_RESET,
    FATAL,
    GREEN,
    ICON_WINDOW,
    ORANGE,
    PROMPT,
    RED,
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

pytestmark = [pytest.mark.hardware, pytest.mark.display1]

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
SERVICES = list(SERVICE_NAMES.values())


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


# ------------------------------------------------------------- TFT and rendering


def test_tft_spi_setup(lcd, uart):
    """Reads the clock, SPI, pin and DMA registers over SWD: SPI4 drives the panel as
    master, from the APB2 clock, at 30 to 62.5 MHz (the ST7789's limit), on the PE2/PE6
    pins (AF5) with PE4, PE1 and PE0 as outputs, and DMA1 stream 0 feeds its transmit
    register.

    The panel can't be read back (issue #50), so these tests check the MCU side."""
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
    """Reads the backlight's pin and timer registers and the UI state over SWD after
    startup: PE5 is TIM15 channel 1 at 25 kHz to within 1 %, the backlight is on, and it
    was turned on only after the first full frame had been sent (no garbage at
    power-on)."""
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
    """Sets DISPLAY's Backlight Config Parameter over SCPI, reading TIM15's duty over
    SWD: it starts at 100 %, 40 % takes effect within 0.5 s, 3 % (below the 5 % minimum)
    is refused with -222, and 40 % is restored after a reset."""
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


@pytest.mark.test_app
def test_frames_flushed_by_dma(lcd):
    """Presses Soft Key 1 twice to change page, reading the UI state over SWD: the new
    screen is sent by DMA, completed by its interrupt, with no transfer errors, and a
    full-screen redraw takes under 20 ms."""
    lcd()
    before = read_state()
    presses([1, 1])  # Next twice: Application page B, then the Core page
    after = wait_state(lambda s: s.title == "Core", 3, "the Core page")
    assert after.dma_flushes > before.dma_flushes, "no DMA flushes"
    assert after.flushes >= after.dma_flushes
    assert after.dma_errors == 0
    assert after.full_frames > before.full_frames, "no full-screen redraw recorded"
    assert 0 < after.full_frame_us < 20000, f"full frame took {after.full_frame_us} us"


# ------------------------------------------------------- startup screen, colours


@pytest.mark.test_app
def test_startup_screen(run_scenario):
    """Boots a test scenario that holds the startup screen for 6 s, reading the screen
    over SWD and pressing a key: the screen shows the version and both logos, "By Dan
    M0WUT", "Starting <Service> service..." for each Service in order, then
    "Initialisation complete"; the key press does nothing; and the first page follows
    within 100 ms."""
    uart = run_scenario("slow_start", env=TEST_RAM_ENV)
    st = wait_state(
        lambda s: s.screen == STARTUP and "Test Application" in s.status_text,
        3,
        "the startup screen",
    )
    assert st.status_text == "Starting Test Application service..."
    m = uart.wait_for(BOOT_RE, 1)
    assert st.version == f"{m.group(2)}       {build_cached(TEST_RAM_ENV).timestamp}"
    snap = snapshot("startup_screen")
    assert_no_icons(st, snap)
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


@pytest.mark.test_app
def test_colours(lcd):
    """Takes a snapshot of the Core page over SWD: the background is #080808, the title
    and legend are orange (#e1970c), and Config Parameter and Status Value rows are
    white, the same colour."""
    lcd()
    st = goto_page("Core")
    snap = snapshot("colours_core_page")
    assert snap.at(318, 100) == rgb565(BACKGROUND), "background"
    assert snap.count(ORANGE, 0, 0, 200, 20) > 20, "title not orange"
    assert snap.count(ORANGE, 0, 150, 80, 170) > 10, "legend not orange"
    assert st.rows[0].startswith("Log level\t"), st.rows  # a Config Parameter
    labels = [r.split("\t")[0] for r in st.rows]
    version = labels.index("Instrument version")  # a Status Value
    assert version < st.visible_rows, st.rows
    for i in (0, version):
        y0 = 22 + 18 * i
        assert snap.count(WHITE, 0, y0, 320, y0 + 18) > 20, f"row {i} not white"
        assert snap.count(ORANGE, 0, y0, 320, y0 + 18) == 0, f"row {i} has orange"


# Test page B's Channel Colour swatches: ChannelColour(n) for n = -1 to 9, each
# 24 x 24 px, left to right from (6, 90), 28 px apart.
SWATCH_CHANNELS = range(-1, 10)


@pytest.mark.test_app
def test_channel_colours(lcd):
    """Snapshots Test page B, which draws the Channel Colours of Channels -1 to 9:
    1 to 8 are orange, light blue, light green, pink, yellow, purple, mint and indigo,
    and the rest wrap round (0 is 8, 9 is 1)."""
    lcd()
    goto_page("Test page B")
    snap = snapshot("channel_colours")
    for i, channel in enumerate(SWATCH_CHANNELS):
        want = CHANNEL_COLOURS[(channel - 1) % 8]
        got = snap.at(18 + 28 * i, 102)
        assert got == rgb565(want), f"Channel {channel}: {got:#06x}, not {want:#08x}"


def assert_no_icons(st, snap=None) -> None:
    """No Icon Window (issue #71): it's only on carousel pages. In the snapshot, none
    of the icons' own colours (white text may be there on some screens)."""
    assert not any(i.shown for i in st.icons), st.icons
    if snap:
        for colour in (GREEN, AMBER):
            assert snap.count(colour, *ICON_WINDOW) == 0, f"{colour:#x} in the window"


# -------------------------------------------------------- config prompts on LCD


def boot_to_prompt(request, uart, action: str) -> str:
    fresh_config(request, uart)  # with blocks to damage
    uart.clear()
    reset_with(SCENARIOS["normal"], config_action=action)
    m = uart.wait_for(rf"\t(\S[^\t]*{PROMPT_RE}[^\n]*)\n", 6)
    return m.group(1).strip()


@pytest.mark.test_app
def test_blank_prompt_on_lcd(request, uart):
    """Boots with a blank config, reading the screen over SWD while holding Soft Key 4:
    the LCD shows the UART's question with only "Confirm" (hold 3 s) in the legend; a 1
    s hold shows rising progress, then resets to 0 and does nothing; a 3 s hold carries
    on with the boot."""
    question = boot_to_prompt(request, uart, "blank")
    st = wait_state(lambda s: s.screen == PROMPT, 2, "the prompt on the LCD")
    assert st.status_text == question
    assert_no_icons(st, snapshot("blank_prompt"))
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


@pytest.mark.test_app
def test_corrupt_prompt_on_lcd(request, uart):
    """Boots with TEST_AUX's config block corrupted: the LCD shows the UART's question,
    naming TEST_AUX, and holding Soft Key 4 for 3 s carries on with the boot."""
    question = boot_to_prompt(request, uart, "corrupt_aux")
    st = wait_state(lambda s: s.screen == PROMPT, 2, "the prompt on the LCD")
    # The state block keeps the first 95 characters of what the LCD shows.
    assert len(st.status_text) >= 90 and question.startswith(st.status_text)
    assert "TEST_AUX" in st.status_text
    hold_sampling(4, 3500, [3600])
    wait_page()


@pytest.mark.test_app
def test_factory_reset_on_lcd(request, uart):
    """Holds Soft Keys 1 and 4 at reset, then lets go early: the LCD shows "Factory
    Reset: keep holding Soft Keys 1+4" with rising progress, and after letting go says
    the Factory Reset was cancelled and boots normally."""
    put_on_board(request, build_cached(TEST_ENV))
    uart.clear()
    reset_with(SCENARIOS["normal"], keys=KEY1 | KEY4, config_action="fresh")
    a = wait_state(lambda s: s.screen == FACTORY_RESET, 3, "the Factory Reset hold")
    assert a.status_text == "Factory Reset: keep holding Soft Keys 1+4"
    assert_no_icons(a, snapshot("factory_reset"))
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


@pytest.mark.test_app
@pytest.mark.parametrize("context", list(FATALS))
def test_fatal_error_screen(context, lcd, run_scenario):
    """Causes a Fatal Error as below, reading the screen over SWD while pressing keys:
    the whole screen shows the code (in red), message and text, with no popup and the
    backlight on; the legend shows only "Restart" (hold 3 s) on Soft Key 4; short
    presses and a 1 s hold change nothing; and 10 s later the screen is the same.

    | Case | How the Fatal Error is caused | Code and message |
    |---|---|---|
    | running | TEST:FAT over SCPI | 1450 Test fatal error |
    | during-flush | TEST:FAT:FLUS, during a screen flush | 1450 Test fatal error |
    | config-load | at boot, the config EEPROM full | 20 Config EEPROM full |
    | stack-overflow | TEST:STAC, a task's stack overflowing | 102 Task stack overflow |
    | ninth-warning | a ninth Warning raised | 101 More than 8 Warnings active |
    """
    how, code, message, supp = FATALS[context]
    raise_fatal(lcd, run_scenario, how)
    st = wait_state(lambda s: s.screen == FATAL, 15, "the Fatal Error screen")
    assert st.fatal[0] == f"Fatal Error {code}"
    assert st.fatal[1] == message
    assert st.fatal[2] == supp
    assert st.popup_code == 0
    assert_no_icons(st, snapshot(f"fatal_{context}_icons"))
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


@pytest.mark.test_app
@pytest.mark.parametrize("context", ["running", "config-load"])
def test_fatal_restart(context, lcd, run_scenario, uart):
    """Causes a Fatal Error as below and holds Soft Key 4 for 3 s: the progress rises
    while held, the board restarts (reset reason "software") and reports the Fatal Error
    at the next boot.

    | Case | How the Fatal Error is caused | Code and message |
    |---|---|---|
    | running | TEST:FAT over SCPI | 1450 Test fatal error |
    | config-load | at boot, the config EEPROM full | 20 Config EEPROM full |
    """
    how, code, message, _ = FATALS[context]
    raise_fatal(lcd, run_scenario, how)
    wait_state(lambda s: s.screen == FATAL, 15, "the Fatal Error screen")
    uart.clear()
    s1, s2 = hold_sampling(4, 3500, [1500, 2500])
    assert 40 <= s1.hold_progress < s2.hold_progress < 100
    uart.wait_for(r"^GTE boot env=", 5)
    uart.wait_for(r"^GTE reset reason=software", 2)
    uart.wait_for(rf"Last Fatal Error: {code} {re.escape(message)}", 5)


@pytest.mark.test_app
def test_fatal_hold_ignores_debugger(lcd, run_scenario, uart):
    """On the Fatal Error screen, holds Soft Key 4 for 1.5 s while a debugger moves,
    resets and stops the cycle counter: the progress shows the real time held (30 to 50
    %) and the board doesn't restart; a 3.5 s hold afterwards does."""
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


@pytest.mark.test_app
def test_fatal_restart_blocked(lcd, uart):
    """Causes a Fatal Error while a test condition blocks restarting: Soft Key 4 reads
    "Blocked", the screen gives the reason, and a 4 s hold doesn't restart. Once the
    condition clears, the key reads "Restart" within about 1 s and a 3 s hold restarts
    the board.

    The Thermal Service will block restarting above the warning temperature (#52)."""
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
