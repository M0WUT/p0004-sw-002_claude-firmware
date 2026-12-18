"""NTP (issue #46), against an SNTP server in the test, on the bench network. The test
Application starts with NTP off. UART timestamps show the clock."""

import datetime
import re
import socket
import struct
import threading
import time

import pytest

import time_common
from gte_fixtures import TEST_RAM_ENV
from net_common import (
    DNS_NAME,
    Net,
    bench_dns,
    host,
    needs_network,
    start_net,
)

pytestmark = [
    pytest.mark.hardware,
    pytest.mark.network1,
    needs_network,
    pytest.mark.test_app,
]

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


def clock_error(net: Net) -> float:
    return time_common.clock_error(net.usb, net.uart)


def gnss(net: Net, offset: float = 0.0):
    time_common.gnss(net.usb, offset)


def test_ntp_sync(net, server):
    """Turns NTP on with a test SNTP server on the bench network, comparing the time on
    the board's UART lines with the PC's: before, the clock is in 1970 and the Status
    Values say it has never synced; after, it is within 50 ms of the server's time,
    ntpSynced is 1, the last sync time is now, and there is no Warning.

    NTP is from issue #46; the test Application starts with NTP off."""
    assert net.status("ntpSynced") == "0"
    assert net.status("lastNtpSync") == "Never"
    assert clock_error(net) < -1e9, "1970 until synced"
    sync(net, server)
    assert abs(clock_error(net)) < 0.05
    assert net.status("ntpSynced") == "1"
    last = datetime.datetime.fromisoformat(net.status("lastNtpSync"))
    assert abs(last.timestamp() - time.time()) < 10
    assert net.usb.query("STAT:QUES:COND?") == "0"


def test_last_ntp_sync_in_primary_clock(net, server):
    """Sets CORE's primaryUtcOffset to 5.5 h and syncs with the test SNTP server: the
    lastNtpSync Status Value ends with +05:30 and names the time of the sync, within 10
    s of the PC's.

    The Primary clock is from issue #88."""
    net.usb.set_parameter("CORE", "primaryUtcOffset", "5.5")
    sync(net, server)
    text = net.status("lastNtpSync")
    assert text.endswith("+05:30"), text
    assert abs(datetime.datetime.fromisoformat(text).timestamp() - time.time()) < 10


def test_ntp_request(net, server):
    """Turns NTP on and records what the test SNTP server receives for 3 s: one 48-byte
    NTP version 4 client packet per sync, with a transmit timestamp to check the reply
    against."""
    sync(net, server)
    time.sleep(3)
    assert len(server.requests) == 1
    packet = server.requests[0][1]
    assert len(packet) == 48 and packet[0] == 0x23
    assert packet[40:48] != bytes(8), "a transmit timestamp to check replies by"


def test_ntp_server_delay(net, server):
    """Has the test SNTP server take 0.4 s between receiving the request and answering:
    the board allows for it, and its clock is within 100 ms of the server's."""
    server.delay = 0.4
    sync(net, server)
    assert abs(clock_error(net)) < 0.1


def test_ntp_network_delay(net, server):
    """Has the test SNTP server delay its reply 0.4 s after stamping it, as a slow
    network would one way: the board can't tell that from 0.2 s each way, so its clock
    is within 0.25 s behind the server's."""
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
    """Has the test SNTP server send the bad reply below: the clock isn't changed, the
    NTP Warning (203) is raised naming the server, ntpSynced stays 0, and once the
    server answers properly a sync clears the Warning and sets the clock.

    | Case | What is wrong with the reply |
    |---|---|
    | origin | its origin timestamp isn't the request's transmit time |
    | mode | it is a client packet (mode 3), not a server's |
    | kiss | it is a kiss-of-death packet (stratum 0, RATE) |
    | unsynchronised | its leap indicator says the server isn't synchronised |
    | zero | its transmit timestamp is zero |
    | truncated | it is 40 bytes, not 48 |
    | port | it comes from another port than the request went to |
    """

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
    """Has the test SNTP server stay silent, then answer: there is one Warning (203),
    the board retries a minute later (not sooner), and that sync clears the Warning."""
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
    """Sets ntpUpdateInterval to 1 minute with the test SNTP server 100 s ahead, then 50
    s behind: the board syncs about every 60 s, and the clock follows the server both
    ways, forward and back."""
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
    """Sets the NTP server with NTP off, then turns NTP on, then changes to a second
    server 30 s ahead: nothing is asked while off, turning it on syncs at once, and the
    new server is used at once, putting the clock 30 s ahead."""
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
    """Has the test Application hold clock corrections, turns NTP on, waits 3 s and
    releases them: the sync waits, the clock stays in 1970 meanwhile, and on release it
    is applied, allowing for the time that passed, to within 100 ms."""
    net.usb.ok("TEST:HOLD 1")
    sync(net, server)
    net.uart.wait_for("correction held back", 1)
    assert clock_error(net) < -1e9
    time.sleep(3)
    net.usb.ok("TEST:HOLD 0")
    net.uart.wait_for("Held clock correction applied", 1)
    assert abs(clock_error(net)) < 0.1


def test_ntp_era(net, server):
    """Has the test SNTP server give 1 January 2040, after NTP's 32-bit seconds wrap in
    2036: the board's clock and last sync time read 2040."""
    target = datetime.datetime(2040, 1, 1, tzinfo=datetime.timezone.utc).timestamp()
    server.offset = target - time.time()
    sync(net, server)
    assert net.status("lastNtpSync").startswith("2040-01-01T00:")
    assert abs(clock_error(net) - server.offset) < 0.1


def test_tasks_unaffected_by_clock(net, server):
    """Counts TEST_AUX's 250 ms ticks on the UART over 4 s, before and after an NTP sync
    that moves the clock about 16 years: the count is the same (to within one), and no
    task misses its watchdog check-in, the board doesn't restart, and the session isn't
    treated as idle."""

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


def require_dns():
    if bench_dns() == "0.0.0.0":
        pytest.skip("the bench offers no DNS server")


def test_ntp_dns(net, server):
    """If the bench offers DNS, turns NTP on with the test server given by name: the
    name is looked up and the board syncs."""
    require_dns()
    server_port = server.name.split(":")[1]
    net.set("ntpServer", f'"{DNS_NAME}:{server_port}"')
    net.set("useNtp", "ON")
    net.uart.wait_for(SYNC_RE, 5)


def test_ntp_dns_unknown_name(net):
    """If the bench offers DNS, turns NTP on with a server name that doesn't exist
    (nowhere.gte.test): the sync fails with the NTP Warning (203)."""
    require_dns()
    net.set("ntpServer", '"nowhere.gte.test"')
    net.set("useNtp", "ON")
    net.uart.wait_for(r"203\s+NTP sync failed", 5)
    assert {e[0] for e in net.usb.errors()} == {NTP_FAILED}
    net.set("useNtp", "OFF")


def test_ntp_no_dns_server(scpi_board, uart):
    """If the bench offers no DNS server, turns NTP on with the default server name: the
    sync fails at once with the Warning "no DNS server" (203), rather than hanging."""
    net = start_net(scpi_board, uart, env=TEST_RAM_ENV)
    if net.status("dnsAddress") != "0.0.0.0":
        pytest.skip("the bench offers a DNS server")
    net.set("useNtp", "ON")
    uart.wait_for(r"203\s+NTP sync failed: europe\.pool\.ntp\.org: no DNS server", 5)
    net.usb.errors()


def test_ntp_not_tried_without_link(net, server):
    """Has the test SNTP server stay silent until the Warning (203) is raised, then
    takes the Ethernet link down: the Warning clears and nothing more is tried. With the
    link back up and the server answering, the board syncs."""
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


def test_gnss_outranks_ntp(net, server):
    """Sets the time from the test Application's stand-in GNSS Receiver, then syncs with
    a test SNTP server 100 s ahead: the NTP sync is logged as not applied because GNSS
    is in charge, and the clock stays within 100 ms of the PC's.

    Ranked time sources are from issue #88: GNSS outranks NTP."""
    gnss(net)
    assert abs(clock_error(net)) < 0.1
    server.offset = 100
    net.uart.clear()
    sync(net, server)
    net.uart.wait_for(r"NTP sync with .*: not applied, GNSS is in charge", 1)
    assert abs(clock_error(net)) < 0.1


@pytest.mark.parametrize("how", ["stale", "lost"])
def test_ntp_takes_over_from_gnss(net, server, how):
    """Sets the time by the stand-in GNSS Receiver, syncs NTP 100 s ahead (not applied),
    then stops GNSS as below: NTP syncs again straight away, not an hour later, and the
    clock follows the NTP server.

    | Case | How GNSS stops |
    |---|---|
    | stale | no GNSS time for over 10 s |
    | lost | TEST:GNSS:LOST, as on losing the fix |
    """
    gnss(net)
    server.offset = 100
    sync(net, server)
    net.uart.wait_for("not applied, GNSS is in charge", 1)
    net.uart.clear()
    started = time.time()
    if how == "lost":
        net.usb.ok("TEST:GNSS:LOST")
    net.uart.wait_for(r"NTP sync with .*: clock corrected by", 15)
    took = time.time() - started
    assert took < 2 if how == "lost" else 9 < took < 13
    assert 99.9 < clock_error(net) < 100.1
