"""Every SCPI command the board has, each with every kind of argument there is, over
USB and over TCP: not a random sample, the whole of it. How the fuzz tests work, and how
to repeat a failure, is in fuzz_common.py.

The commands are found in Core's sources (fuzz_common.core_headers), so a new one is
covered as soon as it is written. FORBIDDEN ones are left out, as everywhere.
"""

from __future__ import annotations

import random
import re

import pytest

from gte_fixtures import DIAG_KEY, Scpi
from fuzz_common import (
    FORBIDDEN,
    NUMBERS,
    WORDS,
    Fuzz,
    Memory,
    core_headers,
    fuzz,
    resync,
)
from net_common import needs_network
from test_fuzz_ethernet import locked_net, tcp_scpi

__all__ = ["fuzz", "locked_net"]
pytestmark = [pytest.mark.hardware, pytest.mark.test_app]

EVERY = 8  # lines between checks that the board still answers
APP = '"APPLICATION_TEST"'

# One of each kind of argument, as it is written on a line
QUOTED = [
    '""',
    '"x"',
    *(f'"{"x" * n}"' for n in (15, 16, 17, 31, 32, 63, 64, 95, 96, 127, 128, 200)),
    '"a""b"',
    '""""',
    '"a;b"',
    '"a,b"',
    '"a:b"',
    '"\\"',
    '"%s%n%x"',
    '"\t"',
    '"é"',
    "'single'",
    '"unterminated',
    'unopened"',
    "''",
]
OTHERS = [
    "#H1F",
    "#B101",
    "#Q17",
    "#HZZ",
    "#",
    "1.5E+3",
    "1E-400",
    "-0",
    "+0",
    "0.0",
    "1,",
    ",1",
    ",",
    ",,",
    "MINimum",
    "MAXimum",
    "DEFault",
    "MIN",
    "MAX",
    "DEF",
    "INFinity",
    "NINF",
    "NAN",
    "ON",
    "OFF",
    "SD",
    "USB",
    "CORE",
    '"CORE"',
    '"NETWORK"',
    '"WEB"',
    APP,
    '"NO_SUCH_SERVICE"',
    '"logLevel"',
    '"count"',
    '"heapFree"',
]
ARGS = list(dict.fromkeys(NUMBERS + WORDS + QUOTED + OTHERS))

# Two or three arguments: the shapes SYST:GTE:PAR and its kin take, right and wrong
MORE = [
    [APP, '"count"'],
    [APP, '"count"', "MIN"],
    [APP, '"count"', "MAX"],
    [APP, '"count"', "DEF"],
    [APP, '"count"', "100"],
    [APP, '"count"', "105"],
    [APP, '"gain"', "9.99"],
    [APP, '"name"', '"' + "n" * 17 + '"'],
    [APP, '"colour"', '"#FFFFFF"'],
    [APP, '"address"', "255.255.255.255"],
    [APP, '"mode"', "SLOW"],
    [APP, '"enabled"', "ON"],
    [APP, '"label"'],
    [APP, '"nothing"'],
    [APP, '""'],
    ['""', '""'],
    ['"CORE"', '"logLevel"'],
    ['"CORE"', '"logLevel"', "MAX"],
    ['"' + "s" * 100 + '"', '"' + "p" * 100 + '"'],
    ["1", "2"],
    ["1", "2", "3"],
    ['"a"', "1", "ON", "#H1", "2.5"],
]
MANY = [8, 9, 10, 30]  # arguments; a command takes at most 8 (kScpiMaxParams)
SUFFIXES = ["0", "1", "2", "9", "99", "65536", "4294967296", "#", "-1"]


def headers(allowed=lambda h: not h.startswith("DIAG")) -> list[str]:
    return [
        h for h in core_headers() if allowed(h) and not FORBIDDEN.search(h.encode())
    ]


def short(header: str) -> str:
    return re.sub(r"[a-z]", "", header)


def other_form(header: str) -> str:
    """Its query if it's a setting, or the setting if it's a query."""
    return header[:-1] if header.endswith("?") else header + "?"


def numbered(header: str, suffix: str, at: int) -> str:
    """With a number on its `at`th keyword (as CHANnel2 has)."""
    keywords = header.split(":")
    at %= len(keywords)
    word = keywords[at]
    query = word.endswith("?")
    keywords[at] = word.rstrip("?") + suffix + ("?" if query else "")
    return ":".join(keywords)


def lines_for(header: str) -> list[str]:
    """Every line to send for one command."""
    h = short(header)
    out = [h, header, h.lower(), other_form(h)]
    out += [f"{h} {a}" for a in ARGS]
    out += [f"{h} {','.join(m)}" for m in MORE]
    out += [f"{h} {','.join(['1'] * n)}" for n in MANY]
    out += [f"{other_form(h)} {a}" for a in ('"x"', "1", APP)]
    for i, suffix in enumerate(SUFFIXES):
        out.append(numbered(h, suffix, i))
    out += [f"{h};{h}", f"{h} 1;{h} 2", f":{h}", f"{h}::", f"{h}:"]
    return out


def sendable(line: str) -> bool:
    """Not FORBIDDEN, the test Application's name aside (its "TEST" is harmless)."""
    return not FORBIDDEN.search(line.replace(APP, "").encode())


def matrix(allowed=lambda h: not h.startswith("DIAG")) -> list[str]:
    lines = [line for h in headers(allowed) for line in lines_for(h)]
    return [line for line in dict.fromkeys(lines) if sendable(line)]


def run_matrix(f: Fuzz, open_session, lines: list[str]):
    """Each line in turn on the session `open_session` gives, checking every EVERY
    lines that the board answers. A session the board closes (SYSTem:LOCal does) is
    opened again."""
    s = open_session()
    s.check_queue_at_end = False
    memory = None
    for i, rng in f.cases(len(lines)):
        line = lines[i % len(lines)]
        f.sent(line)
        try:
            s.write(line)
            if i % EVERY == EVERY - 1:
                resync(f, s, rng)
        except (OSError, AssertionError):
            # Closed by the board (SYSTem:LOCal); a new session must work
            s.close()
            s = open_session()
            s.check_queue_at_end = False
            resync(f, s, rng)
        if i == 400:
            memory = Memory.of(s)
    resync(f, s, random.Random(0))  # and clears what the last lines left queued
    if memory:
        memory.check(s)
    s.close()


@pytest.mark.scpi1
def test_usb_every_command(scpi, fuzz: Fuzz):
    """Sends every SCPI command of Core's that isn't DIAGnostic over USB in every form:
    long, short, lower case, as a query and as a setting, with no argument, with each of
    about 150 kinds (numbers at every edge, words, quoted texts of 0 to 200 characters,
    other bases, half-quoted, with ; , : in them), with 2 to 30 arguments, and with a
    number on each keyword. After every 8 lines a plain query still gets the right
    answer, and the board doesn't restart, log an error or lose memory."""
    path = scpi.path
    scpi.close()
    run_matrix(fuzz, lambda: Scpi(path), matrix())


@pytest.mark.scpi1
@needs_network
def test_tcp_every_command(locked_net, fuzz: Fuzz):
    """Sends every SCPI command of Core's that isn't DIAGnostic over TCP, in every form
    and with every kind of argument, as test_usb_every_command does over USB. After
    every 8 lines a plain query still gets the right answer, a session the board ends
    (SYSTem:LOCal) can be opened again, and the board doesn't restart, log an error or
    lose memory."""
    run_matrix(fuzz, lambda: tcp_scpi(locked_net.ip), matrix())


# DIAGnostic commands that stop, hang or cut off the board, or hide what the tests
# watch (MEMory:RESet clears the stacks' high-water marks), aren't sent even unlocked.
DIAG_LEFT_OUT = re.compile(
    r"FATal|HANG|NETWork:LINK|MEMory:RESet|THERmal|LOG:STALl|LOG:RESet|UNLock"
)


@pytest.mark.scpi1
def test_usb_every_diagnostic_command(scpi, fuzz: Fuzz):
    """Unlocks the DIAGnostic commands and sends each one that doesn't stop, hang or cut
    off the board over USB in every form and with every kind of argument, as
    test_usb_every_command does. After every 8 lines a plain query still gets the right
    answer, and the board doesn't restart, log an error or lose memory."""
    path = scpi.path
    scpi.close()

    def unlocked() -> Scpi:
        s = Scpi(path)
        s.ok(f'DIAG:UNL "{DIAG_KEY}"')
        return s

    lines = matrix(lambda h: h.startswith("DIAG") and not DIAG_LEFT_OUT.search(h))
    assert len(lines) > 1000
    run_matrix(fuzz, unlocked, lines)
    s = unlocked()
    s.write("DIAG:STOR:DET 1")  # the SD card's slot as it really is
    s.write("DIAG:USBH:VBUS 1")
    s.write("*CLS")
    s.close()
