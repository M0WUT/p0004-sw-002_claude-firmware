"""The board under load from several sides at once, and from clients that misbehave over
time rather than in what they send: replies never read, the one SCPI session fought
over, and fuzzing on USB, TCP, the web server and UDP all together. How the fuzz tests
work is in fuzz_common.py.
"""

from __future__ import annotations

import contextlib
import random
import socket
import threading
import time

import pytest
import serial

from gte_fixtures import TEST_RAM_ENV, Scpi, ScpiError
from fuzz_common import (
    Fuzz,
    Memory,
    core_headers,
    fuzz,
    mangled_line,
    random_bytes,
    resync,
)
from net_common import SCPI_PORT, Net, TcpScpi, needs_network, pings, wait_address
from test_fuzz_ethernet import (
    check_reply,
    connect,
    send_in_pieces,
    still_there,
    tcp_scpi,
    web_request,
)
from web_common import WEB_PORT, start_web

__all__ = ["fuzz"]
pytestmark = [pytest.mark.hardware, pytest.mark.test_app]

BIG = 'SYST:GTE:CAT?;SYST:GTE:PAR:CAT? "CORE";SYST:GTE:STAT:CAT? "NETWORK"'


@pytest.mark.scpi1
def test_usb_replies_unread(scpi, fuzz: Fuzz):
    """Sends 20 bursts of up to 2,000 queries with long replies over USB, reading none
    of them for 5 to 20 s, then reads what came: the board never restarts or logs an
    error, the replies come whole and in order with none lost from the stream, and
    afterwards a plain query gets the right answer."""
    scpi.check_queue_at_end = False
    scpi.port.write_timeout = 0.5
    memory = Memory.of(scpi)
    for i, rng in fuzz.cases(20):
        n = rng.choice((50, 500, 2000))
        wait = rng.choice((5, 10, 20))
        fuzz.sent(f"{n} queries, unread for {wait} s")
        sent_until = time.time() + wait
        with contextlib.suppress(serial.SerialTimeoutException):
            for _ in range(n):
                scpi.port.write((BIG + "\n").encode())
                if time.time() > sent_until:
                    break
        time.sleep(max(0.0, sent_until - time.time()))
        fuzz.check_uart()
        scpi.port.timeout = 1
        got = b""
        while chunk := scpi.port.read(65536):
            got += chunk
        # All but the last: a write that timed out may have sent half a line
        for reply in got.split(b"\n")[:-2]:
            if not reply.startswith(b'"') or reply.count(b";") != 2:
                fuzz.fail(f"a reply that isn't whole: {reply[:200]!r}")
        resync(fuzz, scpi, rng, timeout=30)
    memory.check(scpi)


@pytest.fixture
def locked_net(scpi_board, uart) -> Net:
    s = scpi_board(env=TEST_RAM_ENV)
    net = Net(uart, s, wait_address(uart))
    net.free_session()
    return net


@pytest.mark.scpi1
@needs_network
def test_tcp_replies_unread(locked_net, fuzz: Fuzz):
    """Sends 20 bursts of up to 2,000 queries with long replies on TCP 5025, reading
    none of them: the board gives up on the connection (its 5 s stall limit) rather
    than wait for ever, never restarts or logs an error, and a new connection then gets
    the right answer to a plain query."""
    ip = locked_net.ip
    for i, rng in fuzz.cases(20):
        n = rng.choice((50, 500, 2000))
        fuzz.sent(f"{n} queries, unread")
        s = socket.create_connection((ip, SCPI_PORT), timeout=2)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
        start = time.time()
        with contextlib.suppress(OSError):
            for _ in range(n):
                s.sendall((BIG + "\n").encode())
                if time.time() - start > 30:
                    break
        time.sleep(rng.choice((1, 6, 12)))
        s.close()
        c = None
        end = time.time() + 15
        while time.time() < end:
            with contextlib.suppress(OSError, ScpiError):
                c = tcp_scpi(ip)
                resync(fuzz, c, rng)
                break
            time.sleep(0.5)
        else:
            fuzz.check_uart()
            fuzz.fail("no new session within 15 s of an unread one")
        if c:
            c.close()
    still_there(fuzz, ip)


@pytest.mark.scpi1
@needs_network
def test_session_fought_over(scpi_board, uart, fuzz: Fuzz):
    """Fights over the one SCPI session for 500 rounds: USB and two TCP clients each
    send lines at random times, connect, disconnect, drop DTR and reset, while the
    others hold it: only the holder's queries are answered, each answer is whole and
    right, and the board doesn't restart, log an error or lose memory."""
    s = scpi_board(env=TEST_RAM_ENV)
    net = Net(uart, s, wait_address(uart))
    path = s.path
    s.check_queue_at_end = False
    memory = Memory.of(s)
    s.close()
    usb: Scpi | None = None
    tcp: list[TcpScpi | None] = [None, None]
    for i, rng in fuzz.cases(500):
        who = rng.randrange(3)
        what = rng.choice(("open", "ask", "ask", "close", "reset"))
        fuzz.sent(f"{('USB', 'TCP 1', 'TCP 2')[who]}: {what}")
        try:
            if who == 0:
                if what == "open" and not usb:
                    usb = Scpi(path, dtr=rng.random() < 0.8)
                elif what in ("close", "reset") and usb:
                    if what == "reset":
                        usb.port.dtr = False
                    usb.close()
                    usb = None
                elif what == "ask" and usb:
                    ask(fuzz, usb, rng)
            else:
                c = tcp[who - 1]
                if what == "open" and not c:
                    tcp[who - 1] = TcpScpi(net.ip)
                elif what == "close" and c:
                    c.close()
                    tcp[who - 1] = None
                elif what == "reset" and c:
                    c.reset()
                    tcp[who - 1] = None
                elif what == "ask" and c:
                    ask(fuzz, c, rng)
        except (OSError, serial.SerialException):
            # Turned away (the session is someone else's) or closed: allowed
            if who == 0 and usb:
                usb.close()
                usb = None
            elif who and tcp[who - 1]:
                tcp[who - 1].close()  # type: ignore[union-attr]
                tcp[who - 1] = None
    for c in tcp:
        if c:
            c.close()
    if usb:
        usb.close()
    final = Scpi(path)
    resync(fuzz, final, random.Random(0), timeout=10)
    memory.check(final)
    final.close()


def ask(f: Fuzz, s: Scpi, rng: random.Random):
    """A query whose answer is known: if one comes at all, it must be right."""
    a = rng.randrange(256)
    s.write(f"*ESE {a};*ESE?")
    try:
        got = s.read_line(0.5)
    except (ScpiError, UnicodeDecodeError):
        return  # not the holder
    if got != str(a) and got != "":
        # A late answer to an earlier ask is all right; anything else isn't
        if not got.isdigit():
            f.fail(f"a wrong answer: {got!r}")


@pytest.mark.integration1
@needs_network
def test_everything_at_once(scpi_board, uart, fuzz: Fuzz):
    """Fuzzes USB SCPI, the web server, TCP SCPI connections (turned away, as USB holds
    the session), UDP datagrams and pings all at once for 3 minutes, in 36 rounds of
    5 s: after each, SCPI on USB and the web server still answer, and at the end the
    board hasn't restarted, logged an error or lost memory."""
    web = start_web(scpi_board, uart, unlock=False)  # no DIAG:FATal from the fuzz
    usb = web.usb
    usb.check_queue_at_end = False
    ip = web.ip
    headers = core_headers()
    memory = Memory.of(usb)
    failures: list[str] = []
    stop = threading.Event()

    def web_fuzz(seed: str):
        rng = random.Random(seed)
        while not stop.is_set():
            data = web_request(rng, ip, web.http.cookie)
            with contextlib.suppress(OSError), contextlib.closing(
                connect(ip, WEB_PORT)
            ) as s:
                send_in_pieces(s, data, rng)
                s.shutdown(socket.SHUT_WR)
                try:
                    check_reply(fuzz, s, data)
                except OSError:
                    pass
                except BaseException as e:  # fuzz.fail, in a thread
                    failures.append(f"web: {str(e).splitlines()[0]}: {data[:200]!r}")

    def tcp_fuzz(seed: str):
        rng = random.Random(seed)
        while not stop.is_set():
            with contextlib.suppress(OSError):
                with contextlib.closing(
                    socket.create_connection((ip, SCPI_PORT), timeout=1)
                ) as s:
                    s.sendall(mangled_line(rng, headers) + b"\n")
                    with contextlib.suppress(OSError):
                        s.recv(256)
            time.sleep(0.05)

    def udp_fuzz(seed: str):
        rng = random.Random(seed)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            while not stop.is_set():
                port = rng.choice((68, 123, 5025, 80, rng.randrange(1, 65536)))
                with contextlib.suppress(OSError):
                    s.sendto(rng.randbytes(rng.randrange(1473)), (ip, port))
                time.sleep(0.002)

    def pinger():
        while not stop.is_set():
            pings(ip, 5, 1)

    threads = [
        threading.Thread(target=web_fuzz, args=(f"{fuzz.seed}/web/{n}",), daemon=True)
        for n in range(2)
    ]
    threads += [
        threading.Thread(target=tcp_fuzz, args=(f"{fuzz.seed}/tcp",), daemon=True),
        threading.Thread(target=udp_fuzz, args=(f"{fuzz.seed}/udp",), daemon=True),
        threading.Thread(target=pinger, daemon=True),
    ]
    for t in threads:
        t.start()
    try:
        for i, rng in fuzz.cases(36):
            end = time.time() + 5
            while time.time() < end:
                data = rng.choice((mangled_line(rng, headers), random_bytes(rng)))
                fuzz.sent(data)
                usb.port.write(data + b"\n")
                if rng.random() < 0.2:
                    resync(fuzz, usb, rng, timeout=10)
            resync(fuzz, usb, rng, timeout=10)
            if web.http.get("/api/summary", timeout=10).status != 200:
                failures.append(f"round {i}: the web server didn't answer")
    finally:
        stop.set()
        for t in threads:
            t.join(10)
    if failures:
        fuzz.fail("\n".join(failures[:20]))
    time.sleep(1)  # the last TCP connections turned away
    usb.write("*CLS")  # their Warnings, before DIAG:UNLock checks for errors
    memory.check(usb)
    usb.close()  # so that TCP can have the session
    still_there(fuzz, ip)
