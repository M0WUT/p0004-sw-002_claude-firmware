"""The Files page's API (issue #49): the Volumes, listing and downloading their files,
PC Access and Format, checked against SCPI and against Linux's view of the drives."""

import hashlib
import os
import shutil
import threading
import time
from urllib.parse import quote

import pytest

from net_common import needs_network, wait_for
from storage_common import MIB, SD, USB, Vol, VolumeSpec, each_volume, storage
from web_common import Http, Web, assert_healthy, web

__all__ = ["storage", "web"]  # fixtures
pytestmark = [
    pytest.mark.hardware,
    pytest.mark.web1,
    needs_network,
    pytest.mark.test_app,
]

FOLDER = "WEBTEST"
ID = {SD: "sd", USB: "usb"}
STORAGE_ID = 7
PASSED_THROUGH = "isn't available while it is passed through to the PC"
NAMES = [
    "plain.txt",
    "with space.csv",
    "hash#percent%plus+.csv",
    "amp&equals=.csv",
    "Ünïcödé 日本.txt",
    "quote'semi;comma,.txt",
    "l" + "o" * 180 + "ng.txt",
]


def volume_json(http: Http, spec: VolumeSpec) -> dict:
    volumes = http.read("/api/volumes")["volumes"]
    return next(v for v in volumes if v["id"] == ID[spec])


def listing(http: Http, spec: VolumeSpec, path: str) -> dict[str, tuple[bool, int]]:
    """{name: (directory, size)}"""
    entries = http.read(f"/api/files?volume={ID[spec]}&path={quote(path, safe='')}")
    return {e["name"]: (e["directory"], e["size"]) for e in entries["entries"]}


def file_path(spec: VolumeSpec, path: str) -> str:
    return f"/api/file?volume={ID[spec]}&path={quote(path, safe='')}"


def download(http: Http, spec: VolumeSpec, path: str, timeout: float = 60):
    return http.get(file_path(spec, path), timeout=timeout)


def pc_access(w: Web, spec: VolumeSpec, on: bool):
    r = w.http.set(STORAGE_ID, spec.id("PcAccess"), on)
    assert r.status == 200, r


@pytest.fixture
def volumes(web, storage) -> dict[VolumeSpec, Vol]:
    """Both Volumes, with GTE; left with GTE, and as they were if Formatted."""
    return {spec: storage(spec, s=web.usb) for spec in (SD, USB)}


def put_files(v: Vol, files: dict[str, bytes]):
    """Files written by Linux, in FOLDER, emptied first."""
    folder = v.give() / FOLDER
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    for name, data in files.items():
        p = folder / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    v.take()


# --------------------------------------------------------------------- Volumes


def test_volumes(web, volumes):
    """Reads the Volumes through the web API (GET /api/volumes): the SD card and the USB
    stick are listed, each present, with the capacity and used space SCPI reports, PC
    Access off, Format available and idle, and not being logged to.

    The Files page's API is from issue #49."""
    got = web.http.read("/api/volumes")
    assert got["service"] == STORAGE_ID
    assert [v["id"] for v in got["volumes"]] == ["sd", "usb"]
    for spec, v in volumes.items():
        j = volume_json(web.http, spec)
        assert (j["label"], j["state"]) == (spec.label, "gte")
        assert (j["bytesTotal"], j["bytesUsed"]) == (v.total, v.used)
        assert (j["pcAccess"], j["pcAccessId"]) == (False, spec.id("PcAccess"))
        assert (j["canFormat"], j["format"]) == (True, "idle")
        assert j["logging"] is False


@each_volume
def test_absent_volume(web, volumes, spec):
    """Removes the Volume below and reads it through the web API: it is "absent" with no
    space and can't be Formatted, listing or downloading its files gives 409 "not
    fitted", and it comes back when refitted.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    web.usb.ok(f"{spec.detect} 0")
    try:
        volumes[spec].wait_state("Absent")
        j = volume_json(web.http, spec)
        assert (j["state"], j["bytesTotal"], j["canFormat"]) == ("absent", 0, False)
        r = web.http.get(f"/api/files?volume={ID[spec]}&path=")
        assert (r.status, r.error) == (409, f"The {spec.label} is not fitted")
        assert download(web.http, spec, "x.txt").status == 409
    finally:
        web.usb.ok(f"{spec.detect} 1")
    volumes[spec].ready()
    assert volume_json(web.http, spec)["state"] == "gte"


# ----------------------------------------------------------------------- files


@each_volume
def test_listing(web, volumes, spec):
    """Writes files and a folder to the Volume below as a PC, then lists them through
    the web API: names (long, non-ASCII, with URL characters), sizes and the folder are
    as written, a path with extra slashes works, and an emptied folder lists empty.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    files = {name: b"x" * (i * 700) for i, name in enumerate(NAMES)}
    files["sub/inner.txt"] = b"inner"
    put_files(volumes[spec], files)
    want = {n: (False, len(d)) for n, d in files.items() if "/" not in n}
    want["sub"] = (True, 0)
    got = listing(web.http, spec, FOLDER)
    assert {n: (d, 0 if d else s) for n, (d, s) in got.items()} == want
    assert listing(web.http, spec, f"{FOLDER}/sub") == {"inner.txt": (False, 5)}
    assert listing(web.http, spec, f"/{FOLDER}/sub/") == {"inner.txt": (False, 5)}
    assert FOLDER in listing(web.http, spec, "")
    put_files(volumes[spec], {})
    assert listing(web.http, spec, FOLDER) == {}


@each_volume
def test_listing_long(web, volumes, spec):
    """Writes 500 files with long names into one folder of the Volume below as a PC,
    then lists it through the web API: each file is listed exactly once.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    names = {f"measurement number {i:04d} of the long run.csv" for i in range(500)}
    put_files(volumes[spec], {n: b"" for n in names})
    got = web.http.read(f"/api/files?volume={ID[spec]}&path={FOLDER}")["entries"]
    assert len(got) == 500
    assert {e["name"] for e in got} == names
    put_files(volumes[spec], {})
    assert_healthy(web.uart)


@each_volume
def test_download(web, volumes, spec):
    """Writes files of 0, 1, 511, 512, 513 and 2048 bytes and 5 MiB, and files with
    awkward names, to the Volume below as a PC, then downloads each through the web API:
    each has the SHA-256 of what was written, the right length and type, and its name in
    the download header.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    sizes = [0, 1, 511, 512, 513, 2048, 5 * MIB]
    files = {f"f{n}.bin": os.urandom(n) for n in sizes}
    files.update({n: n.encode() for n in NAMES})
    put_files(volumes[spec], files)
    for name, data in files.items():
        r = download(web.http, spec, f"{FOLDER}/{name}")
        assert r.status == 200, name
        assert r.headers["content-length"] == str(len(data))
        assert r.headers["content-type"] == "application/octet-stream"
        assert r.headers["content-disposition"] == (
            "attachment; filename*=UTF-8''" + quote(name, safe="-._~")
        )
        assert hashlib.sha256(r.body).digest() == hashlib.sha256(data).digest(), name
    assert_healthy(web.uart)


@each_volume
def test_download_speed(web, volumes, spec):
    """Downloads a 4 MiB file from the Volume below through the web API: it arrives
    whole at 200 KiB/s or more.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    data = os.urandom(4 * MIB)
    put_files(volumes[spec], {"speed.bin": data})
    start = time.time()
    r = download(web.http, spec, f"{FOLDER}/speed.bin")
    rate = len(data) / 1024 / (time.time() - start)
    print(f"{spec.label}: {rate:.0f} KiB/s")
    assert r.body == data
    assert rate >= 200


def test_two_downloads(web, volumes):
    """Downloads a 3 MiB file from each Volume at once through the web API while
    querying over USB: both arrive right, SCPI always answers within 250 ms, and no task
    misses its watchdog check-in."""
    data = {spec: os.urandom(3 * MIB) for spec in (SD, USB)}
    for spec, d in data.items():
        put_files(volumes[spec], {"two.bin": d})
    got: dict[VolumeSpec, bytes] = {}

    def one(spec):
        c = web.client()
        c.cookie = web.http.cookie
        got[spec] = download(c, spec, f"{FOLDER}/two.bin").body

    threads = [threading.Thread(target=one, args=(s,)) for s in data]
    for t in threads:
        t.start()
    worst = 0.0
    while any(t.is_alive() for t in threads):
        start = time.time()
        assert web.usb.query("*OPC?") == "1"
        worst = max(worst, time.time() - start)
        time.sleep(0.05)
    assert got == data
    assert worst < 0.25
    assert_healthy(web.uart)


def start_download(w: Web, spec: VolumeSpec, path: str):
    """A download with its first bytes read: the socket."""
    s = w.raw(
        (
            f"GET {file_path(spec, path)} HTTP/1.1\r\nHost: {w.ip}\r\n"
            f"Cookie: {w.http.cookie}\r\n\r\n"
        ).encode()
    )
    s.settimeout(15)
    assert s.recv(1000).startswith(b"HTTP/1.1 200")
    return s


def rest(s) -> int:
    """How many more bytes come before the connection closes."""
    n = 0
    try:
        while data := s.recv(65536):
            n += len(data)
    except ConnectionError:
        pass
    return n


@each_volume
@pytest.mark.parametrize("how", ["client", "removed", "pc_access"])
def test_download_interrupted(web, volumes, spec, how):
    """Starts downloading an 8 MiB file from the Volume below through the web API, then
    interrupts it as below: the download ends short, its file is closed, the Volume can
    be handed to the PC and back, and ten more downloads started and abandoned (more
    than there are file slots) leave a full download still working.

    | Case | Interruption | Volume |
    |---|---|---|
    | client-sd | the client closes the connection | the SD card |
    | client-usb | the client closes the connection | the USB stick |
    | removed-sd | the Volume is removed | the SD card |
    | removed-usb | the Volume is removed | the USB stick |
    | pc_access-sd | PC Access is turned on | the SD card |
    | pc_access-usb | PC Access is turned on | the USB stick |
    """
    size = 8 * MIB
    put_files(volumes[spec], {"big.bin": os.urandom(size)})
    s = start_download(web, spec, f"{FOLDER}/big.bin")
    if how == "client":
        s.close()
        time.sleep(1)
    elif how == "removed":
        web.usb.ok(f"{spec.detect} 0")
        assert rest(s) < size - 100_000
        volumes[spec].wait_state("Absent")
        web.usb.ok(f"{spec.detect} 1")
        volumes[spec].ready()
    else:
        pc_access(web, spec, True)
        assert rest(s) < size - 100_000
    if how != "pc_access":
        pc_access(web, spec, True)
    volumes[spec].wait_state("PC")
    pc_access(web, spec, False)
    volumes[spec].ready()
    for _ in range(10):  # more than there are file slots
        s = start_download(web, spec, f"{FOLDER}/big.bin")
        s.close()
    assert len(download(web.http, spec, f"{FOLDER}/big.bin").body) == size


def test_bad_paths(web, volumes):
    """Asks the web API for paths that climb out of the Volume (../), are missing, use a
    drive letter or backslash, are too long, name a folder as a file or a file as a
    folder, or name an unknown Volume or none: each is refused with 400 or 404, and the
    board stays healthy."""
    put_files(volumes[SD], {"a.txt": b"a"})
    cases = [
        ("/api/files?volume=sd&path=../x", 400),
        ("/api/files?volume=sd&path=a/../../x", 400),
        ("/api/files?volume=sd&path=%2e%2e", 400),
        ("/api/files?volume=sd&path=1:/", 400),
        ("/api/files?volume=sd&path=a%5cb", 400),
        ("/api/files?volume=sd&path=" + "a" * 400, 400),
        ("/api/files?volume=sd", 400),
        ("/api/files?path=", 400),
        ("/api/files?volume=nope&path=", 404),
        ("/api/files?volume=sd&path=no-such-folder", 404),
        ("/api/file?volume=sd&path=no-such-file", 404),
        ("/api/file?volume=sd&path=", 400),
        ("/api/file?volume=sd&path=../x", 400),
    ]
    for path, status in cases:
        assert web.http.get(path).status == status, path
    assert download(web.http, SD, FOLDER).status in (400, 404)
    r = web.http.get(f"/api/files?volume=sd&path={FOLDER}/a.txt")
    assert r.status in (400, 404)
    assert_healthy(web.uart)


# -------------------------------------------------------------------- PC Access


@each_volume
def test_pc_access(web, volumes, spec):
    """Turns PC Access on for the Volume below through the web API, then off: while on,
    the Volume shows as with the PC, listing and downloading give 409 saying why, and
    the other Volume still lists; once off, its files list again.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    put_files(volumes[spec], {"a.txt": b"a"})
    other = USB if spec is SD else SD
    pc_access(web, spec, True)
    volumes[spec].wait_state("PC")
    j = volume_json(web.http, spec)
    assert (j["state"], j["pcAccess"], j["canFormat"]) == ("pc", True, False)
    for r in (
        web.http.get(f"/api/files?volume={ID[spec]}&path="),
        download(web.http, spec, f"{FOLDER}/a.txt"),
    ):
        assert r.status == 409
        assert r.error == f"The {spec.label} {PASSED_THROUGH}"
    assert web.http.get(f"/api/files?volume={ID[other]}&path=").status == 200
    pc_access(web, spec, False)
    volumes[spec].ready()
    assert listing(web.http, spec, FOLDER) == {"a.txt": (False, 1)}


# ----------------------------------------------------------------------- Format


def test_format_refused(web, volumes):
    """Asks the web API to Format the SD card without "ERASE", with no Volume, with an
    unknown one, and with PC Access on: each is refused (400, 404, then 409 "PC Access
    is on"), and its files are still there."""
    put_files(volumes[SD], {"keep.txt": b"keep"})
    for body in ({"volume": "sd"}, {"volume": "sd", "confirm": "yes"}):
        assert web.http.post("/api/format", body).status == 400, body
    assert web.http.post("/api/format", {"confirm": "ERASE"}).status == 400
    r = web.http.post("/api/format", {"volume": "x", "confirm": "ERASE"})
    assert r.status == 404
    pc_access(web, SD, True)
    volumes[SD].wait_state("PC")
    r = web.http.post("/api/format", {"volume": "sd", "confirm": "ERASE"})
    assert (r.status, r.error) == (
        409,
        "The SD card can't be formatted: PC Access is on",
    )
    pc_access(web, SD, False)
    volumes[SD].ready()
    assert download(web.http, SD, f"{FOLDER}/keep.txt").body == b"keep"


@each_volume
def test_format(web, volumes, spec):
    """Formats the Volume below through the web API, reading its state throughout: a
    second Format meanwhile is refused (409), the progress only rises and ends at "ok"
    100, SCPI reports the same, and the Volume is then empty.

    | Case | Volume |
    |---|---|
    | sd | the SD card |
    | usb | the USB stick |
    """
    volumes[spec].require_test_media()
    put_files(volumes[spec], {"gone.txt": b"gone"})
    web.http.write("/api/format", {"volume": ID[spec], "confirm": "ERASE"})
    r = web.http.post("/api/format", {"volume": ID[spec], "confirm": "ERASE"})
    assert r.status == 409
    seen: list[int] = []

    def done() -> bool:
        j = volume_json(web.http, spec)
        seen.append(j["formatPercent"])
        return j["format"] != "running"

    wait_for("the Format", done, 120, 0.1)
    j = volume_json(web.http, spec)
    assert (j["format"], j["formatPercent"]) == ("ok", 100)
    assert seen == sorted(seen)
    assert web.usb.query(f"SYST:GTE:STOR:FORM? {spec.name}") == "OK,100"
    volumes[spec].ready()
    assert FOLDER not in listing(web.http, spec, "")


# --------------------------------------------------------- Application Logging


@pytest.fixture
def logging_to_sd(web, volumes):
    """Application Logging running to the SD card only: the data file's path. Stopped
    at the end."""
    for name, on in (("applicationLoggingToSd", 1), ("applicationLoggingToUsb", 0)):
        web.usb.set_parameter("STORAGE", name, "ON" if on else "OFF")
    web.usb.ok("TEST:DATA:STAR 8")
    folder = web.usb.status("STORAGE", "sdLogFolder").strip('"')
    yield f"{folder}/data_001.csv"
    web.usb.ok("TEST:DATA:STOP")


def test_logging_shown(web, volumes, logging_to_sd):
    """With Application Logging to the SD card only, reads the Volumes through the web
    API: only the SD card shows it is being logged to, and it alone can't be Formatted;
    once logging stops it no longer shows."""
    sd, usb = volume_json(web.http, SD), volume_json(web.http, USB)
    assert (sd["logging"], sd["canFormat"]) == (True, False)
    assert (usb["logging"], usb["canFormat"]) == (False, True)
    web.usb.ok("TEST:DATA:STOP")
    assert volume_json(web.http, SD)["logging"] is False


def test_refused_while_logging(web, volumes, logging_to_sd):
    """With Application Logging to the SD card, asks the web API for PC Access and to
    Format it: both are refused with Storage's own reason ("Application Logging to the
    SD card is on"), and logging carries on."""
    reason = "Application Logging to the SD card is on"
    r = web.http.set(STORAGE_ID, "sdPcAccess", True)
    assert (r.status, r.error) == (400, reason)
    r = web.http.post("/api/format", {"volume": "sd", "confirm": "ERASE"})
    assert (r.status, r.error) == (409, reason)
    assert web.usb.status("STORAGE", "applicationLogging") == "1"


def test_download_while_logging(web, volumes, logging_to_sd):
    """Downloads the data file three times while Application Logging writes 100 rows a
    second: each download has every row up to the last flush, complete, and logging
    loses no row; after it stops, the file has all 2,000 rows and its header row."""
    web.usb.ok("TEST:DATA:RATE 100,2000")
    time.sleep(8)  # more than the 5 s flush interval
    for _ in range(3):
        r = download(web.http, SD, logging_to_sd)
        assert r.status == 200
        rows = [x for x in r.body.decode().splitlines() if x and x[0] != "#"]
        assert len(rows) > 100
        columns = len(rows[0].split(","))
        assert columns == 9  # Timestamp and 8
        assert all(len(x.split(",")) == columns for x in rows[:-1])
        time.sleep(2)

    def rate() -> list[int]:
        return [int(x) for x in web.usb.query("TEST:DATA:RATE?").split(",")]

    wait_for("the rows", lambda: rate()[0] == 0, 30)
    assert rate() == [0, 2000, 0]
    web.usb.ok("TEST:DATA:STOP")
    r = download(web.http, SD, logging_to_sd)
    rows = [x for x in r.body.decode().splitlines() if x and x[0] != "#"]
    assert len(rows) == 2001
    assert_healthy(web.uart)
