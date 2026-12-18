"""The Debug log (Build: Storage - Debug log and Application Logging, issue #48):
log.csv and application_log.csv on each Volume, compared with the debug UART."""

import re
import time

import pytest

from gte_fixtures import TEST_ENV, build_cached, reopen, reset_board
from log_common import (
    LOG_COLUMNS,
    check_tasks,
    debug_id,
    fetch,
    logging,
    uart_rows,
)
from storage_common import SD, USB, each_volume
from update_common import UPDATE_ENV, UPDATE_VERSION

__all__ = ["logging"]
pytestmark = [pytest.mark.hardware, pytest.mark.storage1, pytest.mark.test_app]


@each_volume
def test_matches_uart(logging, uart, spec):
    """Boots with the Volume below, raises and clears a Warning, then reads the boot's
    log.csv as a PC: every line is as the UART printed it (order, timestamp, Service,
    severity, code and text), starting from before the Volume mounted, and includes the
    Warning.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |

    The Debug log is from issue #48."""
    logs, v = logging(spec)
    folder = logs.wait_folder(spec)
    logs.warn(1, "for the log")
    logs.s.write("TEST:WARN:CLE 1")
    time.sleep(0.5)
    (log,) = fetch(v, f"{folder}/log.csv")
    uart_log = uart_rows(uart)
    assert log.columns == LOG_COLUMNS
    assert len(log.rows) > 50
    assert log.rows == uart_log[: len(log.rows)]
    assert any("MAC" in row[4] for row in log.rows)
    assert any(row[3] == "1401" for row in log.rows)


@each_volume
def test_application_log(logging, spec):
    """Has the test Application log its test lines, then reads log.csv and
    application_log.csv from the Volume below as a PC: application_log.csv is exactly
    log.csv's lines from the Application (bar at most one logged as the files were
    read).

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    logs, v = logging(spec)
    folder = logs.wait_folder(spec)
    logs.s.ok("TEST:LOG:SPEC")
    log, app = fetch(v, f"{folder}/log.csv", f"{folder}/application_log.csv")
    assert app.columns == LOG_COLUMNS
    expected = [r for r in log.rows if r[1] == "APPLICATION_TEST"]
    assert app.rows == expected[: len(app.rows)]
    assert len(expected) - len(app.rows) <= 1
    assert len(app.rows) > 9


def test_rfc4180_quoting(logging):
    """Has the test Application log messages with commas, quotes, CR, LF, a leading #
    and nothing at all, then reads application_log.csv as a PC: each comes back
    unchanged, and supplementary text follows ": "."""
    logs, v = logging(SD)
    folder = logs.wait_folder(SD)
    logs.s.ok("TEST:LOG:SPEC")
    (app,) = fetch(v, f"{folder}/application_log.csv")
    messages = [r[4] for r in app.rows]
    first = messages.index("plain")
    assert messages[first:][:9] == [
        "plain",
        "a,b",
        'say "hi"',
        "two\nlines",
        "cr\rlf\r\n",
        "#hash",
        '"',
        "",
        'joined: x, "y"',
    ]
    assert app.raw.count(b"\r\n") >= len(app.rows) + len(app.header) + 1


@each_volume
def test_header(logging, spec):
    """Reads log.csv's header (#key,value lines) from the Volume below as a PC: the
    versions, Instrument, serial number, the three Boards and the start time agree with
    *IDN? and CORE's Status Values.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    logs, v = logging(spec)
    folder = logs.wait_folder(spec)
    (log,) = fetch(v, f"{folder}/log.csv")
    _, instrument, serial, version = logs.s.query("*IDN?").split(",")
    assert log.value("Instrument") == instrument
    assert log.value("Serial number") == serial
    assert log.value("Instrument version") == version

    def core(name: str) -> str:
        return logs.s.status("CORE", name).strip('"')

    for key, name in [
        ("GTE Core version", "coreVersion"),
        ("LCD Board", "lcdBoard"),
        ("IO Board", "ioBoard"),
        ("IO Board revision", "ioBoardRevision"),
        ("IO Board serial", "ioBoardSerial"),
        ("Instrument Board", "instrumentBoard"),
        ("Instrument Board revision", "instrumentBoardRevision"),
        ("Instrument Board serial", "instrumentBoardSerial"),
    ]:
        assert log.value(key) == core(name)
    assert re.fullmatch(r"1970-01-01T00:00:\d\d\.\d{3}\+00:00", log.value("Start time"))


def test_header_on_update_image(logging):
    """Starts logging on the SD card with the test Application built as Instrument
    version v99.0.0 and reads log.csv's header as a PC: "Instrument version" is v99.0.0
    and "GTE Core version" is Core's own version.

    In Core's repo the two are otherwise the same (issue #99)."""
    logs, v = logging(SD, env=UPDATE_ENV)
    (log,) = fetch(v, f"{logs.wait_folder(SD)}/log.csv")
    assert log.value("Instrument version") == UPDATE_VERSION
    assert log.value("GTE Core version") == build_cached(UPDATE_ENV).core_version


def test_log_level(logging, uart):
    """Sets CORE's log level to DEBUG and then WARNING, and other Services' levels,
    comparing log.csv with the UART: a line below its Service's level is in neither,
    each Service's level applies at once and to it alone, and Helpers (the Watchdog)
    follow CORE's."""
    logs, v = logging(SD)
    folder = logs.wait_folder(SD)
    logs.s.set_parameter("CORE", "logLevel", "DEBUG")
    time.sleep(2.5)
    logs.s.set_parameter("CORE", "logLevel", "WARNING")
    time.sleep(0.2)
    mark = len(uart_rows(uart))
    logs.s.ok("TEST:HOLD 1")
    logs.s.set_parameter("STORAGE", "logLevel", "WARNING")
    logs.s.set_parameter("STORAGE", "logFlushInterval", "6")  # logged as INFO
    logs.s.set_parameter("SCPI", "logLevel", "INFO")
    time.sleep(2.5)
    (log,) = fetch(v, f"{folder}/log.csv")
    printed = uart_rows(uart)
    assert log.rows == printed[: len(log.rows)]
    beats = [i for i, r in enumerate(log.rows) if r[2] == "DEBUG"]
    assert beats and all(i < mark for i in beats)
    # Watchdog is a Helper
    assert {log.rows[i][1] for i in beats} == {"CORE", "Watchdog"}
    for rows in (log.rows[mark:], printed[mark:]):
        assert not [r for r in rows if r[1] in ("CORE", "Watchdog")]
        assert not [r for r in rows if "logFlushInterval" in r[4]]
        assert [r for r in rows if r[1] == "SCPI"]


def test_warning_lines(logging):
    """Raises a test Warning, raises it again and clears it, then reads log.csv: there
    are its two WARNING lines, then INFO lines for "already active" and "cleared", all
    with its code."""
    logs, v = logging(SD)
    folder = logs.wait_folder(SD)
    logs.warn(2, "one")
    logs.warn(2, "two")
    logs.s.write("TEST:WARN:CLE 2")
    (log,) = fetch(v, f"{folder}/log.csv")
    mine = [r[2:] for r in log.rows if r[3] == "1402"]
    assert mine == [
        ["WARNING", "1402", "Test warning 2: one"],
        ["WARNING", "1402", "Test warning 2: two"],
        ["INFO", "1402", "Warning updated (already active)"],
        ["INFO", "1402", "Warning cleared"],
    ]


def test_secret_not_logged(logging):
    """Sets the test Application's secret Config Parameter over SCPI, then reads both
    log files: the value is in neither, and the line about it shows ****."""
    logs, v = logging(SD)
    folder = logs.wait_folder(SD)
    logs.s.set_parameter("APPLICATION_TEST", "password", '"hunter2xyz"')
    log, app = fetch(v, f"{folder}/log.csv", f"{folder}/application_log.csv")
    assert b"hunter2xyz" not in log.raw + app.raw
    assert b"password = ****" in log.raw


@each_volume
def test_switches(logging, spec):
    """Turns the Debug log off for the Volume below, logs a line, then turns it on and
    logs another: the first is only on the other Volume, the second is on both, and the
    Volume goes on in the same file with one header.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    other = USB if spec is SD else SD
    logs, v, v2 = logging(spec, other)
    folder, folder2 = logs.wait_folder(spec), logs.wait_folder(other)
    logs.set(debug_id(spec), "OFF")
    time.sleep(0.5)
    logs.warn(1, "while off")
    time.sleep(0.5)
    logs.set(debug_id(spec), "ON")
    logs.warn(2, "on again")
    logs.s.write("TEST:WARN:CLE 1")
    logs.s.write("TEST:WARN:CLE 2")
    (log,) = fetch(v, f"{folder}/log.csv")
    (log2,) = fetch(v2, f"{folder2}/log.csv")
    text, text2 = log.raw.decode(), log2.raw.decode()
    assert "while off" not in text and "on again" in text
    assert "while off" in text2 and "on again" in text2
    assert text.count("#GTE Core version") == 1


def test_switches_saved(logging, uart):
    """With the real EEPROM, reads STORAGE's logging switches and flush interval, tries
    flush intervals of 0 and 61 s, then changes them and restarts: the defaults are
    right (Debug log on, Application Logging off, 5 s), the bad intervals are refused
    with -222, and the changes survive the restart."""
    logs, _ = logging(SD, env=TEST_ENV)
    s = logs.s
    for name, value in [
        ("debugLogToSd", "1"),
        ("debugLogToUsb", "1"),
        ("applicationLoggingToSd", "0"),
        ("applicationLoggingToUsb", "0"),
        ("logFlushInterval", "5"),
    ]:
        assert s.parameter("STORAGE", name) == value
    for bad in ("0", "61"):
        s.write(f'SYST:GTE:PAR "STORAGE","logFlushInterval",{bad}')
        s.expect_error(-222)
    logs.set("debugLogToUsb", "OFF")
    logs.set("applicationLoggingToSd", "ON")
    logs.set("logFlushInterval", "7")
    uart.clear()
    s.write("SYST:REB")
    s2 = reopen(uart, s)
    assert s2.parameter("STORAGE", "debugLogToUsb") == "0"
    assert s2.parameter("STORAGE", "applicationLoggingToSd") == "1"
    assert s2.parameter("STORAGE", "logFlushInterval") == "7"
    s2.close()


@each_volume
@pytest.mark.parametrize("seconds", [1, 10])
def test_flush(logging, uart, spec, seconds):
    """Sets the flush interval below, logs a line, and resets the board without warning
    1.5 intervals later: the line is in log.csv on the Volume below, and the file is
    whole.

    | Case | Flush interval | Volume |
    |---|---|---|
    | 1-sd | 1 s | the SD card |
    | 1-usb | 1 s | the USB stick |
    | 10-sd | 10 s | the SD card |
    | 10-usb | 10 s | the USB stick |
    """
    logs, v = logging(spec)
    folder = logs.wait_folder(spec)
    logs.set("logFlushInterval", str(seconds))
    time.sleep(11)  # the interval before has run out
    logs.warn(3, "before the reset")
    time.sleep(1.5 * seconds + 0.5)
    logs.s.check_queue_at_end = False
    logs.s.close()
    reset_board()
    logs, v = logging(spec)
    (log,) = fetch(v, f"{folder}/log.csv")
    assert any("before the reset" in r[4] for r in log.rows)


@each_volume
def test_clean_close(logging, uart, spec):
    """With a 60 s flush interval, logs a line and turns PC Access on, then logs another
    and restarts (SYST:REB): each line is in log.csv on the Volume below.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    logs, v = logging(spec, env=TEST_ENV)
    folder = logs.wait_folder(spec)
    logs.set("logFlushInterval", "60")
    logs.warn(4, "before PC Access")
    (log,) = fetch(v, f"{folder}/log.csv")
    assert any("before PC Access" in r[4] for r in log.rows)
    uart.clear()
    logs.warn(5, "before the restart")
    logs.s.write("SYST:REB")
    v.s = reopen(uart, logs.s)
    v.ready()
    (log,) = fetch(v, f"{folder}/log.csv")
    assert any("before the restart" in r[4] for r in log.rows)
    v.s.close()


@each_volume
def test_pc_access_drops(logging, spec):
    """Logs a line while the Volume below has PC Access on, then another after: the
    first never reaches that Volume, even afterwards, and the other Volume has it; the
    second is on both.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    other = USB if spec is SD else SD
    logs, v, v2 = logging(spec, other)
    folder, folder2 = logs.wait_folder(spec), logs.wait_folder(other)
    v.give()
    logs.warn(6, "with the PC")
    time.sleep(1)
    v.take()
    time.sleep(0.5)
    logs.warn(7, "back again")
    (log,) = fetch(v, f"{folder}/log.csv")
    (log2,) = fetch(v2, f"{folder2}/log.csv")
    assert b"with the PC" not in log.raw and b"back again" in log.raw
    assert b"with the PC" in log2.raw


def test_fatal_logged_next_boot(logging, uart):
    """With the real EEPROM, causes a Fatal Error (DIAG:FATal), then boots twice: the
    first boot's log.csv has one INFO line from CORE about the last Fatal Error (107),
    and the second boot's has none."""
    logs, v = logging(SD, env=TEST_ENV)
    logs.s.check_queue_at_end = False
    uart.clear()
    logs.s.write('DIAG:FAT "for the log"')
    uart.wait_for("FATAL ", 5)
    logs.s.close()
    logs, v = logging(SD, env=TEST_ENV, config=None)
    (log,) = fetch(v, f"{logs.wait_folder(SD)}/log.csv")
    mine = [r for r in log.rows if "Last Fatal Error" in r[4]]
    assert len(mine) == 1 and mine[0][1:3] == ["CORE", "INFO"]
    assert "107 Engineering test Fatal Error" in mine[0][4]
    assert mine[0][4].endswith("(CORE)")  # the text is cut to fit the record
    logs, v = logging(SD, env=TEST_ENV, config=None)
    (log,) = fetch(v, f"{logs.wait_folder(SD)}/log.csv")
    assert b"Last Fatal Error" not in log.raw


def test_log_storm(logging, uart):
    """Has two tasks log as fast as they can for 10 s: every line is in log.csv or
    counted as lost, none is torn or out of order, SCPI always answers within 200 ms,
    and no task misses its watchdog check-in."""
    logs, v = logging(SD)
    folder = logs.wait_folder(SD)
    logs.s.ok("TEST:LOG:FLO 10000")
    worst = 0.0
    while True:
        start = time.time()
        left, *counts = logs.s.query("TEST:LOG:FLO?").split(",")
        worst = max(worst, time.time() - start)
        if left == "0":
            break
        time.sleep(0.05)
    time.sleep(1)
    (log,) = fetch(v, f"{folder}/log.csv")
    lost = sum(
        int(m.group(1)) for r in log.rows if (m := re.match(r"(\d+) lines lost", r[4]))
    )
    total = 0
    for which, count in enumerate(int(c) for c in counts):
        seen = [
            int(m.group(1))
            for r in log.rows
            if (m := re.fullmatch(rf"flood {which} line (\d+)", r[4]))
        ]
        assert seen == sorted(set(seen)) and len(seen) > 10
        total += count - len(seen)
    assert 0 <= total <= lost
    assert worst < 0.2
    check_tasks(uart)


def test_no_volume(logging, uart):
    """Removes both Volumes, raises and clears a Warning, then refits them: there is no
    Warning about having nowhere to log, the line logged meanwhile is not in the new
    file, and the boot's folder appears once a Volume is fitted."""
    logs, v = logging(SD)
    for spec in (SD, USB):
        logs.s.ok(f"{spec.detect} 0")
    v.wait_state("Absent")
    logs.warn(8, "nobody listening")
    logs.s.write("TEST:WARN:CLE 8")
    time.sleep(1)
    assert not logs.s.warnings_active()
    for spec in (SD, USB):
        logs.s.ok(f"{spec.detect} 1")
    v.ready()
    (log,) = fetch(v, f"{logs.wait_folder(SD)}/log.csv")
    assert b"nobody listening" not in log.raw
    check_tasks(uart)
