"""The Debug log (Build: Storage - Debug log and Application Logging, issue #48):
log.csv and application_log.csv on each Volume, compared with the debug UART."""

import re
import time

import pytest

from conftest import ENV, TEST_ENV, reopen, reset_board
from log_common import (
    LOG_COLUMNS,
    Logs,
    check_tasks,
    debug_id,
    fetch,
    logging,
    names,
    uart_rows,
)
from storage_common import SD, USB, Vol, each_volume, wait_until

__all__ = ["logging"]
pytestmark = [pytest.mark.hardware, pytest.mark.storage1]


@each_volume
def test_matches_uart(logging, uart, spec):
    """Every log line of a boot is in log.csv as the UART printed it: order, timestamp,
    Service, severity, code and text. The first is from before the Volume mounted."""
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
    """application_log.csv is exactly log.csv's lines from the Application Service
    (bar any logged in the moment between the two being closed)."""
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
    """Messages with commas, quotes, CR, LF, a leading # and nothing at all come back
    unchanged; supplementary text follows ": "."""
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
    """#key,value lines: versions, Instrument, serial number, the three Boards and the
    start time, agreeing with *IDN? and CORE's Status Values."""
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
        ("GTE Core version", "version"),
        ("LCD Board", "lcdBoard"),
        ("IO Board", "ioBoard"),
        ("IO Board revision", "ioBoardRevision"),
        ("IO Board serial", "ioBoardSerial"),
        ("Instrument Board", "instrumentBoard"),
        ("Instrument Board revision", "instrumentBoardRevision"),
        ("Instrument Board serial", "instrumentBoardSerial"),
    ]:
        assert log.value(key) == core(name)
    assert re.fullmatch(r"1970-01-01T00:00:\d\d\.\d{3}", log.value("Start time"))


def test_log_level(logging, uart):
    """A line below its Service's Log level is in neither the UART nor the file. Each
    Service has its own level, applied at once, and Helpers follow CORE's."""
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
    """A Warning raised, raised again and cleared: its lines, with its code."""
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
    """Setting a secret parameter leaves its value in no file."""
    logs, v = logging(SD)
    folder = logs.wait_folder(SD)
    logs.s.set_parameter("APPLICATION_TEST", "password", '"hunter2xyz"')
    log, app = fetch(v, f"{folder}/log.csv", f"{folder}/application_log.csv")
    assert b"hunter2xyz" not in log.raw + app.raw
    assert b"password = ****" in log.raw


@each_volume
def test_switches(logging, spec):
    """A Volume's switch off: its file stops, and the other's carries on. On again: it
    goes on in the same file, with one header."""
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
    """The switches and the flush interval survive a restart (real EEPROM), and have
    the right defaults and limits."""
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
    """Reset without warning 1.5 flush intervals after a line: it's in the file, and
    the file is whole."""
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
    """A line logged just before SYST:REB, or before PC Access goes on, is in the
    file, whatever the flush interval."""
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
    """Lines logged while a Volume has PC Access on never reach it, even afterwards;
    the other Volume has them."""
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
    """After a Fatal Error the next boot's log.csv has one INFO line about it, and the
    boot after that has none."""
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
    """Two tasks logging as fast as they can for 10 s: every line is in the file or
    counted as lost, none torn; SCPI answers within 200 ms; no missed check-in."""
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
    """With no Volume, and one fitted later: no Warning, and its folder appears."""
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


def test_core_has_no_application_log(scpi_board, logging):
    """The Core firmware (no Application) writes log.csv and no application_log.csv."""
    core = scpi_board(env=ENV)
    wait_until(
        "a folder",
        lambda: Logs(core).folder(SD) or Vol(core, SD).state == "Absent",
        15,
    )
    folder = Logs(core).folder(SD)
    core.finish()
    logs, v = logging(SD)
    assert folder, "no folder from Core"
    assert names(v, folder) == {"log.csv"}
