"""What is about several Services at once: each goes on working while another is busy.
(The rest of their tests are with the Service they most exercise.)"""

import datetime
import shutil
import time
from functools import partial

import pytest

from conftest import APP, TEST_ENV, TEST_PRODUCT, TEST_VERSION, board_uid
from lcd import (
    goto_page,
    local_operation,
    open_lcd,
    press,
    presses,
    read_state,
    wait_page,
    wait_state,
)
from log_common import (
    check_tasks,
    fetch,
    gte_folder,
    logging,
    lost_code,
    small_volume,
)
from net_common import TcpScpi, needs_network, start_net, wait_for
from storage_common import (
    MIB,
    SD,
    USB,
    VOLUMES,
    Vol,
    erasable,
    storage,
    wait_until,
)
from test_application_logging import when
from test_i2c import EEPROM, data
from test_log_folders import fill, limit_of, reboot
from test_ntp import Server
from test_storage_pc import Busy, both
from test_web_server import Load
from web_common import assert_healthy, web

# fixtures
__all__ = ["both", "erasable", "logging", "storage", "web"]
pytestmark = [pytest.mark.hardware, pytest.mark.integration1]


@pytest.fixture
def lcd(scpi_board):
    """lcd(scenario="normal", ...) -> Scpi, once the first page shows (open_lcd)."""
    return partial(open_lcd, scpi_board)


def test_ui_survives_update_storm(lcd, uart):
    """Two tasks change Status Values at ~1 kHz for 20 s while keys are pressed:
    no Fatal Error, no watchdog reset, flushes keep completing, and the page shows
    the final values, as SCPI gives them."""
    s = lcd()
    goto_page("Test Application")
    before = read_state()
    uart.clear()
    s.ok("TEST:STR 20000")
    end = time.time() + 20
    flushes = []
    while time.time() < end:
        presses([3, 2])  # scroll down and back up on the long page
        flushes.append(read_state().flushes)
    end = time.time() + 5
    while s.query("TEST:STR?") == "1":
        assert time.time() < end, "the storm didn't finish"
        time.sleep(0.1)
    assert "FATAL" not in uart.text, "Fatal Error during the storm"
    assert "GTE boot" not in uart.text, "the board reset during the storm"
    assert flushes[0] > before.flushes and flushes[-1] > flushes[0], "flushes stalled"
    a, b = s.status(APP, "stormA"), s.status(APP, "stormB")
    st = wait_state(
        lambda s: s.row("Storm A") == a and s.row("Storm B") == b,
        1.5,
        "the final storm values",
    )
    assert st.dma_errors == 0
    assert int(a) > 15000 and int(b) > 15000, f"storm too slow: {a}, {b}"


def test_cdc_soak(scpi):
    """2,000 back-to-back queries: every reply complete and correct."""
    idn = f"M0WUT,{TEST_PRODUCT},{board_uid()},{TEST_VERSION}"
    bad = []
    t0 = time.time()
    for i in range(2000):
        q, want = ("*IDN?", idn) if i % 2 else ("SYST:ERR:COUN?", "0")
        reply = scpi.query(q)
        if reply != want:
            bad.append((i, reply))
    assert not bad, f"{len(bad)} bad replies, first {bad[:3]}"
    print(f"2000 queries in {time.time() - t0:.1f} s")


def test_bus_shared_between_tasks(scpi_board):
    """20 s of EEPROM reads and config saves in the SCPI task, with another task
    reading the TMP102 all the time: every value is right."""
    s = scpi_board(env=TEST_ENV)
    s.ok("TEST:BUS:STR 20000")
    end, n = time.time() + 19, 0
    while time.time() < end:
        assert data(s, EEPROM, 2, 0x7FFA, 2) == "2948"
        if n % 50 == 0:  # each save writes a few bytes: keep them few
            s.set_parameter(APP, "count", "20" if n % 100 else "25")
        n += 1
    time.sleep(1.5)
    running, reads, wrong = s.query("TEST:BUS:STR?").split(",")
    assert (running, wrong) == ("0", "0")
    assert int(reads) > 5000 and n > 500, (reads, n)


def test_cleanup_responsive(logging, uart):
    """Deleting a folder of 1,000 files during a run: no row lost and no missed
    check-in."""
    logs, v = logging(SD)
    small_volume(v)
    logs.wait_folder(SD)
    limit = limit_of(v)
    logs.debug_to()  # nothing written before the next boot
    where = v.give()
    shutil.rmtree(gte_folder(where))
    many = gte_folder(where) / "0001"
    many.mkdir(parents=True)
    for i in range(1000):
        (many / f"file with a long name {i}.csv").write_bytes(b"x" * 4096)
    fill(where, "other.bin", limit // 2 * 3)
    v.take()
    logs, v = reboot(logging, v)
    logs.data_to(SD)
    logs.start(8)
    logs.rate(200, 15000)
    assert logs.wait_rate(100) == (15000, 0)
    logs.stop()
    # 95 to 135 s, steadily, depending on the card's own state
    wait_until("room made", lambda: "0001" not in v.listing("GTE"), 240, 1)
    assert logs.s.status("STORAGE", "rowsLost") == "0"
    check_tasks(uart)


@needs_network
def test_clock_held(logging, uart):
    """A clock correction during Application Logging waits: the rows' times have no
    jump. It's applied on stop, on *RST, and when the last Volume is lost."""
    logs, v = logging(SD)
    s = logs.s
    server = Server()
    try:
        wait_for(
            "an address",
            lambda: s.status("NETWORK", "ipAddress").strip('"') != "0.0.0.0",
            30,
        )
        logs.data_to(SD)
        for i, how in enumerate(("TEST:DATA:STOP", "*RST")):
            server.offset = i * 86400.0
            s.set_parameter("NETWORK", "useNtp", "OFF")
            logs.start()
            s.ok('TEST:DATA:ROW 1,1.0,ON,"before"')
            s.set_parameter("NETWORK", "ntpServer", f'"{server.name}"')
            seen = len(server.requests)
            s.set_parameter("NETWORK", "useNtp", "ON")
            wait_for("a sync", lambda: len(server.requests) > seen, 10)
            time.sleep(1)
            s.ok('TEST:DATA:ROW 2,1.0,ON,"after"')
            s.write(how)
            wait_for("stopped", lambda: not logs.running(), 5)
            (data,) = fetch(v, f"{logs.wait_folder(SD)}/data_{2 * i + 1:03d}.csv")
            before, after = (when(r[0]) for r in data.rows)
            assert 0 < (after - before).total_seconds() < 30
            logs.start()
            s.ok('TEST:DATA:ROW 3,1.0,ON,"corrected"')
            logs.stop()
            logs.s.ok("*OPC")
            (log,) = fetch(v, f"{logs.wait_folder(SD)}/log.csv")
            last = when(log.rows[-1][0]).timestamp()
            target = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
            expected = target.timestamp() + server.offset
            assert abs(last - expected) < 30
            s.ok("*CLS")
        server.offset = 5 * 86400.0
        s.set_parameter("NETWORK", "useNtp", "OFF")
        logs.start()
        seen = len(server.requests)
        s.set_parameter("NETWORK", "useNtp", "ON")
        wait_for("a sync", lambda: len(server.requests) > seen, 10)
        uart.wait_for("correction held back", 3)
        uart.clear()
        v.detect(False)
        uart.wait_for("Held clock correction applied", 5)
        wait_until("off", lambda: not logs.running(), 5)
        assert [code for code, _ in s.errors()] == [lost_code(SD)]
        v.detect(True)
        v.ready()
    finally:
        s.set_parameter("NETWORK", "useNtp", "OFF")
        server.close()


def test_services_run_during_format(erasable, uart):
    """While the USB stick is formatted, SCPI answers in < 250 ms, the LCD goes on being
    drawn, the SD card works, and no Service misses a check-in."""
    v = erasable(USB)
    other = Vol(v.s, SD).ready()
    first = read_state()
    v.start_format()
    other.start("APP", "T-during.bin", MIB, 3)
    slowest = 0.0
    while v.progress()[0] == "RUNNING":
        t0 = time.time()
        assert v.s.query("*IDN?").startswith("M0WUT,")
        slowest = max(slowest, time.time() - t0)
    last = read_state()
    assert v.progress() == ("OK", 100)
    v.restore_marker()
    assert other.wait_job().error == "OK"
    other.remove("T-during.bin")
    assert slowest < 0.25, f"slowest reply {slowest * 1000:.0f} ms"
    assert last.flushes > first.flushes and last.now_ms > first.now_ms
    check_tasks(uart)


def test_scpi_during_transfers(both):
    """While both drives are busy, every *IDN? on USB is answered in < 250 ms."""
    s = both[0].s
    busy = Busy(both)
    slowest = 0.0
    end = time.time() + 20
    while time.time() < end:
        t0 = time.time()
        assert s.query("*IDN?").startswith("M0WUT,")
        slowest = max(slowest, time.time() - t0)
    busy.finish()
    for v in both:
        v.take()
    print(f"slowest reply {slowest * 1000:.0f} ms")
    assert slowest < 0.25


@needs_network
def test_tcp_scpi_during_transfers(scpi_board, uart):
    """The same over TCP."""
    n = start_net(scpi_board, uart)
    vols = [Vol(n.usb, spec).ready() for spec in VOLUMES]
    busy = Busy(vols)
    n.free_session()
    c = n.tcp()
    slowest = 0.0
    end = time.time() + 20
    while time.time() < end:
        t0 = time.time()
        assert c.query("*IDN?").startswith("M0WUT,")
        slowest = max(slowest, time.time() - t0)
    busy.finish()
    for v in vols:
        v.unmount()
    c.close()
    print(f"slowest reply {slowest * 1000:.0f} ms")
    assert slowest < 0.25


def test_lcd_during_transfers(both):
    """While both drives are busy, key presses act and frames are flushed."""
    wait_page()
    local_operation(both[0].s)
    busy = Busy(both)
    press(4)  # an Application page: keep the legend up
    first = read_state()
    for _ in range(5):
        before = read_state()
        press(1)
        assert read_state().page_index != before.page_index
    last = read_state()
    busy.finish()
    for v in both:
        v.take()
    assert last.flushes > first.flushes and last.dma_errors == 0


def test_scpi_during_requests(web):
    """With two clients requesting as fast as they can, SCPI answers within 250 ms, on
    USB and then on TCP, and a Soft Key still changes the LCD's page."""
    idn = web.usb.query("*IDN?")
    with Load(web.ip, "/lib/uplot.js") as a, Load(web.ip, "/api/services") as b:
        worst = 0.0
        for _ in range(100):
            start = time.time()
            assert web.usb.query("*IDN?") == idn
            worst = max(worst, time.time() - start)
        assert worst < 0.25
        local_operation(web.usb)
        before = read_state().page_index
        press(1)
        assert read_state().page_index == before + 1
        web.net.free_session()
        tcp = TcpScpi(web.ip)
        for _ in range(100):
            start = time.time()
            assert tcp.query("*IDN?") == idn
            worst = max(worst, time.time() - start)
        tcp.close()
        assert worst < 0.25
    assert not a.error and not b.error
    assert a.count > 5 and b.count > 5
    assert_healthy(web.uart)


def test_log_written_during_requests(web):
    """Three clients requesting as fast as they can for 30 s, with lines logged all the
    time: the Debug log's SD card and USB stick carry on (no I/O Warning), and no
    check-in is missed."""
    paths = ("/lib/uplot.js", "/api/services", "/api/summary")
    with (
        Load(web.ip, paths[0]) as a,
        Load(web.ip, paths[1]) as b,
        Load(web.ip, paths[2]) as c,
    ):
        end = time.time() + 30
        n = 0
        while time.time() < end:
            n += 1
            web.usb.write(f'SYST:GTE:PAR "TEST_AUX","rate",{n % 100 + 1}')
            assert web.usb.query("*OPC?") == "1"
    assert not (a.error or b.error or c.error)
    assert web.usb.errors() == []
    assert_healthy(web.uart)
