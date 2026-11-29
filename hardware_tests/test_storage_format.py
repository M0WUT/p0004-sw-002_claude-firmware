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
    storage,
    wait_until,
)
from test_storage import check_tasks

__all__ = ["storage"]
pytestmark = pytest.mark.hardware


@pytest.fixture
def erasable(storage):
    """erasable(spec, ...) -> a Vol the test may erase."""

    def _start(spec, *args, **kw) -> Vol:
        v = storage(spec, *args, **kw)
        v.require_test_media()
        return v

    return _start


@each_volume
def test_format(erasable, spec):
    """All files gone, GTE mounts it, Linux mounts it and finds nothing wrong."""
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


@each_volume
def test_format_progress(erasable, spec):
    """Progress never goes down, moves through at least 5 values and ends at 100."""
    v = erasable(spec)
    assert v.progress() == ("IDLE", 0)
    v.start_format()
    seen = v.wait_format()
    v.restore_marker()
    assert seen == sorted(seen) and seen[-1] == 100
    assert len(set(seen)) >= 5, seen
    assert v.progress() == ("OK", 100)


@each_volume
def test_format_needs_confirmation(erasable, spec):
    """Without "ERASE" nothing is written: -109, -224 or -104."""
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


@each_volume
def test_format_refused(erasable, spec):
    """Refused (-221) with PC Access on, with the Volume absent, and while one is
    already running; nothing else changes."""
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


@each_volume
def test_pc_access_refused_during_format(erasable, spec):
    """PC Access on is refused, with a message, while a Format runs; works after."""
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


def test_services_run_during_format(erasable, uart):
    """While the USB stick is formatted, SCPI answers in < 250 ms, the LCD goes on being
    drawn, the SD card works, and no Service misses a check-in."""
    v = erasable(USB)
    other = Vol(v.s, SD).ready()
    first = read_state()
    v.start_format()
    other.start("APP", "T-during.bin", MIB, 3)
    slowest = 0.0
    while v.progress()[0] == "RUNNING":
        t0 = time.time()
        assert v.s.query("*IDN?").startswith("M0WUT,")
        slowest = max(slowest, time.time() - t0)
    last = read_state()
    assert v.progress() == ("OK", 100)
    v.restore_marker()
    assert other.wait_job().error == "OK"
    other.remove("T-during.bin")
    assert slowest < 0.25, f"slowest reply {slowest * 1000:.0f} ms"
    assert last.flushes > first.flushes and last.now_ms > first.now_ms
    check_tasks(uart)


@pytest.fixture
def lcd_sd(scpi_board, erasable) -> Vol:
    """The SD card, which the test may erase, with the LCD's first page showing."""
    return erasable(SD, open_lcd(scpi_board, unlock=True))


def test_format_overlay(scpi_board, erasable):
    """Started over SCPI, the LCD shows a progress overlay that agrees with SCPI; no
    key closes it or changes the page, the legend is blank, and it goes when the
    Format ends, with the same page underneath. On the USB stick, which takes longer."""
    v = erasable(USB, open_lcd(scpi_board, unlock=True))
    before = goto_page("Core")
    v.start_format()
    seen = 0
    while True:
        result, low = v.progress()
        if result != "RUNNING":
            break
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


def test_format_refused_on_lcd(lcd_sd):
    """Yes held after PC Access has come on: refused, and the message stays until OK."""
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


def test_format_from_lcd(lcd_sd):
    """Storage page, Edit, Format SD card: asks first. No, and a 1 s hold of Yes, do
    nothing; holding Yes 3 s formats, with progress, and back to the list."""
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
    """The Format row isn't there while PC Access is on."""
    s = open_lcd(scpi_board, unlock=True)
    v = Vol(s, SD).ready()
    goto_page("Storage")
    wait_state(lambda x: "Format SD card\t" in x.rows, 2, "the Format row")
    v.pc_access(True)
    wait_state(lambda x: "Format SD card\t" not in x.rows, 3, "the Format row going")
    v.pc_access(False)
    v.wait_state("GTE")
    wait_state(lambda x: "Format SD card\t" in x.rows, 3, "the Format row back")


def test_pc_access_indicator(scpi_board):
    """The LCD's PC Access indicator (top right) shows only while a Volume has PC
    Access on."""
    s = open_lcd(scpi_board, unlock=True)
    vols = [Vol(s, spec).ready() for spec in (SD, USB)]
    goto_page("Core")
    assert not read_state().pc_access_indicator
    off = snapshot("pc_access_off").non_background(290, 0, 320, 20)
    for v in vols:
        v.pc_access(True)
        wait_state(lambda x: x.pc_access_indicator, 2, "the indicator")
        assert snapshot("pc_access_on").non_background(290, 0, 320, 20) > off
        v.pc_access(False)
        wait_state(lambda x: not x.pc_access_indicator, 2, "the indicator going")
        v.wait_state("GTE")


@each_volume
def test_storage_page(scpi_board, spec):
    """The Storage page has rows for the Volume, and they follow it."""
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


@each_volume
def test_format_medium_removed(erasable, spec, uart):
    """Removed part-way: a Warning, the overlay closes and the Volume is absent. Put
    back it is there again (perhaps unusable), and another Format works."""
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
