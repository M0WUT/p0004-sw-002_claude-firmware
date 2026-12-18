"""Fuzzing the board's USB and Ethernet inputs: what the test_fuzz_*.py files share.

Every input is made from a seed, the test's name and the case's number, so a run can be
repeated exactly, and case 137 is the same whether or not cases 0 to 136 ran first:

    --gte-fuzz-seed=N       another set of inputs (default 1, so that the suite's report
                            is of the same inputs every time)
    --gte-fuzz-cases=N      run N cases in each test instead of its own number
    --gte-fuzz-scale=K      run K times each test's own number (for a long run)
    --gte-fuzz-cases=A-B    run only cases A to B (to repeat a failure)

Each test leaves its inputs in logs/<rig>/fuzz-<test>.log, and a failure shows the last
few. Two kinds of check follow every input:

- The board is still well: it hasn't restarted, stopped with a Fatal Error or logged an
  ERROR, and it answers a question it is asked next.
- Where the input is a real command with something wrong in it (bad_command), it is
  refused with the right error, gives no reply, and changes nothing.

Inputs that would be *right* to disturb the board or the bench are never sent: see
FORBIDDEN.
"""

from __future__ import annotations

import random
import re
import string
import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import NoReturn

import pytest

from gte_fixtures import DIAG_KEY, REPO, Scpi, ScpiError, log_dir
from test_scpi_diag import MIN_STACK_WORDS, stacks

SHOWN = 5  # how many of the last inputs a failure shows
CHECK_EVERY = 20  # cases between looks at the UART

# Never sent: commands and settings that restart or stop the board, erase a medium,
# make a sound, or hide what the tests watch. Matched in any case, anywhere in the
# input.
FORBIDDEN = re.compile(
    rb"REB|SEC|ERASE|ENGINEERING|TEST|BEEP|LOGL|CRITICAL|\bUI\b", re.I
)


class Fuzz:
    """One test's cases, and the record of them."""

    def __init__(self, request, uart):
        self.name = re.sub(r"\W+", "-", request.node.name).strip("-")
        self.seed = request.config.getoption("--gte-fuzz-seed")
        self.wanted = request.config.getoption("--gte-fuzz-cases")
        self.scale = request.config.getoption("--gte-fuzz-scale")
        self.uart = uart
        self.case = -1
        self.last: deque[str] = deque(maxlen=SHOWN)
        self.path = log_dir() / f"fuzz-{self.name}.log"
        self.log = open(self.path, "w")

    def cases(self, count: int) -> Iterator[tuple[int, random.Random]]:
        """`count` cases (or what --gte-fuzz-cases says): each one's number and its
        random numbers. Checks the UART as it goes."""
        first, last = 0, count * self.scale - 1
        if self.wanted:
            a, dash, b = self.wanted.partition("-")
            first, last = (int(a), int(b)) if dash else (0, int(a) - 1)
        for self.case in range(first, last + 1):
            yield self.case, random.Random(f"{self.seed}/{self.name}/{self.case}")
            if self.case % CHECK_EVERY == 0:
                self.check_uart()
        self.check_uart()

    def sent(self, data: bytes | str):
        """Record an input, before it is sent."""
        line = f"case {self.case}: {data!r}"
        self.last.append(line if len(line) < 400 else line[:400] + "...")
        self.log.write(line + "\n")
        self.log.flush()

    def fail(self, why: str) -> NoReturn:
        pytest.fail(
            f"{why}\nseed {self.seed}, case {self.case}. Last inputs (all of them are "
            f"in {self.path}):\n" + "\n".join(self.last),
            pytrace=False,
        )

    def check_uart(self):
        """No restart, Fatal Error or ERROR since the board was started."""
        if len(self.uart.lines_matching(r"^GTE boot ")) > 1:
            self.fail("the board restarted")
        bad = self.uart.lines_matching(r"^FATAL |\t(ERROR|CRITICAL)\t")
        if bad:
            self.fail(f"the board logged: {bad[0][1].string}")

    def close(self):
        self.log.close()


@pytest.fixture
def fuzz(request, uart):
    f = Fuzz(request, uart)
    yield f
    f.close()


@dataclass
class Memory:
    """What must not shrink while a test runs. Take it after some cases of every kind:
    newlib allocates a task's scratch the first time it formats a float."""

    heap: int

    SLACK = 1024  # B: allocations that come and go

    @classmethod
    def of(cls, s: Scpi) -> "Memory":
        return cls(int(s.status("CORE", "heapFree")))

    def check(self, s: Scpi):
        """No heap lost, and no task's stack nearly used up. Unlocks DIAG, so it comes
        last."""
        now = Memory.of(s).heap
        assert now > self.heap - self.SLACK, f"heap free: {self.heap} B, then {now} B"
        s.ok(f'DIAG:UNL "{DIAG_KEY}"')
        short = {n: w for n, w in stacks(s).items() if w < MIN_STACK_WORDS}
        assert not short, f"stacks nearly used up (words never used): {short}"


# ------------------------------------------------------------- random and mangled

# Where bugs tend to be: around what a byte, a signed or unsigned word holds
NUMBERS = (
    "0 1 -1 127 128 255 256 32767 32768 65535 65536 2147483647 2147483648 -2147483648 "
    "-2147483649 4294967295 4294967296 9223372036854775807 9223372036854775808 1e9 "
    "1e999 -1e999 nan inf 0x7F 0.1 .5 5. 00001 +5 1" + "0" * 60
).split()
WORDS = "ON OFF MIN MAX DEF INFO SD USB TRUE %s%n %d ../.. #RRGGBB #XXXXXX".split()


def scramble(rng: random.Random, data: bytes, pieces: tuple[bytes, ...] = ()) -> bytes:
    """`data` with one to four things done to it."""
    out = bytearray(data)
    for _ in range(rng.randint(1, 4)):
        at = rng.randint(0, len(out))
        what = rng.randrange(7)
        if what == 0 and out:  # one bit
            out[at % len(out)] ^= 1 << rng.randrange(8)
        elif what == 1 and out:  # one byte
            out[at % len(out)] = rng.randrange(256)
        elif what == 2:  # some bytes gone
            del out[at : at + rng.randint(1, 8)]  # noqa: E203
        elif what == 3:  # some bytes more
            out[at:at] = rng.randbytes(rng.randint(1, 8))
        elif what == 4:  # a piece of itself again
            piece = out[at : at + rng.randint(1, 32)]  # noqa: E203
            out[at:at] = piece * rng.randint(1, 8)
        elif what == 5:  # cut short
            del out[at:]
        else:
            out[at:at] = rng.choice(pieces or (b"\0", b"\xff"))
    return bytes(out)


def permitted(make: Callable[[], bytes]) -> bytes:
    """The first input from `make` that isn't FORBIDDEN."""
    while True:
        data = make()
        if not FORBIDDEN.search(data):
            return data


def core_headers() -> list[str]:
    """Every SCPI header Core's sources register, as they are written there."""
    found: list[str] = []
    for source in sorted((REPO / "lib/services/src/gte").glob("*.cc")):
        found += re.findall(r'Register\(\s*"([^"%]+)"', source.read_text())
    assert len(found) > 50, found
    return found


def spelled(rng: random.Random, header: str) -> str:
    """A header in its long or short form, in some mix of cases."""
    if rng.random() < 0.7:
        header = re.sub(r"[a-z]", "", header)
    return rng.choice((str, str.lower, str.upper))(header)


def argument(rng: random.Random) -> str:
    """Some argument: perhaps a right one."""
    names = (
        "CORE",
        "NETWORK",
        "DISPLAY",
        "SCPI",
        "WEB",
        "count",
        "instrumentVersion",
        "hostname",
    )
    return rng.choice(
        (
            rng.choice(NUMBERS),
            rng.choice(WORDS),
            f'"{rng.choice(names)}"',
            f'"{rng.choice(WORDS)}"',
            '"' + "".join(rng.choices(string.printable, k=rng.randint(0, 80))) + '"',
            "".join(rng.choices(string.ascii_letters, k=rng.randint(1, 12))),
            "",
        )
    )


def mangled_line(rng: random.Random, headers: list[str]) -> bytes:
    """One to three real commands with any arguments, most of them then scrambled."""

    def make() -> bytes:
        units = []
        for _ in range(rng.randint(1, 3)):
            args = ",".join(argument(rng) for _ in range(rng.choice((0, 1, 2, 3, 9))))
            units.append(f"{spelled(rng, rng.choice(headers))} {args}".rstrip(" "))
        line = rng.choice((";", ";:", "; ")).join(units).encode()
        if rng.random() < 0.7:
            pieces = (b";", b":", b",", b'"', b"'", b"?", b"*", b"#", b"\0", b"\n")
            line = scramble(rng, line, pieces)
        return line

    return permitted(make)


def random_bytes(rng: random.Random) -> bytes:
    """Any bytes: none to three times the longest line, some with line ends in them."""

    def make() -> bytes:
        size = rng.choice((1, 8, 64, 255, 256, 257, 800))
        data = bytearray(rng.randbytes(rng.randint(0, size)))
        for _ in range(rng.choice((0, 0, 1, 5))):
            data.insert(rng.randint(0, len(data)), 0x0A)
        if rng.random() < 0.3:  # text only
            data = bytearray(b & 0x7F for b in data)
        return bytes(data)

    return permitted(make)


def resync(f: Fuzz, s: Scpi, rng: random.Random, timeout: float = 5):
    """End whatever line the board is in, then ask it something: whatever it still has
    to say to the fuzzing comes first, and then the right answer must."""
    a, b = rng.randrange(256), rng.randrange(64)
    want = f"{a};{b}"
    s.write("")
    s.write(f"*CLS;*ESE {a};*SRE {b};*ESE?;*SRE?")
    end = time.time() + timeout
    seen = b""
    while time.time() < end:
        try:
            got = s.read_line(max(0.1, end - time.time()))
        except UnicodeDecodeError:
            continue  # the fuzzing's own text, quoted back
        except ScpiError as e:
            seen = str(e).encode()
            break
        if got == want:
            return
        seen = got.encode()
    f.check_uart()
    f.fail(f"no answer to a plain query after the input (last reply: {seen[-200:]!r})")


# --------------------------------------------------- real commands, wrong arguments

APP = '"APPLICATION_TEST"'


@dataclass(frozen=True)
class Arg:
    """What an argument has to be."""

    kind: str  # integer, float, boolean, choice, text, colour, address, name
    good: str = ""  # one that is right, as it is written in a command
    low: float = 0
    high: float = 0
    step: float = 0
    length: int = 0  # the longest text it takes


SERVICE_NAME = Arg("name", APP)
PARAMETERS = {  # the test Application's, one of each type at least
    "count": Arg("integer", "35", 0, 100, 5),
    "channels": Arg("integer", "3", 1, 8),
    "gain": Arg("float", "2.5", 0, 10, 0.5),
    "enabled": Arg("boolean", "OFF"),
    "mode": Arg("choice", "FAST"),
    "name": Arg("text", '"Fuzz"', length=16),
    "colour": Arg("colour", '"#E1970C"'),
    "address": Arg("address", "10.1.2.3"),
}


@dataclass(frozen=True)
class Command:
    header: str
    args: tuple[Arg, ...] = ()

    def line(self, args: list[str] | None = None) -> str:
        given = [a.good for a in self.args] if args is None else args
        return f"{self.header} {','.join(given)}" if given else self.header


SETTERS = [
    Command(f'SYST:GTE:PAR {APP},"{name}",', (arg,)) for name, arg in PARAMETERS.items()
]
NUMERIC = [
    Command("*ESE", (Arg("integer", "17", 0, 255),)),
    Command("*SRE", (Arg("integer", "9", 0, 255),)),
    Command("STAT:OPER:ENAB", (Arg("integer", "300", 0, 65535),)),
    Command("STAT:QUES:ENAB", (Arg("integer", "301", 0, 65535),)),
    Command("TEST:OPER:STAT", (Arg("integer", "0", 0, 1),)),
]
VALUES = [  # these may be negative
    Command(f"TEST:{where}:VAL", (Arg("integer", str(41 + i), -1e6, 1e6),))
    for i, where in enumerate(("A", "CHAN1", "CHAN2", "CHAN3", "CHAN4"))
]
NAMED = [
    Command("SYST:GTE:PAR?", (SERVICE_NAME, Arg("name", '"count"'))),
    Command("SYST:GTE:STAT?", (SERVICE_NAME, Arg("name", '"label"'))),
    Command("SYST:GTE:PAR:CAT?", (SERVICE_NAME,)),
    Command("SYST:GTE:STAT:CAT?", (SERVICE_NAME,)),
    Command("SYST:GTE:PAR:DEF", (SERVICE_NAME,)),
    Command(
        "SYST:GTE:PAR", (SERVICE_NAME, Arg("name", '"count"'), PARAMETERS["count"])
    ),
]
BARE = [
    Command(header)
    for header in (
        "*IDN? *CLS *RST *OPC *OPC? *WAI *ESE? *ESR? *SRE? *STB? *TST? ABOR "
        "SYST:ERR? SYST:ERR:COUN? SYST:VERS? SYST:REB SYST:LOC SYST:REM STAT:OPER? "
        "STAT:OPER:COND? STAT:QUES:COND? STAT:PRES SYST:GTE:CAT? SYST:GTE:RES:REQ? "
        "TEST:A:VAL? TEST:CHAN2:VAL?"
    ).split()
]
LETTERS = "ghijklmnoqrstuvwyzGHIJKLMNOQRSTUVWYZ"  # in no number, in any base or form


def word(rng: random.Random) -> str:
    return "".join(rng.choices(LETTERS, k=rng.randint(4, 10)))


def number(rng: random.Random, low: float, high: float) -> str:
    return str(rng.randint(int(low), int(high)))


def with_last(c: Command, value: str) -> str:
    """The command with its last argument replaced. (A SETTERS header ends in a comma:
    the value follows it.)"""
    if c in SETTERS:
        return c.header + value
    return c.line([a.good for a in c.args[:-1]] + [value])


# Each kind of wrong command: (the line, the errors it may give)
Bad = tuple[str, tuple[int, ...]]


def missing(rng: random.Random) -> Bad:
    c = rng.choice(NUMERIC + VALUES + NAMED)
    args = [a.good for a in c.args]
    return c.line(args[: rng.randrange(len(args))]), (-109,)


def too_many(rng: random.Random) -> Bad:
    c = rng.choice(NUMERIC + VALUES + NAMED + BARE)
    # SYST:GTE:PAR? takes a third argument of its own: MIN, MAX or DEF
    least = 2 if c.header == "SYST:GTE:PAR?" else 1
    extra = [rng.choice(("1", "-5", "ON", '"x"', word(rng)))] * rng.choice(
        (least, least + 1, 7, 12)
    )
    return c.line([a.good for a in c.args] + extra), (-108,)


def delimiter(rng: random.Random) -> Bad:
    kind = rng.randrange(3)
    if kind == 0:  # between the header's keywords
        wrong = rng.choice("./,-_|\\")
        c = rng.choice(NUMERIC[2:] + VALUES + NAMED)
        return c.line().replace(":", wrong, 1), (-113,)
    if kind == 1:  # between the header and its argument
        c = rng.choice(NUMERIC + VALUES)
        return f"{c.header}{rng.choice(',:=/.|')}{c.args[0].good}", (-113,)
    # Between the arguments. A ";" ends the command, and what follows is another.
    c = rng.choice(
        [c for c in NAMED if len(c.args) > 1 and c.header != "SYST:GTE:PAR?"]
    )
    wrong = rng.choice((" ", ";", ":", "|", "/", ".", "\t", " - ", "="))
    return (
        f"{c.header} " + wrong.join(a.good for a in c.args),
        (-109, -113, -104, -224),
    )


def negative(rng: random.Random) -> Bad:
    c = rng.choice(NUMERIC + SETTERS[:3])
    value = "-" + rng.choice((number(rng, 1, 9), number(rng, 10, 10**9)))
    return with_last(c, value), (-222,)


def letters(rng: random.Random) -> Bad:
    c = rng.choice(NUMERIC + VALUES + SETTERS[:3])
    digits = number(rng, 1, 99)
    at = rng.randint(0, len(digits))
    mixed = digits[:at] + rng.choice(LETTERS) + digits[at:]
    return with_last(c, rng.choice((mixed, word(rng), "5 5", "--5", "1.2.3"))), (-104,)


def out_of_range(rng: random.Random) -> Bad:
    c = rng.choice(NUMERIC + VALUES + SETTERS[:3])
    high = int(c.args[0].high)
    over = rng.choice((1, rng.randint(2, 1000), 2**31, 2**32, 2**32 + 5, 2**62))
    if c.args[0].step and over == 1:
        over = 5  # on the step, so only the range is wrong
    return with_last(c, str(high + over)), (-222,)


def off_step(rng: random.Random) -> Bad:
    if rng.random() < 0.5:
        n = rng.choice([n for n in range(101) if n % 5])
        return with_last(SETTERS[0], str(n)), (-224,)
    value = rng.randint(0, 9) + rng.choice((0.1, 0.2, 0.3, 0.4, 0.6, 0.7, 0.9, 0.49))
    return with_last(SETTERS[2], f"{value:.2f}"), (-224,)


def quoting(rng: random.Random) -> Bad:
    """Quotes where there should be none, none where there should be, or only one."""
    c = rng.choice(
        NUMERIC + VALUES + NAMED + [s for s in SETTERS if "address" not in s.header]
    )
    good = c.args[-1].good
    bare = good.strip('"')
    wrong = rng.choice((bare, f'"{bare}', f'{bare}"')) if bare != good else f'"{good}"'
    return with_last(c, wrong), (-104,)


def bad_choice(rng: random.Random) -> Bad:
    name, codes = rng.choice((("mode", (-224,)), ("enabled", (-104,))))
    wrong = rng.choice(("2", "-1", "YES", "NONE", "FASTER", "OFFF", "O", word(rng)))
    return f'SYST:GTE:PAR {APP},"{name}",{wrong}', codes


def bad_colour(rng: random.Random) -> Bad:
    digits = "".join(rng.choices("0123456789abcdefABCDEF", k=6))
    at = rng.randrange(6)
    wrong = rng.choice("XxGgZz -+.#%")
    value = rng.choice(
        (
            "#" + digits[:at] + wrong + digits[at + 1 :],  # noqa: E203
            "#" + digits[:at] + "X" + digits[at + 1 :],  # noqa: E203
            "#" + digits[:at],  # short
            "#" + digits + rng.choice("0aX"),  # long
            digits,
            "0x" + digits,
            rng.choice("XG$") + digits,
            "red",
            "#XXXXXX",
            "255,0,0",
        )
    )
    return with_last(SETTERS[6], f'"{value}"'), (-224,)


def bad_address(rng: random.Random) -> Bad:
    octets = [number(rng, 0, 255) for _ in range(4)]
    at = rng.randrange(4)
    what = rng.randrange(6)
    if what == 0:
        octets[at] = rng.choice(("256", "999", "65536", "4294967297"))
    elif what == 1:
        octets[at] = "-" + number(rng, 1, 255)
    elif what == 2:
        # A space before the first would be the space after the comma, which SCPI allows
        spaced = (" 1",) if at else ()
        octets[at] = rng.choice(("X", "1x", "", "a", "*", "+1") + spaced)
    elif what == 3:
        octets.append(number(rng, 0, 255))
    elif what == 4:
        del octets[at]
    else:
        return with_last(SETTERS[7], rng.choice("-:/ ").join(octets)), (-104,)
    return with_last(SETTERS[7], ".".join(octets)), (-104,)


def bad_text(rng: random.Random) -> Bad:
    if rng.random() < 0.4:
        long = "".join(rng.choices(string.ascii_letters, k=rng.randint(17, 180)))
        return with_last(SETTERS[5], f'"{long}"'), (-222,)
    text = list("".join(rng.choices(string.ascii_letters, k=rng.randint(1, 12))))
    text.insert(rng.randint(0, len(text)), rng.choice("()[]{}<>|\\~^`,;\t"))
    return with_last(SETTERS[5], f'"{"".join(text)}"'), (-224,)


def channel(rng: random.Random) -> Bad:
    absent = rng.choice(
        (0, 5, 6, 9, 10, 99, 255, 256, 257, 65537, 2**31, 2**32 + 1, 10**30)
    )
    what = rng.randrange(3)  # (with no number at all, it is channel 1)
    if what == 0:
        return f"TEST:CHAN{absent}:VAL {number(rng, 0, 99)}", (-114,)
    if what == 1:
        return f"TEST:CHAN{absent}:VAL?", (-114,)
    wrong = rng.choice(("-1", "X", "1X", "1.5", "#", "#1", "(1)"))
    return f"TEST:CHAN{wrong}:VAL?", (-113,)


def unknown_name(rng: random.Random) -> Bad:
    c = rng.choice(NAMED)
    args = [a.good for a in c.args]
    at = rng.randrange(min(len(args), 2))
    args[at] = rng.choice(
        (f'"{word(rng)}"', '""', args[at][:-1] + 'X"', args[at][:-2] + '"')
    )
    return c.line(args), (-224,)


def unknown_command(rng: random.Random) -> Bad:
    c = rng.choice(NUMERIC + VALUES + NAMED)
    keywords = c.header.split(":")
    at = rng.randrange(len(keywords))
    query = "?" if keywords[at].endswith("?") else ""
    keywords[at] = keywords[at].rstrip("?") + rng.choice(LETTERS) * 2 + query
    return Command(":".join(keywords), c.args).line(), (-113,)


def too_long(rng: random.Random) -> Bad:
    """A command that would work, in a line longer than the 255-character buffer."""
    c = rng.choice(NUMERIC + VALUES)
    start = with_last(c, "1")
    size = rng.choice((256, 257, 300, 512, 513, 1024, 5000, 20000))
    filler = rng.choice((" ", ";*WAI", ";*ESE 1", ",1", "0", "A", ":SYST", '"', ";"))
    line = start + filler * (size // len(filler) + 1)
    return line[: rng.choice((size, size + 1))], (-363,)


SET_ONLY = (
    "*CLS *RST *WAI ABOR SYST:REB SYST:LOC SYST:REM STAT:PRES SYST:GTE:PAR:DEF "
    "TEST:COUN TEST:WARN"
).split()
QUERY_ONLY = (
    "*IDN *ESR *STB *TST SYST:ERR SYST:ERR:NEXT SYST:ERR:COUN SYST:VERS STAT:OPER "
    "STAT:OPER:COND STAT:OPER:EVEN STAT:QUES STAT:QUES:COND SYST:GTE:CAT SYST:GTE:STAT "
    "SYST:GTE:PAR:CAT SYST:GTE:STAT:CAT SYST:GTE:RES:REQ TEST:KEYS TEST:UPT"
).split()


def query_only(rng: random.Random) -> Bad:
    """Setting what can only be read, or reading what can only be set."""
    value = rng.choice(("", " 0", " 1", ' "X"', f" {APP}", f' {APP},"label","X"'))
    what = rng.randrange(4)
    if what == 0:  # a Status Value, as if it were a Config Parameter
        name = rng.choice(("label", "counter", "ready", "temperature", "dataUsed"))
        return f'SYST:GTE:PAR {APP},"{name}",{rng.choice(("1", "ON"))}', (-224,)
    if what == 1:
        return f"{rng.choice(SET_ONLY)}?{value}", (-113,)
    return rng.choice(QUERY_ONLY) + value, (-113,)


BAD_COMMANDS: dict[str, Callable[[random.Random], Bad]] = {
    "missing": missing,
    "too-many": too_many,
    "delimiter": delimiter,
    "negative": negative,
    "letters": letters,
    "range": out_of_range,
    "step": off_step,
    "quoting": quoting,
    "choice": bad_choice,
    "colour": bad_colour,
    "address": bad_address,
    "text": bad_text,
    "channel": channel,
    "name": unknown_name,
    "command": unknown_command,
    "too-long": too_long,
    "query-only": query_only,
}


def set_known_values(s: Scpi):
    """Everything bad_command() could change, at a value that isn't its default, so
    that a reset to defaults shows too."""
    for c in NUMERIC + VALUES:
        s.ok(c.line())
    for c in SETTERS:
        s.ok(with_last(c, c.args[0].good))


def known_values(s: Scpi) -> list[str]:
    first = ["*ESE?", "*SRE?", ":STAT:OPER:ENAB?", ":STAT:QUES:ENAB?"]
    first += [f":{c.header}?" for c in VALUES]
    lines = [";".join(first)]
    names = list(PARAMETERS)
    for some in (names[:4], names[4:]):
        lines.append(";:".join(f'SYST:GTE:PAR? {APP},"{n}"' for n in some))
    return [s.query(line) for line in lines]


def run_bad_commands(f: Fuzz, s: Scpi, kind: str, count: int = 100):
    """`count` wrong commands of one kind: each adds its error to the queue and nothing
    else, gives no reply, and changes nothing. Every one is tried, and then all that
    weren't refused as they should be are reported together."""
    set_known_values(s)
    want = known_values(s)
    wrong: list[str] = []
    for _, rng in f.cases(count):
        line, codes = BAD_COMMANDS[kind](rng)
        f.sent(line)
        s.write(line)
        try:
            errors = s.errors()
        except (AssertionError, UnicodeDecodeError) as e:
            wrong.append(f"{line!r}: gave a reply, or none to SYST:ERR? ({e})")
            resync(f, s, rng)
            set_known_values(s)
            continue
        now = known_values(s)
        got = [code for code, _ in errors]
        if not got or not set(got) <= set(codes) or (kind != "delimiter" and got[1:]):
            wrong.append(f"{line!r}: errors {errors or 'none'}, not {codes}")
        if now != want:
            wrong.append(f"{line!r}: changed {want} to {now}")
            set_known_values(s)
    if wrong:
        some = list(dict.fromkeys(wrong))
        f.fail(
            f"{len(some)} wrong commands not refused as they should be:\n"
            + "\n".join(some[:20])
        )
