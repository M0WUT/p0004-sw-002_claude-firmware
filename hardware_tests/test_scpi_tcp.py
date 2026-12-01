"""SCPI over TCP 5025 (issue #46): the same parser, error queue and commands as USB."""

import socket
import time

import pytest
import pyvisa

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
    """*IDN? over TCP is the same as over USB."""
    assert tcp.query("*IDN?") == net.idn


def test_tcp_line_reader(tcp):
    """LF and CRLF, empty lines, several lines in one segment, and a line split across
    segments; every reply ends with exactly one LF."""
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
    """An overlong line gives -363 and none of it runs."""
    tcp.write("*ESE 1;" + " " * 300 + "*ESE 2")
    tcp.expect_error(-363)
    assert tcp.query("*ESE?") == "0"


def test_tcp_long_reply(tcp):
    """Over the W5500's 2 KiB socket buffer, read quickly and then slowly."""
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
    """2,000 back-to-back queries, all correct."""
    start = time.time()
    for i in range(2000):
        assert tcp.query(f"*ESE {i % 256};*ESE?") == str(i % 256)
    assert time.time() - start < 60


def test_tcp_half_close(net):
    """A client that sends and shuts its side (nc -N) still gets its replies."""
    c = net.tcp()
    c.write("*OPC?\nSYST:VERS?")
    c.sock.shutdown(socket.SHUT_WR)
    assert [c.read_line(), c.read_line()] == ["1", "1999.0"]
    assert c.closed_by_peer()


def test_tcp_reconnect(net):
    """50 connections, each straight after the last closes: no socket leaks, and none
    refused."""
    for _ in range(50):
        c = TcpScpi(net.ip)
        assert c.query("*OPC?") == "1"
        c.close()
    c = TcpScpi(net.ip)
    assert c.errors() == []
    c.close()


def test_pyvisa_socket(net):
    """PyVISA opens the port as a TCPIP SOCKET resource."""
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
    """SYST:REB over TCP: the connection closes, and TCP works after the restart."""
    uart.clear()
    tcp.write("SYST:REB")
    assert tcp.closed_by_peer(3)
    uart.wait_for(r"GTE reset reason=software", 10)
    uart.trim_before_last(r"^GTE boot")
    assert wait_address(uart, 20) == net.ip
    again = net.tcp()
    assert again.query("*OPC?") == "1"
    again.close()
