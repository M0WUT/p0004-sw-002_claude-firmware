"""The USB_DEVICE Service (Build: USB Device CDC and SCPI, issue #44): TinyUSB CDC on
the LCD Board's device port, with the identity from Release USB identity (issue #38).
"""

import re
import subprocess
from pathlib import Path

import pytest

from gte_fixtures import (
    REPO,
    product,
    TEST_RAM_ENV,
    USB_PID,
    USB_VID,
    board_uid,
    build_cached,
    open_scpi,
    put_on_board,
    reset_board,
    wait_gone,
    cdc_path,
)

pytestmark = [pytest.mark.hardware, pytest.mark.usb_device1]


def instrument_bcd() -> int:
    """bcdDevice expected from the Instrument's latest tag (the test Application's is
    Core's repo): major and minor as two BCD digits each, at most 99 (v1.2 is 0x0102),
    0x0000 with no tag or none with a major.minor."""
    r = subprocess.run(
        ["git", "-C", str(REPO), "describe", "--tags", "--abbrev=0"],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return 0
    m = re.match(r"v?(\d+)(?:\.(\d+))?", r.stdout.strip())
    if not m:
        return 0
    major, minor = (min(int(g or 0), 99) for g in m.groups())
    return int(f"{major:02d}{minor:02d}", 16)


def sysfs_device(serial: str) -> Path:
    for dev in Path("/sys/bus/usb/devices").iterdir():
        f = dev / "serial"
        if f.exists() and f.read_text().strip() == serial:
            return dev
    pytest.fail(f"no USB device with serial {serial} in sysfs")


def read(dev: Path, name: str) -> str:
    return (dev / name).read_text().strip()


def check_identity(product: str):
    dev = sysfs_device(board_uid())
    assert int(read(dev, "idVendor"), 16) == USB_VID
    assert int(read(dev, "idProduct"), 16) == USB_PID
    assert read(dev, "manufacturer") == "M0WUT"
    assert read(dev, "product") == product
    assert int(read(dev, "bcdDevice"), 16) == instrument_bcd()
    classes = sorted(
        (read(i, "bInterfaceClass"), read(i, "bInterfaceSubClass"))
        for i in dev.glob(f"{dev.name}:*")
    )
    assert classes == [
        ("02", "02"),
        ("08", "06"),
        ("0a", "00"),
    ], f"not one CDC ACM and one MSC: {classes}"


@pytest.mark.test_app
def test_enumerates_application(scpi):
    """With the test Application running, reads the board's USB device from Linux: it
    is CAFE:4004 from M0WUT, product "GTE Test", serial number the board's UID,
    bcdDevice the Instrument version's major.minor, with one CDC ACM and one mass
    storage interface.

    The UID is read over SWD. The USB identity is from issues #38 and #44; bcdDevice is
    the Instrument's version since #99."""
    check_identity(product())


def test_reenumerates_after_reset(request, uart):
    """Resets the board through SWD three times in a row: each time its USB serial port
    comes back and answers *IDN?."""
    put_on_board(request, build_cached(TEST_RAM_ENV))
    for i in range(3):
        uart.clear()
        reset_board()
        wait_gone(cdc_path(product(), board_uid()))
        s = open_scpi(uart, product())
        try:
            assert s.query("*IDN?").startswith("M0WUT,"), f"reset {i + 1}"
        finally:
            s.close()
