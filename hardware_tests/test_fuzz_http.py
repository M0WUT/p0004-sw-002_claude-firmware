"""The web server at and past its limits: requests exactly at each size limit and one
byte over, every malformed shape the parser has a rule for, every route with every
method, requests sent a byte at a time, replies never read, and more connections than
it has room for. How the fuzz tests work is in fuzz_common.py.

The limits are web_service.cc's and http_request.h's: a request line of 1400 bytes, a
head of 3072, a body of 512, 5 s to send a whole request, 10 s to read a reply without
progress, and three clients at once.
"""

from __future__ import annotations

import contextlib
import json
import socket
import threading
import time

import pytest

from fuzz_common import Fuzz, Memory, fuzz
from net_common import needs_network
from test_fuzz_ethernet import KEEP_OUT, STATUSES, connect, still_there
from web_common import WEB_PORT, Web, routes, start_web

__all__ = ["fuzz"]
pytestmark = [pytest.mark.hardware, needs_network, pytest.mark.test_app]

MAX_LINE, MAX_HEAD, MAX_BODY = 1400, 3072, 512
HOST = ""  # the board's address: it answers no other Host (DNS rebinding)
REQUEST_TIMEOUT_S, REPLY_TIMEOUT_S, CLIENTS = 5, 10, 3


@pytest.fixture
def web(scpi_board, uart) -> Web:
    """The test Application with the web password set, and logged in."""
    global HOST
    w = start_web(scpi_board, uart)
    HOST = w.ip
    return w


def exchange(ip: str, data: bytes, timeout: float = 15) -> tuple[int, bytes, bytes]:
    """Send a request whole and read until the board closes: (status, head, body);
    status 0 if it closed with no reply."""
    with contextlib.closing(connect(ip, WEB_PORT)) as s:
        s.settimeout(timeout)
        with contextlib.suppress(ConnectionError):
            s.sendall(data)
        got = b""
        with contextlib.suppress(ConnectionError):
            while chunk := s.recv(65536):
                got += chunk
    if not got:
        return 0, b"", b""
    head, _, body = got.partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 "), f"not an HTTP reply: {got[:200]!r}"
    return int(head[9:12]), head, body


def get(path: str, *headers: str) -> bytes:
    lines = [f"GET {path} HTTP/1.1", f"Host: {HOST}", *headers, "", ""]
    return "\r\n".join(lines).encode()


def post(
    path: str,
    body: bytes,
    *headers: str,
    length: str | None = None,
    kind: str | None = "application/json",
) -> bytes:
    """A POST with a Content-Type of `kind` (none if None)."""
    size = str(len(body)) if length is None else length
    lines = [f"POST {path} HTTP/1.1", f"Host: {HOST}", f"Content-Length: {size}"]
    lines += [f"Content-Type: {kind}"] if kind is not None else []
    lines += headers
    return "\r\n".join([*lines, "", ""]).encode() + body


def line_of(size: int) -> bytes:
    """A GET whose request line (to its CR) is `size` bytes, for a path not there."""
    fixed = len("GET / HTTP/1.1\r")
    return get("/" + "p" * (size - fixed))


def head_of(size: int) -> bytes:
    """A GET of /api/summary whose head, to its blank line, is `size` bytes."""
    base = get("/api/summary", "X-Pad: ")
    return get("/api/summary", "X-Pad: " + "h" * (size - len(base)))


def echo(text: str, size: int) -> bytes:
    """POST /api/app/echo with `text`, its body padded with spaces to `size` bytes."""
    body = json.dumps({"text": text}).encode()
    return post("/api/app/echo", body.ljust(size))


def echo_at_both_limits(text: str) -> bytes:
    """An echo whose head is exactly MAX_HEAD and body exactly MAX_BODY: the whole of
    the board's request buffer."""
    body = json.dumps({"text": text}).encode().ljust(MAX_BODY)
    base = len(post("/api/app/echo", body, "X-Pad: ")) - len(body)
    return post("/api/app/echo", body, "X-Pad: " + "h" * (MAX_HEAD - base))


def with_host(data: bytes) -> bytes:
    """A request written with "Host: g", for the board's address."""
    return data.replace(b"Host: g\r", f"Host: {HOST}\r".encode()).replace(
        b"Host: g\n", f"Host: {HOST}\n".encode()
    )


ECHO_X = ("/api/app/echo", b'{"text":"x"}')


def limits() -> list[tuple[str, bytes, set[int]]]:
    """(what it is, the request, the statuses it may get)"""
    return [(what, with_host(data), want) for what, data, want in _limits()]


def _limits() -> list[tuple[str, bytes, set[int]]]:
    return [
        ("line at its limit", line_of(MAX_LINE), {404}),
        ("line a byte over", line_of(MAX_LINE + 1), {414}),
        ("line far over", line_of(MAX_LINE * 3), {414}),
        ("head at its limit", head_of(MAX_HEAD), {200}),
        ("head a byte over", head_of(MAX_HEAD + 1), {431}),
        ("head far over", head_of(MAX_HEAD * 4), {431}),
        ("body at its limit", echo("at", MAX_BODY), {200}),
        ("body a byte over", echo("over", MAX_BODY + 1), {413}),
        ("head and body both at their limits", echo_at_both_limits("both"), {200}),
        ("echo of 99 characters", echo("e" * 99, 200), {200}),
        ("echo of 100 characters (its buffer)", echo("e" * 100, 200), {400}),
        ("query echo of 99", get("/api/app/echo?text=" + "q" * 99), {200}),
        ("query echo of 100", get("/api/app/echo?text=" + "q" * 100), {400}),
        ("no Host", b"GET /api/summary HTTP/1.1\r\n\r\n", {400}),
        ("two Hosts", get("/api/summary", "Host: other"), {200}),
        ("HTTP/1.0", b"GET /api/summary HTTP/1.0\r\nHost: g\r\n\r\n", {505}),
        ("HTTP/2", b"GET /api/summary HTTP/2\r\nHost: g\r\n\r\n", {505}),
        ("HTTP/1.11", b"GET /api/summary HTTP/1.11\r\nHost: g\r\n\r\n", {505}),
        ("not HTTP", b"GET /api/summary FTP/1.1\r\nHost: g\r\n\r\n", {400}),
        ("two spaces", b"GET  /api/summary HTTP/1.1\r\nHost: g\r\n\r\n", {400}),
        ("a space after", b"GET /api/summary HTTP/1.1 \r\nHost: g\r\n\r\n", {400}),
        ("tab for space", b"GET\t/api/summary HTTP/1.1\r\nHost: g\r\n\r\n", {400}),
        ("no path", b"GET  HTTP/1.1\r\nHost: g\r\n\r\n", {400}),
        ("no slash", b"GET api/summary HTTP/1.1\r\nHost: g\r\n\r\n", {400}),
        ("whole URL", b"GET http://g/api/summary HTTP/1.1\r\nHost: g\r\n\r\n", {400}),
        ("lower-case method", b"get /api/summary HTTP/1.1\r\nHost: g\r\n\r\n", {405}),
        ("unknown method", b"BREW /api/summary HTTP/1.1\r\nHost: g\r\n\r\n", {405}),
        ("method not a token", b"G(T /api/summary HTTP/1.1\r\nHost: g\r\n\r\n", {400}),
        ("bare LF lines", b"GET /api/summary HTTP/1.1\nHost: g\n\n", {200}),
        ("mixed line ends", b"GET /api/summary HTTP/1.1\r\nHost: g\n\r\n", {200}),
        ("bare CR in a line", b"GET /api/summary HTTP/1.1\r\nHo\rst: g\r\n\r\n", {400}),
        ("NUL in the head", b"GET /api/summary HTTP/1.1\r\nHost: g\0\r\n\r\n", {400}),
        ("header with no colon", get("/api/summary", "Nothing"), {400}),
        ("header name with a space", get("/api/summary", "X Y: 1"), {400}),
        ("empty header name", get("/api/summary", ": v"), {400}),
        ("folded header", get("/api/summary", "X-A: 1", " folded"), {400}),
        ("empty header value", get("/api/summary", "X-A:"), {200}),
        ("400 headers", get("/api/summary", *(f"H{i}: v" for i in range(400))), {431}),
        ("100 headers", get("/api/summary", *(f"H{i}: v" for i in range(100))), {200}),
        ("Transfer-Encoding", get("/api/summary", "Transfer-Encoding: chunked"), {501}),
        (
            "POST with no length",
            b"POST /api/app/echo HTTP/1.1\r\nHost: g\r\n\r\n",
            {411},
        ),
        ("length +5", post("/api/app/echo", b"{}   ", length="+5"), {400}),
        ("length 5 then a space", post("/api/app/echo", b"{}   ", length="5 "), {400}),
        ("length after spaces", post("/api/app/echo", b"{}   ", length="  5"), {400}),
        ("length 05", post("/api/app/echo", b'{"text":"0"}', length="012"), {200}),
        ("length in hex", post("/api/app/echo", b"{}", length="0x2"), {400}),
        ("length -1", post("/api/app/echo", b"{}", length="-1"), {400}),
        ("length 5,5", post("/api/app/echo", b"{}   ", length="5,5"), {400}),
        ("length huge", post("/api/app/echo", b"{}", length="9" * 30), {413}),
        ("length 2^32+2", post("/api/app/echo", b"{}", length=str(2**32 + 2)), {413}),
        ("length 2^64+2", post("/api/app/echo", b"{}", length=str(2**64 + 2)), {413}),
        ("empty length", post("/api/app/echo", b"", length=""), {400}),
        ("two lengths", post("/api/app/echo", b"{}", "Content-Length: 2"), {400}),
        (
            "length too short",
            post("/api/app/echo", b'{"text":"cut"}', length="5"),
            {400},
        ),
        ("length zero", post("/api/app/echo", b"", length="0"), {400}),
        ("GET with a body", get("/api/summary", "Content-Length: 4") + b"abcd", {200}),
        ("NUL in the path", get("/%00"), {400}),
        ("half an escape", get("/a%2"), {400}),
        ("not hex", get("/a%zz"), {400}),
        ("an escaped NUL in a query", get("/api/app/echo?text=a%00b"), {400}),
        ("parent folder", get("/../api/summary"), {400}),
        ("escaped parent", get("/%2e%2e/api/summary"), {400}),
        ("this folder", get("/./api/summary"), {400}),
        ("trailing parent", get("/api/.."), {400}),
        ("escaped slash", get("/api%2fsummary"), {200}),
        ("a query of only ?", get("/api/summary?"), {200}),
        ("query with no =", get("/api/app/echo?text"), {400}),
        ("query of & only", get("/api/app/echo?&&&"), {400}),
        ("text twice", get("/api/app/echo?text=a&text=b"), {200}),
        ("plus for space", get("/api/app/echo?text=a+b"), {200}),
        ("POST with no type", post("/api/app/echo", b"{}", kind=None), {415}),
        ("POST of text", post("/api/app/echo", b"{}", kind="text/plain"), {415}),
        ("type jsonx", post("/api/app/echo", b"{}", kind="application/jsonx"), {415}),
        ("type empty", post("/api/app/echo", b"{}", kind=""), {415}),
        (
            "type and charset",
            post(*ECHO_X, kind="application/json; charset=utf-8"),
            {200},
        ),
        ("type in capitals", post(*ECHO_X, kind="APPLICATION/JSON"), {200}),
        ("type twice", post(*ECHO_X, "Content-Type: text/plain"), {200, 400, 415}),
        ("Origin ours", post(*ECHO_X, f"Origin: http://{HOST}"), {200}),
        ("Origin another site", post(*ECHO_X, "Origin: http://evil"), {403}),
        ("Origin ours, https", post(*ECHO_X, f"Origin: https://{HOST}"), {403}),
        ("Origin ours and more", post(*ECHO_X, f"Origin: http://{HOST}.x"), {403}),
        ("Origin empty", post(*ECHO_X, "Origin:"), {403}),
        ("Origin null", post(*ECHO_X, "Origin: null"), {403}),
        ("not JSON", post("/api/app/echo", b"text=hello"), {400}),
        ("JSON not an object", post("/api/app/echo", b'["text","x"]'), {400}),
        ("JSON cut short", post("/api/app/echo", b'{"text":"x'), {400}),
        ("JSON nested", post("/api/app/echo", b'{"text":{"a":1}}'), {400}),
        ("JSON escapes", post("/api/app/echo", b'{"text":"\\u0041\\n\\""}'), {200}),
        ("JSON bad escape", post("/api/app/echo", b'{"text":"\\x41"}'), {400}),
        (
            "JSON lone surrogate",
            post("/api/app/echo", b'{"text":"\\ud800"}'),
            {200, 400},
        ),
        ("JSON escaped NUL", post("/api/app/echo", b'{"text":"a\\u0000b"}'), {400}),
        (
            "JSON key twice",
            post("/api/app/echo", b'{"text":"a","text":"b"}'),
            {200, 400},
        ),
        ("JSON deep", post("/api/app/echo", b"[" * 250 + b"]" * 250), {400}),
        # a number is read as its text (json.h)
        ("JSON 1e999", post("/api/app/echo", b'{"text":1e999}'), {200}),
        ("JSON with a NUL", post("/api/app/echo", b'{"text":"a\0b"}'), {400}),
    ]


# What the echo must give back, whole
ECHOED = {
    "body at its limit": "at",
    "head and body both at their limits": "both",
    "echo of 99 characters": "e" * 99,
    "query echo of 99": "q" * 99,
    "length 05": "0",
    "JSON escapes": 'A\n"',
    "plus for space": "a b",
}


@pytest.mark.web1
def test_web_limits(web, fuzz: Fuzz):
    """Sends about 80 requests at each of the web server's limits and one byte past
    them (request line, head, body, the echo's buffer), and of every malformed shape
    its parser has a rule for (versions, spaces, line ends, NULs, headers, lengths,
    escapes, folders, JSON): each gets one well-formed reply with the status its rule
    gives, and the board doesn't restart, log an error or lose memory."""
    web.usb.check_queue_at_end = False
    memory = Memory.of(web.usb)
    wrong = []
    requests = limits()
    for i, _ in fuzz.cases(len(requests)):
        what, data, want = requests[i % len(requests)]
        fuzz.sent(f"{what}: {data[:300]!r}")
        status, head, body = exchange(web.ip, data)
        if status not in want:
            wrong.append(f"{what}: {status}, not {sorted(want)}: {body[:120]!r}")
        elif what in ECHOED and json.loads(body) != {"text": ECHOED[what]}:
            wrong.append(f"{what}: echoed {body[:200]!r}")
    assert web.http.get("/api/summary").status == 200
    memory.check(web.usb)
    if wrong:
        fuzz.fail(f"{len(wrong)} wrong replies:\n" + "\n".join(wrong))


@pytest.mark.web1
def test_web_one_request_per_connection(web, fuzz: Fuzz):
    """Sends 200 connections with two to five requests in one go (pipelined), and with
    junk after a whole request: each gets exactly one reply, to its first request, and
    then the board closes it."""
    for i, rng in fuzz.cases(200):
        n = rng.randint(2, 5)
        first = rng.choice(("/api/summary", "/api/app/echo?text=first", "/nothing"))
        data = get(first) + b"".join(
            rng.choice((get("/api/app/echo?text=next"), b"junk\r\n\r\n", b"\0" * 64))
            for _ in range(n - 1)
        )
        fuzz.sent(data)
        status, head, body = exchange(web.ip, data)
        if status == 0:
            fuzz.fail("no reply")
        if body.count(b"HTTP/1.1 ") or (b"next" in body):
            fuzz.fail(f"more than one reply: {body[:300]!r}")
        want = {"/api/summary": 200, "/nothing": 404}.get(first, 200)
        if status != want:
            fuzz.fail(f"{status} to {first}, not {want}")


def legit(ip: str, deadline: float) -> float:
    """How long a plain GET takes to be answered, retried until `deadline` s."""
    start = time.time()
    while time.time() - start < deadline:
        try:
            status, _, _ = exchange(ip, get("/api/summary"), timeout=deadline)
            if status == 200:
                return time.time() - start
        except OSError:
            pass
        time.sleep(0.1)
    return float("inf")


@pytest.mark.web1
def test_web_slow_senders(web, fuzz: Fuzz):
    """Keeps six connections sending a request a byte every half second, never
    finishing, for 60 s, opening a new one as each is closed: the board closes each
    within its 5 s limit, and a plain GET is still answered within 7 s every time it is
    tried."""
    stop = threading.Event()
    kept: list[float] = []  # how long the board let each slow connection last

    def slow():
        while not stop.is_set():
            try:
                s = socket.create_connection((web.ip, WEB_PORT), timeout=2)
            except OSError:
                time.sleep(0.2)
                continue
            start = time.time()
            data = get("/api/summary", "X-Slow: " + "s" * 400)
            with contextlib.closing(s), contextlib.suppress(OSError):
                for byte in data[:-2]:  # never the blank line
                    if stop.is_set():
                        return
                    s.sendall(bytes([byte]))
                    time.sleep(0.5)
                    if time.time() - start > 30:
                        break
            kept.append(time.time() - start)

    threads = [threading.Thread(target=slow, daemon=True) for _ in range(6)]
    for t in threads:
        t.start()
    slowest = 0.0
    try:
        for i, _ in fuzz.cases(12):
            fuzz.sent(f"a plain GET while six send slowly ({i})")
            took = legit(web.ip, 7)
            slowest = max(slowest, took)
            if took == float("inf"):
                fuzz.fail("a plain GET wasn't answered within 7 s")
            time.sleep(max(0.0, 5 - took))
    finally:
        stop.set()
        for t in threads:
            t.join(5)
    assert kept, "no slow connection ended"
    assert max(kept) < REQUEST_TIMEOUT_S + 2.5, f"kept open for {max(kept):.1f} s"
    still_there(fuzz, web.ip, web.usb)


@pytest.mark.web1
def test_web_unread_replies(web, fuzz: Fuzz):
    """Opens connections that ask for the biggest file and never read it, six at a time
    for 60 s: a plain GET is still answered within 13 s (the 10 s a reply may stall,
    and some), and the board doesn't restart, log an error or lose memory."""
    memory = Memory.of(web.usb)
    stop = threading.Event()
    left: list[socket.socket] = []
    lock = threading.Lock()

    def hog():
        while not stop.is_set():
            try:
                s = socket.create_connection((web.ip, WEB_PORT), timeout=2)
                s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
                s.sendall(get("/lib/uplot.js"))
            except OSError:
                time.sleep(0.2)
                continue
            with lock:
                left.append(s)
                while len(left) > 6:
                    left.pop(0).close()
            time.sleep(1)

    t = threading.Thread(target=hog, daemon=True)
    t.start()
    try:
        for i, _ in fuzz.cases(10):
            fuzz.sent(f"a plain GET while replies go unread ({i})")
            if legit(web.ip, REPLY_TIMEOUT_S + 3) == float("inf"):
                fuzz.fail("a plain GET wasn't answered within 13 s")
            time.sleep(4)
    finally:
        stop.set()
        t.join(5)
        with lock:
            for s in left:
                s.close()
    still_there(fuzz, web.ip, web.usb)
    memory.check(web.usb)


@pytest.mark.web1
def test_web_connection_flood(web, fuzz: Fuzz):
    """Opens 100 connections as fast as it can, 20 times over, each sending half a
    request, and leaves them all open for a moment: the board turns away what it has
    no room for, and once they close, answers a plain GET within 7 s, without
    restarting or logging an error."""
    for i, rng in fuzz.cases(20):
        fuzz.sent(f"100 connections at once ({i})")
        opened = []
        for _ in range(100):
            with contextlib.suppress(OSError):
                s = socket.create_connection((web.ip, WEB_PORT), timeout=0.5)
                with contextlib.suppress(OSError):
                    s.sendall(b"GET /api/sum")
                opened.append(s)
        time.sleep(rng.choice((0, 0.5, 2)))
        for s in opened:
            s.close()
        if legit(web.ip, 7) == float("inf"):
            fuzz.fail(f"no answer after a flood ({len(opened)} connections opened)")


def forged_cookies(real: str) -> list[tuple[str, str, set[int]]]:
    """(what, the Cookie header's value, the statuses it may get) for the session
    cookie `real` ("gte=<32 hex digits>"): all near misses but the first three."""
    name, _, token = real.partition("=")
    out = [
        ("the real one", real, {200}),
        ("after another", f"a=1; {real}", {200}),
        ("before another", f"{real}; a=1", {200}),
    ]
    for i, c in enumerate(token):
        other = "0" if c != "0" else "1"
        out.append(
            (f"digit {i} changed", f"{name}={token[:i]}{other}{token[i + 1:]}", {401})
        )
    if token.upper() != token:
        out.append(("in capitals", f"{name}={token.upper()}", {401}))
    out += [
        ("a digit short", f"{name}={token[:-1]}", {401}),
        ("a digit more", f"{name}={token}0", {401}),
        ("twice over", f"{name}={token}{token}", {401}),
        ("a space after", f"{name}={token} ", {401}),
        ("a space before", f"{name}= {token}", {401}),
        ("in quotes", f'{name}="{token}"', {401}),
        ("name in capitals", f"{name.upper()}={token}", {401}),
        ("name with more before", f"x{name}={token}", {401}),
        ("name with more after", f"{name}x={token}", {401}),
        ("space before =", f"{name} ={token}", {401}),
        ("no value", f"{name}=", {401}),
        ("no =", name, {401}),
        ("all zeros", f"{name}={'0' * len(token)}", {401}),
        ("not hex", f"{name}={'g' * len(token)}", {401}),
        ("half of it", f"{name}={token[:16]}", {401}),
        ("a ; inside", f"{name}={token[:16]};{token[17:]}", {401}),
        ("a wrong one first", f"{name}={'0' * len(token)}; {real}", {200, 401}),
        ("very long", f"{name}={token * 40}", {401, 431}),
        ("only ;", ";;;;", {401}),
        ("empty", "", {401}),
    ]
    return out


@pytest.mark.web1
def test_web_forged_cookies(web, fuzz: Fuzz):
    """Asks for a protected page with the session cookie changed in over 50 near-miss
    ways (each digit in turn, cut short, quoted, spaced, renamed): only the real cookie
    gets in, and the session still works afterwards."""
    cases = forged_cookies(web.http.cookie)
    cases += [
        ("second header", "a=1\r\nCookie: " + web.http.cookie, {200, 401}),
    ]
    wrong = []
    for i, _ in fuzz.cases(len(cases)):
        what, value, want = cases[i]
        data = get("/api/volumes", f"Cookie: {value}")
        fuzz.sent(data)
        status, _, body = exchange(web.ip, data)
        if status not in want:
            wrong.append(f"{what}: {status}, not {sorted(want)}: {body[:100]!r}")
    assert web.http.read("/api/summary")["loggedIn"]
    if wrong:
        fuzz.fail(f"{len(wrong)} wrong replies:\n" + "\n".join(wrong[:30]))


METHODS = ["GET", "HEAD", "POST", "PUT", "DELETE", "OPTIONS", "PATCH", "TRACE", "get"]
BODIES = [
    b"",
    b"{}",
    b"[]",
    b"null",
    b'{"text":"x","service":1,"id":"count","value":1,"volume":"sd","path":"/"}',
    b'{"service":13,"id":"count","value":"MAX"}',
    b"{" * 40,
    b"x" * MAX_BODY,
]
QUERIES = ["", "?", "?volume=sd", "?volume=sd&path=/", "?service=1", "?path=%2e%2e"]
QUERIES += ["?volume=usb&path=/" + "d/" * 200, "?service=-1", "?a=" + "%41" * 300]


def every_request() -> list[tuple[str, bytes, bool]]:
    """(what, request, protected) for every route, method, query and body."""
    out = []
    for kind, path, protected in routes():
        if KEEP_OUT.search(path.encode()):
            continue
        for method in METHODS:
            for query in QUERIES if method in ("GET", "HEAD") else [""]:
                bodies = BODIES if method in ("POST", "PUT", "PATCH") else [None]
                for body in bodies:
                    target = path + query
                    if body is None:
                        data = f"{method} {target} HTTP/1.1\r\nHost: {HOST}\r\n\r\n"
                        data = data.encode()
                    else:
                        data = post(target, body).replace(b"POST", method.encode(), 1)
                    out.append((f"{method} {target[:60]}", data, protected))
    return out


@pytest.mark.web1
def test_web_every_route(web, fuzz: Fuzz):
    """Sends every route the sources register, except those that restart, erase or log
    out, with every method (GET, HEAD, POST, PUT, DELETE, OPTIONS, PATCH, TRACE, get),
    queries of every shape and bodies of every shape, both logged in and not: each gets
    one well-formed reply, never a 500, a protected route 401 when not logged in, and
    the board doesn't restart, log an error or lose memory."""
    web.usb.check_queue_at_end = False
    memory = Memory.of(web.usb)
    requests = every_request()
    cookie = f"Cookie: {web.http.cookie}\r\n".encode()
    wrong = []
    for i, _ in fuzz.cases(len(requests) * 2):
        what, data, protected = requests[i // 2 % len(requests)]
        logged_in = i % 2 == 0
        if logged_in:
            data = data.replace(b"\r\n", b"\r\n" + cookie, 1)
        fuzz.sent(data)
        status, _, body = exchange(web.ip, data)
        if status not in STATUSES:
            wrong.append(f"{what} (logged in: {logged_in}): {status} {body[:100]!r}")
        elif protected and not logged_in and status not in (400, 401, 405, 411, 413):
            # 400: a POST body that isn't a flat JSON object is refused first
            wrong.append(f"{what} not logged in: {status}")
    assert web.http.read("/api/summary")["loggedIn"]
    memory.check(web.usb)
    if wrong:
        fuzz.fail(f"{len(wrong)} wrong replies:\n" + "\n".join(wrong[:30]))
