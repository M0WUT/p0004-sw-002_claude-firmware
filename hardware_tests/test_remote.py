"""Remote operation and the Local key (Build: remote operation and the Local key,
issue #68).

While a SCPI session is open and has not sent SYSTem:LOCal, the Instrument is in
remote operation: the SCPI Service's Status Value "remote" is 1, every Soft Key but
Local is refused, and the Soft Key Legend is always shown with only Soft Key 4,
"Local", "hold 3 s". Holding Local closes the session. SYSTem:LOCal returns to local
operation with the session kept; SYSTem:REMote goes back. Remote operation starting
sounds one 30 ms blip and stopping two, 100 ms apart (remoteBeep, issue #51); the
tests that check sounds are marked sound, as a test run is otherwise silent (#82).

Remote state is read over SCPI (the Status Value), the LCD over SWD (lcd.py's state
block), and the sounds from the buzzer log. Keys are pressed through the SWD Soft
Key override, which acts exactly like a real key.
"""

import time
from pathlib import Path

import pytest

from gte_fixtures import APP, DIAG_KEY, SESSION_RE, TEST_ENV, Scpi, hold_keys
from lcd import (
    APP_PAGE,
    BROWSE,
    CONFIRM,
    EDIT,
    FATAL,
    KEY_SOUND,
    MESSAGE,
    NO_DIALOG,
    PAGE,
    PROGRESS,
    REMOTE_START_SOUND,
    REMOTE_STOP_SOUND,
    RESTART,
    SELECT,
    Beep,
    beeps_since,
    goto_page,
    hold_local,
    hold_sampling,
    local_operation,
    open_editor,
    open_lcd,
    press,
    presses,
    read_buzzer,
    read_state,
    snapshot,
    wait_state,
)
from net_common import Net, TcpScpi, needs_network, start_net
from storage_common import USB, erasable, storage
from test_thermal import WARNING, go_critical, reading

__all__ = ["erasable", "storage"]
pytestmark = [pytest.mark.hardware, pytest.mark.ui1]

LOCAL_LEGEND = ["", "", "", "Local"]
LOCAL_HOLDS = ["", "", "", "hold 3 s"]
BLIP_MS, GAP_MS, TOL_MS = 30, 100, 2
REFUSED = 1104


def is_remote(s: Scpi) -> bool:
    v = s.status("SCPI", "remote")
    assert v in ("0", "1"), v
    return v == "1"


def remote_legend(st) -> bool:
    return st.legend == LOCAL_LEGEND and st.legend_hold == LOCAL_HOLDS


def wait_remote(on: bool = True, timeout: float = 3):
    """The LCD shows remote operation (the Local legend, always visible) or not."""
    what = "the remote legend" if on else "the page's own legend"
    return wait_state(
        lambda st: st.screen == PAGE
        and (remote_legend(st) and st.legend_visible) == on
        and (on or not remote_legend(st)),
        timeout,
        what,
    )


def no_key_acted(st, before) -> bool:
    """No key has acted, and the page hasn't changed, since `before`."""
    return (st.page_index, st.page_changes, st.actions) == (
        before.page_index,
        before.page_changes,
        before.actions,
    )


def remote_beeps(since: int) -> list[Beep]:
    """Remote operation sounds since read_buzzer() gave `since`."""
    time.sleep(0.3)  # the stop sound takes 160 ms; each is logged when it ends
    return [
        b
        for b in beeps_since(since)
        if b.sound in (REMOTE_START_SOUND, REMOTE_STOP_SOUND)
    ]


def sounds(beeps: list[Beep]) -> list[str]:
    """The beeps as "start" / "stop" sounds, each checked for its timing."""
    out = []
    i = 0
    while i < len(beeps):
        b = beeps[i]
        assert abs(b.length_ms - BLIP_MS) <= TOL_MS, beeps
        if b.sound == REMOTE_START_SOUND:
            out.append("start")
            i += 1
            continue
        second = beeps[i + 1] if i + 1 < len(beeps) else None
        assert second and second.sound == REMOTE_STOP_SOUND, f"half a stop: {beeps}"
        assert abs(second.length_ms - BLIP_MS) <= TOL_MS, beeps
        gap = second.start_ms - (b.start_ms + b.length_ms)
        assert abs(gap - GAP_MS) <= TOL_MS, f"stop blips {gap} ms apart: {beeps}"
        out.append("stop")
        i += 2
    return out


def buzzer_count() -> int:
    return read_buzzer()[0]


@pytest.fixture
def net(scpi_board, uart) -> Net:
    """The test Application with an address, DIAG unlocked, and USB SCPI open."""
    return start_net(scpi_board, uart)


@pytest.fixture
def net_free(net) -> Net:
    """The same with no session open."""
    net.free_session()
    return net


# ------------------------------------------------------ entering and leaving


@pytest.mark.sound
def test_usb_session_is_remote(scpi_board, uart):
    """Opens the USB serial port, waits past an Application page's 5 s legend hide time,
    then closes the port and opens it again: opening starts remote operation (one start
    sound, the "Local" legend, which stays up), closing returns to local operation (the
    stop sound, the page's own legend), and reopening starts it again.

    Remote operation and the Local key are from issue #68."""
    s = scpi_board()
    st = wait_remote()
    assert st.page_kind == APP_PAGE
    assert is_remote(s)
    _, log = read_buzzer()
    assert sounds([b for b in log if b.sound == REMOTE_START_SOUND]) == ["start"]
    time.sleep(6)
    st = read_state()
    assert st.legend_visible and remote_legend(st)
    n = buzzer_count()
    path = s.path
    s.finish()
    uart.wait_for(r"\[SCPI\].*Session released: USB", 2)
    st = wait_remote(False)
    assert st.legend[0] == "Next"
    assert sounds(remote_beeps(n)) == ["stop"]
    n = buzzer_count()
    again = Scpi(path)
    try:
        assert again.query("*OPC?") == "1"
        wait_remote()
        assert is_remote(again)
        assert sounds(remote_beeps(n)) == ["start"]
    finally:
        again.finish()


@needs_network
@pytest.mark.sound
def test_tcp_session_is_remote(net_free, uart):
    """Opens a TCP SCPI session, then closes it: opening starts remote operation (start
    sound, "Local" legend) and closing ends it (stop sound)."""
    wait_remote(False)
    n = buzzer_count()
    tcp = net_free.tcp()
    assert tcp.query("*OPC?") == "1"
    assert is_remote(tcp)
    wait_remote()
    assert sounds(remote_beeps(n)) == ["start"]
    n = buzzer_count()
    tcp.close()
    uart.wait_for("Session released: TCP", 2)
    wait_remote(False)
    assert sounds(remote_beeps(n)) == ["stop"]


@needs_network
@pytest.mark.sound
def test_refused_connection_stays_local(net):
    """With USB holding the session in local operation (SYST:LOC), a TCP client connects
    and is refused: the Instrument stays in local operation, with no sound, and USB gets
    one refusal Warning (1104)."""
    local_operation(net.usb)
    wait_remote(False)
    n = buzzer_count()
    c = TcpScpi(net.ip)
    try:
        c.write("*IDN?")
        assert c.closed_by_peer()
    finally:
        c.close()
    errs = net.usb.errors()
    assert [e[0] for e in errs] == [REFUSED], errs
    assert not is_remote(net.usb)
    assert not remote_legend(read_state())
    assert remote_beeps(n) == []


@needs_network
@pytest.mark.sound
def test_waiting_usb_starts_remote(net_free, uart):
    """With a TCP client holding the session and USB waiting behind it, the TCP client
    closes: remote operation ends (stop sound), then USB's next whole line starts it
    again (start sound), with one refusal Warning (1104) for the wait."""
    tcp = net_free.tcp()
    assert tcp.query("*OPC?") == "1"
    usb = Scpi(net_free.usb.path)
    try:
        usb.write("*IDN?")
        assert usb.no_reply(0.5)
        wait_remote()
        n = buzzer_count()
        tcp.close()
        uart.wait_for("Session released: TCP", 2)
        wait_remote(False)
        assert sounds(remote_beeps(n)) == ["stop"]
        n = buzzer_count()
        assert usb.query("*OPC?") == "1"
        assert is_remote(usb)
        wait_remote()
        assert sounds(remote_beeps(n)) == ["start"]
        errs = usb.errors()
        assert [e[0] for e in errs] == [REFUSED], errs
    finally:
        usb.close()


@pytest.mark.sound
def test_syst_loc(scpi_board):
    """Sends SYST:LOC in remote operation, then *IDN?, then presses Next: local
    operation starts (the stop sound, the page's own legend), the session goes on
    answering without making it remote again, and Next moves one page on."""
    s = scpi_board()
    wait_remote()
    n = buzzer_count()
    s.ok("SYST:LOC")
    assert not is_remote(s)
    st = wait_remote(False)
    assert st.legend[0] == "Next" and st.legend_visible
    assert sounds(remote_beeps(n)) == ["stop"]
    assert s.query("*IDN?")
    assert not is_remote(s)
    press(1)  # Next
    assert read_state().page_index == (st.page_index + 1) % st.page_count


@pytest.mark.sound
def test_syst_rem(scpi_board):
    """Sends SYST:REM in local operation (after SYST:LOC): remote operation starts
    again, with the start sound and the "Local" legend."""
    s = scpi_board()
    s.ok("SYST:LOC")
    wait_remote(False)
    time.sleep(0.3)  # the stop sound
    n = buzzer_count()
    s.ok("SYST:REM")
    assert is_remote(s)
    wait_remote()
    assert sounds(remote_beeps(n)) == ["start"]


@pytest.mark.sound
@pytest.mark.parametrize(
    "command, remote",
    [("SYSTem:LOCal", False), ("SYSTem:REMote", True)],
    ids=["loc", "rem"],
)
def test_syst_loc_rem_repeated(scpi_board, command, remote):
    """Sends the command below twice: the second does nothing, with no sound, and the
    Instrument stays as it was.

    | Case | Command | State |
    |---|---|---|
    | loc | SYSTem:LOCal | local operation |
    | rem | SYSTem:REMote | remote operation |
    """
    s = scpi_board()
    s.ok(command)
    wait_remote(remote)
    time.sleep(0.3)  # any sound of the first
    n = buzzer_count()
    s.ok(command)
    assert is_remote(s) == remote
    assert remote_beeps(n) == []
    wait_remote(remote)


def test_syst_rwlock_refused(scpi_board):
    """Sends SYST:RWL and SYSTem:RWLock, which the Instrument doesn't have: each gives
    error -113 (undefined header), and it stays in remote operation."""
    s = scpi_board()
    s.write("SYST:RWL")
    s.expect_error(-113)
    s.write("SYSTem:RWLock")
    s.expect_error(-113)
    assert is_remote(s)


def test_nothing_else_changes(scpi_board):
    """Changes *ESE, an error, a Warning, a Config Parameter and the page shown, then
    goes in and out of remote operation (SYST:REM/LOC and a new session): all of them
    are kept, as there is no *RST."""
    s = scpi_board(unlock=True)
    local_operation(s)
    press(1)  # Next: off the first page
    page = read_state().page_index
    s.write("*ESE 7")
    s.set_parameter("UI", "keyBeep", "OFF")
    s.write('DIAG:WARN "kept"')
    s.write("BOGUS")
    assert s.query("SYST:REM;:SYST:LOC;:SYST:REM;:*OPC?") == "1"
    path = s.path
    s.check_queue_at_end = False
    s.close()
    wait_remote(False)
    again = Scpi(path)
    try:
        assert again.query("*ESE?") == "7"
        wait_remote()
        assert read_state().page_index == page
        assert again.parameter("UI", "keyBeep") == "0"
        assert again.warnings_active()
        errs = again.errors()
        assert [e[0] for e in errs] == [106, -113], errs
        again.ok(f'DIAG:UNL "{DIAG_KEY}"')
        again.ok("DIAG:WARN:CLE")
    finally:
        again.finish()


@needs_network
def test_fatal_error_unresponsive(net_free):
    """Causes a Fatal Error over a TCP session: the TCP session gets no reply, FIN or
    RST for 5 s, and the USB device stays enumerated but answers nothing."""
    tcp = net_free.tcp()
    tcp.ok(f'DIAG:UNL "{DIAG_KEY}"')
    usb = Scpi(net_free.usb.path)
    try:
        tcp.write('DIAG:FAT "remote"')
        wait_state(lambda st: st.screen == FATAL, 5, "the Fatal Error screen")
        tcp.write("*IDN?")
        assert tcp.silent(5) == "", "the GTE should do nothing on the connection"
        usb.write("*IDN?")
        assert usb.no_reply(1)
        assert Path(usb.path).exists()
    finally:
        usb.close()


@pytest.mark.test_app
def test_errors_keep_session(scpi_board, uart):
    """Causes SCPI errors and raises a Warning in remote operation: the session stays
    open, the Instrument stays in remote operation, and the errors are queued."""
    s = scpi_board()
    wait_remote()
    uart.clear()
    s.write("BOGUS")
    s.write("*ESE 999")
    s.write('TEST:WARN 1,"remote"')
    assert s.query("*OPC?") == "1"
    assert is_remote(s)
    assert "Session released" not in uart.text
    errs = s.errors()
    assert [e[0] for e in errs] == [-113, -222, 1401], errs
    s.ok("TEST:WARN:CLE 1")
    assert is_remote(s)
    assert remote_legend(read_state())


@pytest.mark.sound
def test_remote_sounds_off(scpi_board):
    """With remoteBeep OFF, goes in and out of remote operation through SYST:LOC/REM,
    the Local key and a session closing and opening: none of it makes a sound."""
    s = scpi_board()
    s.set_parameter("UI", "remoteBeep", "OFF")
    n = buzzer_count()
    s.ok("SYST:LOC")
    s.ok("SYST:REM")
    hold_local()
    wait_remote(False)
    path = s.path
    s.close()  # ignored since Local, until DTR goes low
    again = Scpi(path)
    assert again.query("*OPC?") == "1"
    wait_remote()
    again.close()
    wait_remote(False)
    last = Scpi(path)
    try:
        assert last.query("*OPC?") == "1"
        wait_remote()
        assert remote_beeps(n) == []
        last.set_parameter("UI", "remoteBeep", "ON")
    finally:
        last.finish()


# ------------------------------------------------------- Soft Keys in remote


def assert_keys_refused(s: Scpi):
    """Keys 1-3 do nothing, silently: no page change, mode change or UI action, no
    key blip, no popup, no Warning, nothing reaching the Application. A short press of
    Local does nothing either (it blips, as Yes does: it is a key that acts)."""
    before = read_state()
    app_keys = s.query("TEST:KEYS?")
    n = buzzer_count()
    presses([1, 2, 3])
    time.sleep(0.3)
    assert [b for b in beeps_since(n) if b.sound == KEY_SOUND] == []
    press(4)
    time.sleep(0.3)
    after = read_state()
    assert (after.page_index, after.mode, after.dialog) == (
        before.page_index,
        before.mode,
        before.dialog,
    )
    assert after.page_changes == before.page_changes
    assert after.actions == before.actions
    assert after.popup_log == before.popup_log
    assert after.legend_visible and remote_legend(after)
    assert s.query("TEST:KEYS?") == app_keys
    assert s.errors() == []


@pytest.mark.test_app
@pytest.mark.sound
def test_keys_refused(scpi_board):
    """In remote operation, presses every Soft Key on an Application page, a Service
    page and the Warnings page: keys 1 to 3, and a short press of Local, do nothing and
    make no key sound, while the page keeps updating (the Application's counter is
    redrawn, a new Warning gets its row)."""
    s = scpi_board()
    assert wait_remote().page_kind == APP_PAGE
    assert_keys_refused(s)
    s.ok("TEST:COUN 0")
    time.sleep(0.5)
    before = snapshot("remote_counter_0").region(0, 0, 320, 140)
    s.ok("TEST:COUN 12345")
    time.sleep(0.5)  # the Application page's Refresh() every 100 ms
    assert snapshot("remote_counter_12345").region(0, 0, 320, 140) != before
    for title in ["User Interface", "Warnings"]:
        local_operation(s)
        goto_page(title)
        s.ok("SYST:REM")
        wait_remote()
        assert_keys_refused(s)
    rows = read_state().row_count
    s.warn(1, text="live")
    st = wait_state(lambda x: x.row_count == rows + 1, 3, "the new Warning's row")
    assert st.title == "Warnings" and remote_legend(st)
    s.ok("TEST:WARN:CLE 1")


def open_select(s: Scpi) -> None:
    goto_page("User Interface")
    press(4)  # Edit
    assert read_state().mode == SELECT


def open_number_editor(s: Scpi) -> None:
    s.set_parameter(APP, "enabled", "OFF")
    s.set_parameter(APP, "gain", "8.0")
    open_editor("Gain")
    press(1)  # 8.5, not saved
    assert read_state().edit_text == "8.5"


def open_refusal(s: Scpi) -> None:
    s.set_parameter(APP, "enabled", "ON")
    s.set_parameter(APP, "gain", "8.0")
    open_editor("Gain")
    presses([1, 3])  # 8.5, Save: refused
    assert read_state().dialog == MESSAGE


def open_restart(s: Scpi) -> None:
    s.set_parameter(APP, "channels", "2")
    open_editor("Channels")
    presses([1, 3])  # 3, Save
    assert read_state().dialog == RESTART


def open_format_confirm(s: Scpi) -> None:
    st = goto_page("Storage")
    labels = [r.partition("\t")[0] for r in st.rows]
    if "Format SD card" not in labels:
        pytest.skip("no SD card to offer a Format")
    press(4)  # Edit
    presses([2] * labels.index("Format SD card"))
    press(3)  # Format
    assert read_state().dialog == CONFIRM


@pytest.mark.test_app
@pytest.mark.parametrize(
    "opener",
    [open_select, open_number_editor, open_refusal, open_restart, open_format_confirm],
    ids=["select", "editor", "refusal", "restart", "format_confirm"],
)
def test_remote_cancels(scpi_board, opener):
    """In local operation, opens what is below on the LCD, then sends SYST:REM: it is
    cancelled without saving, back to browsing the same page with no dialog.

    | Case | Open on the LCD |
    |---|---|
    | select | a Service page's selection list |
    | editor | Gain's editor, with a change not saved |
    | refusal | the popup refusing a Save |
    | restart | the Restart now / Later popup |
    | format_confirm | the Format SD card confirmation |
    """
    s = scpi_board()
    s.ok("SYST:LOC")
    wait_remote(False)
    opener(s)
    before = read_state()
    title = "Test Application" if before.mode == EDIT else None
    gain = s.parameter(APP, "gain")
    s.ok("SYST:REM")
    st = wait_remote()
    assert (st.mode, st.dialog) == (BROWSE, NO_DIALOG)
    assert st.page_index == before.page_index
    assert st.title == (title or before.title)
    assert s.parameter(APP, "gain") == gain
    assert st.edit_kind == 0
    if opener is open_format_confirm:
        time.sleep(1)
        assert s.query("SYST:GTE:STOR:FORM? SD").split(",")[0] != "RUNNING"


@pytest.mark.test_app
def test_new_session_cancels(scpi_board, uart):
    """Leaves Gain's editor open in local operation, closes the session, then opens a
    new one: the new session's remote operation cancels the editor, back to browsing the
    same page, nothing saved."""
    s = scpi_board()
    local_operation(s)
    open_number_editor(s)
    page = read_state().page_index
    path = s.path
    s.finish()  # local operation: the editor stays open
    uart.wait_for(r"Session released: USB", 2)
    assert read_state().mode == EDIT
    again = Scpi(path)
    try:
        assert again.query("*OPC?") == "1"
        st = wait_remote()
        assert (st.mode, st.dialog, st.page_index) == (BROWSE, NO_DIALOG, page)
        assert st.title == "Test Application"
        assert again.parameter(APP, "gain") == "8.0"
    finally:
        again.finish()


def test_next_held_across_start(scpi_board):
    """Presses Next in local operation and holds it while SYST:REM starts remote
    operation, then releases it: the release does nothing, and the LCD stays on the same
    page."""
    s = scpi_board()
    local_operation(s)
    wait_remote(False)
    hold_keys(1 << 0)  # it may act now
    time.sleep(0.3)
    before = read_state()
    s.ok("SYST:REM")
    wait_remote()
    hold_keys(0)
    time.sleep(0.3)
    assert no_key_acted(read_state(), before)


def test_next_held_across_stop(scpi_board):
    """Presses Next in remote operation, where it is refused, and holds it while
    SYST:LOC starts local operation: releasing it does nothing, and a new press of Next
    then moves one page on."""
    s = scpi_board()
    before = wait_remote()
    hold_keys(1 << 0)
    local_operation(s)
    wait_remote(False)
    hold_keys(0)
    time.sleep(0.3)
    assert no_key_acted(read_state(), before)
    press(4)  # an Application page: the first press may only wake the legend
    press(1)
    assert read_state().page_index == (before.page_index + 1) % before.page_count


def test_local_held_from_before_start(scpi_board, uart):
    """Presses Soft Key 4 in local operation and holds it for 3.5 s after SYST:REM
    starts remote operation: it doesn't count as holding Local (no progress shown, still
    remote); released and held again for 3 s, it ends the session."""
    s = scpi_board()
    local_operation(s)
    wait_remote(False)
    uart.clear()
    hold_keys(1 << 3)
    s.ok("SYST:REM")
    time.sleep(3.5)
    st = read_state()
    assert remote_legend(st) and st.hold_progress == 0
    hold_keys(0)
    assert is_remote(s)
    assert "Session released" not in uart.text
    hold_local()
    uart.wait_for(r"Session released: USB \(Local\)", 2)
    s.close()  # ignored until DTR cycles


def test_local_held_across_stop_and_start(scpi_board, uart):
    """Holds Local for 4 s in remote operation, sending SYST:LOC then SYST:REM after
    1.5 s: the hold doesn't count, as neither part is 3 s long in one spell of remote
    operation; released and held again for 3 s, it ends the session."""
    s = scpi_board()
    wait_remote()
    uart.clear()
    hold_keys(1 << 3)
    time.sleep(1.5)
    s.write("SYST:LOC;:SYST:REM")
    time.sleep(2.5)
    hold_keys(0)
    st = read_state()
    assert remote_legend(st) and "local" not in st.actions
    assert is_remote(s)
    assert "Session released" not in uart.text
    hold_local()
    uart.wait_for(r"Session released: USB \(Local\)", 2)
    s.close()  # ignored until DTR cycles


def test_fatal_restart_hold_in_remote(scpi_board, uart):
    """In remote operation, causes the critical temperature's Fatal Error: holding
    Restart for 3 s still restarts the Instrument."""
    s = scpi_board(env=TEST_ENV, unlock=True)
    wait_remote()
    assert reading(s) < WARNING, "the bench is too warm for this test"
    go_critical(s)
    wait_state(lambda st: st.legend[3] == "Restart", 2.5, "Restart")
    uart.clear()
    hold_sampling(4, 3500, [3600])
    uart.wait_for(r"^GTE reset reason=software", 5)


@pytest.mark.test_app
def test_format_overlay_blocks_local(scpi_board, erasable, uart):
    """In remote operation, starts a Format of the USB stick over SCPI and holds Local
    for 3.4 s: the progress overlay stays and the hold does nothing until the Format
    ends; then the legend is Local again and a hold closes the session. The stick is
    erased."""
    v = erasable(USB, open_lcd(scpi_board, unlock=True))
    v.s.ok("SYST:REM")
    v.start_format()
    wait_state(lambda x: x.dialog == PROGRESS, 3, "the progress overlay")
    uart.clear()
    (held,) = hold_sampling(4, 3400, [3300])
    assert held.dialog == PROGRESS and held.legend == ["", "", "", ""]
    assert held.hold_progress == 0
    assert v.progress()[0] == "RUNNING", "the Format ended during the hold"
    assert is_remote(v.s)
    v.wait_format()
    v.restore_marker()
    st = wait_state(lambda x: x.dialog == NO_DIALOG, 3, "the overlay going")
    assert remote_legend(st)
    assert "Session released" not in uart.text
    hold_local()
    uart.wait_for(r"Session released: USB \(Local\)", 2)
    v.s.close()  # ignored until DTR cycles: the fixture opens a new session


# ---------------------------------------------------------------------- Local


def ignored(usb: Scpi, uart) -> bool:
    """A line on the USB port gets no reply and opens no session."""
    uart.clear()
    usb.write("*OPC?")
    return usb.no_reply(1) and "Session opened" not in uart.text


def cycle_dtr(usb: Scpi, uart) -> None:
    uart.clear()
    usb.port.dtr = False
    time.sleep(0.3)
    usb.port.dtr = True
    uart.wait_for(SESSION_RE, 2)


@needs_network
@pytest.mark.sound
def test_local_usb(net, uart):
    """In remote operation over USB, holds Local for 2 s, then 3 s: 2 s shows progress
    and does nothing; 3 s closes the USB session (logged as INFO "Session released: USB
    (Local)", no Warning, the stop sound); the still-open port is then ignored, even
    after a TCP session comes and goes, until DTR goes low then high."""
    usb = net.usb
    wait_remote()
    states = hold_sampling(4, 2000, [700, 1700, 2300])
    assert 10 <= states[0].hold_progress < states[1].hold_progress <= 70, [
        x.hold_progress for x in states
    ]
    assert states[1].held_key == 4 and states[2].hold_progress == 0
    assert is_remote(usb)
    uart.clear()
    popups = read_state().popup_log
    n = buzzer_count()
    hold_local()
    uart.wait_for(r"\[SCPI\]\s+INFO\s+Session released: USB \(Local\)", 2)
    st = wait_remote(False)
    assert st.popup_log == popups
    assert sounds(remote_beeps(n)) == ["stop"]
    assert ignored(usb, uart)
    tcp = net.tcp()
    assert tcp.query("*OPC?") == "1"
    assert is_remote(tcp)
    tcp.close()
    uart.wait_for("Session released: TCP", 2)
    assert ignored(usb, uart)
    cycle_dtr(usb, uart)
    assert usb.query("*OPC?") == "1"
    assert is_remote(usb)
    assert usb.errors() == []


@needs_network
def test_local_tcp(net_free, uart):
    """Holds Local with a TCP session open: the connection is closed, logged as "Session
    released: TCP (Local)", and a client can connect again at once, starting remote
    operation."""
    tcp = net_free.tcp()
    assert tcp.query("*OPC?") == "1"
    wait_remote()
    uart.clear()
    hold_local()
    assert tcp.closed_by_peer(3)
    uart.wait_for(r"Session released: TCP \(Local\)", 2)
    again = net_free.tcp()
    assert again.query("*OPC?") == "1"
    assert is_remote(again)
    wait_remote()
    assert again.errors() == []


@needs_network
def test_local_ignores_waiting_usb(net_free, uart):
    """Holds Local while USB waits behind a TCP session: the TCP connection closes and
    the waiting USB port is ignored too, even after another TCP client comes and goes,
    until DTR goes low then high."""
    tcp = net_free.tcp()
    assert tcp.query("*OPC?") == "1"
    usb = Scpi(net_free.usb.path)
    try:
        usb.write("*IDN?")
        assert usb.no_reply(0.5)
        hold_local()
        assert tcp.closed_by_peer(3)
        assert ignored(usb, uart)
        again = net_free.tcp()
        assert again.query("*OPC?") == "1"
        again.close()
        uart.wait_for("Session released: TCP", 2)
        assert ignored(usb, uart)
        cycle_dtr(usb, uart)
        assert usb.query("*OPC?") == "1"
        errs = usb.errors()
        assert [e[0] for e in errs] == [REFUSED], errs
    finally:
        usb.close()


@pytest.mark.test_app
@needs_network
def test_local_lets_command_finish(net_free, uart):
    """Holds Local while a TCP command line is running (a 2 s wait, then setting A): the
    running line finishes, the line sent after it is dropped (B unchanged), and the
    session closes."""
    tcp = net_free.tcp()
    tcp.write("TEST:A:VAL 0;:TEST:B:VAL 0")
    assert tcp.query("*OPC?") == "1"
    hold_keys(1 << 3)
    try:
        time.sleep(1.5)  # Local completes 1.5 s into the 2 s wait
        tcp.write("TEST:WAIT 2000;:TEST:A:VAL 5")
        tcp.write("TEST:B:VAL 7")
        time.sleep(2.5)
    finally:
        hold_keys(0)
    assert tcp.closed_by_peer(3)
    uart.wait_for(r"Session released: TCP \(Local\)", 2)
    again = net_free.tcp()
    assert again.query("TEST:A:VAL?;:TEST:B:VAL?") == "5;0"
    assert again.errors() == []
