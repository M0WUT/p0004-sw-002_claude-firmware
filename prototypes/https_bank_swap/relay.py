"""PROTOTYPE (issue #93): lets the isolated bench link reach GitHub's two hosts, and
nothing else. A TCP relay that reads the server name from the TLS hello, and passes the
bytes on untouched, so the GTE's TLS session is with GitHub itself.

    python relay.py <bench address> <port> [round trip, ms]

With a round trip, at most 2 KB (the W5500's receive window) is sent to the GTE per
round trip, as it would be if the GTE were that far from GitHub itself."""

import fcntl
import socket
import struct
import sys
import termios
import threading
import time

ALLOWED = {"github.com", "release-assets.githubusercontent.com"}
WINDOW = 2048


def server_name(hello: bytes) -> str:
    """The name in a ClientHello record's server_name extension, or ""."""
    at = 5 + 4 + 2 + 32
    at += 1 + hello[at]  # session id
    at += 2 + struct.unpack_from(">H", hello, at)[0]  # cipher suites
    at += 1 + hello[at]  # compression
    end = at + 2 + struct.unpack_from(">H", hello, at)[0]
    at += 2
    while at + 4 <= end:
        kind, size = struct.unpack_from(">HH", hello, at)
        if kind == 0:
            n = struct.unpack_from(">H", hello, at + 7)[0]
            return hello[at + 9 : at + 9 + n].decode("ascii", "replace")  # noqa: E203
        at += 4 + size
    return ""


def unacknowledged(s: socket.socket) -> int:
    buf = fcntl.ioctl(s.fileno(), termios.TIOCOUTQ, b"\0" * 4)
    return struct.unpack("i", buf)[0]


def pump(source, sink, round_trip=0.0):
    try:
        while data := source.recv(WINDOW if round_trip else 65536):
            sink.sendall(data)
            if round_trip:
                while unacknowledged(sink):
                    time.sleep(0.0005)
                time.sleep(round_trip)
    except OSError:
        pass
    finally:
        try:
            sink.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def client(gte: socket.socket, round_trip: float):
    with gte:
        gte.settimeout(20)
        hello = b""
        while len(hello) < 5 or len(hello) < 5 + struct.unpack_from(">H", hello, 3)[0]:
            more = gte.recv(4096)
            if not more or (hello + more)[0] != 22:
                return
            hello += more
        name = server_name(hello)
        if name not in ALLOWED:
            print("refused", repr(name), flush=True)
            return
        t = time.time()
        with socket.create_connection((name, 443), timeout=20) as far:
            print(f"{name}: {(time.time() - t) * 1000:.0f} ms to connect", flush=True)
            far.sendall(hello)
            threading.Thread(target=pump, args=(gte, far), daemon=True).start()
            pump(far, gte, round_trip)
            time.sleep(1)


if __name__ == "__main__":
    address, port = sys.argv[1], int(sys.argv[2])
    round_trip = float(sys.argv[3]) / 1000 if len(sys.argv) > 3 else 0.0
    listener = socket.create_server((address, port))
    print("relaying", flush=True)
    while True:
        s, _ = listener.accept()
        threading.Thread(target=client, args=(s, round_trip), daemon=True).start()
