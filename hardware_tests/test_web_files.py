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
pytestmark = [pytest.mark.hardware, pytest.mark.web1, needs_network]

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
    """Presence, capacity, used space and PC Access as SCPI reports them."""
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
    """A removed Volume is "absent", with no space; its files give the reason; it comes
    back when refitted."""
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
    """Names (long, non-ASCII, with URL characters), sizes and folders as Linux wrote
    them; an empty folder is empty."""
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
    """500 files with long names in one folder: each once."""
    names = {f"measurement number {i:04d} of the long run.csv" for i in range(500)}
    put_files(volumes[spec], {n: b"" for n in names})
    got = web.http.read(f"/api/files?volume={ID[spec]}&path={FOLDER}")["entries"]
    assert len(got) == 500
    assert {e["name"] for e in got} == names
    put_files(volumes[spec], {})
    assert_healthy(web.uart)


@each_volume
def test_download(web, volumes, spec):
    """Empty, 1 byte, just around a sector and 5 MiB: the SHA-256 of what Linux wrote,
    with the right length and name."""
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
    """At least 200 KiB/s."""
    data = os.urandom(4 * MIB)
    put_files(volumes[spec], {"speed.bin": data})
    start = time.time()
    r = download(web.http, spec, f"{FOLDER}/speed.bin")
    rate = len(data) / 1024 / (time.time() - start)
    print(f"{spec.label}: {rate:.0f} KiB/s")
    assert r.body == data
    assert rate >= 200


def test_two_downloads(web, volumes):
    """One from each Volume at once: both right, SCPI answers within 250 ms, and no
    missed check-in."""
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
    """The client going away, the Volume being removed, and PC Access going on, all
    part-way: the download ends short, its file is closed, and the Volume can be handed
    over and used again."""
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
    """Climbing out, missing, a folder as a file, a file as a folder, bad characters,
    unknown or no Volume: each refused."""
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
    """Switched on and off from the web. While on, listing and download say why not,
    and the other Volume carries on."""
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
    """Without the confirmation, for an unknown Volume, or with PC Access on: refused,
    and the files are still there."""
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
    """Progress rises to 100 and the state says so; the Volume is then empty; the same
    over SCPI."""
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
    """Only the Volume being logged to says so, and Format isn't offered for it."""
    sd, usb = volume_json(web.http, SD), volume_json(web.http, USB)
    assert (sd["logging"], sd["canFormat"]) == (True, False)
    assert (usb["logging"], usb["canFormat"]) == (False, True)
    web.usb.ok("TEST:DATA:STOP")
    assert volume_json(web.http, SD)["logging"] is False


def test_refused_while_logging(web, volumes, logging_to_sd):
    """PC Access and Format are refused with Storage's own reason, and logging carries
    on."""
    reason = "Application Logging to the SD card is on"
    r = web.http.set(STORAGE_ID, "sdPcAccess", True)
    assert (r.status, r.error) == (400, reason)
    r = web.http.post("/api/format", {"volume": "sd", "confirm": "ERASE"})
    assert (r.status, r.error) == (409, reason)
    assert web.usb.status("STORAGE", "applicationLogging") == "1"


def test_download_while_logging(web, volumes, logging_to_sd):
    """A data file being written downloads as far as its last flush, complete as far as
    it goes; logging at 100 rows/s loses no row and has no gap."""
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
