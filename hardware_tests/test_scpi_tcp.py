"""SCPI over TCP 5025 (issue #46): the same parser, error queue and commands as USB."""

import socket
import time

import pytest
import pyvisa

from gte_fixtures import ScpiError
from net_common import (
    SCPI_PORT,
    Net,
    TcpScpi,
    needs_network,
    start_net,
    wait_address,
)

pytestmark = [pytest.mark.hardware, pytest.mark.scpi1, needs_network]


@pytest.fixture
def net(scpi_board, uart) -> Net:
    """The test Application with an address and no SCPI session open."""
    n = start_net(scpi_board, uart)
    n.idn = n.usb.query("*IDN?")
    n.free_session()
    return n


@pytest.fixture
def tcp(net):
    c = net.tcp()
    c.write("*CLS")
    yield c
    c.close()


def test_tcp_idn(net, tcp):
    """Sends *IDN? over TCP port 5025: the answer is the same as over USB.

    SCPI over TCP is from issue #46."""
    assert tcp.query("*IDN?") == net.idn


def test_tcp_line_reader(tcp):
    """Sends commands over TCP ending in LF and CRLF, empty lines, several lines in one
    segment and one line split across two segments 0.5 s apart: every command runs, and
    every reply ends with exactly one LF."""
    tcp.write("*OPC?", end="\r\n")
    assert tcp.read_line() == "1"
    tcp.write("\n\r\n*OPC?")
    assert tcp.read_line() == "1"
    tcp.write("SYST:VERS?\n*OPC?\nSYST:ERR:COUN?")
    assert [tcp.read_line() for _ in range(3)] == ["1999.0", "1", "0"]
    tcp.write("SYST:V", end="")
    time.sleep(0.5)
    tcp.write("ERS?")
    assert tcp.read_line() == "1999.0"
    assert tcp.no_reply(0.3)


def test_tcp_overlong_line(tcp):
    """Sends a line over TCP longer than the input buffer: it gives -363 and none of it
    runs."""
    tcp.write("*ESE 1;" + " " * 300 + "*ESE 2")
    tcp.expect_error(-363)
    assert tcp.query("*ESE?") == "0"


def test_tcp_long_reply(tcp):
    """Asks over TCP for a reply longer than the W5500's 2 KiB socket buffer, first
    reading it at once, then sending the request ten times and reading the replies 3 s
    later: every reply arrives whole."""
    tcp.ok('DIAG:UNL "GTE-ENGINEERING"')
    line = ";".join([":DIAG:COMM:CAT?"] * 4)
    whole = tcp.query(line)
    assert len(whole) > 2048 and whole.endswith('"')
    for _ in range(10):  # more than the PC's window is slow to take
        tcp.write(line)
    time.sleep(3)
    for _ in range(10):
        assert tcp.read_line(5) == whole


def test_tcp_soak(tcp):
    """Sends 2,000 queries back to back over TCP: every answer is right, and they take
    under 60 s."""
    start = time.time()
    for i in range(2000):
        assert tcp.query(f"*ESE {i % 256};*ESE?") == str(i % 256)
    assert time.time() - start < 60


def test_tcp_half_close(net):
    """Sends two queries over TCP and then shuts its sending side, as nc -N does: both
    replies still arrive, and then the board closes the connection."""
    c = net.tcp()
    c.write("*OPC?\nSYST:VERS?")
    c.sock.shutdown(socket.SHUT_WR)
    assert [c.read_line(), c.read_line()] == ["1", "1999.0"]
    assert c.closed_by_peer()


@pytest.mark.test_app
def test_tcp_reconnect(net):
    """Opens 1,000 TCP connections, each straight after the last closes, sending *OPC?
    on each: none is refused, every one answers, the board doesn't miss a watchdog
    check-in, and no errors are left in the queue.

    Issue #85: a client's FIN and its next connection could both arrive between the
    board's looks at its two SCPI sockets, so the new one was refused while the old
    session waited to be released. It hit one connection in a few hundred, so 50 rarely
    did. The 1,000 take about 14 s, which also covers the second fault found there:
    logging each session spun on the UART at SCPI's priority, and after about 2 s of
    reconnects the watchdog reset the board. (The uart fixture fails a watchdog miss.)
    """
    for i in range(1000):
        c = TcpScpi(net.ip)
        try:
            reply = c.query("*OPC?")
        except ScpiError as e:
            pytest.fail(f"connection {i}: {e}")
        finally:
            c.close()
        assert reply == "1", f"connection {i}"
    c = TcpScpi(net.ip)
    assert c.errors() == []
    c.close()


@pytest.mark.test_app
def test_tcp_reconnect_quiet_log(scpi_board, uart):
    """Sets SCPI's log level to WARNING, so nothing is logged per session, then opens
    200 TCP connections, each straight after the last closes, sending *OPC? on each:
    none is refused and every one answers.

    Issue #86: a closed session's socket listened again only on the next Tick, and the
    W5500 has no backlog, so a client that used and closed the other socket within that
    time was refused. At INFO, logging the release hid it. A client that connects and
    closes without sending anything can still be refused: the W5500 takes and closes
    those connections by itself, faster than SCPI looks at its sockets.
    """
    net = start_net(scpi_board, uart)
    net.free_session()
    c = TcpScpi(net.ip)
    c.ok('SYST:GTE:PAR "SCPI","logLevel",WARNING')
    c.close()
    for i in range(200):
        try:
            c = TcpScpi(net.ip)
        except ConnectionRefusedError:
            pytest.fail(f"connection {i} refused")
        try:
            reply = c.query("*OPC?")
        except ScpiError as e:
            pytest.fail(f"connection {i}: {e}")
        finally:
            c.close()
        assert reply == "1", f"connection {i}"


def test_pyvisa_socket(net):
    """Opens the board's SCPI port with PyVISA as a TCPIP SOCKET resource and sends
    *IDN?: the answer is the same as over USB."""
    rm = pyvisa.ResourceManager("@py")
    inst = rm.open_resource(
        f"TCPIP::{net.ip}::{SCPI_PORT}::SOCKET",
        read_termination="\n",
        write_termination="\n",
    )
    try:
        assert inst.query("*IDN?") == net.idn  # type: ignore
    finally:
        inst.close()
        rm.close()


def test_tcp_reboot(net, tcp, uart):
    """Sends SYST:REB over TCP: the board closes the connection, restarts (reset reason
    "software") with the same address, and answers over TCP again."""
    uart.clear()
    tcp.write("SYST:REB")
    assert tcp.closed_by_peer(3)
    uart.wait_for(r"GTE reset reason=software", 10)
    uart.trim_before_last(r"^GTE boot")
    assert wait_address(uart, 20) == net.ip
    again = net.tcp()
    assert again.query("*OPC?") == "1"
    again.close()
