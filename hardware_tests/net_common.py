"""The bench network (issue #46): an isolated USB Ethernet link to the GTE, with this
PC as its DHCP server (a dnsmasq systemd service). Nothing here needs sudo: leases are
read from that service's journal.

Each rig has its own (issue #67): the Ethernet adapter on the rig's hub, the
NetworkManager profile for that adapter, and the dnsmasq service that serves it.
"""

import ipaddress
import json
import re
import socket
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache

import pytest

from gte_fixtures import (
    ENUM_TIMEOUT,
    Scpi,
    ScpiError,
    UartCapture,
    check_test_app_scpi,
    take_rig,
)

DNS_NAME = "ntp.gte.test"  # answered by the bench DNS, if it has one
SCPI_PORT = 5025
LEASE_TIMEOUT = 15
ADDRESS_RE = (
    r"\[NETWORK\].*Address (?P<ip>\S+) mask (?P<mask>\S+) gateway (?P<gw>\S+) "
    r"DNS (?P<dns>\S+) \((?P<how>DHCP|static)\)"
)

# Brings the network up first; skips if the rig has none (gte_fixtures.bench_network)
needs_network = pytest.mark.usefixtures("bench_network")


@dataclass(frozen=True)
class HostNetwork:
    """This PC's side of the rig's network."""

    interface: str
    profile: str  # NetworkManager's
    address: ipaddress.IPv4Interface
    unit: str  # the DHCP server's systemd service
    dhcp: str  # and its command line

    @property
    def ip(self) -> str:
        return str(self.address.ip)

    @property
    def netmask(self) -> str:
        return str(self.address.netmask)

    @property
    def static_ip(self) -> str:
        """An address for the GTE, outside the DHCP range."""
        return str(self.address.network.network_address + 5)


def output(*command: str) -> str:
    return subprocess.run(command, capture_output=True, text=True).stdout


def find_profile(interface: str) -> tuple[str, str] | None:
    """The interface's NetworkManager profile with an address: its name and that."""
    for line in output("nmcli", "-t", "-f", "UUID,TYPE", "con", "show").splitlines():
        uuid, _, kind = line.partition(":")
        if kind != "802-3-ethernet":
            continue
        fields = "connection.interface-name,ipv4.addresses,connection.id"
        got = output("nmcli", "-g", fields, "con", "show", uuid).splitlines()
        if len(got) == 3 and got[0] == interface and got[1]:
            return got[2], got[1].split(",")[0].strip()
    return None


def find_dhcp(interface: str) -> tuple[str, str]:
    """The running dnsmasq service for the interface, and its command line."""
    shown = output(
        "systemctl",
        "show",
        "*.service",
        "--state=active",
        "-p",
        "Id",
        "-p",
        "ExecStart",
    )
    for block in shown.split("\n\n"):
        unit = re.search(r"^Id=(.*)$", block, re.M)
        start = re.search(r"^ExecStart=(.*dnsmasq.*)$", block, re.M)
        if unit and start and f"--interface={interface} " in start.group(1):
            return unit.group(1), start.group(1)
    return "", ""


@cache
def host() -> HostNetwork:
    """The rig's network as this PC is set up for it. Skips if there is none."""
    interface = take_rig().network
    if not interface:
        pytest.skip("the rig has no Ethernet adapter")
    found = find_profile(interface)
    if not found:
        pytest.skip(f"this PC has no NetworkManager profile for {interface}")
    address = ipaddress.IPv4Interface(found[1])
    return HostNetwork(interface, found[0], address, *find_dhcp(interface))


def addresses() -> dict[str, list[ipaddress.IPv4Interface]]:
    return {
        link["ifname"]: [
            ipaddress.IPv4Interface(f"{a['local']}/{a['prefixlen']}")
            for a in link["addr_info"]
        ]
        for link in json.loads(output("ip", "-4", "-j", "addr") or "[]")
        if link.get("ifname")
    }


NMCLI_CON = ("nmcli", "-w", "20", "con")


def put_up(profile: str):
    subprocess.run([*NMCLI_CON, "up", profile], check=True, capture_output=True)


def bring_up():
    """The host's side up, however the last run left it."""
    h = host()
    for name, found in addresses().items():
        if name != h.interface and any(
            h.address.network.overlaps(a.network) for a in found
        ):
            pytest.fail(f"{name} has the same subnet as the rig's {h.interface}")
    if h.address not in addresses().get(h.interface, []):
        put_up(h.profile)
        wait_for(
            f"{h.ip} on {h.interface}",
            lambda: h.address in addresses().get(h.interface, []),
            10,
        )


def take_down(profile: str):
    """Take the host's side down, and check it went: nmcli can return 0 although
    polkit refused it, and DHCP would then go on being answered (issue #79)."""
    down = subprocess.run([*NMCLI_CON, "down", profile], capture_output=True, text=True)
    show = subprocess.run(
        ["nmcli", "-g", "GENERAL.STATE", "con", "show", profile],
        capture_output=True,
        text=True,
    )
    state = show.stdout.strip()  # nothing once the profile is down
    if show.returncode or state:
        said = "\n".join(
            text.strip()
            for text in (down.stdout, down.stderr, show.stdout, show.stderr)
            if text.strip()
        )
        pytest.fail(
            f"host network {profile} is not down after nmcli con down "
            f"(state {state or 'unknown'}; polkit? see docs/machine-setup.md). "
            f"nmcli exit {down.returncode}, show exit {show.returncode}:\n{said}",
            pytrace=False,
        )


def bench_dns() -> str:
    """The DNS server the bench offers, "0.0.0.0" if none."""
    m = re.search(r"--dhcp-option=6,(\S+)", host().dhcp)
    return m.group(1) if m else "0.0.0.0"


def journal(since: float) -> list[str]:
    out = subprocess.run(
        ["journalctl", "-u", host().unit, "--since", f"@{since:.3f}", "-o", "cat"],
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


def wait_for(
    what: str | Callable[[], str], condition, timeout: float, interval: float = 0.2
):
    """Poll `condition` until it is true, and return it. `what` names it in the
    failure; as a function, it is called only then (to say what was seen)."""
    end = time.time() + timeout
    while time.time() < end:
        result = condition()
        if result:
            return result
        time.sleep(interval)
    pytest.fail(f"{what() if callable(what) else what}: not within {timeout} s")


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
        check_test_app_scpi(line)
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

    def silent(self, wait: float) -> str:
        """What the GTE did on the connection within `wait` s: "" if nothing at all
        (no data, no FIN, no reset), else what it did."""
        if self._buffer:
            return f"replied {self._buffer!r}"
        self.sock.settimeout(wait)
        try:
            got = self.sock.recv(64)
        except TimeoutError:
            return ""
        except ConnectionError as e:
            return f"reset the connection ({e})"
        return f"replied {got!r}" if got else "closed the connection"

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
    usb = scpi_board(**{"unlock": True, **kw})
    return Net(uart, usb, wait_address(uart, ENUM_TIMEOUT), started)
