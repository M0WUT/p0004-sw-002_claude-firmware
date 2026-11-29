"""The bench network (issue #46): an isolated USB Ethernet link to the GTE, with this
PC as its DHCP server (the usb-dhcp systemd service, dnsmasq). Nothing here needs sudo:
leases are read from that service's journal."""

import re
import socket
import subprocess
import time
from dataclasses import dataclass, field

import pytest

from conftest import ENUM_TIMEOUT, Scpi, ScpiError, UartCapture

HOST_IP = "10.42.0.1"
NETMASK = "255.255.255.0"
DHCP_UNIT = "usb-dhcp"
NM_PROFILE = "usb-dhcp-server"  # NetworkManager's profile for the host side
DNS_NAME = "ntp.gte.test"  # answered by the bench DNS, if it has one
SCPI_PORT = 5025
LEASE_TIMEOUT = 15
ADDRESS_RE = (
    r"\[NETWORK\].*Address (?P<ip>\S+) mask (?P<mask>\S+) gateway (?P<gw>\S+) "
    r"DNS (?P<dns>\S+) \((?P<how>DHCP|static)\)"
)


def host_has_address() -> bool:
    out = subprocess.run(["ip", "-4", "-br", "addr"], capture_output=True, text=True)
    return f" {HOST_IP}/" in out.stdout


needs_network = pytest.mark.skipif(
    not host_has_address(), reason=f"this PC has no {HOST_IP} (bench network down)"
)


def dhcp_options() -> str:
    """The DHCP server's command line."""
    return subprocess.run(
        ["systemctl", "show", DHCP_UNIT, "-p", "ExecStart"],
        capture_output=True,
        text=True,
    ).stdout


def bench_dns() -> str:
    """The DNS server the bench offers, "0.0.0.0" if none."""
    m = re.search(r"--dhcp-option=6,(\S+)", dhcp_options())
    return m.group(1) if m else "0.0.0.0"


def journal(since: float) -> list[str]:
    out = subprocess.run(
        ["journalctl", "-u", DHCP_UNIT, "--since", f"@{since:.3f}", "-o", "cat"],
        capture_output=True,
        text=True,
    )
    return out.stdout.splitlines()


def dhcp_events(since: float, mac: str) -> list[tuple[str, str, str]]:
    """(message, address, rest) the server logged for this MAC, e.g.
    ("DHCPACK", "10.42.0.17", "gte-012345")."""
    events = []
    for line in journal(since):
        m = re.search(
            rf"(DHCP[A-Z]+)\([^)]*\) (?:([\d.]+) )?{mac}(?: (.*))?$", line, re.I
        )
        if m:
            events.append((m.group(1), m.group(2) or "", m.group(3) or ""))
    return events


def wait_for(what: str, condition, timeout: float, interval: float = 0.2):
    end = time.time() + timeout
    while time.time() < end:
        result = condition()
        if result:
            return result
        time.sleep(interval)
    pytest.fail(f"{what}: not within {timeout} s")


def pings(ip: str, count: int = 1, timeout: int = 1) -> int:
    """How many of `count` pings were answered."""
    out = subprocess.run(
        ["ping", "-n", "-c", str(count), "-i", "0.02", "-W", str(timeout), ip],
        capture_output=True,
        text=True,
    ).stdout
    m = re.search(r"(\d+) received", out)
    return int(m.group(1)) if m else 0


class TcpScpi(Scpi):
    """SCPI on TCP 5025, with the same methods as the CDC port's Scpi."""

    def __init__(self, ip: str, timeout: float = 2):
        self.sock = socket.create_connection((ip, SCPI_PORT), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._buffer = b""

    def write(self, line: str, end: str = "\n"):
        self.sock.sendall((line + end).encode())

    def read_line(self, timeout: float = 2) -> str:
        end = time.time() + timeout
        while b"\n" not in self._buffer:
            self.sock.settimeout(max(0.01, end - time.time()))
            try:
                data = self.sock.recv(4096)
            except TimeoutError:
                data = b""
            if not data:
                raise ScpiError(f"no complete reply (got {self._buffer!r})")
            self._buffer += data
        line, self._buffer = self._buffer.split(b"\n", 1)
        return line.decode()

    def no_reply(self, wait: float = 0.5) -> bool:
        self.sock.settimeout(wait)
        try:
            return not self._buffer and self.sock.recv(1) == b""
        except TimeoutError:
            return True

    def closed_by_peer(self, timeout: float = 2) -> bool:
        """True if the GTE closes the connection (without sending anything)."""
        self.sock.settimeout(timeout)
        try:
            return self.sock.recv(1) == b""
        except ConnectionError:
            return True
        except TimeoutError:
            return False

    def reset(self):
        """Close with a TCP reset rather than a FIN."""
        linger = (1).to_bytes(4, "little") + (0).to_bytes(4, "little")
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
        self.sock.close()

    def close(self):
        self.sock.close()


@dataclass
class Net:
    """The board on the bench network. `usb` is its USB SCPI session."""

    uart: UartCapture
    usb: Scpi
    ip: str = ""
    started: float = 0  # host time just before the reset
    idn: str = ""
    clients: list[TcpScpi] = field(default_factory=list)

    @property
    def mac(self) -> str:
        return self.status("mac").strip('"')

    def status(self, name: str) -> str:
        return self.usb.query(f'SYST:GTE:STAT? "NETWORK","{name}"').strip('"')

    def par(self, name: str, extra: str = "") -> str:
        return self.usb.query(f'SYST:GTE:PAR? "NETWORK","{name}"{extra}')

    def set(self, name: str, value: str):
        self.usb.ok(f'SYST:GTE:PAR "NETWORK","{name}",{value}')

    def free_session(self):
        """Close the USB session, so TCP can have it."""
        self.usb.close()
        self.uart.wait_for(r"\[SCPI\].*Session released: USB", 2)

    def tcp(self) -> TcpScpi:
        c = TcpScpi(self.ip)
        self.clients.append(c)
        return c


def wait_address(uart, timeout: float = LEASE_TIMEOUT) -> str:
    return uart.wait_for(ADDRESS_RE, timeout).group("ip")


def start_net(scpi_board, uart, **kw) -> Net:
    started = time.time()
    usb = scpi_board(unlock=True, **kw)
    return Net(uart, usb, wait_address(uart, ENUM_TIMEOUT), started)
