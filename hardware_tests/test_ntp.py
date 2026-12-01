"""NTP (issue #46), against an SNTP server in the test, on the bench network. The test
Application starts with NTP off. UART timestamps show the clock."""

import datetime
import re
import socket
import struct
import threading
import time

import pytest

from conftest import TEST_RAM_ENV
from net_common import (
    DNS_NAME,
    Net,
    bench_dns,
    host,
    needs_network,
    start_net,
    wait_for,
)

pytestmark = [pytest.mark.hardware, pytest.mark.network1, needs_network]

NTP_EPOCH = 2208988800  # 1900 to 1970
NTP_FAILED = 203
SYNC_RE = r"\[NETWORK\].*NTP sync with"


def ntp_time(t: float) -> bytes:
    return struct.pack(">II", (int(t) + NTP_EPOCH) & 0xFFFFFFFF, int(t % 1 * 2**32))


class Server(threading.Thread):
    """An SNTP server on its own port. `offset` shifts its time; `reply` may change
    the 48-byte answer, or return None to stay silent."""

    def __init__(self):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host().ip, 0))
        self.name = f"{host().ip}:{self.sock.getsockname()[1]}"
        self.offset = 0.0
        self.delay = 0.0  # before answering, between receive and transmit
        self.late = 0.0  # after stamping the transmit time
        self.reply = lambda packet: packet
        self.from_other_port = False
        self.requests: list[tuple[float, bytes]] = []
        self.start()

    def run(self):
        while True:
            try:
                data, peer = self.sock.recvfrom(512)
            except OSError:
                return
            now = time.time()
            self.requests.append((now, data))
            received = ntp_time(now + self.offset)
            time.sleep(self.delay)
            sent = ntp_time(time.time() + self.offset)
            packet = bytes([0x24, 2, 6, 0xEC]) + bytes(8) + b"TEST"
            packet += sent + data[40:48] + received + sent
            packet = self.reply(packet)
            time.sleep(self.late)
            if packet is None:
                continue
            if self.from_other_port:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
                    other.bind((host().ip, 0))
                    other.sendto(packet, peer)
            else:
                self.sock.sendto(packet, peer)

    def close(self):
        self.sock.close()


@pytest.fixture
def server():
    s = Server()
    yield s
    s.close()


@pytest.fixture
def net(scpi_board, uart) -> Net:
    """The test Application, with an address, NTP off."""
    return start_net(scpi_board, uart)


def sync(net: Net, server: Server):
    net.set("ntpServer", f'"{server.name}"')
    net.set("useNtp", "ON")
    net.uart.wait_for(SYNC_RE, 5)


def stamps(net: Net, count: int = 8) -> list[float]:
    """Firmware clock minus host clock, for `count` fresh UART lines."""
    net.uart.clear()
    out = []
    for i in range(count):
        net.usb.ok('DIAG:UNL "GTE-ENGINEERING"')  # logs a line
        wait_for(
            "a UART line",
            lambda: len(net.uart.lines_matching("DIAG commands unlocked")) > i,
            2,
            0.01,
        )
    for at, m in net.uart.lines_matching(r"^(\S+)\t\[SCPI\].*DIAG commands unlocked"):
        t = datetime.datetime.fromisoformat(m.group(1) + "+00:00").timestamp()
        out.append(t - at)
    return out


def clock_error(net: Net) -> float:
    """Firmware clock minus host clock. Lines reach us late, never early, so the
    largest difference is the best."""
    return max(stamps(net))


def test_ntp_sync(net, server):
    """The clock goes from 1970 to the server's time, and the Status Values say so."""
    assert net.status("ntpSynced") == "0"
    assert net.status("lastNtpSync") == "Never"
    assert clock_error(net) < -1e9, "1970 until synced"
    sync(net, server)
    assert abs(clock_error(net)) < 0.05
    assert net.status("ntpSynced") == "1"
    last = datetime.datetime.fromisoformat(net.status("lastNtpSync") + "+00:00")
    assert abs(last.timestamp() - time.time()) < 10
    assert net.usb.query("STAT:QUES:COND?") == "0"


def test_ntp_request(net, server):
    """A version 4 client packet, once per sync."""
    sync(net, server)
    time.sleep(3)
    assert len(server.requests) == 1
    packet = server.requests[0][1]
    assert len(packet) == 48 and packet[0] == 0x23
    assert packet[40:48] != bytes(8), "a transmit timestamp to check replies by"


def test_ntp_server_delay(net, server):
    """Time the server spends answering isn't network delay."""
    server.delay = 0.4
    sync(net, server)
    assert abs(clock_error(net)) < 0.1


def test_ntp_network_delay(net, server):
    """400 ms one-way can't be told from 200 ms each way: within that."""
    server.late = 0.4
    sync(net, server)
    assert -0.25 < clock_error(net) < 0


@pytest.mark.parametrize(
    "bad",
    [
        "origin",
        "mode",
        "kiss",
        "unsynchronised",
        "zero",
        "truncated",
        "port",
    ],
)
def test_ntp_bad_replies(net, server, bad):
    """A bad reply: the clock isn't touched, the NTP Warning is raised and the rest
    carries on."""

    def put(packet: bytes, at: int, data: bytes) -> bytes:
        end = at + len(data)
        return packet[:at] + data + packet[end:]

    server.reply = {
        "origin": lambda p: put(p, 24, bytes(8)),
        "mode": lambda p: put(p, 0, b"\x23"),
        "kiss": lambda p: put(p, 1, b"\0" + p[2:12] + b"RATE"),
        "unsynchronised": lambda p: put(p, 0, b"\xe4"),
        "zero": lambda p: put(p, 40, bytes(8)),
        "truncated": lambda p: p[:40],
        "port": lambda p: p,
    }[bad]
    server.from_other_port = bad == "port"
    net.set("ntpServer", f'"{server.name}"')
    net.set("useNtp", "ON")
    net.uart.wait_for(r"203\s+NTP sync failed", 5)
    errs = net.usb.errors()
    assert [e[0] for e in errs] == [NTP_FAILED]
    assert server.name in errs[0][1]
    assert net.usb.query("STAT:QUES:COND?") == "512"
    assert net.status("ntpSynced") == "0"
    assert clock_error(net) < -1e9
    # A good sync clears it (turning NTP off and on tries again at once).
    net.set("useNtp", "OFF")
    server.reply, server.from_other_port = lambda packet: packet, False
    sync(net, server)
    assert net.usb.query("STAT:QUES:COND?") == "0"
    assert abs(clock_error(net)) < 0.05


def test_ntp_retry(net, server):
    """A silent server: one Warning, a retry a minute (no flood), and a sync clears the
    Warning once the server is back."""
    server.reply = lambda packet: None
    net.set("ntpServer", f'"{server.name}"')
    net.set("useNtp", "ON")
    net.uart.wait_for(r"203\s+NTP sync failed", 5)
    assert [e[0] for e in net.usb.errors()] == [NTP_FAILED]
    server.reply = lambda packet: packet
    net.uart.wait_for(SYNC_RE, 70)
    net.uart.wait_for(r"203\s+Warning cleared", 1)
    assert len(server.requests) == 2
    gap = server.requests[1][0] - server.requests[0][0]
    assert 59 < gap < 65
    assert net.usb.errors() == []
    assert net.usb.query("STAT:QUES:COND?") == "0"


def test_ntp_interval(net, server):
    """Synced every ntpUpdateInterval; a sync can also put the clock back."""
    net.set("ntpUpdateInterval", "1")
    server.offset = 100
    sync(net, server)
    assert 99.9 < clock_error(net) < 100.1
    server.offset = -50
    net.uart.clear()
    net.uart.wait_for(SYNC_RE, 65)
    assert len(server.requests) == 2
    assert 59 < server.requests[1][0] - server.requests[0][0] < 62
    assert -50.1 < clock_error(net) < -49.9


def test_ntp_parameters_are_live(net, server):
    """Turning NTP on, and changing the server, take effect at once."""
    net.set("ntpServer", f'"{server.name}"')
    time.sleep(1)
    assert server.requests == [], "off: no requests"
    net.set("useNtp", "ON")
    net.uart.wait_for(SYNC_RE, 5)
    other = Server()
    try:
        other.offset = 30
        net.uart.clear()
        net.set("ntpServer", f'"{other.name}"')
        net.uart.wait_for(SYNC_RE, 5)
        assert (len(server.requests), len(other.requests)) == (1, 1)
        assert 29.9 < clock_error(net) < 30.1
    finally:
        other.close()


def test_ntp_held(net, server):
    """While corrections are held a sync waits; releasing applies it, allowing for the
    time that passed."""
    net.usb.ok("TEST:HOLD 1")
    sync(net, server)
    net.uart.wait_for("correction held back", 1)
    assert clock_error(net) < -1e9
    time.sleep(3)
    net.usb.ok("TEST:HOLD 0")
    net.uart.wait_for("Held clock correction applied", 1)
    assert abs(clock_error(net)) < 0.1


def test_ntp_era(net, server):
    """2040 is after NTP's 32-bit seconds wrap (2036)."""
    target = datetime.datetime(2040, 1, 1, tzinfo=datetime.timezone.utc).timestamp()
    server.offset = target - time.time()
    sync(net, server)
    assert net.status("lastNtpSync").startswith("2040-01-01T00:")
    assert abs(clock_error(net) - server.offset) < 0.1


def test_tasks_unaffected_by_clock(net, server):
    """The clock jumping doesn't change how often tasks run, upset the watchdog, or
    look like idle time to the session."""

    def ticks_in(seconds: float) -> int:
        net.uart.clear()
        time.sleep(seconds)
        return len(net.uart.lines_matching(r"\[TEST_AUX\].*aux tick"))  # every 250 ms

    before = ticks_in(4)
    server.offset = 5e8
    net.uart.clear()
    sync(net, server)
    assert not re.search("missed its check-in|GTE boot|idle", net.uart.text)
    assert abs(ticks_in(4) - before) <= 1
    assert 14 <= before <= 18
    assert net.usb.query("*OPC?") == "1"
    assert not re.search("missed its check-in|GTE boot|idle", net.uart.text)


def test_ntp_dns(net, server):
    """A server given by name."""
    if bench_dns() == "0.0.0.0":
        pytest.skip("the bench offers no DNS server")
    server_port = server.name.split(":")[1]
    net.set("ntpServer", f'"{DNS_NAME}:{server_port}"')
    net.set("useNtp", "ON")
    net.uart.wait_for(SYNC_RE, 5)
    net.set("ntpServer", '"nowhere.gte.test"')
    net.uart.wait_for(r"203\s+NTP sync failed", 5)
    net.usb.errors()
    net.set("useNtp", "OFF")


def test_ntp_no_dns_server(scpi_board, uart):
    """A name with no DNS server to ask is a failed sync, not a hang."""
    net = start_net(scpi_board, uart, env=TEST_RAM_ENV)
    if net.status("dnsAddress") != "0.0.0.0":
        pytest.skip("the bench offers a DNS server")
    net.set("useNtp", "ON")
    uart.wait_for(r"203\s+NTP sync failed: europe\.pool\.ntp\.org: no DNS server", 5)
    net.usb.errors()


def test_ntp_not_tried_without_link(net, server):
    """Link down clears the NTP Warning and stops trying; link up syncs."""
    server.reply = lambda packet: None
    net.set("ntpServer", f'"{server.name}"')
    net.set("useNtp", "ON")
    net.uart.wait_for(r"203\s+NTP sync failed", 5)
    net.usb.errors()
    net.usb.ok("DIAG:NETW:LINK 0")
    net.uart.wait_for(r"203\s+Warning cleared", 5)
    server.reply = lambda packet: packet
    net.uart.clear()
    net.usb.ok("DIAG:NETW:LINK 1")
    net.uart.wait_for(SYNC_RE, 20)
    assert net.usb.query("STAT:QUES:COND?") == "0"
