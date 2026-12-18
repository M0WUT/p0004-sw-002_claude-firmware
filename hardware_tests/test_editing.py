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
- Colours: UP and DOWN step through the eight Channel Colours, Colour 1 to Colour
  8, drawn as a swatch; Save, Back. A custom colour (set from the web or SCPI) can't
  be made on the LCD: it shows as "Custom" until UP or DOWN (issue #90).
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

from gte_fixtures import APP, TEST_ENV
from lcd import (
    BOOLEAN_EDITOR,
    CHANNEL_COLOURS,
    COLOUR_EDITOR,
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


@pytest.mark.test_app
def test_integer_editor(lcd, uart):
    """Edits Count (0 to 100, step 5) on the LCD, pressing Soft Keys and reading the UI
    over SWD: the legend is UP DOWN Save Back; UP and DOWN step by 5 and wrap at the
    ends; Back discards; Save stores it through the same path as SCPI (its side effect
    runs), returns to the list on the same row with the new value, and the value
    survives a reset.

    The on-device editors are from issue #51 (decided in #17)."""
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


@pytest.mark.test_app
def test_number_auto_repeat(lcd):
    """Holds UP for 1.5 s in Count's editor: it steps once at the press, then about 10
    times a second from 0.5 s (9 to 13 steps in all)."""
    s = lcd()
    s.set_parameter(APP, "count", "0")
    open_editor("Count")
    (held,) = hold_sampling(1, 1500, [1600])
    steps = int(held.edit_text) // 5
    # 1 at the press, then about 10 between 0.5 s and 1.5 s
    assert 9 <= steps <= 13, f"{steps} steps in a 1.5 s hold"
    press(4)
    assert s.parameter(APP, "count") == "0"


@pytest.mark.test_app
def test_float_editor(lcd):
    """Edits Gain on the LCD from 9.5, pressing UP, UP, DOWN: it reads 10.0, 0.0, 10.0
    (steps of 0.5, one decimal, wrapping at the ends), and Save stores 10.0."""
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
    """With the temperature unit in Fahrenheit, edits the LCD Board's warning
    temperature on the Thermal page: it is edited in °F, wrapping between -40.0 and
    302.0 (the TMP102's -40 to 150 °C) in steps of 0.1, and stored in °C."""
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


@pytest.mark.test_app
def test_boolean_editor(lcd):
    """Edits Enabled on the LCD: UP and DOWN both toggle between ON and OFF, and Save
    stores it."""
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


@pytest.mark.test_app
def test_enum_editor(lcd):
    """Edits Mode on the LCD: UP and DOWN step through OFF, SLOW and FAST, wrapping at
    the ends, and Save stores it."""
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


@pytest.mark.test_app
def test_colour_editor(lcd):
    """Sets Colour to Channel Colour 4 (#E91E63) and edits it on the LCD: the editor
    opens on Colour 4, drawn as a pink swatch; UP and DOWN step through the eight
    Channel Colours, wrapping at the ends, and Save stores Colour 8 (#3F51B5)."""
    s = lcd()
    s.set_parameter(APP, "colour", '"#E91E63"')
    st = open_editor("Colour")
    assert (st.edit_kind, st.edit_text) == (COLOUR_EDITOR, "#E91E63")
    assert st.legend == [UP, DOWN, "Save", "Back"]
    snap = snapshot("colour_editor")
    assert snap.count(CHANNEL_COLOURS[3], 0, 30, 320, 130) > 100, "no swatch"
    seen = []
    for key in [1, 1, 1, 1, 1, 2]:
        press(key)
        seen.append(read_state().edit_text)
    want = [f"#{CHANNEL_COLOURS[i]:06X}" for i in (4, 5, 6, 7, 0, 7)]
    assert seen == want
    press(3)
    assert s.parameter(APP, "colour") == '"#3F51B5"'


@pytest.mark.test_app
def test_colour_editor_custom(lcd):
    """Sets Colour to #123456, which isn't a Channel Colour, and opens its editor on the
    LCD: it shows "Custom" with a #123456 swatch, and Save keeps #123456; opened again,
    UP goes to Colour 1 and DOWN to Colour 8, and Back keeps #123456."""
    s = lcd()
    s.set_parameter(APP, "colour", '"#123456"')
    st = open_editor("Colour")
    assert (st.edit_kind, st.edit_text) == (COLOUR_EDITOR, "#123456")
    snap = snapshot("colour_editor_custom")
    assert snap.count(0x123456, 0, 30, 320, 130) > 100, "no custom swatch"
    press(3)  # Save
    assert s.parameter(APP, "colour") == '"#123456"'
    open_editor("Colour")
    press(1)
    assert read_state().edit_text == "#E1970C"
    press(4)  # Back
    open_editor("Colour")
    press(2)
    assert read_state().edit_text == "#3F51B5"
    press(4)
    assert read_state().mode == SELECT
    assert s.parameter(APP, "colour") == '"#123456"'


# ------------------------------------------------------------------- the text


@pytest.mark.test_app
def test_text_editor_characters(lcd):
    """Edits Name on the LCD, pressing UP once for each character of the editable list:
    the highlighted character (an orange box) steps through the whole list exactly once,
    in order, wrapping from the last to the first; DOWN goes the other way; and Back
    keeps the old value."""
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


def text_after(keys: list[int]) -> list[tuple[str, int]]:
    """The text editor's text and cursor after each key."""
    seen = []
    for key in keys:
        press(key)
        st = read_state()
        seen.append((st.edit_text, st.edit_cursor))
    return seen


@pytest.mark.test_app
def test_text_editor_cursor(lcd):
    """Presses RIGHT three times in Name's editor, on "Ab": the cursor moves onto the b,
    then one past the end, then wraps to the start."""
    s = lcd()
    s.set_parameter(APP, "name", '"Ab"')
    open_editor("Name")
    assert text_after([3, 3, 3]) == [("Ab", 1), ("Ab", 2), ("Ab", 0)]
    back_text()


@pytest.mark.test_app
def test_text_editor_add(lcd):
    """Moves one past the end of "Ab" in Name's editor and presses UP, then RIGHT: UP
    adds a character, giving "AbA", and RIGHT moves past the new end."""
    s = lcd()
    s.set_parameter(APP, "name", '"Ab"')
    open_editor("Name")
    assert text_after([3, 3, 1, 3])[2:] == [("AbA", 2), ("AbA", 3)]
    back_text()


@pytest.mark.test_app
def test_text_editor_delete(lcd):
    """Presses Del in Name's editor, on "AbA", at the start and then one past the end:
    the first deletes the highlighted A, giving "bA", and the second does nothing."""
    s = lcd()
    s.set_parameter(APP, "name", '"AbA"')
    open_editor("Name")
    assert text_after([4, 3, 3, 4]) == [("bA", 0), ("bA", 1), ("bA", 2), ("bA", 2)]
    back_text()


@pytest.mark.test_app
def test_text_editor_full(lcd):
    """Adds a 16th character to a 15-character Name in its editor, which is the limit,
    then presses RIGHT: the cursor wraps from the last character to the start, with no
    place past the end."""
    s = lcd()
    text = "abcdefghijklmnopq"[: NAME_CAPACITY - 1]
    s.set_parameter(APP, "name", f'"{text}"')
    open_editor("Name")
    presses([3] * len(text))  # one past the end
    assert text_after([1, 3]) == [(text + "A", NAME_CAPACITY - 1), (text + "A", 0)]
    back_text()


@pytest.mark.test_app
def test_text_editor_holds(lcd):
    """Presses and holds RIGHT and Del in Name's editor: a short press acts once, on
    release; holding RIGHT shows progress and saves at 2 s, without also moving; holding
    Del for 2 s goes back, saving and deleting nothing."""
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


@pytest.mark.test_app
def test_text_charset(scpi):
    """Sets Name over SCPI with every editable symbol, then with characters outside the
    list (comma, quotes, <, é): the first are accepted, and the others refused with
    -224, leaving Name as it was."""
    s = scpi
    s.set_parameter(APP, "name", '"a_b@c!#$%&*+/:"')
    s.set_parameter(APP, "name", '"=? .-Z9"')
    for bad in ['"a,b"', '"x""y"', '"<b>"', '"café"']:
        s.write(f'SYST:GTE:PAR "{APP}","name",{bad}')
        s.expect_error(-224)
    assert s.parameter(APP, "name") == '"=? .-Z9"'


@pytest.mark.test_app
def test_text_editor_other_character(lcd):
    """Opens Name's editor with "a,b" stored, as firmware from before the comma was
    refused could have: it shows unchanged, and on the comma UP gives A, the first
    editable character, and DOWN then the last."""
    s = lcd()
    s.ok('TEST:NAME:RAW "a,b"')
    st = open_editor("Name")
    assert st.edit_text == "a,b"
    press(3)  # onto the ","
    press(1)
    assert read_state().edit_text == "aAb"
    press(2)
    assert read_state().edit_text == "a?b"
    back_text()


@pytest.mark.test_app
def test_ip_editor(lcd):
    """Edits Address on the LCD: the editor cycles only 0-9 and "."; a valid address is
    saved; an invalid one ("10...0.9") is refused with a popup "Not an IPv4 address",
    and after OK the editor still holds it and nothing is saved."""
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


@pytest.mark.test_app
def test_secret_editor(lcd):
    """Edits Password on the LCD: its row shows dots, the editor starts blank and the
    old value is never in the UI state or on screen, Save stores the new value, and Back
    keeps it."""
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


@pytest.mark.test_app
def test_save_refused_popup(lcd):
    """Saves Gain at 8.5 with Enabled ON, which the test Application refuses: a popup
    gives its reason and nothing is saved; while it is up, only OK is in the legend,
    other keys do nothing, and it is still up 10 s later; OK returns to the editor with
    8.5 still there."""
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


@pytest.mark.test_app
def test_save_needs_restart(lcd, uart):
    """Saves Channels, which applies after a restart: it is stored and a popup offers
    Restart now or Later; Later closes the popup, and Restart restarts the board, after
    which the new value is in use."""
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


@pytest.mark.test_app
def test_editor_keeps_its_copy(lcd):
    """While Count is being edited on the LCD, sets it over SCPI: the editor keeps the
    user's value, and Back then shows the value SCPI set."""
    s = lcd()
    s.set_parameter(APP, "count", "20")
    open_editor("Count")
    press(1)  # 25
    s.set_parameter(APP, "count", "50")
    time.sleep(0.5)
    assert read_state().edit_text == "25"
    press(4)
    assert read_state().row("Count") == "50"


@pytest.mark.test_app
def test_warning_popup_over_editor(lcd):
    """Raises a Warning while Name is being edited: its popup shows over the editor for
    2 s, key presses keep editing underneath, and the edit is intact afterwards."""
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


@pytest.mark.test_app
@pytest.mark.manual
def test_manual_text_editor_looks_right(lcd):
    """A person looks at Name's editor (the highlighted character and the legend with
    its "hold 2 s" lines) and at the Password row shown as dots, pressing the real Soft
    Key 1 if each looks right and Soft Key 4 if not: both look right."""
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
