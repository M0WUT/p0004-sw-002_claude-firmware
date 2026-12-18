"""SYSTem and STATus (issue #44): the error queue, the status registers, restart and
Factory Reset."""

import re

import pytest

from gte_fixtures import TEST_ENV, reopen

pytestmark = [pytest.mark.hardware, pytest.mark.scpi1]

APP = '"APPLICATION_TEST"'
WARN_106 = "Engineering test Warning (DIAG:WARNing)"


def test_syst_vers(scpi):
    """Sends SYST:VERS?: it answers 1999.0, the SCPI version the firmware follows."""
    assert scpi.query("SYST:VERS?") == "1999.0"


def test_error_queue(scpi):
    """Causes two errors, then reads the error queue over SCPI: SYST:ERR:COUN? counts
    them, SYST:ERR? gives them oldest first (-113, then -222), and once empty it gives
    0,"No error" and the count is 0."""
    scpi.write("BOGUS")
    scpi.write("*ESE 999")
    assert scpi.query("SYST:ERR:COUN?") == "2"
    assert scpi.error() == (-113, "Undefined header")
    assert scpi.query("SYST:ERR:COUN?") == "1"
    assert scpi.error() == (-222, "Data out of range")
    assert scpi.query("SYST:ERR?") == '0,"No error"'
    assert scpi.query("SYST:ERR:COUN?") == "0"


def test_error_queue_overflow(scpi):
    """Causes 21 errors: the queue holds 16, keeping the oldest 15, and the newest entry
    is -350 "Queue overflow"."""
    scpi.write("*ESE 999")
    for _ in range(20):
        scpi.write("BOGUS")
    assert scpi.query("SYST:ERR:COUN?") == "16"
    errs = scpi.errors()
    assert errs[0] == (-222, "Data out of range")
    assert errs[1:15] == [(-113, "Undefined header")] * 14
    assert errs[15] == (-350, "Queue overflow")


def test_warning_in_error_queue(scpi_diag):
    """Raises a Warning over SCPI (DIAG:WARN "bench check"): it is queued as an error,
    106,"Engineering test Warning (DIAG:WARNing): bench check"."""
    s = scpi_diag
    s.write('DIAG:WARN "bench check"')
    assert s.errors() == [(106, f"{WARN_106}: bench check")]
    s.ok("DIAG:WARN:CLE")


def test_ques_warning_bit(scpi_diag):
    """Raises and clears Warnings while reading the QUEStionable register over SCPI: bit
    9 (512) is set in the condition register only while a Warning is active, the event
    register keeps it until read, and with STAT:QUES:ENAB 512 a Warning sets bit 3 of
    *STB?."""
    s = scpi_diag
    assert s.query("STAT:QUES:COND?;STAT:QUES?") == "0;0"
    s.write('DIAG:WARN "one"')
    assert s.query("STAT:QUES:COND?") == "512"
    s.write("DIAG:WARN:CLE")
    assert s.errors() == [(106, f"{WARN_106}: one")]
    assert s.query("STAT:QUES:COND?") == "0"
    assert s.query("STAT:QUES:EVEN?") == "512", "event not latched"
    assert s.query("STAT:QUES?") == "0", "event not cleared by reading"
    s.write("*CLS;STAT:QUES:ENAB 512")
    assert s.query("*STB?") == "0"
    s.write('DIAG:WARN "two"')
    assert int(s.query("*STB?")) & 8, "QUES summary (bit 3) not set"
    assert s.errors() == [(106, f"{WARN_106}: two")]
    s.ok("DIAG:WARN:CLE")


@pytest.mark.test_app
def test_oper_register(scpi):
    """Sets and clears the test Application's OPERation bit 9 over SCPI: the condition
    register shows it while set, the event register keeps it until read, and with
    STAT:OPER:ENAB 512 it sets bit 7 (128) of *STB?."""
    assert scpi.query("STAT:OPER:COND?;STAT:OPER?") == "0;0"
    scpi.ok("TEST:OPER:STAT 1")
    assert scpi.query("STAT:OPER:COND?") == "512"
    assert scpi.query("STAT:OPER:EVEN?") == "512"
    assert scpi.query("STAT:OPER?") == "0"
    assert scpi.query("*STB?") == "0"
    scpi.ok("TEST:OPER:STAT 0;STAT:OPER:ENAB 512;TEST:OPER:STAT 1")
    assert scpi.query("*STB?") == "128"
    scpi.ok("TEST:OPER:STAT 0")


def test_enable_queries(scpi):
    """Sets the OPERation and QUEStionable enable registers over SCPI: they read back as
    set, and masks above 65535 are refused with -222, leaving them unchanged."""
    scpi.ok("STAT:OPER:ENAB 65535;STAT:QUES:ENAB 528")
    assert scpi.query("STAT:OPER:ENAB?;STAT:QUES:ENAB?") == "65535;528"
    scpi.write("STAT:OPER:ENAB 65536")
    scpi.write("STAT:QUES:ENAB 70000")
    assert scpi.errors() == [(-222, "Data out of range")] * 2
    assert scpi.query("STAT:OPER:ENAB?;STAT:QUES:ENAB?") == "65535;528"


def test_stat_pres(scpi):
    """Sets both enable registers, then sends STAT:PRES: both read 0."""
    scpi.ok("STAT:OPER:ENAB 512;STAT:QUES:ENAB 512;STAT:PRES")
    assert scpi.query("STAT:OPER:ENAB?;STAT:QUES:ENAB?") == "0;0"


@pytest.mark.test_app
def test_syst_reboot(scpi_board, uart):
    """With the real EEPROM, changes a Reset-mode Config Parameter (channels) and sends
    SYST:REB: the board restarts (reset reason "software"), USB comes back, the new
    value has been applied, and no restart is waiting any more."""
    s = scpi_board(env=TEST_ENV)
    s.ok(f'SYST:GTE:PAR {APP},"channels",6')
    assert s.query("SYST:GTE:RES:REQ?") == "1"
    uart.clear()
    s.write("SYST:REB")
    s = reopen(uart, s)
    try:
        uart.wait_for(r"^GTE reset reason=software", 1)
        assert s.query("SYST:GTE:RES:REQ?") == "0"
        assert s.query(f'SYST:GTE:PAR? {APP},"channels"') == "6"
        uart.wait_for(r"\[APPLICATION_TEST\].*Channels \(channels\): 6 \[reset\]", 1)
        assert s.errors() == []
    finally:
        s.close()


@pytest.mark.test_app
def test_factory_reset(scpi_board, uart):
    """With the real EEPROM, changes Config Parameters of two Services (including a log
    level), then sends SYST:SEC:IMM: after the restart every one is back at its default,
    and the MAC address is unchanged."""
    s = scpi_board(env=TEST_ENV)
    mac = uart.wait_for(r"\[CORE\].*\tMAC ([0-9A-F:]{17})$", 1).group(1)
    s.ok(f'SYST:GTE:PAR {APP},"count",20')
    s.ok('SYST:GTE:PAR "TEST_AUX","rate",9')
    s.ok('SYST:GTE:PAR "TEST_AUX","logLevel",WARNING')
    uart.clear()
    s.write("SYST:SEC:IMM")
    s = reopen(uart, s)
    try:
        assert re.search(rf"\tMAC {mac}$", uart.text, re.M), "MAC changed"
        assert s.query(f'SYST:GTE:PAR? {APP},"count"') == "10"
        assert s.query('SYST:GTE:PAR? "TEST_AUX","rate"') == "5"
        assert s.query('SYST:GTE:PAR? "TEST_AUX","logLevel"') == "INFO"
        assert s.errors() == []
    finally:
        s.close()
