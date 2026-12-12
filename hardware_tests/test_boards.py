"""The Board Helper (issue #45): Board Identities, and each Application's lists of
accepted Boards. No IO Board or Instrument Board exists yet, so most of it can only
be tested later (issue #61)."""

import re
import time

import pytest

from conftest import (
    BOARDS_ENVS,
    BOOT_RE,
    ENV,
    TEST_RAM_ENV,
    answer_blank_prompt,
    build_cached,
    fresh_config,
    hold_keys,
    open_scpi,
    put_on_board,
    reset_with,
)
from lcd import FATAL, wait_state
from test_config_storage import KEY1, KEY4

pytestmark = [pytest.mark.hardware, pytest.mark.core1]

BOARD_VALUES = (
    "ioBoard ioBoardRevision ioBoardSerial ioBoardFirmware instrumentBoard "
    "instrumentBoardRevision instrumentBoardSerial"
).split()
IO_FATAL = (
    32,
    "IO Board not accepted: found none; GTE Test {} needs P0004-PCB-002 rev 1 fw 1.0",
)
INSTRUMENT_FATAL = (
    33,
    "Instrument Board not accepted: found none; GTE Test {} needs Test Board",
)
MISSING = {
    "io": ("IO", IO_FATAL),
    "instrument": ("Instrument", INSTRUMENT_FATAL),
    "both": ("Both", IO_FATAL),
}


def fatal_text(kind: str) -> tuple[int, str]:
    name, (code, text) = MISSING[kind]
    return code, text.format(name)


def boot(request, uart, kind: str, keys: int = 0):
    fresh_config(request, uart)
    put_on_board(request, build_cached(BOARDS_ENVS[kind]))
    uart.clear()
    reset_with(0, keys=keys)
    uart.wait_for(BOOT_RE, 5)


def wait_fatal(uart, kind: str):
    code, text = fatal_text(kind)
    uart.wait_for(rf"\[BoardHelper\]\s*\tERROR\t{code}\t{re.escape(text)}$", 5)


@pytest.mark.parametrize("env", [ENV, TEST_RAM_ENV], ids=["core", "test-app"])
def test_no_boards(scpi_board, env):
    """With no IO Board or Instrument Board fitted, boots the firmware below and reads
    CORE's Board Status Values over SCPI: all seven read "not fitted", and there is no
    Warning.

    | Case | Firmware | Boards it needs |
    |---|---|---|
    | core | Core firmware, with no Application | none |
    | test-app | the test Application | none (its lists are empty) |
    """
    s = scpi_board(env=env)
    assert [s.status("CORE", v) for v in BOARD_VALUES] == ['"not fitted"'] * 7
    assert not s.warnings_active()


def test_boards_read_before_services(run_scenario):
    """Boots the test Application and watches the UART: the IO Board and the Instrument
    Board are each read once ("not fitted"), before the first Service starts
    initialising."""
    u = run_scenario("normal", env=TEST_RAM_ENV)
    u.wait_for(r"starting the scheduler$", 5)
    lines = [line for _, line in u.lines]
    first = next(i for i, ln in enumerate(lines) if ln.endswith("\tInitialising"))
    for board in ("IO Board", "Instrument Board"):
        at = [
            i
            for i, ln in enumerate(lines)
            if re.search(rf"\[BoardHelper\]\s*\tINFO\t\t{board}: not fitted$", ln)
        ]
        assert len(at) == 1 and at[0] < first, (board, at, first)


@pytest.mark.parametrize("kind", list(MISSING))
def test_missing_required_board_fatal(kind, request, uart):
    """With no Boards fitted, boots a test Application that needs the Boards below: it
    stops with a Fatal Error saying what it found and what it needs, on the LCD and the
    UART (repeated), before any Service has initialised.

    | Case | Application needs | Fatal Error |
    |---|---|---|
    | io | an IO Board | 32: IO Board not accepted: found none |
    | instrument | an Instrument Board | 33: Instrument Board not accepted: found none |
    | both | both Boards | 32: IO Board not accepted: found none |
    """
    boot(request, uart, kind)
    wait_fatal(uart, kind)
    st = wait_state(lambda s: s.screen == FATAL, 15, "the Fatal Error screen")
    code, text = fatal_text(kind)
    assert st.fatal[0] == f"Fatal Error {code}"
    assert ": ".join(st.fatal[1:3]) == text
    time.sleep(2.5)  # the UART repeat
    assert uart.lines_matching(rf"^FATAL .*\tERROR\t{code}\t")
    assert "Initialising" not in uart.text


def test_missing_board_restart_and_factory_reset(request, uart):
    """From the Fatal Error of an Application that needs an IO Board, holds Soft Key 4:
    the board restarts, and the next boot reports the last Fatal Error (32) and stops
    again. Then holds Soft Keys 1 and 4 at reset: a Factory Reset still happens."""
    boot(request, uart, "io")
    wait_fatal(uart, "io")
    uart.clear()
    hold_keys(KEY4)
    uart.wait_for(r"Soft Key 4 held for 3 s: restarting", 6)
    hold_keys(0)
    uart.wait_for(r"Last Fatal Error: 32 IO Board not accepted", 5)
    wait_fatal(uart, "io")
    uart.clear()
    reset_with(0, keys=KEY1 | KEY4)
    uart.wait_for(r"Factory Reset done; restarting$", 8)
    hold_keys(0)
    uart.wait_for(r"(?s)Factory Reset done.*\tERROR\t32\t", 8)


@pytest.mark.parametrize(
    "kind, io, instrument",
    [
        pytest.param("io", True, False, marks=pytest.mark.needs_boards("io")),
        pytest.param(
            "instrument", False, True, marks=pytest.mark.needs_boards("instrument")
        ),
        pytest.param(
            "both", True, True, marks=pytest.mark.needs_boards("io", "instrument")
        ),
    ],
    ids=["io", "instrument", "both"],
)
def test_real_board_fitted(kind, io, instrument, request, uart):
    """With the Boards below fitted, boots a test Application that needs them and reads
    CORE's Board Status Values over SCPI: the Application runs, each fitted Board is
    reported with its name, revision, serial number (and firmware version for the IO
    Board), and there is no Warning.

    | Case | Boards fitted and needed |
    |---|---|
    | io | IO Board (P0004-PCB-002) |
    | instrument | Instrument Board (Test Board) |
    | both | IO Board and Instrument Board |

    The Board Helper is from issue #45; no IO or Instrument Board exists yet (issue
    #61)."""
    boot(request, uart, kind)
    answer_blank_prompt(uart)
    uart.wait_for(r"starting the scheduler$", 10)
    s = open_scpi(uart, f"GTE Test {MISSING[kind][0]}")
    want = {}
    if io:
        want["ioBoard"] = "P0004-PCB-002"
        want["ioBoardRevision"] = want["ioBoardSerial"] = r"\d+"
        want["ioBoardFirmware"] = r"\d+\.\d+"
    if instrument:
        want["instrumentBoard"] = "Test Board"
        want["instrumentBoardRevision"] = want["instrumentBoardSerial"] = r"\d+"
    try:
        for name, pattern in want.items():
            got = s.status("CORE", name)
            assert re.fullmatch(f'"{pattern}"', got), (name, got)
        assert not s.warnings_active()
    finally:
        s.close()
