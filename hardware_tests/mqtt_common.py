"""An MQTT 3.1.1 broker inside the test (issue #53), on the rig's bench network.

It keeps a record of everything a client does: each CONNECT (client id, keep-alive,
credentials, Last Will) and each PUBLISH (topic, payload, retain flag, when), plus
PINGREQs and DISCONNECTs. It can refuse a CONNECT with a return code, drop the
connection, or stop listening. One client at a time is enough for the GTE.

Retained messages are kept as a broker keeps them, and a client that goes without a
DISCONNECT has its Last Will published (and retained, if it asked).
"""

from __future__ import annotations

import socket
import struct
import threading
import time
from dataclasses import dataclass, field

import pytest

# CONNACK return codes
ACCEPTED = 0
BAD_CREDENTIALS = 4
NOT_AUTHORISED = 5

CONNECT, CONNACK, PUBLISH, PUBACK = 1, 2, 3, 4
SUBSCRIBE, SUBACK, PINGREQ, PINGRESP, DISCONNECT = 8, 9, 12, 13, 14


@dataclass
class Connect:
    """One CONNECT the broker received."""

    at: float
    client_id: str
    keep_alive: int
    clean_session: bool
    username: str | None
    password: bytes | None
    will_topic: str | None
    will_payload: bytes | None
    will_retain: bool
    will_qos: int


@dataclass
class Message:
    """One PUBLISH: from the client, or its Last Will (`will` True)."""

    at: float
    topic: str
    payload: bytes
    retain: bool
    qos: int
    connection: int  # which connection (counted from 1) sent it
    will: bool = False

    @property
    def text(self) -> str:
        return self.payload.decode()


@dataclass
class Session:
    """One accepted TCP connection."""

    number: int
    sock: socket.socket
    connect: Connect | None = None
    accepted: bool = False
    disconnected: bool = False  # sent DISCONNECT
    closed_at: float | None = None
    pings: list[float] = field(default_factory=list)


class ProtocolError(Exception):
    pass


def read_exact(sock: socket.socket, n: int) -> bytes:
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("closed")
        data += chunk
    return data


def read_packet(sock: socket.socket) -> tuple[int, int, bytes]:
    """(type, flags, body) of the next control packet."""
    first = read_exact(sock, 1)[0]
    length, shift = 0, 0
    for _ in range(4):
        b = read_exact(sock, 1)[0]
        length |= (b & 0x7F) << shift
        shift += 7
        if not b & 0x80:
            break
    else:
        raise ProtocolError("remaining length longer than 4 bytes")
    return first >> 4, first & 0x0F, read_exact(sock, length)


def packet(kind: int, flags: int, body: bytes) -> bytes:
    n = len(body)
    length = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        length.append(b | (0x80 if n else 0))
        if not n:
            break
    return bytes([kind << 4 | flags]) + bytes(length) + body


class Reader:
    """Fields of a packet body, in order."""

    def __init__(self, body: bytes):
        self.body, self.at = body, 0

    def u8(self) -> int:
        self.at += 1
        return self.body[self.at - 1]

    def u16(self) -> int:
        self.at += 2
        return struct.unpack(">H", self.body[self.at - 2 : self.at])[0]  # noqa: E203

    def data(self) -> bytes:
        n = self.u16()
        self.at += n
        if self.at > len(self.body):
            raise ProtocolError("field runs past the packet")
        return self.body[self.at - n : self.at]  # noqa: E203

    def text(self) -> str:
        return self.data().decode()

    def rest(self) -> bytes:
        return self.body[self.at :]  # noqa: E203


def parse_connect(body: bytes) -> Connect:
    r = Reader(body)
    if r.text() != "MQTT" or r.u8() != 4:
        raise ProtocolError("not MQTT 3.1.1")
    flags = r.u8()
    keep_alive = r.u16()
    client_id = r.text()
    will_topic = will_payload = None
    if flags & 0x04:
        will_topic, will_payload = r.text(), r.data()
    username = r.text() if flags & 0x80 else None
    password = r.data() if flags & 0x40 else None
    return Connect(
        time.time(),
        client_id,
        keep_alive,
        bool(flags & 0x02),
        username,
        password,
        will_topic,
        will_payload,
        bool(flags & 0x20),
        (flags >> 3) & 3,
    )


class Broker:
    """Listens on `ip` (a free port) until close()."""

    def __init__(self, ip: str, port: int = 0):
        self.ip = ip
        self.lock = threading.Condition()
        self.sessions: list[Session] = []
        self.messages: list[Message] = []
        self.retained: dict[str, bytes] = {}
        self.connack_code = ACCEPTED  # answer to the next CONNECTs
        self.raw = bytearray()  # every byte any client sent
        self.listener: socket.socket | None = None
        self.listen(port)

    # ------------------------------------------------------------ listening

    def listen(self, port: int = 0):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((self.ip, port))
        s.listen(4)
        self.port = s.getsockname()[1]
        self.listener = s
        threading.Thread(target=self._accept, args=(s,), daemon=True).start()

    def stop_listening(self):
        """New connections are refused (TCP RST); open ones are kept."""
        if self.listener:
            # shutdown() wakes the accept() thread; close() alone would leave the
            # port listening until it returned.
            try:
                self.listener.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.listener.close()
            self.listener = None

    def _accept(self, listener: socket.socket):
        while True:
            try:
                sock, _ = listener.accept()
            except OSError:
                return
            with self.lock:
                session = Session(len(self.sessions) + 1, sock)
                self.sessions.append(session)
            threading.Thread(target=self._serve, args=(session,), daemon=True).start()

    # ------------------------------------------------------------ a client

    def _serve(self, session: Session):
        sock = session.sock
        try:
            while True:
                kind, flags, body = read_packet(sock)
                with self.lock:
                    self.raw += body
                if not session.connect and kind != CONNECT:
                    raise ProtocolError(f"packet {kind} before CONNECT")
                if kind == CONNECT:
                    self._on_connect(session, body)
                    if not session.accepted:
                        break
                elif kind == PUBLISH:
                    self._on_publish(session, flags, body)
                elif kind == PINGREQ:
                    with self.lock:
                        session.pings.append(time.time())
                    sock.sendall(packet(PINGRESP, 0, b""))
                elif kind == SUBSCRIBE:
                    r = Reader(body)
                    ident = r.u16()
                    topics = 0
                    while r.at < len(body):
                        r.text()
                        r.u8()
                        topics += 1
                    sock.sendall(
                        packet(SUBACK, 0, struct.pack(">H", ident) + bytes(topics))
                    )
                elif kind == DISCONNECT:
                    with self.lock:
                        session.disconnected = True
                    break
        except (OSError, ConnectionError, ProtocolError, IndexError, struct.error):
            pass
        finally:
            self._closed(session)

    def _on_connect(self, session: Session, body: bytes):
        c = parse_connect(body)
        with self.lock:
            session.connect = c
            code = self.connack_code
            session.accepted = code == ACCEPTED
            self.lock.notify_all()
        session.sock.sendall(packet(CONNACK, 0, bytes([0, code])))

    def _on_publish(self, session: Session, flags: int, body: bytes):
        qos = (flags >> 1) & 3
        r = Reader(body)
        topic = r.text()
        if qos:
            ident = r.u16()
            session.sock.sendall(packet(PUBACK, 0, struct.pack(">H", ident)))
        self._store(
            Message(time.time(), topic, r.rest(), bool(flags & 1), qos, session.number)
        )

    def _store(self, m: Message):
        with self.lock:
            self.messages.append(m)
            if m.retain:
                if m.payload:
                    self.retained[m.topic] = m.payload
                else:
                    self.retained.pop(m.topic, None)
            self.lock.notify_all()

    def _closed(self, session: Session):
        try:
            session.sock.close()
        except OSError:
            pass
        with self.lock:
            if session.closed_at is not None:
                return
            session.closed_at = time.time()
            c = session.connect
            will = session.accepted and not session.disconnected and c and c.will_topic
            self.lock.notify_all()
        if will and c and c.will_topic is not None and c.will_payload is not None:
            self._store(
                Message(
                    time.time(),
                    c.will_topic,
                    c.will_payload,
                    c.will_retain,
                    c.will_qos,
                    session.number,
                    will=True,
                )
            )

    # ------------------------------------------------------------ for tests

    def drop(self):
        """Close every open connection at once, as a broker restart does."""
        with self.lock:
            open_ = [s for s in self.sessions if s.closed_at is None]
        for s in open_:
            try:
                s.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def wait(self, what: str, condition, timeout: float):
        """Wait (with the lock) until condition() is true; returns its value."""
        end = time.time() + timeout
        with self.lock:
            while True:
                result = condition()
                if result:
                    return result
                left = end - time.time()
                if left <= 0:
                    pytest.fail(f"broker: {what} not within {timeout} s")
                self.lock.wait(min(left, 0.2))

    def accepted_sessions(self) -> list[Session]:
        with self.lock:
            return [s for s in self.sessions if s.accepted]

    def wait_connected(self, timeout: float = 15, after: int = 0) -> Session:
        """The first accepted connection numbered above `after`."""
        return self.wait(
            "a connection",
            lambda: next(
                (s for s in self.sessions if s.accepted and s.number > after), None
            ),
            timeout,
        )

    def wait_message(
        self,
        topic: str,
        timeout: float = 10,
        since: float = 0,
        payload: bytes | None = None,
    ) -> Message:
        def found():
            for m in self.messages:
                if m.topic == topic and m.at >= since:
                    if payload is None or m.payload == payload:
                        return m
            return None

        return self.wait(f"a message on {topic}", found, timeout)

    def published(
        self, topic: str | None = None, since: float = 0, until: float | None = None
    ) -> list[Message]:
        with self.lock:
            return [
                m
                for m in self.messages
                if (topic is None or m.topic == topic)
                and m.at >= since
                and (until is None or m.at <= until)
            ]

    def open_sessions(self) -> list[Session]:
        with self.lock:
            return [s for s in self.sessions if s.closed_at is None]

    def close(self):
        self.stop_listening()
        with self.lock:
            sessions = list(self.sessions)
        for s in sessions:
            try:
                s.sock.close()
            except OSError:
                pass
