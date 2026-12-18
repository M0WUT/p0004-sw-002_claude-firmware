"""The Primary clock (issue #88) on the Volumes: FAT file times are in its time, as a
PC expects."""

import time

import pytest

from storage_common import SD, storage
from time_common import gnss, utc

__all__ = ["storage"]
pytestmark = [pytest.mark.hardware, pytest.mark.storage3, pytest.mark.test_app]


def test_file_times_in_primary_clock(storage):
    """Writes a file on the SD card at noon UTC, sets CORE's primaryUtcOffset to 5.5 h
    and writes another: read as a PC, the second file's time is 5.5 h after the first's,
    to within a minute.

    FAT keeps the Primary clock's time. The clock is set by the stand-in GNSS Receiver
    to 15 January 2027. The Primary clock is from issue #88."""
    v = storage(SD)
    gnss(v.s, utc(2027, 1, 15, 12) - time.time())
    assert v.create("T-utc.bin", 1).error == "OK"
    v.s.set_parameter("CORE", "primaryUtcOffset", "5.5")
    assert v.create("T-local.bin", 1).error == "OK"
    where = v.give()
    first, second = ((where / n).stat().st_mtime for n in ("T-utc.bin", "T-local.bin"))
    assert abs(second - first - 5.5 * 3600) < 60
    v.take()
