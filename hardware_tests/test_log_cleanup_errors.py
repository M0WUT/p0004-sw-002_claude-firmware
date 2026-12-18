"""Making room when the Volume fails a read during the deletion (issue #69). Each test
puts a small filesystem on the SD card; it is formatted afterwards (it must be test
media)."""

import shutil
import time

import pytest

from log_common import SD_NO_ROOM, gte_folder, logging, small_volume
from storage_common import SD, wait_until
from test_log_folders import fill, limit_of, reboot

__all__ = ["logging"]
pytestmark = [pytest.mark.hardware, pytest.mark.storage3, pytest.mark.test_app]

# Busy steps in a row that give up (log_files.cc, kMaxBusySteps).
MAX_BUSY = 3


def boot_while_deleting(logging):
    """A boot that is deleting folder 0001, of 500 small files, between writes
    (about 20 s). -> Logs, Vol. Until a new file is made, only the deletion lists
    the Volume."""
    logs, v = logging(SD)
    small_volume(v)
    logs.wait_folder(SD)
    limit = limit_of(v)
    where = v.give()
    shutil.rmtree(gte_folder(where))
    many = gte_folder(where) / "0001"
    many.mkdir(parents=True)
    for i in range(500):
        (many / f"file {i}.csv").write_bytes(b"x" * 4096)
    fill(where, "other.bin", limit // 2)  # too little for a file: 0001 goes
    v.take()
    logs, v = reboot(logging, v)  # the Debug log's file starts the deletion
    assert "0001" in v.listing("GTE"), "deleted already"
    return logs, v


def test_cleanup_busy_goes_on(logging):
    """With old log folders being deleted to make room on a small SD card filesystem,
    makes the card report busy twice in a row (one short of giving up): the deletion
    carries on to the end, and no Warning is raised.

    Each test puts a small filesystem on the SD card, which must be test media, and
    formats it afterwards (issue #69)."""
    logs, v = boot_while_deleting(logging)
    v.fail("BUSY", MAX_BUSY - 1)
    wait_until("failed", lambda: v.failing() == 0, 5)
    wait_until("room made", lambda: "0001" not in v.listing("GTE"), 60, 1)
    assert not logs.s.warnings_active()


@pytest.mark.parametrize(
    "error, count, text",
    [("IO", 1, "I/O error"), ("BUSY", MAX_BUSY, "Busy")],
    ids=["io-error", "busy-too-long"],
)
def test_cleanup_error_warns(logging, uart, error, count, text):
    """With old log folders being deleted to make room on a small SD card filesystem,
    makes the card fail as below: the deletion stops, with a line in the Debug log and a
    Warning naming the error. The next log file finishes deleting the half-deleted
    folder, and the Warning clears.

    | Case | Failure | Warning and log text |
    |---|---|---|
    | io-error | one I/O error | I/O error |
    | busy-too-long | busy 3 times in a row, the most it waits for | Busy |
    """
    logs, v = boot_while_deleting(logging)
    v.fail(error, count)
    wait_until("failed", lambda: v.failing() == 0, 5)
    wait_until("a Warning", logs.s.warnings_active, 5)
    assert (SD_NO_ROOM, f"SD card has too little room to log: {text}") in (
        logs.s.errors()
    )
    # The UART is slower than SCPI: the line may still be on its way.
    uart.wait_for(f"SD card: making room stopped: {text}", 5)
    left = len(v.listing("GTE/0001"))
    time.sleep(3)
    assert len(v.listing("GTE/0001")) == left, "still deleting"
    logs.data_to(SD)
    logs.start()  # a new file
    wait_until("room made", lambda: "0001" not in v.listing("GTE"), 60, 1)
    logs.stop()
    assert not logs.s.warnings_active()
