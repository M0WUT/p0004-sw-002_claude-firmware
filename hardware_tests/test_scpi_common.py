"""IEEE 488.2 common commands (issue #44), as documented in their @scpi blocks."""

import re

import pytest
import pyvisa

from conftest import CORE_PRODUCT, TEST_PRODUCT, TEST_VERSION, board_uid

pytestmark = [pytest.mark.hardware, pytest.mark.scpi1]


def test_idn(core_scpi, scpi_board):
    """Sends *IDN? to the Core firmware, then to the test Application: Core answers
    "M0WUT,GTE Core,<UID>,<Core version>" and the Application its own name and version,
    where the UID is the 24-hex-digit one read over SWD (also the USB serial number)."""
    assert core_scpi.firmware
    core_version = core_scpi.firmware.version
    assert (
        core_scpi.query("*IDN?") == f"M0WUT,{CORE_PRODUCT},{board_uid()},{core_version}"
    )
    core_scpi.close()
    app = scpi_board()
    assert app.query("*IDN?") == f"M0WUT,{TEST_PRODUCT},{board_uid()},{TEST_VERSION}"
    assert re.fullmatch(r"[0-9A-F]{24}", board_uid())


def test_rst(scpi, uart):
    """Sets a Config Parameter, the status enables and an error, then sends *RST: the
    test Application's reset hook runs (logged on the UART), and the Config Parameter,
    the status enables and the error queue are all unchanged."""
    scpi.ok('SYST:GTE:PAR "APPLICATION_TEST","count",20')
    scpi.ok("*ESE 60;*SRE 32;STAT:QUES:ENAB 512;STAT:OPER:ENAB 512")
    scpi.write("BOGUS")
    scpi.write("*RST")
    uart.wait_for(r"\[APPLICATION_TEST\].*Reset hook called \(\*RST\)", 2)
    assert scpi.query('SYST:GTE:PAR? "APPLICATION_TEST","count"') == "20"
    assert scpi.query("*ESE?;*SRE?;STAT:QUES:ENAB?;STAT:OPER:ENAB?") == (
        "60;32;512;512"
    )
    assert scpi.errors() == [(-113, "Undefined header")]


def test_cls(scpi_diag):
    """Sets the status enables, then an operation event, a Warning and an error, and
    sends *CLS: the error queue and the ESR, QUES and OPER event registers are cleared,
    and the enables are kept."""
    s = scpi_diag
    s.ok("*ESE 32;STAT:QUES:ENAB 512;STAT:OPER:ENAB 512")
    s.ok("TEST:OPER:STAT 1")
    s.write('DIAG:WARN "for CLS"')
    s.write("BOGUS")
    s.write("*CLS")
    assert s.query("SYST:ERR:COUN?") == "0"
    assert s.query("*ESR?;STAT:QUES?;STAT:OPER?") == "0;0;0"
    assert s.query("*ESE?;STAT:QUES:ENAB?;STAT:OPER:ENAB?") == "32;512;512"
    s.ok("DIAG:WARN:CLE;TEST:OPER:STAT 0")


def test_esr_ese(scpi):
    """Causes an unknown command, an out-of-range value and 20 errors that overflow the
    queue, reading *ESR? after each, then sets *ESE: *ESR? reads 32 (then 0 once read),
    16 (an execution error) and 40 (32 + 8, a device-specific error); *ESE 60 reads
    back, and *ESE 256 is refused with -222.

    The values are the worked examples in the @scpi blocks."""
    scpi.write("BOGUS")
    assert scpi.query("*ESR?") == "32"
    assert scpi.query("*ESR?") == "0"
    scpi.write("*ESE 256")
    assert scpi.query("*ESR?") == "16"
    for _ in range(20):
        scpi.write("BOGUS")
    assert scpi.query("*ESR?") == str(32 + 8)
    scpi.write("*CLS")
    scpi.ok("*ESE 60")
    assert scpi.query("*ESE?") == "60"
    scpi.write("*ESE 256")
    assert scpi.errors() == [(-222, "Data out of range")]
    assert scpi.query("*ESE?") == "60"


def test_stb_sre(scpi):
    """Reads *STB? while setting the status: 0 at first, 4 once the error queue holds an
    error, 36 after *ESE 32, and 100 after *SRE 32 (bit 6, MSS); *SRE 256 is refused
    with -222, and after *CLS it reads 0 again."""
    assert scpi.query("*STB?") == "0"
    scpi.write("BOGUS")
    assert scpi.query("*STB?") == "4"
    scpi.write("*ESE 32")
    assert scpi.query("*STB?") == str(4 + 32)
    scpi.write("*SRE 32")
    assert scpi.query("*SRE?") == "32"
    assert scpi.query("*STB?") == str(4 + 32 + 64)
    scpi.write("*SRE 256")
    assert scpi.query("*SRE?") == "32"
    assert scpi.errors() == [(-113, "Undefined header"), (-222, "Data out of range")]
    scpi.write("*CLS")
    assert scpi.query("*STB?") == "0"


def test_opc_wai(scpi):
    """Sends *OPC?, *OPC and *WAI: *OPC? answers 1, *OPC sets bit 0 of the ESR, and *WAI
    is accepted."""
    assert scpi.query("*OPC?") == "1"
    scpi.ok("*OPC")
    assert scpi.query("*ESR?") == "1"
    scpi.ok("*WAI")


def test_tst(scpi):
    """Sends *TST?: it answers 0, as no self-test is designed yet."""
    assert scpi.query("*TST?") == "0"


def test_pyvisa_asrl(scpi):
    """Opens the board's USB serial port with PyVISA (pyvisa-py) as an ASRL resource and
    sends *IDN? and SYST:ERR?: both answer, with LF and with CRLF write terminations.

    PyVISA support is from issue #6."""
    path = scpi.path
    scpi.close()
    rm = pyvisa.ResourceManager("@py")
    inst = rm.open_resource(f"ASRL{path}::INSTR")
    try:
        assert isinstance(inst, pyvisa.resources.SerialInstrument)
        inst.read_termination = "\n"
        inst.write_termination = "\n"
        inst.timeout = 2000
        assert inst.query("*IDN?") == (
            f"M0WUT,{TEST_PRODUCT},{board_uid()},{TEST_VERSION}"
        )
        inst.write_termination = "\r\n"  # PyVISA's default
        assert inst.query("SYST:ERR?") == '0,"No error"'
    finally:
        inst.close()
        rm.close()
