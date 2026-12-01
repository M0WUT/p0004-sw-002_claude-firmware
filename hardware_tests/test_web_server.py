"""The HTTP server (issue #49): files, errors, awkward clients and load. Raw sockets
where a real client would never send what the test needs."""

import re
import socket
import threading
import time

import pytest

from conftest import DIAG_KEY, ENV, REPO, reset_board
from lcd import press, read_state
from net_common import TcpScpi, needs_network, wait_for
from web_common import (
    Http,
    answers,
    assert_healthy,
    raw_status,
    read_all,
    served_files,
    start_web,
    web,
    web_new,
)

__all__ = ["web", "web_new"]  # fixtures
pytestmark = [pytest.mark.hardware, needs_network]

GET = b"GET %s HTTP/1.1\r\nHost: %s\r\n\r\n"


def get_bytes(ip: str, path: str = "/api/summary") -> bytes:
    return GET % (path.encode(), ip.encode())


# ----------------------------------------------------------------------- files


def test_config_served(web):
    """/config is gzipped HTML that unpacks to web/config.html byte for byte."""
    r = web.http.get("/config")
    assert r.status == 200
    assert r.headers["content-type"] == "text/html; charset=utf-8"
    assert r.headers["content-encoding"] == "gzip"
    assert r.headers["connection"] == "close"
    assert r.content == (REPO / "web/config.html").read_bytes()


def test_static_files(web):
    """Every Core and test Application file is served as it is in the repo, with its
    type; uPlot is the pinned 1.6.32, and its licence file isn't served."""
    types = {"js": "text/javascript", "css": "text/css"}
    for path, want in served_files().items():
        r = web.http.get(path)
        assert (r.status, r.content) == (200, want), path
        kind = types.get(path.rpartition(".")[2], "text/html")
        assert r.headers["content-type"].startswith(kind), path
    assert b"uPlot (v1.6.32)" in web.http.get("/lib/uplot.js").content
    assert web.http.get("/lib/uplot.LICENSE").status == 404


def test_etag(web):
    """If-None-Match with the file's ETag gives 304 and no body; a wrong one gives the
    file."""
    etag = web.http.get("/gte.js").headers["etag"]
    r = web.http.get("/gte.js", headers={"If-None-Match": etag})
    assert (r.status, r.body) == (304, b"")
    assert r.headers["etag"] == etag
    r = web.http.get("/gte.js", headers={"If-None-Match": '"0123456789abcdef"'})
    assert r.status == 200 and r.body
    assert web.http.get("/lib/uplot.js").headers["etag"] != etag


def test_root_redirects(scpi_board, uart):
    """The Core firmware has no Application page: / redirects to /config."""
    core = start_web(scpi_board, uart, login=False, env=ENV)
    r = core.http.get("/")
    assert (r.status, r.headers["location"]) == (302, "/config")


def test_root_application_page(web_new):
    """/ is the test Application's page, without a password being set."""
    r = web_new.http.get("/")
    assert r.status == 200
    assert b"Test Application page" in r.content
    assert web_new.http.get("/app.js").status == 200


# ---------------------------------------------------------------------- errors


def test_unknown_path(web):
    """404, with the reason in JSON."""
    for path in ("/nope", "/api/nope", "/config/", "/CONFIG", "/lib"):
        assert web.http.get(path).status == 404, path
    assert web.http.get("/nope").error == "Not found"


def test_wrong_method(web):
    """405 with Allow, for endpoints and files."""
    r = web.http.post("/api/summary")
    assert (r.status, r.headers["allow"]) == (405, "GET, HEAD")
    r = web.http.get("/api/config")
    assert (r.status, r.headers["allow"]) == (405, "POST")
    r = web.http.request("DELETE", "/api/login")
    assert (r.status, r.headers["allow"]) == (405, "GET, HEAD, POST")
    r = web.http.request("PUT", "/gte.js", body={})
    assert (r.status, r.headers["allow"]) == (405, "GET, HEAD")


def test_head(web):
    """HEAD has GET's headers, and no body."""
    for path in ("/gte.js", "/config", "/api/summary", "/api/services"):
        get, head = web.http.get(path), web.http.request("HEAD", path)
        assert (head.status, head.body) == (200, b""), path
        assert head.headers == get.headers, path


def test_split_request(web):
    """A request arriving a byte at a time, and a head and body in separate
    segments."""
    s = web.raw()
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    for b in get_bytes(web.ip):
        s.sendall(bytes([b]))
        time.sleep(0.005)
    assert raw_status(read_all(s)) == 200
    body = b'{"password":"wrong"}'
    head = (
        f"POST /api/login HTTP/1.1\r\nHost: {web.ip}\r\n"
        f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
    ).encode()
    s = web.raw(head)
    time.sleep(0.5)
    s.sendall(body[:5])
    time.sleep(0.5)
    s.sendall(body[5:])
    assert raw_status(read_all(s)) == 401


H = "Host: {ip}\r\n"
BAD = {
    "not_http": ("hello\r\n\r\n", 400),
    "no_version": ("GET /\r\n" + H + "\r\n", 400),
    "http_1_0": ("GET / HTTP/1.0\r\n" + H + "\r\n", 505),
    "http_2": ("GET / HTTP/2\r\n" + H + "\r\n", 505),
    "long_line": ("GET /" + "a" * 1500 + " HTTP/1.1\r\n" + H + "\r\n", 414),
    "long_headers": ("GET / HTTP/1.1\r\n" + H + "X: " + "a" * 4000 + "\r\n\r\n", 431),
    "no_host": ("GET / HTTP/1.1\r\n\r\n", 400),
    "folded": ("GET / HTTP/1.1\r\n" + H + " more\r\n\r\n", 400),
    "header_no_colon": ("GET / HTTP/1.1\r\n" + H + "nonsense\r\n\r\n", 400),
    "bad_escape": ("GET /%zz HTTP/1.1\r\n" + H + "\r\n", 400),
    "nul_escape": ("GET /%00 HTTP/1.1\r\n" + H + "\r\n", 400),
    "dots": ("GET /lib/../config HTTP/1.1\r\n" + H + "\r\n", 400),
    "escaped_dots": ("GET /lib/%2e%2e/config HTTP/1.1\r\n" + H + "\r\n", 400),
    "absolute": ("GET http://x/ HTTP/1.1\r\n" + H + "\r\n", 400),
    "no_length": ("POST /api/login HTTP/1.1\r\n" + H + "\r\n", 411),
    "bad_length": (
        "POST /api/login HTTP/1.1\r\n" + H + "Content-Length: 1x\r\n\r\n",
        400,
    ),
    "two_lengths": (
        "POST /api/login HTTP/1.1\r\n"
        + H
        + "Content-Length: 2\r\nContent-Length: 2\r\n\r\n{}",
        400,
    ),
    "long_body": (
        "POST /api/login HTTP/1.1\r\n" + H + "Content-Length: 513\r\n\r\n" + "a" * 513,
        413,
    ),
    "chunked": (
        "POST /api/login HTTP/1.1\r\n" + H + "Transfer-Encoding: chunked\r\n\r\n0\r\n",
        501,
    ),
}


def test_bad_requests(web):
    """Each malformed or oversized request gets its own 4xx or 5xx, and the next
    request works."""
    for name, (text, status) in BAD.items():
        s = web.raw(text.replace("{ip}", web.ip).encode())
        reply = read_all(s)
        s.close()
        assert raw_status(reply) == status, name
        assert web.http.get("/api/summary").status == 200, f"after {name}"
    for body in (b"", b"[]", b'{"a":{}}', b"{'a':1}", b'{"a":1', b"\x00"):
        r = web.http.request("POST", "/api/login", body=body)
        assert r.status == 400, body
    assert_healthy(web.uart)


# ------------------------------------------------------------- awkward clients


def test_slow_client(web):
    """A client that sends half a request is closed after 5 s without holding up
    another. Clients that send nothing at all give way to one that does."""
    s = web.raw(b"GET / HTTP/1.1\r\nHo", timeout=10)
    start = time.time()
    assert web.http.get("/api/summary").status == 200
    assert time.time() - start < 1
    assert read_all(s) == b""
    assert 4 < time.time() - start < 7
    idle = [web.raw() for _ in range(3)]
    start = time.time()
    assert web.http.get("/api/summary").status == 200
    assert time.time() - start < 2
    for s in idle:
        s.close()
    assert_healthy(web.uart)


def test_client_disappears(web):
    """A client that resets in the middle of a reply, 50 times, costs no socket."""
    for _ in range(50):
        s = web.raw(get_bytes(web.ip, "/api/services"))
        s.recv(100)
        linger = (1).to_bytes(4, "little") + (0).to_bytes(4, "little")
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
        s.close()
    time.sleep(1)
    parallel(web.ip, 3)
    assert_healthy(web.uart)


def parallel(ip: str, count: int, path: str = "/api/services") -> None:
    """`count` requests at the same moment, each retried while refused."""
    results: list = [None] * count
    gate = threading.Barrier(count)

    def one(i: int):
        gate.wait()
        try:
            results[i] = Http(ip).get(path, timeout=10).status
        except OSError as e:
            results[i] = e

    threads = [threading.Thread(target=one, args=(i,)) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == [200] * count


def test_three_at_once(web):
    """Three requests at the same moment are all answered, 20 times."""
    for _ in range(20):
        parallel(web.ip, 3)


def test_six_at_once(web):
    """A browser's burst of six is all answered, once refused ones are retried."""
    for _ in range(10):
        parallel(web.ip, 6, "/lib/uplot.js")


def heap_free(web) -> int:
    """From CORE's debug heartbeat."""
    web.usb.ok('SYST:GTE:PAR "CORE","logLevel",DEBUG')
    web.uart.clear()
    m = web.uart.wait_for(r"Heartbeat: (\d+) B heap free", 3)
    web.usb.ok('SYST:GTE:PAR "CORE","logLevel",INFO')
    return int(m.group(1))


def test_soak(web):
    """1,000 requests, all correct, with no heap lost and no missed check-in."""
    want = {p: web.http.get(p).body for p in ("/gte.js", "/api/system", "/app.js")}
    before = heap_free(web)
    for i in range(1000):
        path = list(want)[i % 3]
        r = web.http.get(path)
        assert (r.status, r.body) == (200, want[path]), i
    assert heap_free(web) == before
    assert_healthy(web.uart)


class Load:
    """Keeps requesting from a thread."""

    def __init__(self, ip: str, path: str):
        self.count, self.error, self._stop = 0, None, False
        self._ip, self._path = ip, path
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        client = Http(self._ip)
        try:
            while not self._stop:
                assert client.get(self._path, timeout=10).status == 200
                self.count += 1
        except (OSError, AssertionError) as e:
            self.error = e

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *_):
        self._stop = True
        self._t.join(15)


def test_scpi_during_requests(web):
    """With two clients requesting as fast as they can, SCPI answers within 250 ms, on
    USB and then on TCP, and a Soft Key still changes the LCD's page."""
    idn = web.usb.query("*IDN?")
    with Load(web.ip, "/lib/uplot.js") as a, Load(web.ip, "/api/services") as b:
        worst = 0.0
        for _ in range(100):
            start = time.time()
            assert web.usb.query("*IDN?") == idn
            worst = max(worst, time.time() - start)
        assert worst < 0.25
        before = read_state().page_index
        press(1)
        assert read_state().page_index == before + 1
        web.net.free_session()
        tcp = TcpScpi(web.ip)
        for _ in range(100):
            start = time.time()
            assert tcp.query("*IDN?") == idn
            worst = max(worst, time.time() - start)
        tcp.close()
        assert worst < 0.25
    assert not a.error and not b.error
    assert a.count > 5 and b.count > 5
    assert_healthy(web.uart)


def test_log_written_during_requests(web):
    """Three clients requesting as fast as they can for 30 s, with lines logged all the
    time: the Debug log's SD card and USB stick carry on (no I/O Warning), and no
    check-in is missed."""
    paths = ("/lib/uplot.js", "/api/services", "/api/summary")
    with (
        Load(web.ip, paths[0]) as a,
        Load(web.ip, paths[1]) as b,
        Load(web.ip, paths[2]) as c,
    ):
        end = time.time() + 30
        n = 0
        while time.time() < end:
            n += 1
            web.usb.write(f'SYST:GTE:PAR "TEST_AUX","rate",{n % 100 + 1}')
            assert web.usb.query("*OPC?") == "1"
    assert not (a.error or b.error or c.error)
    assert web.usb.errors() == []
    assert_healthy(web.uart)


def test_download_speed_from_flash(web):
    """uPlot (about 22 KiB gzipped) arrives in under half a second."""
    start = time.time()
    for _ in range(5):
        assert web.http.get("/lib/uplot.js").status == 200
    assert (time.time() - start) / 5 < 0.5


# ----------------------------------------------------- network, boot and fatal


def test_link_down_up(web):
    """The link dropping in the middle of a reply, then coming back: served again
    within 15 s, with no Warning."""
    s = web.raw(get_bytes(web.ip, "/api/app/rows"))
    s.recv(10)
    web.usb.ok("DIAG:NETW:LINK 0")
    web.uart.wait_for(r"\[NETWORK\].*Link down", 3)
    time.sleep(2)
    s.close()
    web.usb.ok("DIAG:NETW:LINK 1")
    wait_for("the web server", lambda: answers(web.http), 15)
    parallel(web.ip, 3)
    assert_healthy(web.uart)


def test_boot_without_network(scpi_board, uart):
    """Starts, and answers SCPI, before there is any address; no Warning."""
    s = scpi_board()
    assert s.status("WEB", "requests") == "0"
    assert not s.warnings_active()
    uart.wait_for(r"\[WEB\].*HTTP on port 80, up to 3 clients", 2)


def test_fatal_stops_responding(web):
    """After a Fatal Error nothing answers; after a restart it does."""
    web.usb.check_queue_at_end = False
    web.usb.write('DIAG:FAT "web test"')
    web.uart.wait_for(r"Engineering test Fatal Error", 5)
    try:
        s = web.raw(get_bytes(web.ip), timeout=2)
        assert not re.match(rb"HTTP", s.recv(100))
    except OSError:
        pass
    web.usb.close()
    reset_board()
    wait_for("the web server", lambda: answers(web.http), 30)


def test_rejected_route_count(web):
    """The requests Status Value counts requests, whatever their answer."""
    before = int(web.usb.status("WEB", "requests"))
    web.http.get("/api/summary")
    web.http.get("/nope")
    assert int(web.usb.status("WEB", "requests")) == before + 2


def test_diag_locked(scpi_board):
    """DIAG:WEB:IDLE needs DIAG:UNLock."""
    s = scpi_board()
    s.write("DIAG:WEB:IDLE 10")
    s.expect_error(-203)
    s.ok(f'DIAG:UNL "{DIAG_KEY}"')
    s.ok("DIAG:WEB:IDLE 10")
    s.write("DIAG:WEB:IDLE 0")
    s.expect_error(-222)
