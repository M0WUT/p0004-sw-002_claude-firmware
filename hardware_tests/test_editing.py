"""The on-device editors (Build: on-device editing and Buzzer, issue #51; decided in
#17, with the #51 plan's answers).

Every Config Parameter can be edited on the device. On a Service page's selection
list, Edit (Soft Key 3) opens the selected parameter's editor; it is blank on Status
Value rows. The editor works on its own copy, and Save goes through the same generic
path as the web page and SCPI (range, step, validate_config_field, Live/Reset).

- Numbers and enumerations: UP DOWN Save Back. UP and DOWN step (a number by its
  declared step) and wrap at the ends; held, they repeat after 0.5 s, 10 steps a
  second.
- Booleans: UP and DOWN toggle; Save, Back.
- Text: UP DOWN RIGHT Del. UP and DOWN cycle the highlighted character through the
  editable character list; RIGHT moves right, one past the end to extend the text,
  and wraps; Del deletes. Hold RIGHT 2 s to Save, Del 2 s to go Back. IPv4
  addresses use the same editor with 0-9 and ".".
- Secrets are shown as dots and their editor starts blank.
- A refused Save is a popup that needs OK, then the editor again with the value
  kept. Saving a parameter that applies after a restart offers Restart now / Later.

The test Application declares one parameter of every type. See lcd.py for how the
tests drive and read the UI.
"""

import time
from functools import partial

import pytest

from conftest import APP, TEST_ENV
from lcd import (
    BOOLEAN_EDITOR,
    DOWN,
    EDIT,
    EDITABLE,
    ENUM_EDITOR,
    IP_CHARS,
    IP_EDITOR,
    MESSAGE,
    NO_DIALOG,
    NUMBER_EDITOR,
    ORANGE,
    WHITE,
    RESTART,
    RIGHT,
    SELECT,
    TEXT_EDITOR,
    UP,
    hold_sampling,
    open_editor,
    open_lcd,
    press,
    presses,
    read_state,
    snapshot,
    wait_state,
)

pytestmark = [pytest.mark.hardware, pytest.mark.ui1]

SECRET_SHOWN = "•" * 4
TEXT_HOLDS = ["", "", "hold 2 s: Save", "hold 2 s: Back"]
NAME_CAPACITY = 16  # the test Application's name: char[17]


@pytest.fixture
def lcd(scpi_board):
    """lcd(scenario="normal", ...) -> Scpi, once the first page shows (open_lcd)."""
    return partial(open_lcd, scpi_board)


def save_text() -> None:
    """Hold RIGHT 2 s: Save in the text editor."""
    hold_sampling(3, 2300, [2400])


def back_text() -> None:
    """Hold Del 2 s: Back in the text editor."""
    hold_sampling(4, 2300, [2400])


# ---------------------------------------------------------------- the numbers


def test_integer_editor(lcd, uart):
    """Count (0-100, step 5): legend UP DOWN Save Back; UP and DOWN step by 5 and
    wrap at the ends; Back discards; Save writes through the generic path (the side
    effect runs), returns to the selection list on the same row with the new value,
    and the value survives a reset."""
    s = lcd(env=TEST_ENV)
    s.set_parameter(APP, "count", "95")
    st = open_editor("Count")
    assert (st.edit_kind, st.edit_id, st.edit_text) == (NUMBER_EDITOR, "count", "95")
    assert st.title == "Count"
    assert st.legend == [UP, DOWN, "Save", "Back"]
    seen = []
    for key in [1, 1, 2, 2, 2]:
        press(key)
        seen.append(read_state().edit_text)
    assert seen == ["100", "0", "100", "95", "90"]
    press(4)  # Back
    st = read_state()
    assert st.mode == SELECT and st.row("Count") == "95"
    assert s.parameter(APP, "count") == "95"
    press(3)  # Edit again
    presses([2, 2])
    uart.clear()
    press(3)  # Save
    st = read_state()
    assert st.mode == SELECT and st.row("Count") == "85"
    assert st.rows[st.selected].startswith("Count\t")
    assert s.parameter(APP, "count") == "85"
    uart.wait_for(r"Side effect for count", 2)
    s = lcd(env=TEST_ENV, config=None)  # reset, keeping the stored config
    assert s.parameter(APP, "count") == "85"


def test_number_auto_repeat(lcd):
    """Holding UP steps once at the press, then again every 0.1 s from 0.5 s."""
    s = lcd()
    s.set_parameter(APP, "count", "0")
    open_editor("Count")
    (held,) = hold_sampling(1, 1500, [1600])
    steps = int(held.edit_text) // 5
    # 1 at the press, then about 10 between 0.5 s and 1.5 s
    assert 9 <= steps <= 13, f"{steps} steps in a 1.5 s hold"
    press(4)
    assert s.parameter(APP, "count") == "0"


def test_float_editor(lcd):
    """Gain: steps of 0.5 shown with one decimal, wrapping between 0.0 and 10.0."""
    s = lcd()
    s.set_parameter(APP, "enabled", "OFF")
    s.set_parameter(APP, "gain", "9.5")
    st = open_editor("Gain")
    assert (st.edit_kind, st.edit_text) == (NUMBER_EDITOR, "9.5")
    seen = []
    for key in [1, 1, 2]:
        press(key)
        seen.append(read_state().edit_text)
    assert seen == ["10.0", "0.0", "10.0"]
    press(3)  # Save
    assert read_state().row("Gain") == "10.0 dB"
    assert float(s.parameter(APP, "gain")) == 10.0


def test_float_editor_shown_units(lcd):
    """A Thermal threshold with the unit set to Fahrenheit is edited in degrees F:
    it wraps at the ends of its range in F (-40.0 to 302.0, the TMP102's -40 to 150
    C) and steps by 0.1 F, and is stored in degrees C."""
    s = lcd()
    s.set_parameter("THERMAL", "temperatureUnit", "FAHRENHEIT")
    s.set_parameter("THERMAL", "lcdTemperatureWarning", "-40.0")
    st = open_editor("LCD Board warning", page="Thermal")
    assert st.edit_text == "-40.0"
    seen = []
    for key in [2, 1, 1, 1, 1]:
        press(key)
        seen.append(read_state().edit_text)
    assert seen == ["302.0", "-40.0", "-39.9", "-39.8", "-39.7"]
    press(3)  # Save
    assert s.parameter("THERMAL", "lcdTemperatureWarning") == "-39.7"
    s.write('SYST:GTE:PAR "THERMAL","temperatureUnit",CELSIUS')
    # (-39.7 - 32) * 5 / 9 = -39.83 C
    assert s.parameter("THERMAL", "lcdTemperatureWarning") == "-39.8"
    # The bench is above a -40 threshold: Warning 601, and nothing else
    assert {code for code, _ in s.errors()} <= {601}


def test_boolean_editor(lcd):
    """Enabled: UP and DOWN both toggle; Save writes it."""
    s = lcd()
    s.set_parameter(APP, "enabled", "OFF")
    st = open_editor("Enabled")
    assert (st.edit_kind, st.edit_text) == (BOOLEAN_EDITOR, "OFF")
    assert st.legend == [UP, DOWN, "Save", "Back"]
    seen = []
    for key in [1, 2, 2]:
        press(key)
        seen.append(read_state().edit_text)
    assert seen == ["ON", "OFF", "ON"]
    press(3)
    assert read_state().row("Enabled") == "ON"
    assert s.parameter(APP, "enabled") == "1"


def test_enum_editor(lcd):
    """Mode: UP and DOWN step through OFF, SLOW, FAST, wrapping at the ends."""
    s = lcd()
    s.set_parameter(APP, "mode", "OFF")
    st = open_editor("Mode")
    assert (st.edit_kind, st.edit_text) == (ENUM_EDITOR, "OFF")
    seen = []
    for key in [1, 1, 1, 2]:
        press(key)
        seen.append(read_state().edit_text)
    assert seen == ["SLOW", "FAST", "OFF", "FAST"]
    press(3)
    assert s.parameter(APP, "mode") == "FAST"


# ------------------------------------------------------------------- the text


def test_text_editor_characters(lcd):
    """The highlighted character (an orange box in the snapshot) steps through the
    editable character list exactly once, in order, with UP, wrapping from the last
    back to the first; DOWN goes the other way."""
    s = lcd()
    s.set_parameter(APP, "name", '"Ab"')
    st = open_editor("Name")
    assert (st.edit_kind, st.edit_text, st.edit_cursor) == (TEXT_EDITOR, "Ab", 0)
    assert st.legend == [UP, DOWN, RIGHT, "Del"]
    assert st.legend_hold == TEXT_HOLDS
    snap = snapshot("text_editor")
    assert snap.count(ORANGE, 0, 30, 320, 130) > 40, "no highlighted character"
    seen = []
    for _ in range(len(EDITABLE)):
        press(1)
        seen.append(read_state().edit_text[0])
    assert "".join(seen) == EDITABLE[1:] + EDITABLE[0]
    presses([2, 2])
    assert read_state().edit_text == EDITABLE[-2] + "b"
    back_text()
    assert s.parameter(APP, "name") == '"Ab"'


def test_text_editor_cursor(lcd):
    """RIGHT moves right, one past the end, then wraps to the start. Past the end,
    UP adds the list's first character and Del does nothing. Del deletes the
    highlighted character and closes the gap. At full length RIGHT wraps from the
    last character."""
    s = lcd()
    s.set_parameter(APP, "name", '"Ab"')
    open_editor("Name")
    seen = []
    for key in [3, 3, 1, 3, 3, 4, 3, 3, 4]:
        press(key)
        st = read_state()
        seen.append((st.edit_text, st.edit_cursor))
    assert seen == [
        ("Ab", 1),
        ("Ab", 2),  # past the end
        ("AbA", 2),
        ("AbA", 3),
        ("AbA", 0),  # wrapped
        ("bA", 0),  # Del
        ("bA", 1),
        ("bA", 2),
        ("bA", 2),  # Del past the end: nothing
    ]
    while True:
        press(1)  # past the end: adds a character
        if len(read_state().edit_text) == NAME_CAPACITY:
            break
        press(3)
    st = read_state()
    assert len(st.edit_text) == NAME_CAPACITY
    assert st.edit_cursor == NAME_CAPACITY - 1, "past the end of a full text"
    press(3)
    assert read_state().edit_cursor == 0
    back_text()


def test_text_editor_holds(lcd):
    """A short RIGHT or Del acts once, on release. Holding RIGHT shows progress and
    saves at 2 s, and the release doesn't also move the cursor. Holding Del 2 s goes
    Back: nothing saved, nothing deleted."""
    s = lcd()
    s.set_parameter(APP, "name", '"Ab"')
    open_editor("Name")
    press(1)  # "Bb"
    mid, done = hold_sampling(3, 2300, [1000, 2400])
    assert mid.held_key == 3 and 35 <= mid.hold_progress <= 65, mid.hold_progress
    assert mid.mode == EDIT and mid.edit_cursor == 0
    assert done.mode == SELECT and done.row("Name") == "Bb"
    assert s.parameter(APP, "name") == '"Bb"'
    open_editor("Name")
    press(4)  # a short Del
    assert read_state().edit_text == "b"
    back_text()
    st = read_state()
    assert st.mode == SELECT and st.row("Name") == "Bb"
    assert s.parameter(APP, "name") == '"Bb"'


def test_text_charset(lcd):
    """Text Config Parameters only take characters from the editable list, on every
    path: SCPI refuses others (-224). A value stored before that rule, holding one,
    shows unchanged; UP or DOWN on that character jump to the start of the editable
    character list."""
    s = lcd()
    s.set_parameter(APP, "name", '"a_b@c!#$%&*+/:"')
    s.set_parameter(APP, "name", '"=? .-Z9"')
    for bad in ['"a,b"', '"x""y"', '"<b>"', '"café"']:
        s.write(f'SYST:GTE:PAR "{APP}","name",{bad}')
        s.expect_error(-224)
    assert s.parameter(APP, "name") == '"=? .-Z9"'
    s.ok('TEST:NAME:RAW "a,b"')
    st = open_editor("Name")
    assert st.edit_text == "a,b"
    press(3)  # onto the ","
    press(1)
    assert read_state().edit_text == "aAb"
    press(2)
    assert read_state().edit_text == "a?b"
    back_text()


def test_ip_editor(lcd):
    """Address: the editor cycles only 0-9 and "."; a valid address is saved; an
    invalid one is refused with a popup and nothing changes."""
    s = lcd()
    s.set_parameter(APP, "address", "10.0.0.2")
    st = open_editor("Address")
    assert (st.edit_kind, st.edit_text) == (IP_EDITOR, "10.0.0.2")
    presses([3] * 7)  # onto the 2
    seen = []
    for _ in range(len(IP_CHARS)):
        press(1)
        seen.append(read_state().edit_text[7])
    assert "".join(seen) == IP_CHARS[3:] + IP_CHARS[:3]
    presses([1] * 7)  # 2 -> 9
    assert read_state().edit_text == "10.0.0.9"
    save_text()
    assert s.parameter(APP, "address") == "10.0.0.9"
    open_editor("Address")
    presses([3, 3, 3, 2])  # the second 0 becomes "."
    assert read_state().edit_text == "10...0.9"
    save_text()
    st = read_state()
    assert st.dialog == MESSAGE and st.dialog_message == "Not an IPv4 address"
    press(4)  # OK
    st = read_state()
    assert st.dialog == NO_DIALOG and st.mode == EDIT
    assert st.edit_text == "10...0.9"
    back_text()
    assert s.parameter(APP, "address") == "10.0.0.9"


def test_secret_editor(lcd):
    """Password: the row shows dots; the editor starts blank, and the old value is
    never in the UI state or on screen (only the empty highlight box is drawn); Save
    stores the new one, Back keeps it."""
    s = lcd()
    assert s.query("TEST:PASS?") == '"hunter2"'  # the test Application's default
    st = open_editor("Password")
    assert (st.edit_kind, st.edit_text, st.edit_cursor) == (TEXT_EDITOR, "", 0)
    assert b"hunter2" not in st.raw
    snap = snapshot("secret_editor")
    assert snap.count(WHITE, 0, 50, 320, 90) == 0, "text drawn in a blank editor"
    assert snap.count(ORANGE, 0, 50, 320, 90) > 20, "no highlight box"
    presses([1, 3, 1, 1])  # "A", then "B" after it
    assert read_state().edit_text == "AB"
    save_text()
    st = read_state()
    assert st.row("Password") == SECRET_SHOWN
    assert s.query("TEST:PASS?") == '"AB"'
    open_editor("Password")
    press(1)
    back_text()
    assert s.query("TEST:PASS?") == '"AB"'


# ------------------------------------------------------------- saving


def test_save_refused_popup(lcd):
    """Gain to 8.5 with Enabled ON is refused by the Service's own rule: a popup with
    its reason, nothing saved. While it's up, the legend shows only OK and stays
    visible, other keys do nothing, and it is still up 10 s later. OK returns to the
    editor with 8.5 still there."""
    s = lcd()
    s.set_parameter(APP, "enabled", "ON")
    s.set_parameter(APP, "gain", "8.0")
    open_editor("Gain")
    presses([1, 3])  # 8.5, Save
    st = read_state()
    assert st.dialog == MESSAGE
    assert st.dialog_message == "Gain above 8 dB needs Enabled OFF"
    assert st.legend == ["", "", "", "OK"] and st.legend_visible
    presses([1, 2, 3])
    time.sleep(10)
    st = read_state()
    assert st.dialog == MESSAGE and st.legend_visible
    assert float(s.parameter(APP, "gain")) == 8.0
    press(4)  # OK
    st = read_state()
    assert (st.dialog, st.mode, st.edit_text) == (NO_DIALOG, EDIT, "8.5")
    press(4)  # Back
    assert float(s.parameter(APP, "gain")) == 8.0


def test_save_needs_restart(lcd, uart):
    """Channels applies after a restart: Save stores it and offers Restart now /
    Later. Later closes the popup; Restart restarts the board."""
    s = lcd(env=TEST_ENV)
    s.set_parameter(APP, "channels", "2")
    open_editor("Channels")
    presses([1, 3])  # 3, Save
    st = read_state()
    assert st.dialog == RESTART
    assert st.dialog_message == "Saved. Applies after a restart."
    assert st.legend == ["Restart", "", "", "Later"]
    assert s.parameter(APP, "channels") == "3"
    press(4)  # Later
    st = read_state()
    assert st.dialog == NO_DIALOG and st.mode == SELECT
    press(3)  # Edit
    presses([1, 3])  # 4, Save
    assert read_state().dialog == RESTART
    uart.clear()
    s.check_queue_at_end = False
    press(1)  # Restart
    uart.wait_for(r"^GTE reset reason=software", 10)
    s = lcd(env=TEST_ENV, config=None)
    assert s.parameter(APP, "channels") == "4"


def test_editor_keeps_its_copy(lcd):
    """While Count is being edited, SCPI sets it: the editor keeps the user's value;
    Back then shows the SCPI value."""
    s = lcd()
    s.set_parameter(APP, "count", "20")
    open_editor("Count")
    press(1)  # 25
    s.set_parameter(APP, "count", "50")
    time.sleep(0.5)
    assert read_state().edit_text == "25"
    press(4)
    assert read_state().row("Count") == "50"


def test_warning_popup_over_editor(lcd):
    """A Warning raised while editing pops up for 2 s over the editor; keys keep
    editing underneath, and the edit is intact afterwards."""
    s = lcd()
    s.set_parameter(APP, "name", '"Ab"')
    open_editor("Name")
    s.warn(1)
    wait_state(lambda st: st.popup_code == 1401, 1, "the Warning popup")
    press(1)
    st = read_state()
    assert st.popup_code == 1401 and st.mode == EDIT and st.edit_text == "Bb"
    wait_state(lambda st: st.popup_code == 0, 3, "the popup closing")
    st = read_state()
    assert st.mode == EDIT and st.edit_text == "Bb"
    back_text()


@pytest.mark.manual
def test_manual_text_editor_looks_right(lcd):
    """A person checks the text Editor: the highlighted character, the legend with
    its "hold 2 s" lines, and a secret's row shown as dots. Press the real Soft Key
    1 if it looks right, Soft Key 4 if not."""
    from test_navigation import wait_real_key

    s = lcd()
    s.set_parameter(APP, "name", '"Bench 1"')
    open_editor("Name")
    presses([3, 3])
    print("\nThe Name editor: 'Bench 1' with the 'n' highlighted, legend over keys")
    assert wait_real_key() == 1, "the text Editor looked wrong"
    back_text()
    press(4)  # Back
    print("The Test Application page: Password shown as four dots")
    assert wait_real_key() == 1, "the secret row looked wrong"
