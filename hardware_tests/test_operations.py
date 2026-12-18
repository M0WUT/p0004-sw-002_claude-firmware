"""Pending Operations, *OPC and long Application operations (issue #72).

A set command that starts long work (the test Application's TEST:OPERation:STARt, a
Format) returns at once, and the work is a Pending Operation until its owner ends it.
*OPC?, *OPC and *WAI wait for the set of them to be empty; ABORt, *RST, the LCD's Abort
key and the web page's Abort button tear down every one that can be cancelled.

The test operation's teardown writes "Test operation torn down" on the debug UART,
polled.
"""

import re
import time

import pytest

from gte_fixtures import SESSION_RE, Scpi
from net_common import needs_network, start_net
from lcd import (
    NO_DIALOG,
    PROGRESS,
    hold_local,
    hold_sampling,
    open_lcd,
    read_state,
    wait_state,
)
from storage_common import USB, erasable, storage

__all__ = ["erasable", "storage"]

pytestmark = [pytest.mark.hardware, pytest.mark.scpi1, pytest.mark.test_app]


def op_state(s: Scpi) -> tuple[str, int]:
    """TEST:OPERation? as (state, percent)."""
    reply = s.query("TEST:OPER?")
    m = re.fullmatch(r"(IDLE|RUNNING|OK|ABORTED),(\d+)", reply)
    assert m, f"TEST:OPER? reply malformed: {reply!r}"
    return m.group(1), int(m.group(2))


def test_opc_query_waits(scpi):
    """Starts a 5 s test operation with *OPC? on the same line: the set returns at once,
    and *OPC? answers 1 only when the operation has finished, about 5 s later; the
    operation then reads OK,100."""
    assert op_state(scpi) == ("IDLE", 0)
    start = time.monotonic()
    assert scpi.query("TEST:OPER:STAR 5;*OPC?", timeout=10) == "1"
    took = time.monotonic() - start
    assert 4.8 <= took <= 6.5, f"*OPC? answered after {took:.1f} s"
    assert op_state(scpi) == ("OK", 100)


def test_opc_sets_esr_when_done(scpi):
    """Sends a 4 s test operation and *OPC, then polls *ESR?, *STB? and SYST:ERR?:
    each answers at once, with no error, and ESR bit 0 reads 1 only once the 4 s are
    up."""
    scpi.ok("*ESE 1")
    scpi.write("TEST:OPER:STAR 4;*OPC")
    start = time.monotonic()
    done_at = None
    clear_reads = 0
    while time.monotonic() - start < 8 and done_at is None:
        t = time.monotonic()
        esr = int(scpi.query("*ESR?", timeout=0.5))
        scpi.query("*STB?", timeout=0.5)
        assert scpi.query("SYST:ERR?", timeout=0.5) == '0,"No error"'
        assert time.monotonic() - t < 1.5
        if esr & 1:
            done_at = time.monotonic() - start
        else:
            clear_reads += 1
        time.sleep(0.3)
    assert done_at is not None, "ESR bit 0 never set"
    assert clear_reads >= 8, "ESR bit 0 was set too soon"
    assert 3.8 <= done_at <= 5.5, f"ESR bit 0 set after {done_at:.1f} s"
    assert op_state(scpi) == ("OK", 100)


def test_wai_holds_later_commands(scpi):
    """Starts a 3 s test operation, then sends *WAI and, on separate lines, a query
    and a set: nothing answers for about 3 s, then the query reads the operation as
    OK,100 and the set has run after it."""
    scpi.write("TEST:OPER:STAR 3;*WAI")
    start = time.monotonic()
    scpi.write("TEST:OPER?")
    scpi.write("TEST:A:VAL 7")
    reply = scpi.read_line(timeout=6)
    took = time.monotonic() - start
    assert reply == "OK,100"
    assert 2.8 <= took <= 4.5, f"answered after {took:.1f} s"
    assert scpi.query("TEST:A:VAL?") == "7"


TORN_DOWN = r"Test operation torn down"


@pytest.mark.parametrize("command", ["ABOR", "*RST"])
def test_cancel_tears_down(scpi, uart, command):
    """Starts a 60 s test operation, then sends ABORt or *RST and *OPC?: the
    teardown's UART line appears, *OPC? answers 1 at once, the operation reads ABORTED
    and stays where it stopped, and no error is queued.

    | Case | Command |
    |---|---|
    | ABOR | ABORt |
    | *RST | *RST, which also stops Application Logging and calls the reset hook |
    """
    scpi.ok("TEST:OPER:STAR 60")
    assert op_state(scpi)[0] == "RUNNING"
    uart.clear()
    assert scpi.query(f"{command};*OPC?", timeout=3) == "1"
    uart.wait_for(TORN_DOWN, 2)
    state, percent = op_state(scpi)
    assert state == "ABORTED"
    time.sleep(1.5)
    assert op_state(scpi) == ("ABORTED", percent)
    assert scpi.errors() == []


def test_fatal_tears_down_first(scpi, uart):
    """Starts a 60 s test operation, then raises the test Application's Fatal Error
    1450: the teardown's UART line comes before the Fatal Error's own line."""
    scpi.ok("TEST:OPER:STAR 60")
    scpi.check_queue_at_end = False
    uart.clear()
    scpi.write("TEST:FAT")
    fatal = r"\[APPLICATION_TEST\]\s*\tERROR\t1450\tTest fatal error: boom"
    uart.wait_for(fatal, 5)
    text = uart.text
    torn = text.find("Test operation torn down")
    assert torn >= 0, "the teardown's line never appeared"
    m = re.search(fatal, text)
    assert m and torn < m.start(), "the teardown came after FATAL"


def test_null_teardown_is_fatal(scpi, uart):
    """Begins a Pending Operation with no teardown from the test Application: Fatal
    Error 108, "Pending Operation begun with no teardown", raised as
    APPLICATION_TEST."""
    scpi.check_queue_at_end = False
    uart.clear()
    scpi.write("TEST:OPER:NULL")
    uart.wait_for(
        r"\[APPLICATION_TEST\]\s*\tERROR\t108\t"
        r"Pending Operation begun with no teardown: No teardown",
        5,
    )


@pytest.mark.parametrize("how", ["disconnect", "local"])
def test_session_end_leaves_work(scpi, uart, how):
    """Sends a 15 s test operation and *OPC?, then ends the session as below: no
    reply comes, the operation runs on, and a new session's *OPC? answers 1 only when
    it finishes.

    Local is held while the progress overlay is up, so this is also the check that
    Local still works in remote operation while an operation runs.

    | Case | How the session ends |
    |---|---|
    | disconnect | The USB serial port is closed (DTR low) |
    | local | Local held for 3 s over the progress overlay, then the port closed |
    """
    scpi.write("TEST:OPER:STAR 15;*OPC?")
    start = time.monotonic()
    assert scpi.no_reply(1)
    uart.clear()
    if how == "local":
        hold_local()
        uart.wait_for(r"Session released: USB \(Local\)", 2)
        scpi.close()
    else:
        scpi.close()
        uart.wait_for(r"Session released: USB", 2)
    uart.clear()
    s = Scpi(scpi.path)
    try:
        uart.wait_for(SESSION_RE, 2)
        assert op_state(s)[0] == "RUNNING"
        assert s.query("*OPC?", timeout=20) == "1"
        took = time.monotonic() - start
        assert 14.5 <= took <= 17, f"*OPC? answered {took:.1f} s after the start"
        assert op_state(s) == ("OK", 100)
        assert s.errors() == []
    finally:
        s.close()


def test_format_waits_and_cannot_abort(scpi_board, erasable):
    """Formats the USB stick with ABORt on the same line, then sends *OPC?: the Format
    keeps running, its progress overlay shows no Abort key, and *OPC? answers 1 only
    once the Format has ended well. The stick is erased."""
    v = erasable(USB, open_lcd(scpi_board, unlock=True))
    v.s.ok('SYST:GTE:STOR:FORM USB,"ERASE";ABOR')
    st = wait_state(lambda x: x.dialog == PROGRESS, 3, "the progress overlay")
    assert st.legend[2] == "", f"Soft Key 3 is {st.legend[2]!r} during a Format"
    assert v.progress()[0] == "RUNNING"
    assert v.s.query("*OPC?", timeout=120) == "1"
    assert v.progress() == ("OK", 100)
    v.restore_marker()


@pytest.mark.parametrize("mode", ["local", "remote"])
def test_lcd_abort(scpi_board, uart, mode):
    """Starts a 60 s test operation and holds Abort (Soft Key 3) for 3 s: the overlay
    showed "Test operation", Abort and, in remote operation, Local; the teardown runs,
    INFO "... aborted from front panel" is logged, and the overlay goes.

    | Case | Operation |
    |---|---|
    | local | Local operation (the test starts with SYSTem:LOCal) |
    | remote | Remote operation; Local still closes the session afterwards |
    """
    s = open_lcd(scpi_board)
    if mode == "remote":
        s.ok("SYST:REM")
    s.ok("TEST:OPER:STAR 60")
    st = wait_state(lambda x: x.dialog == PROGRESS, 3, "the progress overlay")
    assert st.dialog_text == "Test operation"
    assert (st.legend[2], st.legend_hold[2]) == ("Abort", "hold 3 s")
    assert st.legend[3] == ("Local" if mode == "remote" else "")
    uart.clear()
    hold_sampling(3, 3400, [3500])
    uart.wait_for(TORN_DOWN, 2)
    uart.wait_for(r"\[UI\].*INFO.*Test operation aborted from front panel", 2)
    wait_state(lambda x: x.dialog == NO_DIALOG, 3, "the overlay going")
    assert op_state(s)[0] == "ABORTED"
    assert s.errors() == []
    if mode == "remote":
        hold_local()
        uart.wait_for(r"Session released: USB \(Local\)", 2)
        s.close()


def test_three_minute_operation(scpi, uart):
    """Starts a 180 s test operation with *OPC? on the same line, reading the LCD every
    20 s: *OPC? answers 1 after about 3 minutes with no watchdog miss, and meanwhile the
    progress overlay shows "Test operation" with a percentage that rises with time."""
    start = time.monotonic()
    scpi.write("TEST:OPER:STAR 180;*OPC?")
    seen = []
    while time.monotonic() - start < 150:
        time.sleep(20)
        st = read_state()
        elapsed = time.monotonic() - start
        assert st.dialog == PROGRESS and st.dialog_text == "Test operation"
        assert abs(st.dialog_percent - elapsed * 100 / 180) <= 3, (st, elapsed)
        seen.append(st.dialog_percent)
    assert seen == sorted(seen) and seen[-1] > seen[0]
    reply = scpi.read_line(timeout=20)
    took = time.monotonic() - start
    assert reply == "1"
    assert 179 <= took <= 182, f"*OPC? answered after {took:.1f} s"
    wait_state(lambda x: x.dialog == NO_DIALOG, 3, "the overlay going")


@needs_network
def test_tcp_close_leaves_work(scpi_board, uart):
    """Over TCP, sends a 10 s test operation and *OPC?, then closes the connection: the
    session is released, the operation runs on, and a new connection's *OPC? answers 1
    only when it finishes."""
    net = start_net(scpi_board, uart)
    net.free_session()
    tcp = net.tcp()
    tcp.write("TEST:OPER:STAR 10;*OPC?")
    start = time.monotonic()
    assert tcp.no_reply(1)
    uart.clear()
    tcp.close()
    uart.wait_for(r"Session released: TCP", 3)
    again = net.tcp()
    assert op_state(again)[0] == "RUNNING"
    assert again.query("*OPC?", timeout=15) == "1"
    took = time.monotonic() - start
    assert 9.5 <= took <= 12, f"*OPC? answered {took:.1f} s after the start"
    assert again.errors() == []
    again.close()
