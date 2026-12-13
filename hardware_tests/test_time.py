"""GTE's clock (issue #88): time sources ranked by quality, set here by the test
Application's stand-in GNSS Receiver (TEST:GNSS), and the CORE Status Values that report
them. NTP alongside GNSS is in test_ntp.py."""

import datetime
import re
import time

import pytest

from time_common import clock_error, gnss, last_stamp, utc

pytestmark = [pytest.mark.hardware, pytest.mark.core1]


def test_gnss_sets_clock(scpi_diag, uart):
    """Sets the time from the stand-in GNSS Receiver, 1 hour ahead of the PC: the clock,
    which was in 1970, is then within 100 ms of that time."""
    assert clock_error(scpi_diag, uart) < -1e9, "1970 until set"
    gnss(scpi_diag, 3600)
    assert abs(clock_error(scpi_diag, uart) - 3600) < 0.1


def test_gnss_held(scpi_diag, uart):
    """Has the test Application hold clock corrections, sets the time from the stand-in
    GNSS Receiver, waits 3 s and releases them: the clock stays in 1970 meanwhile, and
    on release the GNSS time is applied, allowing for the time that passed, to within
    100 ms."""
    scpi_diag.ok("TEST:HOLD 1")
    gnss(scpi_diag)
    assert clock_error(scpi_diag, uart) < -1e9
    time.sleep(3)
    uart.clear()
    scpi_diag.ok("TEST:HOLD 0")
    uart.wait_for("Held clock correction applied", 1)
    assert abs(clock_error(scpi_diag, uart)) < 0.1


def test_time_source_status(scpi_diag):
    """Reads CORE's timeSource and lastTimeSet before the time is set, after GNSS sets
    it, and after GNSS is lost: "None" and "Never", then "GNSS" and about now, then
    "None" with lastTimeSet unchanged.

    GNSS here is the test Application's stand-in GNSS Receiver (TEST:GNSS)."""
    s = scpi_diag
    assert s.status("CORE", "timeSource") == '"None"'
    assert s.status("CORE", "lastTimeSet") == '"Never"'
    gnss(s)
    assert s.status("CORE", "timeSource") == '"GNSS"'
    last = s.status("CORE", "lastTimeSet").strip('"')
    at = datetime.datetime.fromisoformat(last).timestamp()
    assert abs(at - time.time()) < 10
    s.ok("TEST:GNSS:LOST")
    assert s.status("CORE", "timeSource") == '"None"'
    assert s.status("CORE", "lastTimeSet") == f'"{last}"'


@pytest.mark.parametrize(
    "hours, suffix",
    [("0", "+00:00"), ("5.5", "+05:30"), ("-3.75", "-03:45"), ("14", "+14:00")],
    ids=["utc", "india", "newfoundland", "kiribati"],
)
def test_primary_clock_offset(scpi_diag, uart, hours, suffix):
    """Sets the time from the stand-in GNSS Receiver and CORE's primaryUtcOffset to the
    value below: UART timestamps are in the Primary clock's time, ending with its
    offset, and still name the PC's instant to within 100 ms.

    The Primary clock is from issue #88.

    | Case | primaryUtcOffset (h) | Timestamp ends |
    |---|---|---|
    | utc | 0 | +00:00 |
    | india | 5.5 | +05:30 |
    | newfoundland | -3.75 | -03:45 |
    | kiribati | 14 | +14:00 |
    """
    s = scpi_diag
    gnss(s)
    s.set_parameter("CORE", "primaryUtcOffset", hours)
    stamp = last_stamp(s, uart)
    assert stamp.endswith(suffix), stamp
    assert abs(clock_error(s, uart)) < 0.1


@pytest.mark.parametrize(
    "start, before, after, zone",
    [
        (
            utc(2027, 3, 28, 0, 59, 57),
            "2027-03-28T00:59:5",
            "2027-03-28T02:00:0",
            "BST (UTC+01:00)",
        ),
        (
            utc(2027, 10, 31, 0, 59, 57),
            "2027-10-31T01:59:5",
            "2027-10-31T01:00:0",
            "GMT (UTC+00:00)",
        ),
    ],
    ids=["spring", "autumn"],
)
def test_auto_bst_clock_change(scpi_diag, uart, start, before, after, zone):
    """Turns primaryAutoBst on and sets the time from the stand-in GNSS Receiver to 3 s
    before a UK clock change, then lets it run through: timestamps jump an hour at 01:00
    UTC, with the new offset, and Core logs the change once.

    | Case | Clock change | Timestamps before | Then |
    |---|---|---|---|
    | spring | 01:00 UTC, 28 March 2027 | 00:59:5x+00:00 | 02:00:0x+01:00 |
    | autumn | 01:00 UTC, 31 October 2027 | 01:59:5x+01:00 | 01:00:0x+00:00 |
    """
    s = scpi_diag
    s.set_parameter("CORE", "primaryAutoBst", "ON")
    gnss(s, start - time.time())
    stamp = last_stamp(s, uart)
    assert stamp.startswith(before), stamp
    uart.clear()
    uart.wait_for(r"\[CORE\].*Clocks changed to " + re.escape(zone), 6)
    stamp = last_stamp(s, uart)
    assert stamp.startswith(after), stamp
    offset = "+01:00" if "BST" in zone else "+00:00"
    assert stamp.endswith(offset)
    assert abs(datetime.datetime.fromisoformat(stamp).timestamp() - start - 4) < 3
    time.sleep(2)
    assert uart.lines_matching("Clocks changed") == [], "logged once"


def test_auto_bst_locks_offset(scpi_diag, uart):
    """Sets primaryUtcOffset to 2 h, then turns primaryAutoBst on in summer and off
    again: the offset can't be edited meanwhile, +01:00 (BST) is in effect (with no
    "Clocks changed" log), then +02:00; 5.1 h and 15 h are refused."""
    s = scpi_diag
    gnss(s, utc(2027, 7, 1, 12) - time.time())
    s.set_parameter("CORE", "primaryUtcOffset", "2")
    uart.clear()
    s.set_parameter("CORE", "primaryAutoBst", "ON")
    time.sleep(2)
    assert uart.lines_matching("Clocks changed") == [], "a setting, not a change"
    s.write('SYST:GTE:PAR "CORE","primaryUtcOffset",3')
    assert [e[0] for e in s.errors()] != [], "refused while Auto-BST is on"
    assert float(s.parameter("CORE", "primaryUtcOffset")) == 2
    assert s.status("CORE", "primaryOffset") == '"+01:00 (BST)"'
    assert last_stamp(s, uart).endswith("+01:00")
    s.set_parameter("CORE", "primaryAutoBst", "OFF")
    assert s.status("CORE", "primaryOffset") == '"+02:00"'
    assert last_stamp(s, uart).endswith("+02:00")
    for bad in ("5.1", "15"):
        s.write(f'SYST:GTE:PAR "CORE","primaryUtcOffset",{bad}')
        assert len(s.errors()) == 1, bad
    assert float(s.parameter("CORE", "primaryUtcOffset")) == 2


def test_negative_offset_before_time_set(scpi_diag, uart):
    """With no time source yet (the clock just after 1970-01-01 00:00 UTC), sets CORE's
    primaryUtcOffset to -3.75 h: UART timestamps read 1969-12-31T20:1x, ending -03:45,
    rather than wrapping round."""
    s = scpi_diag
    s.set_parameter("CORE", "primaryUtcOffset", "-3.75")
    stamp = last_stamp(s, uart)
    assert stamp.startswith("1969-12-31T20:1") and stamp.endswith("-03:45"), stamp


def test_linked_parameters(scpi):
    """Sets and reads the Primary clock's settings over SCPI through both CORE and
    TEST_AUX's links to them: they are one value with CORE's limits and rules, and
    resetting TEST_AUX's defaults leaves them alone.

    TEST_AUX links CORE's primaryUtcOffset and primaryAutoBst as clockOffset and
    clockAutoBst; Linked Config Parameters are from issue #88."""
    s = scpi

    def core(id: str) -> str:
        return s.parameter("CORE", id)

    def aux(id: str) -> str:
        return s.parameter("TEST_AUX", id)

    cat = s.query('SYST:GTE:PAR:CAT? "TEST_AUX"')
    assert cat.endswith('"clockOffset","clockAutoBst"'), cat
    s.set_parameter("TEST_AUX", "clockOffset", "5.5")
    assert float(core("primaryUtcOffset")) == 5.5
    s.set_parameter("CORE", "primaryUtcOffset", "2")
    assert float(aux("clockOffset")) == 2
    assert s.query('SYST:GTE:PAR? "TEST_AUX","clockOffset",MAX') == s.query(
        'SYST:GTE:PAR? "CORE","primaryUtcOffset",MAX'
    )
    assert float(s.query('SYST:GTE:PAR? "TEST_AUX","clockOffset",DEF')) == 0
    s.set_parameter("TEST_AUX", "clockAutoBst", "ON")
    assert core("primaryAutoBst") == "1"
    s.write('SYST:GTE:PAR "TEST_AUX","clockOffset",3')
    assert len(s.errors()) == 1, "refused by CORE while Auto-BST is on"
    assert float(aux("clockOffset")) == 2
    s.ok('SYST:GTE:PAR:DEF "TEST_AUX"')
    assert (float(core("primaryUtcOffset")), core("primaryAutoBst")) == (2, "1")
