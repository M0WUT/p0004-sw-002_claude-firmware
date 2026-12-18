"""Boot folders, the file size limit and making room (Build: Storage - Debug log and
Application Logging, issue #48). Most put a small filesystem on the SD card, so the
limit is small; the card is formatted afterwards (it must be test media)."""

import shutil
import time
from pathlib import Path

import pytest

from log_common import (
    SD_NO_ROOM,
    check_tasks,
    fetch,
    gte_folder,
    logging,
    lost_code,
    names,
    no_room_code,
    parse,
    rate_row,
    small_volume,
)
from storage_common import SD, USB, Vol, each_volume, wait_until

__all__ = ["logging"]
pytestmark = [pytest.mark.hardware, pytest.mark.storage1, pytest.mark.test_app]


def limit_of(v: Vol) -> int:
    return min(100_000_000, v.total // 32)


def reboot(logging, v: Vol, spec=SD):
    """A new boot, on the Volume as it is."""
    v.s.finish()
    logs, v2 = logging(spec)
    v2.erasing, v2.needs_format = v.erasing, v.needs_format
    return logs, v2


def fill(where: Path, name: str, leave: int):
    """A file that leaves this much room."""
    st = shutil.disk_usage(where)
    with open(where / name, "wb") as f:
        f.write(bytes(max(0, st.free - leave)))


def make_folder(where: Path, number: int, size: int):
    folder = gte_folder(where) / f"{number:04d}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "log.csv").write_bytes(b"x" * size)


@each_volume
def test_folder_per_boot(logging, spec):
    """Boots three times with the other Volume's GTE folder deleted, reading each
    Volume's boot folder: on the Volume below each boot's folder is numbered one above
    the last, and on the other Volume numbering starts again at 0001, each Volume
    counting by itself.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |

    Most of these tests put a small filesystem on the SD card, so the file size limit is
    small, and format it afterwards (it must be test media). From issue #48."""
    other = USB if spec is SD else SD
    logs, v, v2 = logging(spec, other)
    first, first_other = logs.number(spec), logs.number(other)
    assert has_folder(v, first)
    v2.require_test_media()
    logs.debug_to()  # nothing written before the next boot
    shutil.rmtree(gte_folder(v2.give()))
    v2.take()
    for boot in (1, 2):
        logs, v, v2 = logging(spec, other)
        assert logs.number(spec) == first + boot
        assert logs.number(other) == boot
    assert first_other > 0


def has_folder(v: Vol, number: int) -> bool:
    return v.listing("GTE").get(f"{number:04d}") == -1


def test_folder_numbering(logging):
    """Boots with an empty GTE folder, then with folders and files of other names added
    by a PC: the first folder is 0001; the next is one above the highest number (not in
    a gap); 9999 is followed by 10000 and 10001; and other names (a file named 0008,
    notes, 0050a, 123) are neither used, overwritten nor deleted."""
    logs, v = logging(SD)
    small_volume(v)
    wait_until("a folder", lambda: logs.folder(SD) == "GTE/0001", 10)
    where = v.give()
    make_folder(where, 7, 10)
    (gte_folder(where) / "0008").write_text("a file")
    (gte_folder(where) / "notes").mkdir()
    (gte_folder(where) / "0050a").mkdir()
    (gte_folder(where) / "123").mkdir()
    v.take()
    logs, v = reboot(logging, v)
    assert logs.wait_folder(SD) == "GTE/0009"
    assert v.listing("GTE")["0008"] == 6
    where = v.give()
    make_folder(where, 9999, 10)
    v.take()
    logs, v = reboot(logging, v)
    assert logs.wait_folder(SD) == "GTE/10000"
    logs, v = reboot(logging, v)
    assert logs.wait_folder(SD) == "GTE/10001"
    assert {"notes", "0050a", "123", "0008"} <= set(v.listing("GTE"))


def test_same_volume_returns(logging):
    """Turns PC Access on and off during one boot, then logs a Warning: the Debug log
    goes on in the same folder and the same file, after what was already there."""
    logs, v = logging(SD)
    folder = logs.wait_folder(SD)
    (before,) = fetch(v, f"{folder}/log.csv")
    logs.warn(1, "after")
    time.sleep(0.5)
    assert logs.folder(SD) == folder
    (after,) = fetch(v, f"{folder}/log.csv")
    assert after.raw.startswith(before.raw) and b"after" in after.raw


def test_other_volume_returns(logging):
    """Deletes the boot's log folder as a PC, logs a Warning, then Formats the Volume
    and logs another: each time a new folder is made, with a new log file starting with
    its header."""
    logs, v = logging(SD)
    v.require_test_media()
    logs.wait_folder(SD)
    where = v.give()
    shutil.rmtree(gte_folder(where))
    v.take()
    logs.warn(1, "anew")
    wait_until("a folder", lambda: logs.folder(SD) == "GTE/0001", 5)
    (log,) = fetch(v, "GTE/0001/log.csv")
    assert b"anew" in log.raw and log.value("Instrument") == "GTE Test"
    v.start_format()
    v.wait_format()
    v.restore_marker()
    logs.warn(2, "formatted")
    time.sleep(1)
    (log,) = fetch(v, f"{logs.wait_folder(SD)}/log.csv")
    assert b"formatted" in log.raw and b"anew" not in log.raw


def test_file_limit_follows_capacity(logging):
    """On a small SD card filesystem, logs 8,000 rows at 400 a second: the file size
    limit is 1/32 of the Volume (200 to 256 KiB here), the data goes into more than one
    file, and no file passes the limit."""
    logs, v = logging(SD)
    small_volume(v)
    limit = limit_of(v)
    assert 200_000 < limit < 262_145
    logs.data_to(SD)
    logs.start(8)
    logs.rate(400, 8000)
    assert logs.wait_rate(60) == (8000, 0)
    logs.stop()
    folder = logs.wait_folder(SD)
    sizes = [n for name, n in v.listing(folder).items() if name.startswith("data")]
    assert len(sizes) > 1
    assert all(0 < n <= limit for n in sizes)


@each_volume
def test_split_data(logging, uart, spec):
    """On a small filesystem on the Volume below, logs 10,000 rows at 200 a second:
    data_001.csv goes on as data_001_2.csv, _3 and so on, each with the same header, and
    no row is lost, repeated or split between files.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    logs, v = logging(spec)
    small_volume(v)
    logs.data_to(spec)
    logs.start(8)
    logs.s.ok("DIAG:LOG:RES")
    count = 10000
    # Twice the rate the ring is sized for (100 a second, log_files.cc): it rides out a
    # Volume that stops for 1.5 s. At 400 a second a stick once stopped for too long.
    logs.rate(200, count)
    assert logs.wait_rate(120) == (count, 0)
    held, stalls = logs.s.query("DIAG:LOG:RING?"), logs.s.query("DIAG:LOG:STAL?")
    lost = logs.s.status("STORAGE", "rowsLost")
    assert lost == "0", f"rings {held}; longest gaps between writes (ms) {stalls}"
    logs.stop()
    assert logs.s.status("STORAGE", "rowsLost") == "0"
    folder = logs.wait_folder(spec)
    paths = ["data_001.csv", "data_001_2.csv", "data_001_3.csv"]
    assert set(paths) <= names(v, folder)
    extra = sorted(n for n in names(v, folder) if n.startswith("data_001_"))
    paths = ["data_001.csv"] + sorted(extra, key=lambda n: int(n[9:-4]))
    files = fetch(v, *(f"{folder}/{p}" for p in paths))
    rows = [r[1:] for f in files for r in f.rows]
    assert rows == [rate_row(i) for i in range(count)]
    assert all(f.value("Averaging") == "16" for f in files)
    assert len({f.value("Start time") for f in files}) == 1
    check_tasks(uart)


@each_volume
def test_split_log(logging, spec):
    """Fills the boot's log.csv as a PC to just below the file size limit of a small
    filesystem on the Volume below, then logs 20 Warnings: the lines go on in log_2.csv,
    with a header, none is lost, and log.csv stays below the limit.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    logs, v = logging(spec)
    small_volume(v)
    check_split_log(logs, v, spec)


@pytest.mark.manual
def test_split_log_full_size(logging):
    """As test_split_log, at the 100 MB limit of a full-size USB stick: log.csv goes on
    in log_2.csv with nothing lost.

    It takes about 7 minutes and is marked manual, though it needs no person."""
    logs, v = logging(USB)
    check_split_log(logs, v, USB)


def check_split_log(logs, v: Vol, spec):
    folder = logs.wait_folder(spec)
    limit = limit_of(v)
    where = v.give()
    path = where / folder / "log.csv"
    line = b"1970-01-01T00:00:00.000,FILL,INFO,," + b"x" * 1000 + b"\r\n"
    with open(path, "ab") as f:
        room = limit - path.stat().st_size - 200
        f.write(line * (room // len(line)))
        rest = limit - f.tell() - 200
        if rest > 60:
            f.write(line[:37] + b"y" * (rest - 39) + b"\r\n")
    v.take()
    for i in range(20):
        logs.warn(1, f"split {i}")
        logs.s.errors()
    time.sleep(1)
    one, two = fetch(v, f"{folder}/log.csv", f"{folder}/log_2.csv")
    assert limit - 400 < len(one.raw) <= limit
    assert two.value("Instrument") == "GTE Test"
    text = one.raw + two.raw
    assert all(f"split {i}".encode() in text for i in range(20))
    assert b"split 19" in two.raw
    (v.give() / folder / "log.csv").unlink()
    v.take()


@each_volume
def test_cleanup_oldest_first(logging, spec):
    """Boots on a small filesystem on the Volume below with too little room for a new
    file: the lowest-numbered log folders are deleted, only as many as needed, and the
    rest, a folder of another name and a file outside them all stay as they were, with
    no Warning.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    logs, v = logging(spec)
    small_volume(v)
    logs.wait_folder(spec)
    limit = limit_of(v)
    logs.debug_to()  # nothing written before the next boot
    where = v.give()
    shutil.rmtree(gte_folder(where))
    for n in (3, 4, 5, 12):
        make_folder(where, n, limit * 3 // 5)
    (gte_folder(where) / "keep").mkdir()
    (gte_folder(where) / "keep" / "a.txt").write_text("kept")
    fill(where, "other.bin", limit // 10)
    other = (where / "other.bin").stat().st_size
    v.take()
    logs, v = reboot(logging, v, spec)
    assert logs.wait_folder(spec) == "GTE/0013"
    left = {"0005", "0012", "0013", "keep"}
    wait_until("room made", lambda: set(v.listing("GTE")) == left, 10)
    where = v.give()
    assert (where / "other.bin").stat().st_size == other
    assert (gte_folder(where) / "keep" / "a.txt").read_text() == "kept"
    assert (gte_folder(where) / "0005" / "log.csv").stat().st_size == limit * 3 // 5
    v.take()
    assert not logs.s.warnings_active()


def test_cleanup_not_needed(logging):
    """Boots on a small SD card filesystem with room for one whole file: nothing is
    deleted."""
    logs, v = logging(SD)
    small_volume(v)
    logs.wait_folder(SD)
    logs.debug_to()  # nothing written before the next boot
    where = v.give()
    make_folder(where, 2, limit_of(v))
    fill(where, "other.bin", limit_of(v) * 2)
    v.take()
    logs, v = reboot(logging, v)
    assert logs.wait_folder(SD) == "GTE/0003"
    assert {"0001", "0002", "0003"} <= set(v.listing("GTE"))


def test_cleanup_on_data_and_split(logging):
    """On a small SD card filesystem nearly full of old log folders, logs 8,000 rows:
    old folders are deleted to make room for the new data file and for its
    continuations, the current boot's folder never is, and every row is written."""
    logs, v = logging(SD)
    small_volume(v)
    logs.wait_folder(SD)
    limit = limit_of(v)
    logs.debug_to()  # nothing written before the next boot
    where = v.give()
    shutil.rmtree(gte_folder(where))
    for n in (1, 2, 3, 4, 5):  # enough for the rows (840 kB) and the Debug log
        make_folder(where, n, limit * 9 // 10)
    v.take()
    logs, v = reboot(logging, v)
    folder = logs.wait_folder(SD)
    assert folder == "GTE/0006"
    where = v.give()
    fill(where, "other.bin", limit // 2)
    v.take()
    logs.data_to(SD)
    logs.start(8)
    logs.rate(400, 8000)
    assert logs.wait_rate(60) == (8000, 0)
    logs.stop()
    wait_until("room made", lambda: "0002" not in v.listing("GTE"), 10)
    left = set(v.listing("GTE"))
    assert "0001" not in left and "0006" in left
    files = sorted(n for n in names(v, folder) if n.startswith("data"))
    assert len(files) > 1
    parts = fetch(v, *(f"{folder}/{n}" for n in files))
    assert sum(len(p.rows) for p in parts) == 8000


def test_cleanup_cant_reach(logging, uart):
    """Boots on a small SD card filesystem filled by other files, so deleting every old
    log folder wouldn't make enough room: no folder is deleted, and there is one
    Warning."""
    logs, v = logging(SD)
    small_volume(v)
    logs.wait_folder(SD)
    logs.debug_to()  # nothing written before the next boot
    where = v.give()
    shutil.rmtree(gte_folder(where))
    for n in (1, 2):
        make_folder(where, n, 10000)
    fill(where, "other.bin", 60000)
    v.take()
    logs, v = reboot(logging, v)
    logs.wait_folder(SD)
    logs.s.errors()  # the Warning, if it came after *CLS
    assert {"0001", "0002", "0003"} <= set(v.listing("GTE"))
    assert logs.s.warnings_active()
    assert uart.lines_matching(rf"WARNING\t{SD_NO_ROOM}\t")


@each_volume
def test_volume_full(logging, uart, spec):
    """Fills a small filesystem on the Volume below as a PC, then logs 12,000 rows at
    500 a second: when the Volume is full, logging to it stops with a Warning, and every
    row written before that is there, whole and in order.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    logs, v = logging(spec)
    small_volume(v)
    folder = logs.wait_folder(spec)
    logs.debug_to()
    time.sleep(0.5)
    where = v.give()
    fill(where, "other.bin", 150000)
    v.take()
    logs.data_to(spec)
    logs.start(8)
    logs.rate(500, 12000)
    wait_until("dropped", lambda: not logs.running(), 30)
    logs.wait_rate(30)
    codes = [code for code, _ in logs.s.errors()]
    assert lost_code(spec) in codes and no_room_code(spec) in codes
    assert logs.s.query("TEST:DATA:LOST?") == f'"{spec.label}:0;"'
    folder = logs.wait_folder(spec)
    where = v.give()
    data = parse((where / folder / "data_001.csv").read_bytes())
    v.take()
    assert len(data.rows) > 1000
    assert [r[1:] for r in data.rows] == [rate_row(i) for i in range(len(data.rows))]
    check_tasks(uart)
