"""The SCPI session on USB CDC (issue #15): it belongs to the port while DTR is high.
With TCP 5025 (#46) there is still one session in total, whoever connects first."""

import re
import time

import pytest

from gte_fixtures import DIAG_KEY, SESSION_RE, Scpi
from net_common import Net, TcpScpi, host, needs_network, start_net, wait_address

pytestmark = [pytest.mark.hardware, pytest.mark.scpi1]


@pytest.mark.test_app
def test_needs_dtr(scpi, uart):
    """Opens the USB serial port with DTR low and sends a set and a query: the set isn't
    applied and the query gets no reply. Raising DTR then opens the session, and SCPI
    answers.

    The SCPI session is from issue #15."""
    path = scpi.path
    scpi.close()
    uart.wait_for(r"\[SCPI\].*Session released: USB", 2)
    s = Scpi(path, dtr=False)
    try:
        s.write("TEST:A:VAL 9")
        s.write("*IDN?")
        assert s.no_reply(1.0)
        uart.clear()
        s.port.dtr = True
        uart.wait_for(SESSION_RE, 2)
        assert s.query("TEST:A:VAL?") == "0"
        assert s.errors() == []
    finally:
        s.close()


def test_release_and_reopen(scpi, uart):
    """Causes an error, then closes the USB serial port (DTR drops) and opens it again:
    the session is released and opens again without a reset, and the error is still in
    the queue."""
    path = scpi.path
    scpi.write("BOGUS")
    assert scpi.query("SYST:ERR:COUN?") == "1"
    scpi.close()
    uart.wait_for(r"\[SCPI\].*Session released: USB", 2)
    uart.clear()
    s = Scpi(path)
    try:
        uart.wait_for(SESSION_RE, 2)
        assert s.query("*OPC?") == "1"
        assert s.errors() == [(-113, "Undefined header")]
    finally:
        s.close()


# ------------------------------------------------- one session, USB and TCP (#46)

REFUSED = 1104  # "SCPI session refused"


@pytest.fixture
def net(scpi_board, uart) -> Net:
    """The test Application with an address, DIAG unlocked, and USB SCPI open."""
    return start_net(scpi_board, uart)


@pytest.fixture
def net_free(net) -> Net:
    """The same with no session open."""
    net.free_session()
    return net


def refused_once(s: Scpi, *text: str):
    """The queue holds one refusal, saying who was refused and who holds it."""
    errs = s.errors()
    assert [e[0] for e in errs] == [REFUSED], errs
    for t in text:
        assert t in errs[0][1]


def closed_unanswered(ip: str) -> bool:
    c = TcpScpi(ip)
    try:
        c.write("*IDN?")
        return c.closed_by_peer()
    except ConnectionError:  # closed before the write
        return True
    finally:
        c.close()


def usb_session(net: Net, uart) -> Scpi:
    uart.clear()
    s = Scpi(net.usb.path)
    uart.wait_for(SESSION_RE, 2)
    return s


@needs_network
def test_tcp_refused_while_usb_open(net):
    """While USB holds the SCPI session, connects over TCP and sends *IDN?: the TCP
    connection is closed unanswered, USB gets one Warning (1104) naming the refused TCP
    client and USB as the holder, and USB's settings are unchanged.

    There is one SCPI session in all, USB or TCP (#46)."""
    net.usb.ok("*ESE 7")
    assert closed_unanswered(net.ip)
    refused_once(net.usb, f"TCP {host().ip}", "USB")
    assert net.usb.query("*ESE?") == "7"


@needs_network
def test_usb_refused_while_tcp_open(net_free):
    """While a TCP client holds the SCPI session, sends a set and a query over USB: USB
    gets no reply and the set isn't applied, and the TCP client gets one Warning (1104)
    naming USB as refused."""
    tcp = net_free.tcp()
    assert tcp.query("*ESE 7;*ESE?") == "7"
    usb = Scpi(net_free.usb.path)
    try:
        usb.write("*ESE 99")
        usb.write("*IDN?")
        assert usb.no_reply(1)
        refused_once(tcp, "USB", f"TCP {host().ip}")
        assert tcp.query("*ESE?") == "7"
    finally:
        usb.close()
        tcp.close()


@needs_network
def test_second_tcp_client_refused(net_free):
    """While one TCP client holds the SCPI session, a second connects: the second is
    closed unanswered, the first gets one Warning (1104), and the first still answers.
    """
    tcp = net_free.tcp()
    assert tcp.query("*OPC?") == "1"
    assert closed_unanswered(net_free.ip)
    refused_once(tcp)
    assert tcp.query("*OPC?") == "1"
    tcp.close()


@needs_network
def test_refused_attempts_dont_overflow(net):
    """While USB holds the SCPI session, 20 TCP clients connect one after another: each
    is refused, the refusal stays one active Warning (updated 19 times, so the limit of
    8 active Warnings is never reached), and there is no Fatal Error."""
    for _ in range(20):
        assert closed_unanswered(net.ip)
        time.sleep(0.2)
    errs = net.usb.errors()
    assert set(e[0] for e in errs) <= {REFUSED, -350}
    updated = net.uart.lines_matching(r"Warning updated \(already active\)")
    assert len(updated) == 19
    assert net.usb.query("*OPC?") == "1"
    # A Fatal Error repeats "FATAL <log line>"; "Fatal" also appears in a
    # Config Parameter's label ("Beep on Fatal Error")
    assert net.uart.lines_matching(r"^FATAL ") == []
    assert "More than 8 Warnings active" not in net.uart.text


@needs_network
@pytest.mark.parametrize("how", ["close", "reset"])
def test_tcp_release(net_free, uart, how):
    """A TCP client holding the SCPI session closes its connection as below: the session
    is released and USB can then open it, with no Warning.

    | Case | How the TCP client closes |
    |---|---|
    | close | normally (FIN) |
    | reset | abruptly (RST) |
    """
    tcp = net_free.tcp()
    assert tcp.query("*OPC?") == "1"
    tcp.close() if how == "close" else tcp.reset()
    uart.wait_for("Session released: TCP", 2)
    usb = usb_session(net_free, uart)
    assert usb.query("*OPC?") == "1"
    assert usb.errors() == []
    usb.close()


@needs_network
def test_dtr_release(net_free):
    """With USB's session freed by closing the USB serial port, a TCP client connects:
    it gets the session, with no Warning."""
    tcp = net_free.tcp()
    assert tcp.query("*OPC?") == "1"
    assert tcp.errors() == []
    tcp.close()


@needs_network
def test_link_down_release(net, uart):
    """A TCP client holding the SCPI session takes the Ethernet link down
    (DIAG:NETW:LINK 0): the session is released, and USB can then open it with no
    Warning."""
    net.free_session()
    tcp = net.tcp()
    tcp.write(f'DIAG:UNL "{DIAG_KEY}"')
    tcp.write("DIAG:NETW:LINK 0")
    uart.wait_for("Link down", 5)
    uart.wait_for("Session released: TCP", 2)
    usb = usb_session(net, uart)
    assert usb.query("*OPC?") == "1"
    assert usb.errors() == []
    usb.close()
    tcp.reset()


IDLE_S = 70


@needs_network
def test_idle_session_kept(net, uart):
    """Leaves a USB session, then a TCP session, idle for 70 s each: each still answers
    afterwards, the TCP connection isn't closed, there is no idle time to set
    (DIAG:SCPI:IDLE gives -113), and the boot log doesn't mention one.

    Sessions are never released for being idle since #68."""
    # The boot log is in the capture (the SCPI Service logs this at every boot), so
    # the missing line means something.
    assert re.search(r"\d+ SCPI commands, \d+ keywords", uart.text), uart.text[-2000:]
    assert "Idle sessions are released" not in uart.text
    net.usb.write("DIAG:SCPI:IDLE 3")
    net.usb.expect_error(-113)
    uart.clear()
    time.sleep(IDLE_S)
    assert net.usb.query("*OPC?") == "1"
    net.free_session()
    tcp = net.tcp()
    assert tcp.query("*OPC?") == "1"
    assert not tcp.closed_by_peer(IDLE_S)
    assert tcp.query("*OPC?") == "1"
    assert tcp.errors() == []
    assert "Session released: TCP" not in uart.text


@needs_network
def test_waiting_usb_claims_after_release(net_free, uart):
    """Sends *IDN? over USB while a TCP client holds the SCPI session, gets no reply,
    then the TCP client closes: USB is answered without reopening its port, with one
    Warning (1104) for the refusal."""
    tcp = net_free.tcp()
    assert tcp.query("*OPC?") == "1"
    usb = Scpi(net_free.usb.path)
    usb.write("*IDN?")
    assert usb.no_reply(0.5)
    tcp.close()
    uart.wait_for("Session released: TCP", 2)
    assert usb.query("*OPC?") == "1"
    refused_once(usb)
    usb.close()


@needs_network
def test_state_across_sessions(net, uart):
    """Causes an error and sends half a command over USB, then hands the SCPI session to
    TCP: the half command is dropped, the error queue is kept, and DIAG stays unlocked,
    until a restart (SYST:REB) locks it again."""
    net.usb.write("BOGUS")
    net.usb.write("*ESE 1", end="")
    time.sleep(0.2)
    net.free_session()
    tcp = net.tcp()
    assert tcp.query("*OPC?") == "1"
    assert tcp.errors() == [(-113, "Undefined header")]
    tcp.ok("DIAG:WARN:CLE")
    uart.clear()
    tcp.write("SYST:REB")
    assert tcp.closed_by_peer(3)
    uart.wait_for(r"GTE reset reason=software", 10)
    wait_address(uart, 20)
    again = net.tcp()
    again.write("DIAG:WARN:CLE")
    again.expect_error(-203)
    again.close()


@needs_network
def test_split_usb_line_never_runs_in_part(net_free, uart):
    """Starts a USB command while TCP holds the SCPI session and finishes it after TCP
    closes: the whole line is dropped, none of it runs, and the next whole line opens
    the session, with one Warning (1104)."""
    tcp = net_free.tcp()
    assert tcp.query("*OPC?") == "1"
    usb = Scpi(net_free.usb.path)
    usb.write("SYST:VERS?;:*ESE 1", end="")
    time.sleep(0.3)
    tcp.close()
    uart.wait_for("Session released: TCP", 2)
    uart.clear()
    usb.write("2;*IDN?")
    assert usb.no_reply(0.5)
    assert "Session opened" not in uart.text
    assert usb.query("*ESE?") == "0"
    refused_once(usb)
    usb.close()
