"""The SCPI session on USB CDC (issue #15): it belongs to the port while DTR is high.
With TCP 5025 (#46) there is still one session in total, whoever connects first."""

import re
import time

import pytest

from conftest import DIAG_KEY, SESSION_RE, Scpi
from net_common import Net, TcpScpi, host, needs_network, start_net, wait_address

pytestmark = [pytest.mark.hardware, pytest.mark.scpi1]


def test_needs_dtr(scpi, uart):
    """With DTR low a set isn't applied and a query gets no reply; raising DTR opens
    the session."""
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
    """Closing the port (DTR drops) releases the session; reopening works without a
    reset, and the error queue is kept."""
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
    """A TCP client is closed unanswered, with one Warning, while USB has it."""
    net.usb.ok("*ESE 7")
    assert closed_unanswered(net.ip)
    refused_once(net.usb, f"TCP {host().ip}", "USB")
    assert net.usb.query("*ESE?") == "7"


@needs_network
def test_usb_refused_while_tcp_open(net_free):
    """USB gets no reply and nothing runs, with one Warning, while TCP has it."""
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
    """A second TCP client is refused while the first has the session."""
    tcp = net_free.tcp()
    assert tcp.query("*OPC?") == "1"
    assert closed_unanswered(net_free.ip)
    refused_once(tcp)
    assert tcp.query("*OPC?") == "1"
    tcp.close()


@needs_network
def test_refused_attempts_dont_overflow(net):
    """20 refusals are one active Warning (more than 8 active is a Fatal Error)."""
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
    """A TCP client closing (FIN or RST) frees the session for USB, with no Warning."""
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
    """Closing the CDC port frees the session for TCP, with no Warning."""
    tcp = net_free.tcp()
    assert tcp.query("*OPC?") == "1"
    assert tcp.errors() == []
    tcp.close()


@needs_network
def test_link_down_release(net, uart):
    """The link dropping frees a TCP session."""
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
    """A session is never released for being idle (#68): an idle USB session, then an
    idle TCP session, each still answers after 70 s with nothing sent. There is no
    idle time to set, and the boot log no longer mentions one."""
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
    """USB, turned away, is answered once TCP closes, without reopening the port."""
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
    """Half a line from a closed session is dropped; the error queue is kept, and DIAG
    stays unlocked until a restart."""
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
    """A USB command begun while TCP has the session, and finished after TCP closes, is
    dropped whole; the next whole line takes the session."""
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
