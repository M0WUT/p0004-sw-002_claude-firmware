"""The page carousel, the Soft Key Legend, Warning popups and the Warnings page
(Build: Display and navigation, issue #50; decided in issue #17, with the #50 plan's
answers).

Carousel: the Application's pages in registration order, then one page per Service
in registration order (CORE's page holds the old About values), then Warnings. Soft
Key 1 is Next on every page. The test Application registers two pages, "Test page
A" and "Test page B". See lcd.py for how the tests drive and read the UI.
"""

import re
import time
from functools import partial

import pytest

from conftest import APP, KEYS_OVERRIDE_ADDR, SERVICE_NAMES, keys_value, openocd
from lcd import (
    AMBER,
    APP_PAGE,
    BROWSE,
    DOWN,
    EDIT,
    SELECT,
    SERVICE_PAGE,
    UP,
    WARNING_SIGN,
    WARNINGS_PAGE,
    goto_page,
    hold_sampling,
    open_lcd,
    press,
    presses,
    read_state,
    snapshot,
    wait_page,
    wait_state,
)
from test_framework import led

pytestmark = [pytest.mark.hardware, pytest.mark.ui1]

APP_PAGES = ["Test page A", "Test page B"]
SERVICES = list(SERVICE_NAMES.values())
CAROUSEL = APP_PAGES + SERVICES + ["Warnings"]
TEST_APP_CONFIG = {
    "Log level",
    "Count",
    "Gain",
    "Enabled",
    "Name",
    "Mode",
    "Password",
    "Channels",
    "Address",
}
TEST_APP_STATUS = {
    "Data used",
    "Temperature",
    "Ready",
    "Label",
    "Counter",
    "Storm A",
    "Storm B",
}


@pytest.fixture
def lcd(scpi_board):
    """lcd(scenario="normal", ...) -> Scpi, once the first page shows (open_lcd)."""
    return partial(open_lcd, scpi_board)


def app_keys(s) -> dict[str, int]:
    """Presses that reached the Application's pages: {"A2": n, ... "B4": n}."""
    counts = [int(n) for n in s.query("TEST:KEYS?").split(",")]
    return dict(zip(("A2", "A3", "A4", "B2", "B3", "B4"), counts, strict=True))


# ----------------------------------------------------------------- the carousel


def test_page_order(lcd):
    """Next goes through the Application's pages, one page per Service, then
    Warnings, and wraps back to the first page."""
    lcd()
    st = read_state()
    assert st.page_count == len(CAROUSEL)
    seen = [(st.title, st.page_kind)]
    for _ in range(len(CAROUSEL)):
        press(1)
        st = read_state()
        seen.append((st.title, st.page_kind))
    kinds = [APP_PAGE] * 2 + [SERVICE_PAGE] * len(SERVICES) + [WARNINGS_PAGE]
    assert seen == list(zip(CAROUSEL + CAROUSEL[:1], kinds + kinds[:1]))


def test_service_page_rows(lcd):
    """A Service page lists its Config Parameters, then its Status Values, each
    with its label and value as the generic Display() formats it; secrets show as
    dots. CORE's page carries the About values."""
    s = lcd()
    s.set_parameter(APP, "gain", "2.5")
    s.set_parameter(APP, "channels", "6")
    s.set_parameter(APP, "password", '"newsecret"')
    st = goto_page("Test Application")
    assert [r.split("\t")[0] for r in st.rows] == [
        "Log level",
        "Count",
        "Gain",
        "Enabled",
        "Name",
        "Mode",
        "Password",
        "Channels",
        "Address",
        "Data used",
        "Temperature",
        "Ready",
        "Label",
        "Counter",
        "Storm A",
        "Storm B",
    ]
    expect = {
        "Log level": "INFO",  # enum
        "Count": "10",  # integer
        "Gain": "2.5 dB",  # float, with its unit
        "Enabled": "ON",  # boolean
        "Name": "GTE",  # text
        "Mode": "SLOW",
        "Password": "\u2022\u2022\u2022\u2022",  # secret
        "Channels": "6",
        "Address": "192.168.1.10",  # IP address
        "Data used": "1.2 GiB",  # bytes hint
        "Temperature": "23.5 \u00b0C",
        "Ready": "Yes",
        "Label": "TEST",
    }
    for label, value in expect.items():
        assert st.row(label) == value, label
    core = goto_page("Core")
    for label, status in (
        ("Version", "version"),
        ("Environment", "environment"),
        ("Built", "built"),
        ("LCD Board", "lcdBoard"),
        ("IO Board", "ioBoard"),
        ("Instrument Board", "instrumentBoard"),
        ("Internal I2C", "i2cInternal"),
    ):
        assert f'"{core.row(label)}"' == s.status("CORE", status)
    assert re.fullmatch(r"\d{4}-\d\d-\d\d.*", core.row("Built"))
    assert core.row("Power-on count") == s.parameter("CORE", "powerOnCount")


def test_page_values_live(lcd):
    """A Status Value change, and a Config Parameter set over SCPI, both show on the
    open page within 0.5 s, with no key press."""
    s = lcd()
    goto_page("Test Application")
    done = int(s.query("TEST:COUN 1234;UPT?"))
    st = wait_state(lambda s: s.row("Counter") == "1234", 2, "the new Counter")
    assert st.rows_changed_ms - done < 500, f"{st.rows_changed_ms - done} ms"
    done = int(s.query(f'SYST:GTE:PAR "{APP}","count",35;:TEST:UPT?'))
    st = wait_state(lambda s: s.row("Count") == "35", 2, "the new Count")
    assert st.rows_changed_ms - done < 500, f"{st.rows_changed_ms - done} ms"
    assert st.title == "Test Application", "the page changed"


def test_scroll_keys_only_on_long_pages(lcd):
    """A page that fits: Next - - Edit, and Soft Keys 2 and 3 do nothing. A long
    page: Next UP DOWN Edit; DOWN scrolls one row at a time and stops at the last
    row, UP goes back to the top, scrolling never selects, and leaving with Next and
    coming back starts at the top."""
    lcd()
    st = goto_page("Test Aux")
    assert st.row_count <= st.visible_rows
    assert st.legend == ["Next", "", "", "Edit"]
    presses([2, 3])
    after = read_state()
    assert (after.title, after.scroll, after.mode) == ("Test Aux", 0, BROWSE)
    assert after.actions == st.actions, "an unlabelled key did something"

    st = goto_page("Test Application")
    assert st.row_count > st.visible_rows
    assert st.legend == ["Next", UP, DOWN, "Edit"]
    last = st.row_count - st.visible_rows
    for i in range(1, last + 2):  # one press past the end
        press(3)
        st = read_state()
        assert st.scroll == min(i, last) and st.mode == BROWSE
    for i in range(last - 1, -2, -1):
        press(2)
        st = read_state()
        assert st.scroll == max(i, 0) and st.mode == BROWSE
    presses([3, 3])
    presses([1] * len(CAROUSEL))
    st = read_state()
    assert (st.title, st.scroll) == ("Test Application", 0)


def test_select_mode(lcd):
    """Edit opens the selection list (UP DOWN Edit Back): the selection is clamped at
    both ends and kept in view; Edit (Soft Key 3) is labelled on every Config
    Parameter row and opens its editor (#57), and is blank and does nothing on a
    Status Value row; Back returns to the page where it was."""
    lcd()
    st = goto_page("Test Application")
    press(3)  # scroll down one row first
    press(4)  # Edit
    st = read_state()
    assert st.mode == SELECT and st.selected == 1
    assert st.legend == [UP, DOWN, "Edit", "Back"]  # row 1 is a Config Parameter
    presses([1, 1, 1])
    st = read_state()
    assert st.selected == 0 and st.scroll == 0
    labels = []
    for i in range(1, st.row_count + 1):
        labels.append((st.rows[st.selected].partition("\t")[0], st.legend[2]))
        press(2)
        st = read_state()
        assert st.selected == min(i, st.row_count - 1)
        assert st.scroll <= st.selected < st.scroll + st.visible_rows
    edit = {label for label, key in labels if key == "Edit"}
    assert edit == TEST_APP_CONFIG, labels
    assert {label for label, key in labels if key == ""} == TEST_APP_STATUS, labels
    before = st  # the last row: a Status Value
    press(3)
    st = read_state()
    assert (st.mode, st.selected, st.actions) == (
        SELECT,
        before.selected,
        before.actions,
    )
    press(4)  # Back
    st = read_state()
    assert (st.title, st.mode, st.scroll) == ("Test Application", BROWSE, before.scroll)
    press(4)  # Edit: the selection list again, on the first row shown
    while read_state().legend[2] != "Edit":
        press(1)
    st = read_state()
    label = st.rows[st.selected].partition("\t")[0]
    press(3)
    st = read_state()
    assert (st.mode, st.title) == (EDIT, label)


def test_application_pages(lcd):
    """Each Application page has Next plus its own Soft Keys 2-4; a labelled key
    reaches the Application, an unlabelled one does nothing."""
    s = lcd()
    st = read_state()
    assert st.title == "Test page A"
    assert st.legend == ["Next", "Log", "Count+", ""]
    presses([2, 3, 4])
    time.sleep(0.3)
    keys = app_keys(s)
    assert (keys["A2"], keys["A3"], keys["A4"]) == (1, 1, 0)
    press(1)
    st = read_state()
    assert st.title == "Test page B"
    assert st.legend == ["Next", "Hello", "", "Mark"]
    presses([2, 3, 4])
    time.sleep(0.3)
    assert app_keys(s) == {**keys, "B2": 1, "B3": 0, "B4": 1}


@pytest.mark.parametrize("scenario", ["no_app", "no_pages"])
def test_no_app_pages(lcd, scenario):
    """With no Application pages (the Core-only firmware, or an Application that
    registers none), the carousel starts at the first Service page."""
    lcd(scenario)
    st = read_state()
    assert (st.page_index, st.title, st.page_kind) == (0, "Core", SERVICE_PAGE)
    pages = (
        [
            "Core",
            "Display",
            "User Interface",
            "Thermal",
            "Power",
            "Network",
            "Storage",
            "USB Host",
            "Web",
            "USB Device",
            "SCPI",
            "Home Assistant",
            "OSS Licences",
            "Warnings",
        ]
        if scenario == "no_app"
        else SERVICES + ["Warnings"]
    )
    assert st.page_count == len(pages)
    titles = []
    for _ in pages:
        press(1)
        titles.append(read_state().title)
    assert titles == pages[1:] + pages[:1]


# ----------------------------------------------------------- Soft Key Legend


def test_legend_always_visible_on_core_screens(lcd):
    """On Service pages, Warnings and the selection list the legend is still
    visible 7 s after the last press (the Application screens hide it after 5 s)."""
    lcd()
    goto_page("Core")
    time.sleep(7)
    assert read_state().legend_visible
    goto_page("Warnings")
    time.sleep(7)
    assert read_state().legend_visible
    goto_page("Test Application")
    press(4)  # the selection list
    time.sleep(7)
    st = read_state()
    assert st.mode == SELECT and st.legend_visible


def test_legend_hides_on_application_screen(lcd):
    """On an Application page the legend hides 5.0 s +-0.2 s after the last press
    (firmware time), each press restarts that time, the first press after it hides
    only shows it again, and the next press works normally."""
    s = lcd()
    # Start with the legend hidden (5 s after the carousel started), and make the
    # presses in one OpenOCD session, so their spacing doesn't depend on how long
    # OpenOCD takes to start: one to wake it, then two that count, 3 s apart. The
    # last is over 5 s after the waking press, so each must restart the 5 s.
    wait_state(lambda s: not s.legend_visible, 8, "the legend hiding")
    base = app_keys(s)["A2"]
    presses([2, 2, 2], gap_ms=3000)
    st = wait_state(lambda s: not s.legend_visible, 8, "the legend hiding")
    hidden_after = st.legend_changed_ms - st.last_key_ms
    assert 4800 <= hidden_after <= 5200, f"hid {hidden_after} ms after the last press"
    assert app_keys(s)["A2"] == base + 2
    press(2)  # only shows the legend
    st = read_state()
    assert st.legend_visible and st.title == "Test page A"
    time.sleep(0.3)
    assert app_keys(s)["A2"] == base + 2, "the waking press acted"
    press(2)
    time.sleep(0.3)
    assert app_keys(s)["A2"] == base + 3
    wait_state(lambda s: not s.legend_visible, 8, "the legend hiding again")
    press(1)  # Next while hidden: only wakes
    assert read_state().title == "Test page A"


def test_legend_overlays_page(lcd):
    """Showing or hiding the legend doesn't move the page (the content keeps the
    whole 320 x 170), and the legend is four 80 px cells, cell n over key n."""
    lcd()
    visible = snapshot("legend_visible")
    wait_state(lambda s: not s.legend_visible, 8, "the legend hiding")
    hidden = snapshot("legend_hidden")
    assert visible.region(0, 0, 320, 139) == hidden.region(0, 0, 320, 139)
    assert hidden.non_background(0, 140, 320, 170) < visible.non_background(
        0, 140, 320, 170
    )
    st = goto_page("Test Aux")  # Next - - Edit
    snap = snapshot("legend_cells")
    assert st.legend == ["Next", "", "", "Edit"]
    text = [snap.count(0xE1970C, 80 * i + 2, 150, 80 * i + 78, 170) for i in range(4)]
    assert text[0] > 10 and text[3] > 10 and text[1] == 0 and text[2] == 0, text


def new_actions(before: list[str], after: list[str]) -> list[str]:
    """The actions logged between two reads of the state block. The log keeps only
    the last 16, so once it is full each new action shifts the old ones out."""
    for k in range(len(before) + 1):
        if after[: len(before) - k] == before[k:]:
            return after[len(before) - k :]  # noqa: E203
    raise AssertionError(f"action logs don't overlap: {before} then {after}")


def test_hold_fires_once(lcd):
    """On Warnings -> Edit, Clear all shows "hold 2 s: Back". While it's held the
    progress rises and its cell is highlighted; at 2 s Back happens once, and the
    release doesn't also run Clear all."""
    s = lcd()
    s.warn(1)
    goto_page("Warnings")
    press(4)  # Edit
    st = read_state()
    assert st.legend == [UP, DOWN, "Clear", "Clear all"]
    assert st.legend_hold[3] == "hold 2 s: Back"
    s1, s2, s3 = hold_sampling(4, 3000, [600, 1400, 3300])
    assert 15 <= s1.hold_progress < s2.hold_progress < 100
    assert s1.held_key == 4 and s1.mode == SELECT
    assert s3.mode == BROWSE and s3.held_key == 0
    new = new_actions(st.actions, s3.actions)
    assert new == ["back"], new
    assert s3.warning_indicator == 1, "Clear all ran"


# --------------------------------------------- Warning popups and Warnings page


def test_warning_popup(lcd):
    """A new Warning pops up over the page within 0.2 s with "Warning <code>", the
    message and the supplementary text, goes 2.0 s +-0.2 s later, and the page
    underneath hasn't changed. (The Test Application's page: none of its values
    follow the Warnings, as Core's "Active Warnings" does.)"""
    s = lcd()
    before = goto_page("Test Application")
    done = s.warn(1)
    st = wait_state(lambda s: s.popup_code == 1401, 1, "the popup")
    assert st.popup == ["Warning 1401", "Test warning 1", "bench"]
    assert st.popup_shown_ms - done < 200
    st = wait_state(lambda s: s.popup_code == 0, 4, "the popup going")
    code, shown, gone = st.popup_log[-1]
    assert code == 1401 and 1800 <= gone - shown <= 2200, (shown, gone)
    assert (st.title, st.rows) == (before.title, before.rows)


def test_warning_popups_queue(lcd):
    """Three Warnings raised together show one after another, 2 s each, in the
    order raised."""
    s = lcd()
    goto_page("Core")
    s.warn(1, 2, 3)
    st = wait_state(lambda s: len(s.popup_log) >= 3 and s.popup_code == 0, 9, "3")
    log = st.popup_log[-3:]
    assert [c for c, _, _ in log] == [1401, 1402, 1403]
    for (_, shown, gone), (_, next_shown, _) in zip(log, log[1:] + [(0, None, 0)]):
        assert 1800 <= gone - shown <= 2200
        if next_shown is not None:
            assert 0 <= next_shown - gone <= 100


def test_warning_update_no_popup(lcd):
    """Raising an active code again updates its row on the Warnings page but shows
    no new popup."""
    s = lcd()
    s.warn(1)
    st = wait_state(lambda s: len(s.popup_log) == 1 and s.popup_code == 0, 4, "1")
    s.warn(1, text="updated")
    time.sleep(1)
    st = goto_page("Warnings")
    assert len(st.popup_log) == 1, "a second popup for the same code"
    assert st.rows[0].startswith("1401 Test warning 1: updated\t"), st.rows


def test_warning_indicator(lcd):
    """The Warning count at the top right appears only while Warnings are active,
    and shows how many."""
    s = lcd()
    goto_page("Core")
    st = read_state()
    assert st.warning_indicator == 0
    assert snapshot("indicator_none").count(AMBER, 240, 0, 320, 20) == 0
    s.warn(1)
    s.warn(2)
    st = wait_state(lambda s: s.popup_code == 0 and len(s.popup_log) == 2, 6, "2")
    assert st.warning_indicator == 2
    assert snapshot("indicator_two").count(AMBER, 240, 0, 320, 20) > 10
    s.ok("TEST:WARN:CLE 1")
    s.ok("TEST:WARN:CLE 2")
    st = wait_state(lambda s: s.warning_indicator == 0, 1, "the count going")
    assert snapshot("indicator_cleared").count(AMBER, 240, 0, 320, 20) == 0
    assert WARNING_SIGN  # the sign drawn is Montserrat's LV_SYMBOL_WARNING


def test_warnings_page_list(lcd):
    """The Warnings page lists the active Warnings (code, message, supplementary
    text, time since boot), shows "No active warnings" when there are none, offers
    Edit only when the list isn't empty, and scrolls when long."""
    s = lcd()
    st = goto_page("Warnings")
    assert st.row_count == 0 and st.status_text == "No active warnings"
    assert st.legend == ["Next", "", "", ""]
    s.warn(1)
    st = wait_state(lambda s: s.row_count == 1, 1, "the new row")
    assert re.fullmatch(r"1401 Test warning 1: bench\t\d\d:\d\d:\d\d", st.rows[0])
    assert st.legend == ["Next", "", "", "Edit"]
    s.warn(*range(1, 9))
    st = wait_state(lambda s: s.row_count == 8, 1, "eight rows")
    assert st.row_count > st.visible_rows
    assert st.legend == ["Next", UP, DOWN, "Edit"]
    assert [r.split(" ")[0] for r in st.rows] == [str(1400 + i) for i in range(1, 9)]


def test_warnings_clear_one(lcd, uart):
    """Edit -> UP DOWN -> Clear removes the selected Warning (the UART logs it, the
    LED goes off after the last) and keeps a valid selection; clearing the last one
    returns to the Warnings page."""
    s = lcd()
    s.warn(1, 2, 3)
    goto_page("Warnings")
    presses([4, 2])  # Edit, DOWN: the second Warning
    st = read_state()
    assert (st.mode, st.selected) == (SELECT, 1)
    press(3)  # Clear
    uart.wait_for(r"\t1402\tWarning cleared", 2)
    st = read_state()
    assert [r.split(" ")[0] for r in st.rows] == ["1401", "1403"]
    assert st.mode == SELECT and 0 <= st.selected < 2
    presses([3, 3])
    uart.wait_for(r"\t1401\tWarning cleared", 2)
    uart.wait_for(r"\t1403\tWarning cleared", 2)
    st = read_state()
    assert st.mode == BROWSE and st.row_count == 0
    assert not s.warnings_active()
    assert led() == (False, False, False), "LED still on with no Warnings"


def test_warnings_clear_all(lcd, uart):
    """Clear all clears every Warning; held for 2 s it is Back instead, and clears
    nothing."""
    s = lcd()
    s.warn(1, 2, 3)
    goto_page("Warnings")
    press(4)
    hold_sampling(4, 2500, [2700])
    st = read_state()
    assert st.mode == BROWSE and st.row_count == 3, "the hold cleared Warnings"
    assert s.warnings_active()
    press(4)
    press(4, ms=150)  # Clear all
    for code in (1401, 1402, 1403):
        uart.wait_for(rf"\t{code}\tWarning cleared", 2)
    st = read_state()
    assert st.row_count == 0 and st.mode == BROWSE
    assert not s.warnings_active()


def test_cleared_condition_reraised(lcd):
    """When a cleared Warning's condition is still present, its Service raises it
    again: it pops up again and is back in the list."""
    s = lcd()
    s.write("TEST:WARN:STIC 1")
    assert s.errors() == [(1404, "Test warning 4: sticky")]
    st = wait_state(lambda s: s.popup_code == 0 and len(s.popup_log) == 1, 4, "1")
    goto_page("Warnings")
    presses([4, 3])  # Edit, Clear
    st = wait_state(lambda s: len(s.popup_log) == 2, 2, "the popup again")
    assert st.popup_log[-1][0] == 1404
    st = wait_state(lambda s: s.row_count == 1, 1, "the row again")
    assert st.rows[0].startswith("1404 ")
    assert s.errors() == [(1404, "Test warning 4: sticky")], "not raised again"
    s.ok("TEST:WARN:STIC 0")
    assert not s.warnings_active()


# ---------------------------------------------------------------------- manual


GPIOE_IDR = 0x58021010


def wait_real_key(timeout: float = 120) -> int:
    """Wait for a person to press real Soft Key 1 or 4 (read from GPIOE IDR, so it
    works even on the Fatal Error screen). Returns the key."""
    end = time.time() + timeout
    while time.time() < end:
        out = openocd(f'init; echo "IDR=[read_memory {GPIOE_IDR:#x} 32 1]"; shutdown')
        m = re.search(r"IDR=(\S+)", out)
        idr = int(m.group(1), 0) if m else 0xFFFF
        if not idr & (1 << 10):
            return 1
        if not idr & (1 << 14):
            return 4
        time.sleep(0.1)
    pytest.fail("no Soft Key pressed")


@pytest.mark.manual
def test_manual_display_looks_right(run_scenario, scpi_attach):
    """A person checks how it looks: the startup screen, a Service page, a Warning
    popup and the Fatal Error screen. At each one, press Soft Key 1 if it looks
    right, Soft Key 4 if not. Look for: both logos, colours, legible text, legend
    cells above their keys, no garbage at power-on, an even backlight."""
    verdicts = {}
    run_scenario("slow_start")
    print("\nStartup screen (also: no garbage at power-on?)")
    verdicts["startup"] = wait_real_key()
    wait_page()
    goto_page("Test Application")
    print("A Service page: rows, title, legend over the keys")
    verdicts["page"] = wait_real_key()
    s = scpi_attach()
    s.warn(1)
    print("A Warning popup (2 s)")
    verdicts["popup"] = wait_real_key()
    s.check_queue_at_end = False
    s.write("TEST:FAT")
    wait_state(lambda s: s.screen == 5, 15, "the Fatal Error screen")
    print("The Fatal Error screen")
    verdicts["fatal"] = wait_real_key()
    bad = [k for k, v in verdicts.items() if v != 1]
    assert not bad, f"looked wrong: {bad}"


@pytest.mark.manual
def test_manual_real_keys_navigate(lcd):
    """Press the real Soft Key 1 three times: three page changes. This proves the
    button -> GPIO -> UI path that the override skips."""
    lcd()
    openocd(f"init; mww {KEYS_OVERRIDE_ADDR:#x} {keys_value(0):#x}; shutdown")
    before = read_state().page_changes
    print("\nPress the real Soft Key 1 three times")
    wait_state(lambda s: s.page_changes >= before + 3, 60, "three page changes")
