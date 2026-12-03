"""The NETWORK Service (Build: Network, SCPI over TCP and NTP, issue #46): the W5500,
DHCP and static addresses, on the isolated bench network (net_common.py)."""

import contextlib
import re
import subprocess
import time

import pytest

from conftest import TEST_ENV, Scpi, reopen
from net_common import (
    ADDRESS_RE,
    LEASE_TIMEOUT,
    Net,
    bench_dns,
    dhcp_events,
    host,
    needs_network,
    pings,
    start_net,
    wait_address,
    wait_for,
)

pytestmark = [pytest.mark.hardware, pytest.mark.network1, needs_network]

NO_LEASE = (202, "No DHCP lease")


@pytest.fixture
def net(scpi_board, uart) -> Net:
    """The test Application, with an address."""
    return start_net(scpi_board, uart)


@pytest.fixture
def net_eeprom(scpi_board, uart) -> Net:
    """The same with its real EEPROM, so Reset mode can be tried."""
    return start_net(scpi_board, uart, env=TEST_ENV)


@contextlib.contextmanager
def host_network_down():
    """Take this PC off the bench network, so DHCP goes unanswered."""
    profile = host().profile
    nmcli = ["nmcli", "-w", "20", "con"]
    subprocess.run([*nmcli, "down", profile], check=True, capture_output=True)
    try:
        yield
    finally:
        subprocess.run([*nmcli, "up", profile], check=True, capture_output=True)


def reboot(net: Net) -> Net:
    """Restart over USB SCPI and reconnect; DIAG is locked again."""
    net.started = time.time()
    net.uart.clear()
    net.usb.write("SYST:REB")
    net.usb = reopen(net.uart, net.usb)
    net.ip = wait_address(net.uart)
    return net


def test_w5500_detected(net, uart):
    """The version register reads 4, and the MAC is the EEPROM's."""
    uart.wait_for(r"\[NETWORK\].*W5500 version 4, SPI2 at \d+ kHz", 1)
    boot = uart.wait_for(r"\[CORE\].*MAC (\S+)", 1).group(1)
    assert net.mac == boot


def lease_seconds(uart) -> float:
    """Firmware time from boot to its address."""
    m = re.search(r"1970-01-01T00:(\d\d):([\d.]+)\t" + ADDRESS_RE, uart.text)
    assert m
    return int(m.group(1)) * 60 + float(m.group(2))


def test_dhcp_lease(net, uart):
    """A whole DISCOVER/OFFER/REQUEST/ACK, with our hostname, and what the GTE reports
    is what the server leased."""
    m = re.search(ADDRESS_RE, uart.text)
    assert m
    events = dhcp_events(net.started, net.mac)
    names = [e[0] for e in events]
    for name in ("DHCPDISCOVER", "DHCPOFFER", "DHCPREQUEST", "DHCPACK"):
        assert name in names, events
    ack = [e for e in events if e[0] == "DHCPACK"][-1]
    hostname = "gte-" + net.mac.replace(":", "")[-6:].lower()
    assert ack[1:] == (net.ip, hostname)
    assert m.group("how") == "DHCP"
    assert lease_seconds(uart) < LEASE_TIMEOUT
    for name, want in {
        "ipAddress": net.ip,
        "subnetMask": host().netmask,
        "gateway": "0.0.0.0",  # none is offered
        "dnsAddress": bench_dns(),
    }.items():
        assert net.status(name) == want, name
    assert net.status("link") == "1"


def test_ping(net):
    """50 pings to the leased address are all answered."""
    assert pings(net.ip, 50) == 50


def test_dhcp_renew(net, uart):
    """DIAG:NETW:RENew asks the same server for the same address (no DISCOVER), and an
    open TCP session survives."""
    mac = net.mac
    net.free_session()
    tcp = net.tcp()
    before = time.time()
    tcp.ok("DIAG:NETW:REN")
    wait_for(
        "DHCPACK",
        lambda: "DHCPACK" in [e[0] for e in dhcp_events(before, mac)],
        5,
    )
    names = [e[0] for e in dhcp_events(before, mac)]
    assert "DHCPDISCOVER" not in names and "DHCPREQUEST" in names
    uart.wait_for(r"\[NETWORK\].*Lease renewed", 2)
    assert tcp.query('SYST:GTE:STAT? "NETWORK","ipAddress"') == f'"{net.ip}"'
    assert pings(net.ip) == 1
    tcp.close()


def test_dhcp_renews_itself(net):
    """Renewal at T1 (half the lease), unprompted. Needs the bench's 2-minute lease."""
    if ",2m" not in host().dhcp:
        pytest.skip("the bench DHCP lease is not 2 minutes")
    before = time.time()
    wait_for(
        "renewal at T1",
        lambda: "DHCPACK" in [e[0] for e in dhcp_events(before, net.mac)],
        75,
        1,
    )
    assert "DHCPDISCOVER" not in [e[0] for e in dhcp_events(before, net.mac)]


def test_dhcp_same_address_after_reset(scpi_board, uart):
    """A restart asks for a lease again and gets the same address."""
    first = start_net(scpi_board, uart)
    ip = first.ip
    first.usb.close()
    again = start_net(scpi_board, uart)
    assert again.ip == ip
    assert "DHCPACK" in [e[0] for e in dhcp_events(again.started, again.mac)]


def test_static_address(net_eeprom, uart):
    """A static address after a restart: no DHCP at all, and the lease is not used."""
    net, leased = net_eeprom, net_eeprom.ip
    static_ip = host().static_ip
    net.set("staticIp", f'"{static_ip}"')
    net.set("staticSubnetMask", f'"{host().netmask}"')
    net.set("useDhcp", "OFF")
    assert net.usb.query("SYST:GTE:RES:REQ?") == "1"
    assert pings(leased) == 1, "Reset mode: nothing changes until the restart"
    reboot(net)
    assert net.ip == static_ip == net.status("ipAddress")
    assert "(static)" in uart.text
    wait_for("ping", lambda: pings(static_ip), 5)
    assert pings(leased) == 0
    assert dhcp_events(net.started, net.mac) == []
    net.set("useDhcp", "ON")
    assert reboot(net).ip == leased


def test_hostname(net_eeprom):
    """Bad hostnames are refused; a good one reaches the DHCP server after a restart."""
    net = net_eeprom
    for bad in ('""', '"two words"', '"-lead"', '"trail-"', '"dot.ted"'):
        net.usb.write(f'SYST:GTE:PAR "NETWORK","hostname",{bad}')
        net.usb.expect_error(-221)
    net.set("hostname", '"bench-1"')
    reboot(net)
    ack = [e for e in dhcp_events(net.started, net.mac) if e[0] == "DHCPACK"]
    assert ack and ack[-1][2] == "bench-1"


def test_address_parameters_validated(net):
    """Masks, addresses and NTP servers that make no sense are refused."""

    def refused(name: str, value: str):
        was = net.par(name)
        net.usb.write(f'SYST:GTE:PAR "NETWORK","{name}","{value}"')
        net.usb.expect_error(-221)
        assert net.par(name) == was

    for mask in ("255.0.255.0", "0.0.0.0", "255.255.255.255"):
        refused("staticSubnetMask", mask)
    for ip in ("0.0.0.0", "255.255.255.255", "224.0.0.1", "127.0.0.1"):
        refused("staticIp", ip)
    # The subnet's own broadcast and network addresses, whichever is set second.
    for ip in ("192.168.1.255", "192.168.1.0"):
        refused("staticIp", ip)
    net.set("staticSubnetMask", '"255.255.0.0"')
    net.set("staticIp", '"192.168.1.255"')  # an ordinary host in a /16
    refused("staticSubnetMask", "255.255.255.0")
    refused("staticIp", "192.168.255.255")
    refused("staticIp", "192.168.0.0")
    for server in ("", "has space", "host:0", "host:70000", "host:x", ":123"):
        refused("ntpServer", server)


def test_defaults(core_scpi):
    """The shipping defaults (Core build), with the hostname from the MAC. NTP is then
    turned off again: the bench has no internet, so it would hold a Warning."""

    def value(name: str) -> str:
        return core_scpi.query(f'SYST:GTE:PAR? "NETWORK","{name}"').strip('"')

    mac = core_scpi.query('SYST:GTE:STAT? "NETWORK","mac"').strip('"')
    core_scpi.write('SYST:GTE:PAR:DEF "NETWORK"')
    try:
        assert {
            name: value(name)
            for name in (
                "useDhcp hostname staticIp staticSubnetMask staticGateway "
                "staticDnsAddress useNtp ntpServer ntpUpdateInterval"
            ).split()
        } == {
            "useDhcp": "1",
            "hostname": "gte-" + mac.replace(":", "")[-6:].lower(),
            "staticIp": "192.168.1.2",
            "staticSubnetMask": "255.255.255.0",
            "staticGateway": "0.0.0.0",
            "staticDnsAddress": "192.168.1.1",
            "useNtp": "1",
            "ntpServer": "europe.pool.ntp.org",
            "ntpUpdateInterval": "60",
        }
    finally:
        core_scpi.write('SYST:GTE:PAR "NETWORK","useNtp",OFF')
        time.sleep(0.5)
        left = [e[0] for e in core_scpi.errors()]
    assert set(left) <= {203}, left


def test_parameter_defaults(net):
    """PAR:DEF gives back the hostname made from the MAC."""
    host = net.par("hostname")
    net.set("hostname", '"other"')
    net.usb.ok('SYST:GTE:PAR:DEF "NETWORK"')
    assert net.par("hostname") == host


def test_link_down_up(net, uart):
    """The PHY off (a real link drop): no address and no Warning; on again: back."""
    net.usb.ok("DIAG:NETW:LINK 0")
    uart.wait_for(r"\[NETWORK\].*Link down", 5)
    assert net.status("link") == "0"
    assert net.status("ipAddress") == "0.0.0.0"
    assert pings(net.ip) == 0
    time.sleep(3)
    assert net.usb.query("STAT:QUES:COND?") == "0", "a Warning for no link"
    uart.clear()
    net.usb.ok("DIAG:NETW:LINK 1")
    assert wait_address(uart) == net.ip
    wait_for("ping", lambda: pings(net.ip), 3)
    assert net.usb.query("STAT:QUES:COND?") == "0"
    assert "GTE boot" not in uart.text
    net.free_session()
    tcp = net.tcp()
    assert tcp.query("*OPC?") == "1"
    tcp.close()


def test_no_lease(scpi_board, uart):
    """No DHCP server: USB SCPI works at once and stays quick, a Warning is raised, and
    the rest is as if disconnected. The Warning clears on a lease."""
    with host_network_down():
        usb: Scpi = scpi_board(unlock=True)
        usb.check_queue_at_end = False
        net = Net(uart, usb)
        slowest = 0.0
        end = time.time() + LEASE_TIMEOUT + 10
        while "No DHCP lease" not in uart.text:
            assert time.time() < end, "no Warning"
            t = time.time()
            assert usb.query("*OPC?") == "1"
            slowest = max(slowest, time.time() - t)
            time.sleep(0.02)
        assert slowest < 0.1
        assert [e[0] for e in usb.errors()] == [NO_LEASE[0]]
        assert usb.query("STAT:QUES:COND?") == "512"
        assert net.status("link") == "1"
        assert net.status("ipAddress") == "0.0.0.0"
        # still no lease: acknowledged or not, it isn't raised over and over
        time.sleep(20)
        assert usb.errors() == []
    net.ip = wait_address(uart, 30)
    uart.wait_for(r"202\s+Warning cleared", 2)
    assert usb.query("STAT:QUES:COND?") == "0"
    assert pings(net.ip) == 1
    assert "missed its check-in" not in uart.text
    net.free_session()
    tcp = net.tcp()  # SCPI over TCP starts listening with the lease
    assert tcp.query("*OPC?") == "1"
    tcp.close()


def test_no_lease_warning_clears_when_unplugged(scpi_board, uart):
    """The no-lease Warning clears when the link drops."""
    with host_network_down():
        usb = scpi_board(unlock=True)
        uart.wait_for("No DHCP lease", LEASE_TIMEOUT + 10)
        usb.errors()
        usb.ok("DIAG:NETW:LINK 0")
        uart.wait_for(r"202\s+Warning cleared", 5)
        assert usb.query("STAT:QUES:COND?") == "0"


def test_diag_locked(scpi):
    """The network and idle-time DIAG commands need DIAG:UNLock."""
    for cmd in ("DIAG:NETW:LINK 0", "DIAG:NETW:REN", "DIAG:SCPI:IDLE 5"):
        scpi.write(cmd)
        scpi.expect_error(-203)
