"""Application commands (issue #44): an Application registers its own SCPI subtree,
with context pointers (no globals in the parser) and numeric suffixes (issues #6,
#15)."""

import pytest

from gte_fixtures import (
    BOOT_RE,
    SCENARIOS,
    TEST_RAM_ENV,
    build_cached,
    put_on_board,
    reset_with,
)

pytestmark = [pytest.mark.hardware, pytest.mark.scpi1, pytest.mark.test_app]


def test_application_commands(scpi):
    """Sets TEST:A:VAL 5 and TEST:B:VAL 7, two commands the test Application registers
    with one handler but different contexts: each reads back its own value, in short and
    long form.

    Context pointers and suffixes are from issues #6, #15 and #44."""
    scpi.ok("TEST:A:VAL 5;TEST:B:VAL 7")
    assert scpi.query("TEST:A:VAL?;TEST:B:VAL?") == "5;7"
    assert scpi.query("TEST:A:VALue?;:TEST:B:VALUE?") == "5;7"


def test_numeric_suffix(scpi):
    """Sets values through TEST:CHANnel<n>:VAL with suffixes 2 and 4 and with none: each
    reaches the handler as that channel (no suffix is channel 1), and channel 9, out of
    range, is refused with error -114 both to set and to query."""
    scpi.ok("TEST:CHAN2:VAL 3;TEST:CHANNEL4:VAL 8;TEST:CHAN:VAL 1")
    got = [scpi.query(f"TEST:CHAN{n}:VAL?") for n in (1, 2, 3, 4)]
    assert got == ["1", "3", "0", "8"]
    scpi.write("TEST:CHAN9:VAL 1")
    scpi.write("TEST:CHAN9:VAL?")
    assert scpi.no_reply()
    assert [e[0] for e in scpi.errors()] == [-114, -114]


@pytest.mark.parametrize(
    "scenario, message",
    [
        ("scpi_table_full", r"SCPI command table full: TFULl:N[A-Z]+"),
        ("scpi_collision", r"SCPI command hash collision or duplicate: TCOLAlpha:"),
        ("scpi_short_form", r"SCPI keywords share a short form: TSHOrtB"),
    ],
    ids=["table-full", "collision", "short-form"],
)
def test_command_table_limits(request, uart, scenario, message):
    """Boots a test firmware scenario that registers SCPI commands the parser can't
    hold: boot stops with a Fatal Error naming the command's header, as below.

    | Case | The scenario registers | Error code and header named |
    |---|---|---|
    | table-full | more commands than the table holds | 1101, TFULl:N... |
    | collision | two headers with the same 32-bit hash | 1102, TCOLAlpha: |
    | short-form | a keyword another's short form matches | 1105, TSHOrtB |

    The parser keeps one table of keywords for every command (issue #68); the error is
    from open question 10."""
    put_on_board(request, build_cached(TEST_RAM_ENV))
    uart.clear()
    reset_with(SCENARIOS[scenario], config_action="fresh")
    uart.wait_for(BOOT_RE, 5)
    uart.wait_for(rf"\[SCPI\]\s*\tERROR\t110[125]\t{message}", 5)
