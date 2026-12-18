"""Format (issue #47), over SCPI and from the LCD. These erase the media: each test
skips unless the Volume holds storage_common.MARKER in its root, and puts it back
after the Format."""

import time

import pytest

from lcd import (
    CONFIRM,
    MESSAGE,
    NO_DIALOG,
    PROGRESS,
    SELECT,
    goto_page,
    hold_sampling,
    open_lcd,
    press,
    presses,
    read_state,
    snapshot,
    wait_state,
)
from storage_common import (
    MIB,
    SD,
    SERVICE,
    USB,
    Vol,
    each_volume,
    erasable,
    storage,
    wait_until,
)
from test_storage import check_tasks

__all__ = ["erasable", "storage"]
pytestmark = [pytest.mark.hardware, pytest.mark.storage1]


@pytest.mark.test_app
@each_volume
def test_format(erasable, spec):
    """Writes a file to the Volume below and Formats it over SCPI: the file is gone, the
    board mounts the Volume again with little used, and Linux mounts it, finds it empty
    of the file and finds nothing wrong (fsck).

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |

    These erase the media: each test skips unless the Volume holds the GTE-TEST-MEDIA
    marker in its root, and puts it back afterwards. Format is from issue #47."""
    v = erasable(spec)
    assert v.create("T-gone.bin", MIB).error == "OK"
    v.start_format()
    v.wait_format()
    v.wait_state("GTE")
    assert v.listing() == {}
    total = v.total
    assert total > 0 and v.used < 64 * MIB
    v.restore_marker()
    where = v.give()
    assert "T-gone.bin" not in [p.name for p in where.iterdir()]
    assert total <= v.sectors() * 512
    v.fsck()
    v.take()


@pytest.mark.test_app
@each_volume
def test_format_progress(erasable, spec):
    """Formats the Volume below over SCPI, reading the progress throughout: it starts at
    IDLE 0, never goes down, passes through at least 5 values, and ends at OK 100.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = erasable(spec)
    assert v.progress() == ("IDLE", 0)
    v.start_format()
    seen = v.wait_format()
    v.restore_marker()
    assert seen == sorted(seen) and seen[-1] == 100
    assert len(set(seen)) >= 5, seen
    assert v.progress() == ("OK", 100)


@pytest.mark.test_app
@each_volume
def test_format_needs_confirmation(erasable, spec):
    """Asks over SCPI to Format the Volume below without "ERASE", with it in the wrong
    case or form, and for a Volume that doesn't exist: each is refused (-109, -224 or
    -104), and nothing is written.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = erasable(spec)
    assert v.create("T-kept.bin", 100).error == "OK"
    for args, code in [
        ("", -109),
        (',"erase"', -224),
        (',"YES"', -224),
        (",ERASE", -104),
    ]:
        v.s.write(f"SYST:GTE:STOR:FORM {spec.name}{args}")
        v.s.expect_error(code)
    v.s.write('SYST:GTE:STOR:FORM DISK,"ERASE"')
    v.s.expect_error(-224)
    time.sleep(0.5)
    assert v.state == "GTE" and "T-kept.bin" in v.listing()
    assert v.progress() == ("IDLE", 0)


@pytest.mark.test_app
@each_volume
def test_format_refused(erasable, spec):
    """Asks over SCPI to Format the Volume below while PC Access is on, while it is
    absent and while a Format is already running: each is refused with -221, and nothing
    else changes.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = erasable(spec)
    command = f'SYST:GTE:STOR:FORM {spec.name},"ERASE"'
    v.give()
    v.s.write(command)
    v.s.expect_error(-221)
    v.take()
    assert len(v.listing()) > 0
    v.detect(False)
    v.wait_state("Absent")
    v.s.write(command)
    v.s.expect_error(-221)
    v.detect(True)
    v.ready()
    assert len(v.listing()) > 0
    v.start_format()
    v.s.write(command)
    v.s.expect_error(-221)
    v.wait_format()
    v.restore_marker()


@pytest.mark.test_app
@each_volume
def test_pc_access_refused_during_format(erasable, spec):
    """Turns PC Access on over SCPI while the Volume below is being formatted: it is
    refused with -221 saying the Volume is being formatted, writing a file is refused
    too, and PC Access works once the Format has ended.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    v = erasable(spec)
    v.start_format()
    v.s.write(f'SYST:GTE:PAR "{SERVICE}","{spec.id("PcAccess")}",ON')
    code, text = v.s.expect_error(-221)
    assert "being formatted" in text
    assert v.create("T-x.bin", 1).error in ("Being formatted", "Busy")
    v.wait_format()
    v.restore_marker()
    v.give()
    v.take()


@pytest.fixture
def lcd_sd(scpi_board, erasable) -> Vol:
    """The SD card, which the test may erase, with the LCD's first page showing."""
    return erasable(SD, open_lcd(scpi_board, unlock=True))


@pytest.mark.test_app
def test_format_overlay(scpi_board, erasable):
    """Starts a Format of the USB stick over SCPI (it takes longer than the SD card) and
    reads the LCD while pressing Soft Keys: a progress overlay agrees with SCPI's
    progress, no key closes it or changes the page, the legend is blank, and when the
    Format ends it goes, leaving the same page underneath."""
    v = erasable(USB, open_lcd(scpi_board, unlock=True))
    before = goto_page("Core")
    v.start_format()
    seen = 0
    while True:
        result, low = v.progress()
        if result != "RUNNING":
            break
        if low > 80:  # a later press could land after the end, and act
            time.sleep(0.1)
            continue
        press(1 + seen % 4, ms=50, gap_ms=0)
        st = read_state()
        result, high = v.progress()
        if result != "RUNNING" or not seen and st.dialog != PROGRESS:
            continue
        seen += 1
        assert st.dialog == PROGRESS and st.dialog_text == "Formatting USB stick"
        assert low <= st.dialog_percent <= high
        assert st.legend == ["", "", "", ""]
        assert (st.title, st.page_index) == ("Core", before.page_index)
    assert seen >= 2, f"overlay sampled {seen} times"
    v.wait_format()
    st = wait_state(lambda x: x.dialog == NO_DIALOG, 3, "the overlay going")
    v.restore_marker()
    assert (st.title, st.page_index) == ("Core", before.page_index)
    assert st.page_changes == before.page_changes
    assert st.legend[0] == "Next"


@pytest.mark.test_app
def test_format_refused_on_lcd(lcd_sd):
    """Starts to Format the SD card from the LCD's Storage page, then turns PC Access on
    over SCPI before holding Yes: the Format is refused with a message, which stays
    until OK is pressed."""
    v = lcd_sd
    select_format_row()
    press(3)
    v.pc_access(True)
    v.wait_state("PC")
    press(4, ms=3400)
    st = read_state()
    assert (st.dialog, st.dialog_text) == (MESSAGE, "Format SD card")
    assert st.legend == ["", "", "", "OK"]
    time.sleep(3)
    assert read_state().dialog == MESSAGE
    press(4)
    assert read_state().dialog == NO_DIALOG
    v.take()
    assert "GTE-TEST-MEDIA" in v.listing()


def select_format_row():
    """Storage page, Edit, and down to the last-but-one row (Format SD card)."""
    st = goto_page("Storage")
    labels = [r.partition("\t")[0] for r in st.rows]
    row = labels.index("Format SD card")
    press(4)
    presses([2] * row)
    st = read_state()
    assert (st.mode, st.selected) == (SELECT, row)
    assert st.legend[2] == "Format"


@pytest.mark.test_app
def test_format_from_lcd(lcd_sd):
    """Formats the SD card from the LCD (Storage page, Edit, Format SD card): it asks
    first; No, and holding Yes for only 1 s, do nothing; holding Yes for 3 s formats it,
    showing progress, and goes back to the list."""
    v = lcd_sd
    assert v.create("T-lcd.bin", 100).error == "OK"
    select_format_row()
    press(3)
    st = read_state()
    assert (st.dialog, st.dialog_text) == (CONFIRM, "Format SD card")
    assert st.legend == ["No", "", "", "Yes"]
    assert st.legend_hold[3] == "hold 3 s"
    snapshot("format_confirm")
    press(1)  # No
    assert read_state().dialog == NO_DIALOG
    press(3)
    press(4, ms=1000)  # too short
    st = read_state()
    assert st.dialog == CONFIRM and v.progress() == ("IDLE", 0)
    assert "T-lcd.bin" in v.listing()
    states = hold_sampling(4, 3400, [1500, 3200, 3500])
    assert states[0].dialog == CONFIRM and 40 <= states[0].hold_progress <= 60
    assert any(x.dialog == PROGRESS for x in states)
    v.wait_format()
    assert v.listing() == {}
    v.restore_marker()
    st = wait_state(lambda x: x.dialog == NO_DIALOG, 3, "the overlay going")
    assert (st.title, st.mode) == ("Storage", SELECT)


def test_format_offered_only_while_gte_owns(scpi_board):
    """Turns the SD card's PC Access on and off over SCPI while the LCD's Storage page
    shows: the "Format SD card" row goes while PC Access is on and comes back after."""
    s = open_lcd(scpi_board, unlock=True)
    v = Vol(s, SD).ready()
    goto_page("Storage")
    wait_state(lambda x: "Format SD card\t" in x.rows, 2, "the Format row")
    v.pc_access(True)
    wait_state(lambda x: "Format SD card\t" not in x.rows, 3, "the Format row going")
    v.pc_access(False)
    v.wait_state("GTE")
    wait_state(lambda x: "Format SD card\t" in x.rows, 3, "the Format row back")


@each_volume
def test_storage_page(scpi_board, spec):
    """Shows the LCD's Storage page and removes and refits the Volume below: its rows
    read "GTE" with PC Access off, then "Absent".

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    s = open_lcd(scpi_board, unlock=True)
    v = Vol(s, spec).ready()
    goto_page("Storage")
    st = wait_state(lambda x: x.row(spec.label) == "GTE", 2, "GTE")
    assert st.row(f"{spec.label} PC Access") in ("No", "OFF", "Off", "0")
    v.detect(False)
    v.wait_state("Absent")
    wait_state(lambda x: x.row(spec.label) == "Absent", 2, "Absent")
    v.detect(True)
    v.ready()


@pytest.mark.test_app
@each_volume
def test_format_medium_removed(erasable, spec, uart):
    """Removes the Volume below part-way through a Format: the Format fails with a
    Warning, the overlay closes, and the Volume is absent. Put back, it is found again
    (perhaps unusable), and another Format works and the Warning clears.

    | Case | Volume | Warning |
    |---|---|---|
    | sd | the SD card | 805 |
    | usb | the USB stick | 806 |
    """
    v = erasable(spec)
    v.start_format()
    wait_until("part-way", lambda: v.progress()[1] >= 10, 20, 0.01)
    v.detect(False)
    wait_until("the Format fails", lambda: v.progress()[0] == "FAILED", 15)
    v.wait_state("Absent")
    code = 805 if spec is SD else 806
    assert code in [e[0] for e in v.s.errors()]
    wait_state(lambda x: x.dialog == NO_DIALOG, 3, "the overlay going")
    v.detect(True)
    wait_until("back", lambda: v.state not in ("Absent", "Formatting"), 15)
    v.start_format()
    v.wait_format()
    v.restore_marker()
    v.s.errors()
    wait_until("no Warning", lambda: not v.s.warnings_active(), 3)
    check_tasks(uart)
