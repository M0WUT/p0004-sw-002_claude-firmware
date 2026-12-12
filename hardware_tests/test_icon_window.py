"""The Icon Window (Build: status icons, issue #71): status icons in a 170 x 20 px
window at the top right of every carousel page, in nine fixed slots.

Each slot's state (shown, colour, text) is read from the UI state block over SWD, and
its pixels from the shadow framebuffer (lcd.py). Each state is driven through the
hooks that already exist: SCPI sessions and SYST:LOC/SYST:REM, the test Application's
Logging, DIAG:NETW:LINK and lease renewal, an NTP server in the test, DIAG:STOR:DET,
DIAG:USBH:VBUS, PC Access, an unusable Volume, and test Warnings. Each icon must
follow its state within 0.5 s of the state changing, as seen over SCPI or the UART.
"""

import os
import time

import pytest

from conftest import Scpi
from lcd import (
    AMBER,
    APP_PAGE,
    ETHERNET_ICON,
    GREEN,
    ICON_WINDOW,
    LOGGING_ICON,
    NTP_ICON,
    ORANGE,
    PC_ICON,
    PROGRESS,
    RED,
    REMOTE_ICON,
    SD_ICON,
    TEMPERATURE_ICON,
    TITLE_WIDTH,
    USB_ICON,
    WARNINGS_ICON,
    WHITE,
    Snapshot,
    UiState,
    goto_page,
    hold_local,
    icon_slot,
    local_operation,
    open_editor,
    open_lcd,
    press,
    presses,
    read_state,
    rgb565,
    snapshot,
    wait_state,
)
from log_common import logging
from net_common import Net, needs_network, start_net, wait_address, wait_for
from storage_common import MIB, SD, USB, Vol, each_volume, erasable, storage
from test_network import host_network_down
from test_ntp import SYNC_RE, Server, sync
from test_navigation import wait_real_key
from test_storage_pc import set_configuration

__all__ = ["erasable", "logging", "storage"]
pytestmark = [pytest.mark.hardware, pytest.mark.ui2]

ICON_S = 0.5  # an icon follows its state within this
ICON_COLOURS = (WHITE, RED, GREEN, AMBER)
MAGENTA = 0xFF00FF  # the test Application's pages, under the window
TITLE_X = 6  # Core's titles start here
VOLUME_ICON = {"SD": SD_ICON, "USB": USB_ICON}


def wait_icon(slot: int, shown: bool, colour: int | None = None, timeout=ICON_S):
    """Wait until slot `slot` (0-8) is shown (in `colour`, if given) or hidden."""

    def ok(st: UiState) -> bool:
        icon = st.icons[slot]
        return icon.shown == shown and (
            not shown or colour is None or icon.colour == colour
        )

    if not shown:
        what = f"slot {slot + 1} hidden"
    elif colour is None:
        what = f"slot {slot + 1} shown"
    else:
        what = f"slot {slot + 1} shown in {colour:#08x}"
    return wait_state(ok, timeout, what)


def window_view(name: str) -> tuple[UiState, Snapshot]:
    """The state block and a snapshot that agree: the icons didn't change between."""
    for _ in range(5):
        before = read_state()
        time.sleep(0.1)  # drawn and flushed
        snap = snapshot(name)
        after = read_state()
        if before.icons == after.icons and before.page_index == after.page_index:
            return after, snap
    pytest.fail("the icons kept changing")


def check_window(st: UiState, snap: Snapshot, where: str) -> None:
    """Inside the window, nothing but the icons shown: hidden slots are background,
    shown slots have their own colour and no other icon's, and no title is there."""
    for i, icon in enumerate(st.icons):
        box = icon_slot(i)
        if not icon.shown:
            assert snap.non_background(*box) == 0, f"{where}: slot {i + 1} drawn"
            continue
        assert snap.count(icon.colour, *box) > 3, f"{where}: slot {i + 1} not drawn"
        for c in ICON_COLOURS:
            if c != icon.colour:
                assert snap.count(c, *box) == 0, f"{where}: slot {i + 1} has {c:#x}"
    assert snap.count(ORANGE, *ICON_WINDOW) == 0, f"{where}: orange in the window"


def rightmost(snap: Snapshot, colour: int, y0: int, y1: int) -> int:
    """The largest x with a pixel of `colour` in rows [y0, y1), or -1."""
    c = rgb565(colour)
    xs = [x for x in range(320) for y in range(y0, y1) if snap.at(x, y) == c]
    return max(xs, default=-1)


# --------------------------------------------------------------------- the window


def test_window_on_every_page(scpi_board):
    """On every carousel page (Application, Service and Warnings pages), with the
    legend showing and, on an Application page, hidden: inside the window there are
    only the icons shown, each in its own colour, and empty slots are background."""
    s = open_lcd(scpi_board)
    s.warn(1)
    wait_state(lambda x: x.popup_code == 0 and x.icons[WARNINGS_ICON].shown, 4, "1")
    first = read_state()
    assert first.icons[PC_ICON].shown, "the PC icon, with SCPI open over USB"
    for i in range(first.page_count):
        st, snap = window_view(f"icons_page_{i}")
        assert st.legend_visible
        check_window(st, snap, st.title)
        press(1)
    st = goto_page("Test page A")
    assert st.page_kind == APP_PAGE
    wait_state(lambda x: not x.legend_visible, 7, "the legend hiding")
    st, snap = window_view("icons_app_page_no_legend")
    assert not st.legend_visible
    check_window(st, snap, "Application page, no legend")
    s.ok("TEST:WARN:CLE 1")


def test_titles_stop_before_window(scpi_board):
    """Core's titles are 142 px wide and end in dots if too long: an editor titled
    "Beep on remote operation" stops before the window. The longest page title in
    use, "Test Application", is shown in full."""
    open_lcd(scpi_board)
    st = goto_page("Test Application")
    snap = snapshot("title_test_application")
    assert rightmost(snap, ORANGE, 0, 20) < TITLE_X + 120, "Test Application cut short"
    open_editor("Beep on remote operation", page="User Interface")
    st, snap = window_view("title_long")
    assert st.title == "Beep on remote operation"
    edge = rightmost(snap, ORANGE, 0, 20)
    assert TITLE_X + TITLE_WIDTH - 12 <= edge < TITLE_X + TITLE_WIDTH, edge
    assert edge < ICON_WINDOW[0]
    check_window(st, snap, "editor")


def test_application_page_under_window(scpi_board):
    """The test Application's pages draw magenta under the whole window: none of it
    shows, as the window's opaque background covers it."""
    open_lcd(scpi_board)
    for title in ("Test page A", "Test page B"):
        goto_page(title)
        st, snap = window_view(f"icons_{title.replace(' ', '_')}")
        assert snap.count(MAGENTA, 0, 0, 320, 170) == 0, f"{title}: magenta shows"
        check_window(st, snap, title)


def test_icons_over_popup_and_dialog(scpi_board):
    """A Warning popup (from y = 30) and a dialog (from y = 20) leave the icons
    showing and unchanged: the popup, the Format confirmation."""
    s = open_lcd(scpi_board)
    goto_page("Storage")
    before = read_state().icons
    s.warn(1)
    st = wait_state(lambda x: x.popup_code == 1401, 2, "the popup")
    snap = snapshot("icons_over_popup")
    assert st.icons[WARNINGS_ICON].shown
    assert [i for n, i in enumerate(st.icons) if n != WARNINGS_ICON] == [
        i for n, i in enumerate(before) if n != WARNINGS_ICON
    ]
    check_window(st, snap, "popup")
    wait_state(lambda x: x.popup_code == 0, 4, "the popup going")
    st = goto_page("Storage")
    labels = [r.partition("\t")[0] for r in st.rows]
    if "Format SD card" not in labels:
        pytest.skip("no SD card to offer a Format")
    press(4)  # Edit
    presses([2] * labels.index("Format SD card"))
    press(3)  # Format: asks first
    st, snap = window_view("icons_over_confirm")
    assert st.dialog != 0
    check_window(st, snap, "Format confirmation")
    press(4)  # No
    s.ok("TEST:WARN:CLE 1")


# ------------------------------------------------------------------ each icon


@needs_network
def test_remote_icon(scpi_board, uart):
    """REM (white) shows exactly while the SCPI Service's "remote" is 1: a USB
    session, SYST:LOC, SYST:REM, a TCP session, and Local held."""
    net = start_net(scpi_board, uart)

    def check(remote: bool):
        assert net.usb.status("SCPI", "remote") == str(int(remote))
        st = wait_icon(REMOTE_ICON, remote, WHITE)
        if remote:
            assert st.icons[REMOTE_ICON].text == "REM"

    check(True)
    local_operation(net.usb)
    check(False)
    net.usb.ok("SYST:REM")
    check(True)
    net.free_session()
    wait_icon(REMOTE_ICON, False)
    tcp = net.tcp()
    assert tcp.query("*OPC?") == "1"
    assert tcp.query('SYST:GTE:STAT? "SCPI","remote"') == "1"
    wait_icon(REMOTE_ICON, True, WHITE)
    st, snap = window_view("icon_remote")
    check_window(st, snap, "remote")
    hold_local()
    uart.wait_for(r"Session released: TCP \(Local\)", 2)
    wait_icon(REMOTE_ICON, False)
    tcp.close()


def test_logging_icon(logging):
    """The red dot shows while Application Logging is on: from its start until its
    last row is written, as the Status Value applicationLogging."""
    logs, _ = logging(SD)
    wait_icon(LOGGING_ICON, False)
    logs.data_to(SD)
    logs.start()
    assert logs.running()
    st = wait_icon(LOGGING_ICON, True, RED)
    local_operation(logs.s)
    goto_page("Core")
    st, snap = window_view("icon_logging")
    check_window(st, snap, "logging")
    logs.s.ok('TEST:DATA:ROW 1,1.5,ON,"x"')
    logs.stop()
    wait_for("logging off", lambda: not logs.running(), 10, 0.05)
    wait_icon(LOGGING_ICON, False)


@needs_network
def test_pc_connected_icon(scpi_board, uart):
    """The PC icon follows pcConnected (read over TCP): deconfigured by the PC (as
    good as unplugged on this board, issue #20), it goes; configured again, it's
    back."""
    net = start_net(scpi_board, uart)
    wait_icon(PC_ICON, True, WHITE)
    net.free_session()
    c = net.tcp()
    set_configuration(0)
    try:
        wait_for("pcConnected 0", lambda: c.status("STORAGE", "pcConnected") == "0", 5)
        wait_icon(PC_ICON, False)
    finally:
        set_configuration(1)
    wait_for("pcConnected 1", lambda: c.status("STORAGE", "pcConnected") == "1", 15)
    wait_icon(PC_ICON, True, WHITE)
    c.close()


@needs_network
def test_ethernet_icon(scpi_board, uart):
    """The Ethernet icon shows with a link and an address: the PHY off hides it,
    on again it's back with the address, and a lease renewal doesn't hide it."""
    net = start_net(scpi_board, uart)
    wait_icon(ETHERNET_ICON, True, WHITE)
    net.usb.ok("DIAG:NETW:LINK 0")
    wait_for("no link", lambda: net.status("link") == "0", 5, 0.05)
    wait_icon(ETHERNET_ICON, False)
    uart.clear()
    net.usb.ok("DIAG:NETW:LINK 1")
    wait_address(uart)
    wait_icon(ETHERNET_ICON, True, WHITE)
    uart.clear()
    net.usb.ok("DIAG:NETW:REN")
    end = time.time() + 5
    while "Lease renewed" not in uart.text:
        assert time.time() < end, "no renewal"
        assert read_state().icons[ETHERNET_ICON].shown, "hidden during the renewal"
    assert read_state().icons[ETHERNET_ICON].shown


@needs_network
def test_ethernet_icon_needs_address(scpi_board, uart):
    """With a link but no DHCP server, there's no address and no Ethernet icon; the
    icon shows once the lease comes."""
    with host_network_down():
        usb: Scpi = scpi_board(unlock=True)
        usb.check_queue_at_end = False  # the No DHCP lease Warning
        net = Net(uart, usb)
        wait_for("a link", lambda: net.status("link") == "1", 10)
        assert net.status("ipAddress") == "0.0.0.0"
        for _ in range(5):
            assert not read_state().icons[ETHERNET_ICON].shown
            time.sleep(0.5)
    wait_address(uart, 30)
    wait_icon(ETHERNET_ICON, True, WHITE)


@pytest.fixture
def ntp_server():
    s = Server()
    yield s
    s.close()


@needs_network
def test_ntp_icon(scpi_board, uart, ntp_server):
    """NTP (white) shows while the time is current: not before the first sync, from
    it on, not while useNtp is OFF, and shown after the sync that follows turning it
    back ON."""
    net = start_net(scpi_board, uart)
    time.sleep(1)
    assert not read_state().icons[NTP_ICON].shown, "NTP before any sync"
    sync(net, ntp_server)
    st = wait_icon(NTP_ICON, True, WHITE)
    assert st.icons[NTP_ICON].text == "NTP"
    net.set("useNtp", "OFF")
    wait_icon(NTP_ICON, False)
    uart.clear()
    net.set("useNtp", "ON")
    uart.wait_for(SYNC_RE, 5)
    wait_icon(NTP_ICON, True, WHITE)


@needs_network
def test_ntp_icon_stale(scpi_board, uart, ntp_server):
    """With ntpUpdateInterval 1 min and a server that stops answering, NTP shows
    until 2 min after the last good sync and is gone by 0.5 s after that. Takes
    about 2.5 minutes."""
    net = start_net(scpi_board, uart)
    net.set("ntpUpdateInterval", "1")
    sync(net, ntp_server)
    synced = time.time()  # just after the sync: the hide is due by synced + 120 s
    ntp_server.reply = lambda packet: None
    wait_icon(NTP_ICON, True, WHITE)
    time.sleep(max(0.0, synced + 118 - time.time()))
    assert read_state().icons[NTP_ICON].shown, "gone before 2 min"
    st = wait_icon(NTP_ICON, False, timeout=synced + 120 + ICON_S - time.time())
    assert not st.icons[NTP_ICON].shown
    net.usb.errors()  # NTP sync failed (203)


def volume_icon(spec, colour: int | None, pc_shown: bool = True) -> UiState:
    """The Volume's icon shown in `colour`, or hidden (None); the PC icon as it was."""
    st = wait_icon(VOLUME_ICON[spec.name], colour is not None, colour)
    assert st.icons[PC_ICON].shown == pc_shown, "the PC icon changed"
    return st


@each_volume
def test_volume_icon(erasable, spec):
    """A Volume's icon: hidden while Absent; white while GTE has it (Mounting, GTE,
    Formatting); green while the PC has it (PC Access on, then Releasing); red when
    Unusable; hidden with PC Access on and the medium gone. The PC icon doesn't
    change. Erases the medium."""
    v: Vol = erasable(spec)
    slot = VOLUME_ICON[spec.name]
    volume_icon(spec, WHITE)
    v.detect(False)
    v.wait_state("Absent", 5)
    volume_icon(spec, None)
    v.detect(True)
    wait_for("not Absent", lambda: v.state != "Absent", 10, 0.05)
    volume_icon(spec, WHITE)
    v.wait_state("GTE")
    volume_icon(spec, WHITE)
    # The PC's: green, also while it's being given back
    v.give()
    v.wait_state("PC", 5)
    volume_icon(spec, GREEN)
    local_operation(v.s)
    goto_page("Core")
    st, snap = window_view(f"icon_{spec.prefix}_pc")
    check_window(st, snap, "PC Access")
    assert snap.count(GREEN, *icon_slot(slot)) > 3
    v.pc_access(False)
    v.wait_state("Releasing", 1)
    volume_icon(spec, GREEN)
    v.unmount()
    v.wait_state("GTE")
    volume_icon(spec, WHITE)
    # Unusable: no filesystem
    v.wait_medium(False)  # Linux has seen the PC lose it
    v.pc_access(True)
    dev = v.raw()
    v.unmount()
    with open(dev, "r+b", buffering=0) as f:
        f.write(bytes(MIB))
        os.fsync(f.fileno())
    v.pc_access(False)
    v.wait_state("Unusable: no filesystem")
    volume_icon(spec, RED)
    v.s.errors()  # its Warning
    # Formatting, then GTE's again
    v.start_format()
    wait_for("Formatting", lambda: v.state == "Formatting", 5, 0.05)
    volume_icon(spec, WHITE)
    if spec is USB:  # long enough to see: the icons over the progress overlay
        wait_state(lambda x: x.dialog == PROGRESS, 3, "the progress overlay")
        st, snap = window_view("icons_over_progress")
        assert st.dialog == PROGRESS
        check_window(st, snap, "progress overlay")
    v.wait_format()
    v.restore_marker()
    v.wait_state("GTE")
    volume_icon(spec, WHITE)
    # PC Access on and the medium gone: hidden
    v.pc_access(True)
    v.wait_state("PC", 5)
    v.detect(False)
    v.wait_state("Absent", 5)
    volume_icon(spec, None)
    v.detect(True)
    v.pc_access(False)
    v.wait_state("GTE")


def test_pc_access_icon(scpi_board):
    """PC Access turns the medium's own icon green, and back to white when it goes
    off; the PC icon doesn't change."""
    s = open_lcd(scpi_board, unlock=True)
    vols = [Vol(s, spec).ready() for spec in (SD, USB)]
    goto_page("Core")
    for v in vols:
        volume_icon(v.spec, WHITE)
        v.pc_access(True)
        v.wait_state("PC", 5)
        volume_icon(v.spec, GREEN)
        v.pc_access(False)
        v.wait_state("GTE")
        volume_icon(v.spec, WHITE)


def test_temperature_slot_reserved(scpi_board):
    """Slot 8 (the Warning temperature, drawn by issue #52) is always empty, also
    while Warnings are active."""
    s = open_lcd(scpi_board)
    goto_page("Core")
    s.warn(1)
    st = wait_state(
        lambda x: x.popup_code == 0 and x.icons[WARNINGS_ICON].shown, 4, "1"
    )
    st, snap = window_view("icon_temperature")
    assert not st.icons[TEMPERATURE_ICON].shown
    assert snap.non_background(*icon_slot(TEMPERATURE_ICON)) == 0
    s.ok("TEST:WARN:CLE 1")


def test_warning_icon(scpi_board):
    """The Warnings icon (amber) appears only while Warnings are active, with how
    many: 1, 2 and 8; hidden once all are cleared."""
    s = open_lcd(scpi_board)
    goto_page("Core")
    st, snap = window_view("icon_warnings_none")
    assert not st.icons[WARNINGS_ICON].shown
    assert snap.count(AMBER, *ICON_WINDOW) == 0
    s.warn(1)
    st = wait_state(lambda x: x.icons[WARNINGS_ICON].text == "1", 1, "the count 1")
    assert st.icons[WARNINGS_ICON].shown and st.icons[WARNINGS_ICON].colour == AMBER
    s.warn(2)
    wait_state(lambda x: x.icons[WARNINGS_ICON].text == "2", 1, "the count 2")
    s.warn(*range(3, 9))
    wait_state(
        lambda x: x.icons[WARNINGS_ICON].text == "8" and x.popup_code == 0,
        30,
        "the count 8, popups done",
    )
    st, snap = window_view("icon_warnings_eight")
    check_window(st, snap, "8 Warnings")
    assert snap.count(AMBER, *icon_slot(WARNINGS_ICON)) > 10
    for n in range(1, 9):
        s.ok(f"TEST:WARN:CLE {n}")
    wait_icon(WARNINGS_ICON, False, timeout=1)
    st, snap = window_view("icon_warnings_cleared")
    assert snap.count(AMBER, *ICON_WINDOW) == 0


@needs_network
@pytest.mark.manual
def test_manual_icon_window_looks_right(scpi_board, uart, ntp_server):
    """A person checks how the Icon Window looks with as many icons on as possible
    (REM, Application Logging, PC, Ethernet, NTP, the SD card green, the USB stick
    white, 3 Warnings), on a Service page and on an Application page. At each one,
    press Soft Key 1 if it looks right, Soft Key 4 if not. Look for: legible glyphs
    and text, even spacing, the right colours, nothing cut off at the edges."""
    net = start_net(scpi_board, uart)
    s = net.usb
    sync(net, ntp_server)
    sd = Vol(s, SD).ready()
    Vol(s, USB).ready()
    s.set_parameter("STORAGE", "applicationLoggingToUsb", "ON")
    s.ok("TEST:DATA:STAR 4")
    sd.pc_access(True)
    s.warn(1, 2, 3)
    verdicts = {}
    for page in ("Storage", "Test page A"):
        local_operation(s)
        goto_page(page)
        s.ok("SYST:REM")
        wait_state(lambda x: x.popup_code == 0, 10, "the popups done")
        print(f"\nThe Icon Window on {page}: 9 slots, the thermometer's empty")
        verdicts[page] = wait_real_key()
    s.ok("TEST:DATA:STOP")
    sd.pc_access(False)
    for n in (1, 2, 3):
        s.ok(f"TEST:WARN:CLE {n}")
    bad = [k for k, v in verdicts.items() if v != 1]
    assert not bad, f"looked wrong: {bad}"
