"""Parsing and the CDC line reader (issue #44): Vrekrer plus GTE's Execute() layer
(issue #6) and the PyVISA requirements."""

import time

import pytest

pytestmark = [pytest.mark.hardware, pytest.mark.scpi1]


def test_long_short_case(scpi):
    """Sends SYST:ERR? in long form, short form, lower case and with the optional :NEXT:
    each is the same command and answers "No error"."""
    for q in ("SYSTem:ERRor:NEXT?", "SYST:ERR?", "syst:err?", "SYST:ERR:NEXT?"):
        assert scpi.query(q) == '0,"No error"', q


def test_compound_commands(scpi):
    """Sends several commands on one line, separated by ";": their responses come back
    on one line joined by ";", and a header after ":" starts from the root while one
    without it carries on from the last header (SCPI-99 6.2.4)."""
    scpi.write("BOGUS")
    assert scpi.query("*CLS;*ESR?") == "0"
    assert scpi.query("SYST:VERS?;:SYST:ERR:COUN?") == "1999.0;0"
    scpi.write("BOGUS")
    assert scpi.query("SYST:ERR:COUN?;NEXT?") == '1;-113,"Undefined header"'


@pytest.mark.test_app
def test_quoted_strings(scpi):
    """Raises test Warnings over SCPI with texts "A,B" and "x""y": the comma stays
    inside the quoted text, and the doubled quote arrives as part of the text.

    A Warning's text is used as a text Config Parameter takes neither character (issue
    #51)."""
    scpi.write('TEST:WARN 1,"A,B"')
    assert scpi.errors() == [(1401, "Test warning 1: A,B")]
    scpi.write('TEST:WARN 2,"x""y"')
    assert scpi.errors() == [(1402, 'Test warning 2: x""y')]  # doubled when sent


def test_terminators(scpi):
    """Sends commands ending in LF and in CRLF, and empty lines: both endings work, the
    empty lines are ignored, and every response ends with exactly one LF."""
    scpi.write("*OPC?", end="\r\n")
    scpi.port.timeout = 2
    assert scpi.port.read_until(b"\n") == b"1\n"
    scpi.write("", end="\n")
    scpi.write("", end="\r\n")
    scpi.write("*OPC?", end="\n")
    assert scpi.port.read_until(b"\n") == b"1\n"
    assert scpi.no_reply(0.3), "an empty line produced output"


@pytest.mark.test_app
def test_pipelined_lines(scpi):
    """Sends five commands in one USB write: they all run, in order, and the three
    queries answer in turn."""
    scpi.port.write(b"TEST:A:VAL 1\nTEST:A:VAL?\nTEST:A:VAL 2\nTEST:A:VAL?\n*OPC?\n")
    assert [scpi.read_line() for _ in range(3)] == ["1", "2", "1"]


@pytest.mark.test_app
def test_split_line(scpi):
    """Sends one command in three pieces 500 ms apart: it still runs as one line."""
    for part in (b"TEST:A:", b"VAL 4", b"2\n"):
        scpi.port.write(part)
        scpi.port.flush()
        time.sleep(0.5)
    assert scpi.query("TEST:A:VAL?") == "42"


def test_undefined_header(scpi):
    """Sends an unknown command, an unknown query and *IDN without its "?": each adds
    -113 to the error queue with no reply, and the next command works."""
    scpi.write("NOT:A:COMMand 3")
    scpi.write("NOT:A:QUERy?")
    scpi.write("*IDN")  # only the query exists
    assert scpi.no_reply()
    assert scpi.errors() == [(-113, "Undefined header")] * 3
    assert scpi.query("*OPC?") == "1"


@pytest.mark.test_app
def test_overlong_line(scpi):
    """Sends lines around the 255-character input buffer: a line longer than it gives
    one -363 error and none of it runs, a line of exactly 255 characters (with CRLF)
    still runs, and the next line after an overrun works."""
    scpi.ok("TEST:A:VAL 5")
    scpi.write("TEST:A:VAL 6;" + "*WAI;" * 60)
    assert scpi.errors() == [(-363, "Input buffer overrun")]
    assert scpi.query("TEST:A:VAL?") == "5"
    scpi.write("TEST:A:VAL 7;" + "*WAI;" * 48)  # 253 characters: fits
    assert scpi.query("TEST:A:VAL?") == "7"
    longest = "TEST:A:VAL 8;" + "*WAI;" * 48 + "  "
    assert len(longest) == 255
    scpi.write(longest, end="\r\n")  # exactly 255 with CRLF still runs
    assert scpi.query("TEST:A:VAL?") == "8"
    scpi.write("TEST:A:VAL 9;" + "*WAI;" * 48 + "   ")  # 256: one too many
    assert scpi.errors() == [(-363, "Input buffer overrun")]
    assert scpi.query("TEST:A:VAL?") == "8"
