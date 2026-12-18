"""The HTTP server (issue #49): files, errors, awkward clients and load. Raw sockets
where a real client would never send what the test needs."""

import re
import socket
import threading
import time

import pytest

from gte_fixtures import DIAG_KEY, REPO, TEST_NOPAGE_ENV, reset_board
from net_common import needs_network, wait_for
from test_network import host_network_down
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
pytestmark = [pytest.mark.hardware, pytest.mark.web1, needs_network]

GET = b"GET %s HTTP/1.1\r\nHost: %s\r\n\r\n"


def get_bytes(ip: str, path: str = "/api/summary") -> bytes:
    return GET % (path.encode(), ip.encode())


# ----------------------------------------------------------------------- files


def test_config_served(web):
    """Requests /config: it is gzipped HTML that unpacks to web/config.html byte for
    byte, and the connection closes after it.

    The HTTP server is from issue #49."""
    r = web.http.get("/config")
    assert r.status == 200
    assert r.headers["content-type"] == "text/html; charset=utf-8"
    assert r.headers["content-encoding"] == "gzip"
    assert r.headers["connection"] == "close"
    assert r.content == (REPO / "web/config.html").read_bytes()


@pytest.mark.test_app
def test_static_files(web):
    """Requests every file Core and the test Application serve: each is as it is in the
    repo, with its content type; uPlot is the pinned 1.6.32, and its licence file isn't
    served (404)."""
    types = {"js": "text/javascript", "css": "text/css"}
    for path, want in served_files().items():
        r = web.http.get(path)
        assert (r.status, r.content) == (200, want), path
        kind = types.get(path.rpartition(".")[2], "text/html")
        assert r.headers["content-type"].startswith(kind), path
    assert b"uPlot (v1.6.32)" in web.http.get("/lib/uplot.js").content
    assert web.http.get("/lib/uplot.LICENSE").status == 404


def test_etag(web):
    """Requests /gte.js with its own ETag in If-None-Match, then with a wrong one: the
    first gives 304 with no body, the second the file; different files have different
    ETags."""
    etag = web.http.get("/gte.js").headers["etag"]
    r = web.http.get("/gte.js", headers={"If-None-Match": etag})
    assert (r.status, r.body) == (304, b"")
    assert r.headers["etag"] == etag
    r = web.http.get("/gte.js", headers={"If-None-Match": '"0123456789abcdef"'})
    assert r.status == 200 and r.body
    assert web.http.get("/lib/uplot.js").headers["etag"] != etag


@pytest.mark.test_app
def test_root_redirects(scpi_board, uart):
    """With a test Application that has no web page of its own, requests /: it
    redirects (302) to /config."""
    w = start_web(scpi_board, uart, login=False, env=TEST_NOPAGE_ENV)
    r = w.http.get("/")
    assert (r.status, r.headers["location"]) == (302, "/config")


@pytest.mark.test_app
def test_root_application_page(web_new):
    """With no web password set, requests / from the test Application: it serves the
    Application's own page and its script."""
    r = web_new.http.get("/")
    assert r.status == 200
    assert b"Test Application page" in r.content
    assert web_new.http.get("/app.js").status == 200


# ---------------------------------------------------------------------- errors


def test_unknown_path(web):
    """Requests paths that don't exist (including /config/ and /CONFIG): each gives 404,
    with "Not found" in JSON."""
    for path in ("/nope", "/api/nope", "/config/", "/CONFIG", "/lib"):
        assert web.http.get(path).status == 404, path
    assert web.http.get("/nope").error == "Not found"


def test_wrong_method(web):
    """Sends methods an endpoint or file doesn't take (POST to a GET endpoint, GET to a
    POST one, DELETE, PUT to a file): each gives 405 with an Allow header listing what
    it takes."""
    r = web.http.post("/api/summary")
    assert (r.status, r.headers["allow"]) == (405, "GET, HEAD")
    r = web.http.get("/api/config")
    assert (r.status, r.headers["allow"]) == (405, "POST")
    r = web.http.request("DELETE", "/api/login")
    assert (r.status, r.headers["allow"]) == (405, "GET, HEAD, POST")
    r = web.http.request("PUT", "/gte.js", body={})
    assert (r.status, r.headers["allow"]) == (405, "GET, HEAD")


def test_head(web):
    """Sends HEAD for files and endpoints: each gives GET's status and headers, with no
    body."""
    for path in ("/gte.js", "/config", "/api/summary", "/api/services"):
        get, head = web.http.get(path), web.http.request("HEAD", path)
        assert (head.status, head.body) == (200, b""), path
        assert head.headers == get.headers, path


def test_split_request(web):
    """Sends a request a byte at a time, then a POST whose head and body arrive in
    separate pieces 0.5 s apart: both are answered as whole requests."""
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
    """Sends 19 malformed or oversized requests over raw sockets (not HTTP, HTTP/1.0 and
    2, over-long lines and headers, no Host, bad escapes, ../ paths, bad lengths,
    chunked bodies) and bad JSON bodies: each gets its own 4xx or 5xx, and the next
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
    """Opens a connection that sends half a request: another request is answered within
    1 s, and the half request's connection is closed 4 to 7 s later. With three
    connections that send nothing, a request is answered within 2 s."""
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
    """Starts 50 requests and resets each connection in the middle of its reply: no
    socket is lost, as three requests at once are then all answered."""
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
    """Sends three requests at the same moment, 20 times: all are answered."""
    for _ in range(20):
        parallel(web.ip, 3)


def test_six_at_once(web):
    """Sends a browser-like burst of six requests at once, 10 times, retrying any
    refused: all are answered."""
    for _ in range(10):
        parallel(web.ip, 6, "/lib/uplot.js")


def heap_free(web) -> int:
    """From CORE's debug heartbeat."""
    web.usb.ok('SYST:GTE:PAR "CORE","logLevel",DEBUG')
    web.uart.clear()
    m = web.uart.wait_for(r"Heartbeat: (\d+) B heap free", 3)
    web.usb.ok('SYST:GTE:PAR "CORE","logLevel",INFO')
    return int(m.group(1))


@pytest.mark.test_app
def test_soak(web):
    """Sends 1,000 requests: every reply is right, no heap is lost (free heap the same
    before and after), and no task misses its watchdog check-in.

    /metrics is read once first. The WEB task's first float (as a scrape by Prometheus
    on the bench formats) makes newlib allocate the task's 232 B dtoa scratch, which
    it keeps: that must happen before the first reading, not during the soak."""
    assert web.http.get("/metrics").status == 200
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


def test_download_speed_from_flash(web):
    """Downloads uPlot (about 22 KiB gzipped) five times: each takes under 0.5 s on
    average."""
    start = time.time()
    for _ in range(5):
        assert web.http.get("/lib/uplot.js").status == 200
    assert (time.time() - start) / 5 < 0.5


# ----------------------------------------------------- network, boot and fatal


def test_link_down_up(web):
    """Takes the Ethernet link down in the middle of a reply, then brings it back: the
    web server answers again within 15 s, three requests at once all work, and there is
    no Warning."""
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
    """Boots with the PC off the bench network, so the board has no address, and reads
    the WEB Service: SCPI answers, no request has been counted, there is no Warning,
    and the server is listening on port 80 for up to 3 clients.

    With the PC on the network, the board has an address within a second or two of
    booting, and a Prometheus scraping it counts as a request."""
    with host_network_down():
        s = scpi_board()
        assert s.status("WEB", "requests") == "0"
        assert not s.warnings_active()
        uart.wait_for(r"\[WEB\].*HTTP on port 80, up to 3 clients", 2)


def test_fatal_stops_responding(web):
    """Causes a Fatal Error over SCPI: nothing answers HTTP; after a reset, the web
    server answers again."""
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
    """Sends 10 good requests and 10 to a path that doesn't exist: WEB's requests
    Status Value goes up by at least 20 and less than 30, so both kinds are counted,
    once each.

    Another client, such as a Prometheus scraping /metrics every 15 s, may send
    requests of its own meanwhile, and those are counted too. They can only add, so
    the test allows up to 9 of them: one rejected request left uncounted would need 11
    others to reach 20, and each counted twice would reach 30 with none."""
    sent = 10
    before = int(web.usb.status("WEB", "requests"))
    for _ in range(sent):
        assert web.http.get("/api/summary").status == 200
        assert web.http.get("/nope").status == 404
    counted = int(web.usb.status("WEB", "requests")) - before
    assert 2 * sent <= counted < 3 * sent


def test_diag_locked(scpi_board):
    """Sends DIAG:WEB:IDLE before and after unlocking: before, it is refused with -203;
    after, 10 is accepted and 0 is refused with -222."""
    s = scpi_board()
    s.write("DIAG:WEB:IDLE 10")
    s.expect_error(-203)
    s.ok(f'DIAG:UNL "{DIAG_KEY}"')
    s.ok("DIAG:WEB:IDLE 10")
    s.write("DIAG:WEB:IDLE 0")
    s.expect_error(-222)
