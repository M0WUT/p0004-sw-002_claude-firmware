"""The board's clock, read from its UART timestamps, and the stand-in GNSS Receiver
(TEST:GNSS) that sets it (issue #88)."""

import datetime
import time

from gte_fixtures import Scpi
from net_common import wait_for

# A whole UART line's timestamp, not the tail of a line cut by uart.clear()
STAMP = r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}[+-]\d\d:\d\d)"
UNLOCKED = STAMP + r"\t\[SCPI\].*DIAG commands unlocked"


def utc(*args: int) -> float:
    """A UTC date and time (year, month, day, ...) as a POSIX timestamp."""
    return datetime.datetime(*args, tzinfo=datetime.timezone.utc).timestamp()


def gnss(usb: Scpi, offset: float = 0.0):
    """Sets the time as a GNSS Application would: the PC's time plus `offset` s."""
    t = time.time() + offset
    usb.ok(f"TEST:GNSS {int(t)},{int(t % 1 * 1000)}")


def stamps(usb: Scpi, uart, count: int = 8) -> list[float]:
    """Firmware clock minus host clock, for `count` fresh UART lines."""
    uart.clear()
    out = []
    for i in range(count):
        usb.ok('DIAG:UNL "GTE-ENGINEERING"')  # logs a line
        wait_for(
            "a UART line",
            lambda: len(uart.lines_matching("DIAG commands unlocked")) > i,
            2,
            0.01,
        )
    for at, m in uart.lines_matching(UNLOCKED):
        t = datetime.datetime.fromisoformat(m.group(1)).timestamp()
        out.append(t - at)
    return out


def last_stamp(usb: Scpi, uart) -> str:
    """The timestamp on a fresh UART line, as written."""
    uart.clear()
    usb.ok('DIAG:UNL "GTE-ENGINEERING"')
    time.sleep(0.3)  # the line, and nothing older still on its way
    lines = uart.lines_matching(UNLOCKED)
    assert lines, "no UART line"
    return lines[-1][1].group(1)


def clock_error(usb: Scpi, uart) -> float:
    """Firmware clock minus host clock. Lines reach us late, never early, so the
    largest difference is the best."""
    return max(stamps(usb, uart))
