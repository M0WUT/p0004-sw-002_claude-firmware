"""Fuzzing what the board reads from Ethernet: SCPI on TCP 5025, the web server, stray
datagrams, and the answers of an NTP server and an MQTT broker. How it works, and how to
repeat a failure, is in fuzz_common.py.

Not covered: DHCP and DNS replies. A server of either needs a port below 1024, which
this PC's dnsmasq has (docs/machine-setup.md). Nor malformed Ethernet, IP and TCP: the
W5500 handles those by itself.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import random
import re
import socket
import struct
import time
import urllib.parse

import pytest

from gte_fixtures import TEST_RAM_ENV, Scpi, ScpiError
from fuzz_common import (
    BAD_COMMANDS,
    Fuzz,
    Memory,
    core_headers,
    fuzz,
    mangled_line,
    random_bytes,
    resync,
    run_bad_commands,
    scramble,
    word,
)
from mqtt_common import CONNACK, PINGRESP, PUBLISH, Broker, packet, read_packet
from net_common import (
    SCPI_PORT,
    Net,
    TcpScpi,
    host,
    needs_network,
    start_net,
    wait_address,
)
from test_home_assistant import enable_export
from test_ntp import SYNC_RE, Server, clock_error, ntp_time
from web_common import WEB_PORT, Web, routes, start_web

__all__ = ["fuzz"]
pytestmark = [pytest.mark.hardware, needs_network]

WARM_UP = 50  # cases before the heap is first read (fuzz_common.Memory)


def connect(ip: str, port: int) -> socket.socket:
    """A connection, retried while refused: the W5500 has no backlog."""
    end = time.time() + 3
    while True:
        try:
            s = socket.create_connection((ip, port), timeout=5)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            return s
        except ConnectionRefusedError:
            if time.time() > end:
                raise
            time.sleep(0.02)


def reset(s: socket.socket):
    """Close with a TCP reset rather than a FIN."""
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    s.close()


def send_in_pieces(s: socket.socket, data: bytes, rng: random.Random):
    """In one to four segments."""
    cuts = sorted(rng.randint(0, len(data)) for _ in range(rng.randrange(4)))
    for a, b in zip([0, *cuts], [*cuts, len(data)]):
        s.sendall(data[a:b])


# ------------------------------------------------------------------ SCPI on TCP


@pytest.fixture
def locked_net(scpi_board, uart) -> Net:
    """The test Application with an address, no SCPI session open, and the DIAGnostic
    commands locked, so that none of them can run."""
    s = scpi_board(env=TEST_RAM_ENV)
    net = Net(uart, s, wait_address(uart))
    net.free_session()
    return net


def tcp_scpi(ip: str) -> TcpScpi:
    end = time.time() + 3
    while True:
        try:
            return TcpScpi(ip)
        except ConnectionRefusedError:
            if time.time() > end:
                raise
            time.sleep(0.02)


def run_lines(f: Fuzz, ip: str, make, count: int):
    """`count` inputs to TCP 5025, each followed by a plain query. One connection takes
    several, then is closed, or reset, or left with a line unfinished."""
    memory = None
    s = tcp_scpi(ip)
    for i, rng in f.cases(count):
        data = make(rng)
        f.sent(data)
        try:
            send_in_pieces(s.sock, data, rng)
            resync(f, s, rng)
            if i == WARM_UP:
                memory = Memory.of(s)
            if rng.random() < 0.2:
                how = rng.randrange(3)
                if how == 0:
                    s.write("*IDN?;*ESE", end="")
                if how == 1:
                    s.reset()
                else:
                    s.close()
                s = tcp_scpi(ip)
                resync(f, s, rng)
        except OSError as e:
            f.check_uart()
            f.fail(f"the connection failed: {e!r}")
    if memory:
        memory.check(s)
    s.close()


@pytest.mark.test_app
@pytest.mark.scpi1
def test_tcp_random_bytes(locked_net, fuzz: Fuzz):
    """Sends 1,000 bursts of up to 800 random bytes to the SCPI port over TCP, closing
    or resetting the connection now and then: after each one a plain query still gets
    the right answer, and the board doesn't restart, log an error or lose memory."""
    run_lines(fuzz, locked_net.ip, random_bytes, 1000)


@pytest.mark.test_app
@pytest.mark.scpi1
def test_tcp_mangled_commands(locked_net, fuzz: Fuzz):
    """Sends 2,000 lines of real SCPI commands over TCP with random arguments, most then
    damaged, in segments cut anywhere: after each one a plain query still gets the right
    answer, and the board doesn't restart, log an error or lose memory.

    Commands that restart the board, erase a medium or make a sound are left out."""
    headers = core_headers()
    run_lines(fuzz, locked_net.ip, lambda rng: mangled_line(rng, headers), 2000)


@pytest.mark.test_app
@pytest.mark.scpi1
@pytest.mark.parametrize("kind", list(BAD_COMMANDS))
def test_tcp_bad_commands(locked_net, fuzz: Fuzz, kind):
    """Sends 100 real SCPI commands over TCP, each wrong in the way below: every one
    gives the error below and no reply, and no setting changes.

    | Case | What is wrong | Example | Error |
    |---|---|---|---|
    | missing | too few arguments, or none | *ESE | -109 |
    | too-many | 1 to 12 arguments more than it takes | *ESE 17,1 | -108 |
    | delimiter | the wrong separator | *ESE:17 | -113, -109, -104 or -224 |
    | negative | a negative number where none is possible | *ESE -5 | -222 |
    | letters | letters in a number, or instead of one | *ESE 1g7 | -104 |
    | range | a number too big, by 1 up to 2^62 | *ESE 256 | -222 |
    | step | a number between two steps | count 12 (its step is 5) | -224 |
    | quoting | quotes missing, not closed, or not wanted | *ESE "17" | -104 |
    | choice | a word that isn't one of the choices | mode FASTER | -224 or -104 |
    | colour | not # and six hex digits | "#E1X70C" | -224 |
    | address | not an IPv4 address | 10.1.256.3 | -104 |
    | text | text too long, or with a character not allowed | "Fu(zz" | -222 or -224 |
    | channel | a channel that isn't there | TEST:CHAN5:VAL? | -114 or -113 |
    | name | an unknown Service, parameter or Status Value | "counX" | -224 |
    | command | an unknown keyword | *ESEgg 17 | -113 |
    | too-long | a line of 256 to 20,000 characters | *ESE 1;*WAI;*WAI... | -363 |
    | query-only | setting what is only read, or the reverse | *IDN 1 | -113 or -224 |
    """
    s = tcp_scpi(locked_net.ip)
    s.write("*CLS")
    run_bad_commands(fuzz, s, kind)
    s.close()


# ------------------------------------------------------------------- web server

STATUSES = {200, 302, 304, 400, 401, 403, 404, 405, 409, 411, 413, 414, 415, 429}
STATUSES |= {431, 501, 503, 505}  # every one web_service.cc gives, but no 500
# Not sent: what restarts the board, erases, ends the test's login or makes a sound
KEEP_OUT = re.compile(
    rb"reboot|factory|format|defaults|logout|password|ERASE|beep|logLevel|critical",
    re.I,
)


def safe_request(data: bytes) -> bool:
    return not any(
        KEEP_OUT.search(d) for d in (data, urllib.parse.unquote_to_bytes(data))
    )


def request_bytes(
    ip: str, method: str, path: str, body: bytes | None, cookie: str, *more: str
) -> bytes:
    lines = [f"{method} {path} HTTP/1.1", f"Host: {ip}", f"Cookie: {cookie}", *more]
    if body is not None:
        lines += ["Content-Type: application/json", f"Content-Length: {len(body)}"]
    return "\r\n".join(lines).encode() + b"\r\n\r\n" + (body or b"")


QUERIES = (
    "/api/status?service=1",
    "/api/status?service=255",
    "/api/status?service=99999",
    "/api/status?service=X",
    "/api/files?volume=sd&path=/",
    "/api/files?volume=usb&path=/GTE",
    "/api/files?volume=sd&path=/%2e%2e/%2e%2e",
    "/api/files?volume=cd&path=/",
    "/api/file?volume=sd&path=/GTE",
    "/api/file?volume=sd&path=" + "%41" * 100,
    "/config",
    "/gte.js",
    "/",
    "/" + "a/" * 200,
    "/%00",
    "/%",
)
BODIES = (
    b'{"service":1,"id":"powerOnCount","value":5}',
    b'{"service":13,"id":"colour","value":"#E1970X"}',
    b'{"service":13,"id":"name","value":"\\u0041\\ud83d\\ude00\\"\\\\"}',
    b'{"service":1e99,"id":null,"value":[1,{"a":[]}]}',
    b'{"code":65536}',
    b'{"all":"true"}',
    b"[" * 200 + b"]" * 200,
    b'{"a":' * 60,
    b'{"value":"' + b"x" * 900 + b'"}',
    b"{}",
    b"",
)
HEADERS = (
    "Transfer-Encoding: chunked",
    "Content-Length: -1",
    "Content-Length: 99999999999999999999",
    "Content-Length: 5",
    "If-None-Match: *",
    "Expect: 100-continue",
    "Connection: keep-alive",
    "X-Long: " + "y" * 3000,
    "Cookie: gte=" + "0" * 200,
    " folded: line",
    "no colon",
    ": no name",
)


def web_request(rng: random.Random, ip: str, cookie: str) -> bytes:
    """A request for something there is, most of the time scrambled."""
    endpoints = [(m, p) for m, p, _ in routes() if not KEEP_OUT.search(p.encode())]

    def make() -> bytes:
        method, path = rng.choice(endpoints)
        if rng.random() < 0.4:
            method, path = "GET", rng.choice(QUERIES)
        if rng.random() < 0.1:
            method = rng.choice(("HEAD", "PUT", "DELETE", "OPTIONS", "get", "X" * 300))
        body = rng.choice(BODIES) if method == "POST" else None
        if body and rng.random() < 0.5:
            body = scramble(rng, body, (b'"', b"{", b"}", b"[", b"\\", b"\\u", b":"))
        more = rng.sample(HEADERS, rng.choice((0, 0, 0, 1, 2)))
        if rng.random() < 0.7:  # or the board answers 401 and looks no further
            more = [h for h in more if not h.startswith("Cookie")]
        data = request_bytes(ip, method, path, body, cookie, *more)
        if rng.random() < 0.6:
            pieces = (b"\r\n", b"\n", b"\r", b" ", b"%", b"%00", b":", b"?", b"\0")
            data = scramble(rng, data, pieces)
        return data

    while True:
        data = make()
        if safe_request(data):
            return data


def check_reply(f: Fuzz, s: socket.socket, sent: bytes):
    """Nothing at all (the request wasn't whole), or one whole, well-formed reply."""
    first = s.recv(1, socket.MSG_PEEK)
    if not first:
        return
    method = sent.split(b" ", 1)[0].decode("latin-1")
    reply = http.client.HTTPResponse(s, method=method)
    try:
        reply.begin()
        body = reply.read()
    except (http.client.HTTPException, ValueError) as e:
        f.fail(f"not a whole HTTP reply: {e!r}")
    if reply.status not in STATUSES:
        f.fail(f"HTTP status {reply.status}: {body[:200]!r}")
    if body and reply.headers["content-type"] == "application/json":
        try:
            json.loads(body)
        except ValueError as e:
            f.fail(f"a reply that isn't JSON ({e}): {body[:400]!r}")


@pytest.fixture
def web(scpi_board, uart) -> Web:
    """The test Application with the web password set, and logged in."""
    return start_web(scpi_board, uart)


@pytest.mark.test_app
@pytest.mark.web1
def test_web_mangled_requests(web, fuzz: Fuzz):
    """Sends 1,500 damaged HTTP requests to the web server while logged in (wrong
    lengths, headers, escapes and JSON, cut short or cut into pieces): each gets a
    complete, well-formed reply or, if it isn't a whole request, none; no reply is a
    500; and the board doesn't restart, log an error or lose memory.

    Requests that restart the board, erase a medium, log out or make a sound are left
    out."""
    web.usb.check_queue_at_end = False
    memory = None
    for i, rng in fuzz.cases(1500):
        data = web_request(rng, web.ip, web.http.cookie)
        fuzz.sent(data)
        try:
            with contextlib.closing(connect(web.ip, WEB_PORT)) as s:
                try:
                    send_in_pieces(s, data, rng)
                    s.shutdown(socket.SHUT_WR)
                except ConnectionError:
                    pass  # answered and closed before it was all sent
                try:
                    check_reply(fuzz, s, data)
                except ConnectionResetError:
                    pass
            if i % 10 == 0 and web.http.get("/api/summary").status != 200:
                fuzz.fail("GET /api/summary doesn't work any more")
        except OSError as e:
            fuzz.check_uart()
            fuzz.fail(f"the web server didn't answer: {e!r}")
        if i == WARM_UP:
            memory = Memory.of(web.usb)
    assert web.http.read("/api/summary")["loggedIn"]
    web.usb.write("*CLS")
    if memory:
        memory.check(web.usb)


def wrong_value(rng: random.Random, p: dict):
    """A JSON value the Config Parameter `p` (as GET /api/services describes it) can't
    have."""
    if rng.random() < 0.1:
        return rng.choice(([], {}, [1], {"a": 1}, None))
    kind = p["type"]
    if kind in ("integer", "float"):
        return rng.choice(
            (
                p["max"] + rng.choice((1, 1000, 2**31, 2**32)),
                p["min"] - rng.choice((1, 1000, 2**31, 2**32)),
                word(rng),
                "",
                True,
                "1 2",
                1e300,
                "#FF",
                str(int(p["min"])) + rng.choice("gXz,;"),
            )
        )
    if kind == "boolean":
        return rng.choice((2, -1, 0.5, "YES", "maybe", "", word(rng)))
    if kind == "enum":
        return rng.choice((0, 1, -1, True, "", word(rng), p["options"][0] + "X"))
    if kind == "text":
        extra = rng.choice(("<b>", '"', "\\", "\n", "é", "\U0001f600", "'", "\t"))
        long = "x" * (p["maxLength"] + rng.choice((1, 2, 100, 400)))
        return rng.choice((long, "a" + extra + "b", extra))
    if kind == "colour":
        digits = "".join(rng.choices("0123456789ABCDEF", k=6))
        at = rng.randrange(6)
        return rng.choice(
            (
                f"#{digits[:at]}X{digits[at + 1:]}",
                f"#{digits[:at]}",
                f"#{digits}0",
                digits,
                int(digits, 16),
                "red",
            )
        )
    octets = [str(rng.randrange(256)) for _ in range(4)]
    octets[rng.randrange(4)] = rng.choice(("256", "-1", "X", "", "1.1", "1e1"))
    return rng.choice((".".join(octets), "10.0.0", "::1", 5, "localhost"))


def settings(web: Web) -> dict[tuple[int, str], dict]:
    """Every Config Parameter there is, by Service id and its own."""
    return {
        (s["service"], p["id"]): p
        for s in web.http.read("/api/services")["services"]
        for p in s["config"]
    }


@pytest.mark.test_app
@pytest.mark.web1
def test_web_bad_settings(web, fuzz: Fuzz):
    """Posts 600 wrong values to the web server for every Config Parameter of every
    Service (numbers out of range, letters for numbers, "X" in a colour, text too long,
    lists, nothing at all), and unknown Services and parameters: each is refused with
    400 or 404 (413 for an id of 500 characters, too long a request) and a reason,
    and no setting changes."""
    web.usb.check_queue_at_end = False
    before = settings(web)
    types = {p["type"] for p in before.values()}
    assert types >= {"integer", "float", "boolean", "text", "enum", "colour"}, types
    wrong: list[str] = []
    keys = list(before)
    for i, rng in fuzz.cases(600):
        key = keys[i % len(keys)]
        service, name = key
        body = {"service": service, "id": name, "value": wrong_value(rng, before[key])}
        want = {400}
        spoil = rng.random()
        if spoil < 0.05:
            del body[rng.choice(("service", "id", "value"))]
        elif spoil < 0.1:
            body["service"] = rng.choice((0, 200, 255, 256, -1, 2**32 + service, "X"))
            want = {400, 404}
        elif spoil < 0.15:
            body["id"] = rng.choice((word(rng), "", name + "X", name[:-1], "x" * 500))
            want = {413} if len(body["id"]) == 500 else {400, 404}
        fuzz.sent(json.dumps(body))
        r = web.http.post("/api/config", body)
        if r.status not in want or not r.error:
            wrong.append(f"{json.dumps(body)[:200]}: {r.status} {r.body[:200]!r}")
    after = settings(web)
    wrong += [
        f"{k}: was {before[k]}, is {after[k]}" for k in keys if before[k] != after[k]
    ]
    if wrong:
        fuzz.fail(
            f"{len(wrong)} not refused as they should be:\n" + "\n".join(wrong[:20])
        )


# ------------------------------------------------------------- rude connections


@pytest.mark.test_app
@pytest.mark.web1
def test_rude_connections(locked_net, fuzz: Fuzz):
    """Opens 500 TCP connections to the web and SCPI ports and treats them badly (sends
    nothing, half a request, or asks and leaves without reading; resets them, or leaves
    up to eight open at once): both ports still answer every 25 connections, and the
    board doesn't restart or log an error."""
    ip = locked_net.ip
    left: list[socket.socket] = []
    asks = {
        WEB_PORT: f"GET /lib/uplot.js HTTP/1.1\r\nHost: {ip}\r\n\r\n".encode(),
        SCPI_PORT: b"*IDN?;:SYST:GTE:CAT?\n" * 20,
    }
    for i, rng in fuzz.cases(500):
        port = rng.choice(list(asks))
        ask = asks[port]
        data = rng.choice((b"", ask[: rng.randrange(len(ask))], ask, ask * 3))
        how = rng.choice(("close", "reset", "half-close", "leave", "read a little"))
        fuzz.sent(f"port {port}: {len(data)} bytes, {how}")
        try:
            s = socket.create_connection((ip, port), timeout=1)
        except (ConnectionRefusedError, TimeoutError):
            s = None  # every socket is taken: allowed until the next check
        if s:
            with contextlib.suppress(ConnectionError):
                s.sendall(data)
                if how == "half-close":
                    s.shutdown(socket.SHUT_WR)
                elif how == "read a little" and data == ask:
                    with contextlib.suppress(TimeoutError):
                        s.recv(10)
            if how in ("close", "read a little"):
                s.close()
            elif how == "reset":
                reset(s)
            else:
                left.append(s)
        while len(left) > 8:
            left.pop(0).close()
        if i % 25 == 0:
            for old in left:
                old.close()
            left.clear()
            still_there(fuzz, ip)
    for old in left:
        old.close()
    still_there(fuzz, ip)


def still_there(f: Fuzz, ip: str, usb: Scpi | None = None, timeout: float = 15):
    """Both ports answer within `timeout` of every other connection having closed:
    SCPI over `usb` instead if it holds the session."""
    end = time.time() + timeout
    why = ""
    while time.time() < end:
        try:
            with contextlib.closing(connect(ip, WEB_PORT)) as s:
                s.sendall(f"GET /api/summary HTTP/1.1\r\nHost: {ip}\r\n\r\n".encode())
                if not s.recv(64).startswith(b"HTTP/1.1 200"):
                    raise OSError("no 200 from the web server")
            if usb is not None:
                if usb.query("*OPC?") == "1":
                    return
                continue
            c = tcp_scpi(ip)
            try:
                if c.query("*OPC?") == "1":
                    return
            finally:
                c.close()
        except (OSError, ScpiError) as e:
            why = repr(e)
            time.sleep(0.1)
    f.check_uart()
    f.fail(f"the ports don't answer {timeout} s after the last connection: {why}")


# ------------------------------------------------------------------- datagrams


@pytest.fixture
def net(scpi_board, uart) -> Net:
    """The test Application with an address, NTP off and DIAG unlocked."""
    return start_net(scpi_board, uart)


@pytest.mark.network1
def test_stray_datagrams(net, fuzz: Fuzz):
    """Sends 2,000 random UDP datagrams of 0 to 1,472 bytes to the board, half of them
    to its DHCP port (68): it keeps its address, answers pings and SCPI, and then renews
    its DHCP lease as usual."""
    net.usb.check_queue_at_end = False
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for i, rng in fuzz.cases(2000):
            size = rng.choice(
                (0, 1, 7, 8, 240, 511, 512, 513, 1472, rng.randrange(1473))
            )
            data = rng.randbytes(size)
            if size > 240 and rng.random() < 0.5:  # something like a DHCP reply
                data = (
                    b"\x02\x01\x06\x00" + data[4:236] + b"\x63\x82\x53\x63" + data[240:]
                )
            port = rng.choice(
                (68, 68, 68, 67, 53, 123, SCPI_PORT, rng.randrange(1, 65536))
            )
            fuzz.sent(f"port {port}: {data.hex()}")
            with contextlib.suppress(ConnectionRefusedError):
                s.sendto(data, (net.ip, port))
            if i % 10 == 0:
                resync(fuzz, net.usb, rng)
    assert net.status("ipAddress") == net.ip
    net.usb.ok("DIAG:NETW:REN")
    net.uart.wait_for(r"\[NETWORK\].*Lease renewed", 10)


# ------------------------------------------------------------------------- NTP

NTP_BURST = 6  # replies to each request: what the W5500's 2 KiB buffer has room for
NTP_TIMES = (0, 1, 0x7FFFFFFF, 0x80000000, 0x83AA7E7F, 0x83AA7E80, 0xFFFFFFFF)


def ntp_reply(rng: random.Random, right: bytes) -> bytes:
    """A reply that is wrong somewhere: the time, a field, its size, or anywhere."""
    data = bytearray(right)
    what = rng.randrange(5)
    if what == 0:  # extreme times
        for at in (32, 40):
            seconds = rng.choice((*NTP_TIMES, rng.randrange(2**32)))
            data[at : at + 8] = struct.pack(  # noqa: E203
                ">II", seconds, rng.choice((0, 2**32 - 1, rng.randrange(2**32)))
            )
    elif what == 1:  # leap, version, mode; stratum
        data[0], data[1] = rng.randrange(256), rng.randrange(256)
    elif what == 2:
        data = data[: rng.randrange(48)]
    elif what == 3:  # longer than any reply, up to more than the board reads of it
        data += rng.randbytes(rng.choice((1, 20, 250)))
    else:
        data = bytearray(scramble(rng, right))
    return bytes(data)


@pytest.mark.test_app
@pytest.mark.network1
def test_ntp_replies(net, fuzz: Fuzz):
    """Answers the board's NTP requests with 600 wrong replies (extreme times, random
    fields, too short, too long): its clock still reads as a date from 1970 on after
    each few, SCPI and the network go on working, and then a right reply sets the
    clock."""
    net.usb.check_queue_at_end = False
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind((host().ip, 0))
        s.settimeout(5)
        net.set("ntpServer", f'"{host().ip}:{s.getsockname()[1]}"')
        request, board = b"", None
        for i, rng in fuzz.cases(600):
            if not board or i % NTP_BURST == 0:
                time.sleep(0.2)  # OFF then ON in one Tick would be no change
                net.usb.write('SYST:GTE:PAR "NETWORK","useNtp",ON')
                try:
                    request, board = s.recvfrom(512)
                except TimeoutError:
                    fuzz.check_uart()
                    fuzz.fail("the board didn't ask for the time")
            now = ntp_time(time.time())
            right = bytes([0x24, 2, 6, 0xEC]) + bytes(8) + b"TEST"
            right += now + request[40:48] + now + now
            data = ntp_reply(rng, right)
            fuzz.sent(data.hex())
            s.sendto(data, board)
            if i % NTP_BURST == NTP_BURST - 1:
                time.sleep(0.05)
                net.usb.write("*CLS")  # perhaps Warning 203
                net.usb.write('SYST:GTE:PAR "NETWORK","useNtp",OFF')
                resync(fuzz, net.usb, rng)
                last = net.status("lastNtpSync")
                if not re.fullmatch(
                    r"Never|(19[7-9]\d|2\d{3})-\d\d-\d\dT[\d:.]+[+-]\d\d:\d\d", last
                ):
                    fuzz.fail(f"lastNtpSync reads {last!r}")
    server = Server()
    try:
        net.usb.write("*CLS")
        net.uart.clear()
        net.set("ntpServer", f'"{server.name}"')
        net.set("useNtp", "ON")
        net.uart.wait_for(SYNC_RE, 5)
        assert abs(clock_error(net)) < 0.1
    finally:
        server.close()


# ------------------------------------------------------------------------ MQTT


def broker_bytes(rng: random.Random) -> bytes:
    """What no right broker would send the board: one to five packets."""
    out = b""
    for _ in range(rng.randint(1, 5)):
        what = rng.randrange(6)
        if what == 0:
            out += rng.randbytes(rng.choice((1, 2, 5, 64, 600, 3000)))
        elif what == 1:  # any type, with a body
            kind, flags = rng.randrange(16), rng.randrange(16)
            out += packet(
                kind, flags, rng.randbytes(rng.choice((0, 1, 2, 127, 128, 900)))
            )
        elif what == 2:  # a length of more bytes than it may have, or than follow
            out += bytes([rng.randrange(256)]) + rng.choice(
                (b"\xff\xff\xff\xff\xff", b"\xff\xff\xff\x7f", b"\x80\x00", b"\xc8\x01")
            )
        elif what == 3:
            out += packet(CONNACK, 0, rng.randbytes(rng.randrange(5)))
        elif what == 4:
            out += packet(PUBLISH, rng.randrange(16), b"\xff\xff" + rng.randbytes(20))
        else:
            out += packet(PINGRESP, 0, b"") * rng.randint(1, 50)
    return out


@pytest.mark.test_app
@pytest.mark.home_assistant1
def test_mqtt_broker_replies(net, fuzz: Fuzz):
    """Points the Home Assistant export at a broker that sends 200 streams of wrong or
    random MQTT packets, some in place of accepting the connection, and drops it each
    time: the board connects again every time, and then to a right broker, where it goes
    online."""
    net.usb.check_queue_at_end = False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((host().ip, 0))
        listener.listen(4)
        listener.settimeout(20)  # it waits 5 s after a refusal
        port = listener.getsockname()[1]
        enable_export(net.usb, port)
        for i, rng in fuzz.cases(200):
            data = broker_bytes(rng)
            accept = rng.random() < 0.95  # a refusal costs its 5 s
            fuzz.sent(f"{'CONNACK, then ' if accept else ''}{data.hex()}")
            try:
                s, _ = listener.accept()
            except TimeoutError:
                fuzz.check_uart()
                fuzz.fail("the board didn't connect to the broker again")
            with contextlib.closing(s), contextlib.suppress(
                ConnectionError, TimeoutError
            ):
                s.settimeout(5)
                read_packet(s)
                if accept:
                    s.sendall(packet(CONNACK, 0, b"\0\0"))
                send_in_pieces(s, data, rng)
                s.settimeout(0.1)
                while rng.random() < 0.8 and s.recv(4096):
                    pass
            if i % 10 == 0:
                resync(fuzz, net.usb, rng)
    broker = Broker(host().ip, port)
    try:
        broker.wait_connected(20)
        topic = "gte_" + net.mac.replace(":", "").lower() + "/availability"
        broker.wait_message(topic, 30, payload=b"online")
        net.usb.write("*CLS")  # the Warnings of the brokers above
        net.usb.set_parameter("HOME_ASSISTANT", "enabled", "OFF")
    finally:
        broker.close()
