"""Application Logging (Build: Storage - Debug log and Application Logging, issue #48):
the test Application declares columns and pushes rows; Core writes data_NNN.csv."""

import datetime
import shutil
import time

import pytest

from gte_fixtures import reset_board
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
from storage_common import MIB, SD, USB, VOLUMES, Vol, each_volume, wait_until
from test_scpi_diag import stalls

__all__ = ["logging"]
pytestmark = [pytest.mark.hardware, pytest.mark.storage2, pytest.mark.test_app]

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
    """Logs three rows from the test Application to the Volume below and reads
    data_001.csv as a PC: the header has the run's details (start time, averaging, a
    title with quotes, serial number), then a column row with units, then exactly the
    rows pushed, each with its time, in order.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |

    Application Logging is from issue #48."""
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
    """Logs two runs in one boot, then one after a restart: the runs are data_001.csv
    and data_002.csv, and after the restart data_001.csv in a new folder."""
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
    """Logs 300 rows at 100 a second to both Volumes: both files hold the same 300 rows,
    in order."""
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
    """Pushes rows with the wrong number or types of values, and a number too long to
    write: each is refused and not written, and a good row after them is."""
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
    """Pushes a row and stops before starting, then starts twice: while off, the row is
    refused and stopping does nothing; a second start is refused and the first run
    carries on."""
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
    """Reads STORAGE's Application Logging switches: neither Volume is enabled by
    default."""
    logs, _ = logging(SD)
    for spec in VOLUMES:
        assert logs.s.parameter("STORAGE", data_id(spec)) == "0"


def test_start_refused_none_enabled(logging):
    """Starts Application Logging with no Volume enabled: a Warning is raised and the
    Application's start command is refused with -221 "No Volume is enabled"; the next
    good start clears the Warning."""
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
    """With both Volumes enabled, makes the Volume below unavailable as shown and starts
    Application Logging: the start is refused, naming the Volume, with no data file made
    on either Volume and no Warning.

    | Case | Why the Volume is unavailable | Volume |
    |---|---|---|
    | missing-sd | removed | the SD card |
    | missing-usb | removed | the USB stick |
    | pc_access-sd | PC Access on | the SD card |
    | pc_access-usb | PC Access on | the USB stick |
    """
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
    """While Application Logging runs to the Volume below, asks for PC Access and a
    Format of it: both are refused with -221 and nothing changes; PC Access on the other
    Volume works, and once stopped the Volume can be used as normal.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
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
    """Starts and stops Application Logging, reading the OPERation register over SCPI:
    bit 8 is set in the condition register while running, the event latches once and
    clears when read, the summary sets *STB? bit 7, and the test Application's bit 9 is
    left alone."""
    logs, _ = logging(SD)
    s = logs.s
    logs.data_to(SD)
    s.ok("TEST:OPER:STAT 1")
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
    s.ok("TEST:OPER:STAT 0")


def test_rst_stops(logging, uart):
    """Logs 500 rows with a 60 s flush interval, then sends *RST: logging stops with
    every row written and the file closed, the Application's reset hook runs, no Config
    Parameter changes, and after a reset the file holds all 500 rows."""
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


def test_switch_changed_while_running(logging):
    """Changes the Application Logging switch from the SD card to the USB stick during a
    run: the running run stays on the SD card, and only the next run goes to the USB
    stick."""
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
    """Logs rows at 50 a second to the Volume below with a 2 s flush interval, and
    resets the board without warning after 8 s: every row older than 1.5 flush intervals
    is in the file, whole and in order, and the board and Linux both mount the Volume.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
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
    """Logs 100 rows a second of 8 columns to both Volumes for 60 s with the Debug log
    on: no row is lost, all are in order, SCPI always answers within 200 ms, and no task
    misses its watchdog check-in."""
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


@each_volume
def test_rows_kept_during_big_write(logging, uart, spec):
    """Logs 100 rows a second of 8 columns to the Volume below, with the Debug log on,
    while a storage job writes 16 MiB to it: no row is lost, no Warning is raised, and
    the log writer never waits 1 s for the Volume.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |

    The job no longer holds the Volume from the log writer since issue #78."""
    logs, v = logging(spec)
    v.remove("T-big.bin")  # left by an earlier run that failed
    logs.debug_to(spec)
    logs.data_to(spec)
    logs.start(8)
    logs.rate(100, 6000)
    time.sleep(1)
    logs.s.ok("DIAG:LOG:RES")
    v.start("CRE", "T-big.bin", 16 * MIB, 41)
    job = v.wait_job(55)
    assert job.error == "OK", job
    assert stalls(logs.s)[v.spec.label] < 1000
    assert logs.s.query("TEST:DATA:RATE?").startswith("1,"), "rows ended first"
    assert logs.wait_rate(60) == (6000, 0)
    logs.stop()
    assert logs.s.status("STORAGE", "rowsLost") == "0"
    assert logs.s.errors() == []
    (data,) = fetch(v, f"{logs.wait_folder(spec)}/data_001.csv")
    assert [r[1:] for r in data.rows] == [rate_row(i) for i in range(6000)]
    assert v.remove("T-big.bin") == "OK"
    check_tasks(uart)


def test_rows_lost_warning(logging, uart):
    """Pushes 30,000 rows far faster than they can be written: one Warning is raised,
    the lost rows are counted, and the file still parses, with the rest in order."""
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
    """Logs to both Volumes, removes the Volume below (simulated), then the other: on
    the first removal a Warning is raised, the Application is told, and logging carries
    on to the other Volume with every row; on the second, logging stops. Put back, it
    stays off.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |

    The removal is simulated, see #64."""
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
    """Logs 300 rows to both Volumes and removes the Volume below part-way: the other
    Volume's file has every row of the run.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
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
    """As test_destination_lost, with a person pulling the Volume below out and putting
    it back: the Application is told, logging carries on to the other, and it stays off
    once stopped.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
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
    """With only the Debug log being written, turns PC Access on and off for the SD
    card: it works."""
    logs, v = logging(SD)
    logs.wait_folder(SD)
    v.give()
    v.take()
