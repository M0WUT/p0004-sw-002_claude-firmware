"""Application Logging (Build: Storage - Debug log and Application Logging, issue #48):
the test Application declares columns and pushes rows; Core writes data_NNN.csv."""

import datetime
import shutil
import time

import pytest

from conftest import reset_board
from log_common import (
    NO_VOLUME,
    OPER_LOGGING,
    ROWS_LOST,
    check_tasks,
    data_id,
    fetch,
    logging,
    lost_code,
    names,
    rate_row,
)
from net_common import needs_network, wait_for
from storage_common import SD, USB, VOLUMES, Vol, each_volume, wait_until
from test_ntp import Server

__all__ = ["logging"]
pytestmark = pytest.mark.hardware

ROWS = [
    ('1,1.5,ON,"plain"', ["1", "1.500", "1", "plain"]),
    ('-2,-0.0625,OFF,"a,b"', ["-2", "-0.062", "0", "a,b"]),
    (
        '9223372036854775807,1.0,ON,"say ""hi"""',
        ["9223372036854775807", "1.000", "1", 'say "hi"'],
    ),
]


def when(text: str) -> datetime.datetime:
    return datetime.datetime.fromisoformat(text)


@each_volume
def test_data_file(logging, spec):
    """data_001.csv: the header with the run's parameters, a column row with units, and
    exactly the rows pushed, each with its time."""
    logs, v = logging(spec)
    logs.data_to(spec)
    logs.start()
    for command, _ in ROWS:
        logs.s.ok(f"TEST:DATA:ROW {command}")
    logs.stop()
    folder = logs.wait_folder(spec)
    (data,) = fetch(v, f"{folder}/data_001.csv")
    assert data.columns == ["Timestamp", "Index", "Voltage (V)", "Locked", "Note"]
    assert [r[1:] for r in data.rows] == [expected for _, expected in ROWS]
    times = [when(r[0]) for r in data.rows]
    assert times == sorted(times)
    assert when(data.value("Start time")) <= times[0]
    assert data.value("Averaging") == "16"
    assert data.value("Title") == 'Say "hi", twice'
    assert data.value("Serial number") == logs.s.query("*IDN?").split(",")[2]


def test_second_run(logging):
    """The next run is data_002.csv; after a restart, data_001.csv in a new folder."""
    logs, v = logging(SD)
    logs.data_to(SD)
    for i in range(2):
        logs.start()
        logs.s.ok(f'TEST:DATA:ROW {i},1.0,ON,""')
        logs.stop()
    first = logs.wait_folder(SD)
    a, b = fetch(v, f"{first}/data_001.csv", f"{first}/data_002.csv")
    assert [a.rows[0][1], b.rows[0][1]] == ["0", "1"]
    logs, v = logging(SD)
    logs.data_to(SD)
    logs.start()
    logs.stop()
    second = logs.wait_folder(SD)
    assert second != first
    assert "data_001.csv" in names(v, second)


def test_both_destinations(logging):
    """With both Volumes enabled, both files hold the same rows."""
    logs, sd, usb = logging(SD, USB)
    logs.data_to(SD, USB)
    logs.start(8)
    logs.rate(100, 300)
    assert logs.wait_rate(10) == (300, 0)
    logs.stop()
    (a,) = fetch(sd, f"{logs.wait_folder(SD)}/data_001.csv")
    (b,) = fetch(usb, f"{logs.wait_folder(USB)}/data_001.csv")
    assert a.rows == b.rows and len(a.rows) == 300
    assert [r[1:] for r in a.rows] == [rate_row(i) for i in range(300)]


def test_row_wrong_shape(logging):
    """A row with the wrong number or type of values is refused and not written."""
    logs, v = logging(SD)
    logs.data_to(SD)
    logs.start()
    for bad in ("1", '1,1.0,ON,"x",5', '1,1,ON,"x"', '"1",1.0,ON,"x"', "1,1.0,ON,2"):
        logs.refused(f"TEST:DATA:ROW {bad}", "Row refused")
    logs.refused('TEST:DATA:ROW 1,1.0e300,ON,"too long"', "Row refused")
    logs.s.ok('TEST:DATA:ROW 1,1.0,ON,"good"')
    logs.stop()
    (data,) = fetch(v, f"{logs.wait_folder(SD)}/data_001.csv")
    assert [r[4] for r in data.rows] == ["good"]


def test_while_off_and_twice(logging):
    """Off: a row is refused and stopping does nothing. On: a second start is refused
    and the first run goes on."""
    logs, v = logging(SD)
    logs.data_to(SD)
    logs.refused('TEST:DATA:ROW 1,1.0,ON,"x"', "Row refused")
    logs.stop()
    assert not logs.running()
    logs.start()
    logs.refused("TEST:DATA:STAR 4", "already on")
    logs.s.ok('TEST:DATA:ROW 1,1.0,ON,"still going"')
    assert logs.running()
    logs.stop()
    (data,) = fetch(v, f"{logs.wait_folder(SD)}/data_001.csv")
    assert [r[4] for r in data.rows] == ["still going"]


def test_defaults(logging):
    """Neither Volume is enabled for Application Logging by default."""
    logs, _ = logging(SD)
    for spec in VOLUMES:
        assert logs.s.parameter("STORAGE", data_id(spec)) == "0"


def test_start_refused_none_enabled(logging):
    """No Volume enabled: a Warning, and the Application refuses the command that
    would have started it, with -221. The next good start clears the Warning."""
    logs, _ = logging(SD)
    logs.s.write("TEST:DATA:STAR 4")
    errors = dict(logs.s.errors())
    assert set(errors) == {NO_VOLUME, -221}
    assert "No Volume is enabled" in errors[-221]
    assert logs.s.warnings_active()
    assert not logs.running()
    logs.data_to(SD)
    logs.start()
    assert not logs.s.warnings_active()
    logs.stop()


@each_volume
@pytest.mark.parametrize("why", ["missing", "pc_access"])
def test_start_refused(logging, spec, why):
    """A Volume enabled for it is missing or has PC Access on: refused, naming it, with
    no file made on either Volume and no Warning."""
    other = USB if spec is SD else SD
    logs, v, v2 = logging(spec, other)
    logs.data_to(SD, USB)
    folder2 = logs.wait_folder(other)
    if why == "missing":
        v.detect(False)
        v.wait_state("Absent")
    else:
        v.give()
    logs.refused(
        "TEST:DATA:STAR 4",
        spec.label,
        "missing" if why == "missing" else "PC Access",
    )
    assert not logs.running()
    assert not logs.s.warnings_active()
    time.sleep(0.5)
    assert not [n for n in names(v2, folder2) if n.startswith("data")]
    # the first is fine by itself
    logs.data_to(other)
    logs.start()
    logs.stop()


@each_volume
def test_pc_access_and_format_refused(logging, spec):
    """While running to a Volume: PC Access and Format are refused (-221) and nothing
    changes. Allowed on the other Volume, and once stopped."""
    other = USB if spec is SD else SD
    logs, v, v2 = logging(spec, other)
    v.require_test_media()
    logs.data_to(spec)
    logs.start()
    name = f"{spec.prefix}PcAccess"
    logs.refused(f'SYST:GTE:PAR "STORAGE","{name}",ON', "Application Logging")
    assert logs.s.parameter("STORAGE", name) == "0"
    logs.refused(f'SYST:GTE:STOR:FORM {spec.name},"ERASE"', "Application Logging")
    assert v.state == "GTE"
    v2.give()
    v2.take()
    logs.s.ok('TEST:DATA:ROW 1,1.0,ON,"undisturbed"')
    logs.stop()
    (data,) = fetch(v, f"{logs.wait_folder(spec)}/data_001.csv")
    assert [r[4] for r in data.rows] == ["undisturbed"]
    # a run after that folder is gone starts at 001 again
    where = v.give()
    shutil.rmtree(where / "GTE")
    v.take()
    logs.start()
    logs.stop()
    folder = logs.wait_folder(spec)
    wait_until("data_001.csv", lambda: "data_001.csv" in names(v, folder), 5)


def test_oper_bit(logging):
    """STAT:OPER bit 8: condition follows start and stop, the event latches once and
    clears when read, the summary works, and bits 9-12 are left alone."""
    logs, _ = logging(SD)
    s = logs.s
    logs.data_to(SD)
    s.ok("TEST:OPER 1")
    s.query("STAT:OPER?")
    s.write("STAT:OPER:ENAB 256")
    assert not logs.running()
    others = int(s.query("STAT:OPER:COND?"))
    logs.start()
    assert logs.running()
    assert int(s.query("STAT:OPER:COND?")) == others | OPER_LOGGING
    assert int(s.query("*STB?")) & 128
    assert int(s.query("STAT:OPER?")) == OPER_LOGGING
    assert int(s.query("STAT:OPER?")) == 0
    assert not int(s.query("*STB?")) & 128
    logs.stop()
    assert not logs.running()
    assert int(s.query("STAT:OPER:COND?")) == others
    assert int(s.query("STAT:OPER?")) == 0
    s.ok("TEST:OPER 0")


def test_rst_stops(logging, uart):
    """*RST: every row is written and the file closed, then the Application's reset hook
    runs. No Config Parameter changes."""
    logs, v = logging(SD)
    logs.data_to(SD)
    logs.set("logFlushInterval", "60")
    logs.start(8)
    logs.rate(1000, 500)
    assert logs.wait_rate(10) == (500, 0)
    logs.s.write("*RST")
    assert not logs.running()
    uart.wait_for(r"Reset hook called", 2)
    assert logs.s.parameter("STORAGE", data_id(SD)) == "1"
    assert logs.s.parameter("STORAGE", "logFlushInterval") == "60"
    logs.s.close()
    logs.s.check_queue_at_end = False
    logs, v = logging(SD, config=None)
    # The board was reset, with no clean close: what *RST wrote is there
    number = logs.number(SD)
    (data,) = fetch(v, f"GTE/{number - 1:04d}/data_001.csv")
    assert len(data.rows) == 500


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


def test_switch_changed_while_running(logging):
    """Changing the switches during a run affects the next one only."""
    logs, sd, usb = logging(SD, USB)
    logs.data_to(SD)
    logs.start()
    logs.data_to(USB)
    logs.s.ok('TEST:DATA:ROW 1,1.0,ON,"to SD"')
    logs.stop()
    logs.start()
    logs.s.ok('TEST:DATA:ROW 2,1.0,ON,"to USB"')
    logs.stop()
    folder_sd, folder_usb = logs.wait_folder(SD), logs.wait_folder(USB)
    (a,) = fetch(sd, f"{folder_sd}/data_001.csv")
    (b,) = fetch(usb, f"{folder_usb}/data_001.csv")
    assert (a.rows[0][4], b.rows[0][4]) == ("to SD", "to USB")
    assert "data_002.csv" not in names(sd, folder_sd)


@each_volume
def test_flush_data(logging, spec):
    """Reset without warning in the middle of a run: every row older than 1.5 flush
    intervals is there, whole, and GTE and Linux both mount the Volume. (A cluster
    allocated after the last flush may be left over, as FAT allows.)"""
    logs, v = logging(spec)
    logs.data_to(spec)
    logs.set("logFlushInterval", "2")
    folder = logs.wait_folder(spec)
    logs.start(8)
    logs.rate(50, 100000)
    time.sleep(8)
    pushed = int(logs.s.query("TEST:DATA:RATE?").split(",")[1])
    logs.s.check_queue_at_end = False
    logs.s.close()
    reset_board()
    logs, v = logging(spec)
    where = v.give()
    raw = (where / folder / "data_001.csv").read_bytes()
    v.take()
    whole = raw[: raw.rindex(b"\r\n") + 2].decode().split("\r\n")[:-1]
    rows = [line.split(",") for line in whole if not line.startswith("#")][1:]
    assert len(rows) >= pushed - 50 * 3
    assert [r[1:] for r in rows] == [rate_row(i) for i in range(len(rows))]


def test_throughput(logging, uart):
    """100 rows/s of 8 columns to both Volumes for 60 s, with the Debug log on: no row
    lost, all in order, SCPI answers within 200 ms, no missed check-in."""
    logs, sd, usb = logging(SD, USB)
    logs.data_to(SD, USB)
    logs.start(8)
    logs.rate(100, 6000)
    worst = 0.0
    end = time.time() + 60
    while time.time() < end:
        start = time.time()
        logs.s.query("*IDN?")
        worst = max(worst, time.time() - start)
        time.sleep(0.05)
    assert logs.wait_rate(20) == (6000, 0)
    logs.stop()
    assert logs.s.status("STORAGE", "rowsLost") == "0"
    for v, spec in ((sd, SD), (usb, USB)):
        (data,) = fetch(v, f"{logs.wait_folder(spec)}/data_001.csv")
        assert [r[1:] for r in data.rows] == [rate_row(i) for i in range(6000)]
    assert worst < 0.2
    check_tasks(uart)


def test_rows_lost_warning(logging, uart):
    """Rows pushed far too fast: one Warning, the lost ones counted, and the file still
    parses, with the rest in order."""
    logs, v = logging(SD)
    logs.data_to(SD)
    logs.start(8)
    logs.rate(100000, 30000)
    pushed, refused = logs.wait_rate(60)
    logs.s.write("TEST:DATA:STOP")
    assert (pushed, refused) == (30000, 0)
    lost = int(logs.s.status("STORAGE", "rowsLost"))
    codes = [code for code, _ in logs.s.errors()]
    (data,) = fetch(v, f"{logs.wait_folder(SD)}/data_001.csv")
    index = [int(r[1]) for r in data.rows]
    assert index == sorted(set(index))
    assert len(index) + lost == 30000
    if not lost:
        pytest.fail("the card kept up: nothing was lost, so nothing was tested")
    assert codes == [ROWS_LOST]
    check_tasks(uart)


@each_volume
def test_destination_lost(logging, uart, spec):
    """A Volume removed (simulated, see #64) during a run: a Warning, the Application is
    told, the other has every row; then that one too: off. Put back: still off."""
    other = USB if spec is SD else SD
    logs, v, v2 = logging(spec, other)
    s = logs.s
    logs.data_to(SD, USB)
    logs.start(8)
    logs.rate(50, 400)
    time.sleep(2)
    v.detect(False)
    assert logs.wait_rate(15) == (400, 0)
    wait_until("told", lambda: s.query("TEST:DATA:LOST?") != '""', 3)
    assert s.query("TEST:DATA:LOST?") == f'"{spec.label}:1;"'
    assert logs.running()
    assert lost_code(spec) in [code for code, _ in s.errors()]
    time.sleep(0.5)
    v2.detect(False)
    wait_until("off", lambda: not logs.running(), 5)
    told = f'"{spec.label}:1;{other.label}:0;"'
    wait_until("told", lambda: s.query("TEST:DATA:LOST?") == told, 3)
    assert lost_code(other) in [code for code, _ in s.errors()]
    for vol in (v, v2):
        vol.detect(True)
        vol.ready()
    time.sleep(1)
    assert not logs.running()
    check_tasks(uart)


@each_volume
def test_destination_lost_no_gap(logging, spec):
    """The Volume that stays gets every row of the run the other was removed from."""
    other = USB if spec is SD else SD
    logs, v, v2 = logging(spec, other)
    logs.data_to(SD, USB)
    folder2 = logs.wait_folder(other)
    logs.start(8)
    logs.rate(50, 300)
    time.sleep(2)
    v.detect(False)
    assert logs.wait_rate(15) == (300, 0)
    logs.s.write("TEST:DATA:STOP")
    assert [code for code, _ in logs.s.errors()] == [lost_code(spec)]
    (data,) = fetch(v2, f"{folder2}/data_001.csv")
    assert [r[1:] for r in data.rows] == [rate_row(i) for i in range(300)]
    v.detect(True)
    v.ready()


@pytest.mark.manual
@each_volume
def test_destination_lost_physical(logging, spec):
    """As test_destination_lost, with a person pulling the medium out."""
    other = USB if spec is SD else SD
    logs, v, _ = logging(spec, other)
    logs.data_to(SD, USB)
    logs.start(8)
    logs.rate(50, 100000)
    input(f"\nPull the {spec.label} out, then press Enter")
    wait_until("told", lambda: spec.label in logs.s.query("TEST:DATA:LOST?"), 5)
    assert logs.running()
    logs.stop()
    logs.s.errors()
    input(f"\nPut the {spec.label} back, then press Enter")
    Vol(logs.s, spec).ready()
    assert not logs.running()


def test_debug_log_doesnt_block_pc_access(logging):
    """PC Access is allowed while only the Debug log is being written."""
    logs, v = logging(SD)
    logs.wait_folder(SD)
    v.give()
    v.take()
