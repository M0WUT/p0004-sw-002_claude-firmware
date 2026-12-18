"""The Instrument's web server, from this PC (issue #49)."""

import gzip
import http.client
import json
import re
import socket
import time
from dataclasses import dataclass, field

import pytest

from gte_fixtures import HERE, REPO, uses_test_app
from net_common import Net, start_net, wait_for

WEB_PORT = 80
PASSWORD = "bench-password"
JSON_TYPE = "application/json"
CONNECT_TRIES_S = 3  # how long a refused connection is retried, as browsers' pages do


@dataclass
class Reply:
    status: int
    headers: dict[str, str]  # lower-case names
    body: bytes  # as sent: perhaps gzipped

    @property
    def content(self) -> bytes:
        if self.headers.get("content-encoding") == "gzip":
            return gzip.decompress(self.body)
        return self.body

    def json(self):
        assert self.headers["content-type"] == JSON_TYPE, self
        return json.loads(self.body, parse_constant=not_json)

    @property
    def error(self) -> str:
        return self.json()["error"]


def not_json(text: str):
    raise AssertionError(f"{text} is not JSON")


class Http:
    """One client: a browser's worth of cookie, retries and headers."""

    def __init__(self, ip: str):
        self.ip = ip
        self.cookie = ""

    def request(
        self,
        method: str,
        path: str,
        body=None,
        headers: dict[str, str] | None = None,
        timeout: float = 5,
    ) -> Reply:
        """Any JSON-able body, or bytes as they are."""
        send = dict(headers or {})
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            send.setdefault("Content-Type", JSON_TYPE)
        if self.cookie:
            send.setdefault("Cookie", self.cookie)
        end = time.time() + CONNECT_TRIES_S
        while True:
            conn = http.client.HTTPConnection(self.ip, WEB_PORT, timeout=timeout)
            try:
                conn.connect()
                break
            except ConnectionRefusedError:
                conn.close()
                if time.time() > end:
                    raise
                time.sleep(0.05)
        try:
            conn.request(method, path, body=data, headers=send)
            r = conn.getresponse()
            got = {k.lower(): v for k, v in r.getheaders()}
            return Reply(r.status, got, r.read())
        finally:
            conn.close()

    def get(self, path: str, **kw) -> Reply:
        return self.request("GET", path, **kw)

    def post(self, path: str, body=None, **kw) -> Reply:
        return self.request("POST", path, body={} if body is None else body, **kw)

    def read(self, path: str):
        """A GET that must succeed: its JSON."""
        r = self.get(path)
        assert r.status == 200, (path, r)
        return r.json()

    def write(self, path: str, body=None):
        """A POST that must succeed: its JSON."""
        r = self.post(path, body)
        assert r.status == 200, (path, r)
        return r.json()

    def keep_cookie(self, r: Reply) -> str:
        self.cookie = r.headers["set-cookie"].split(";")[0]
        return self.cookie

    def login(self, password: str = PASSWORD) -> Reply:
        r = self.post("/api/login", {"password": password})
        if r.status == 200:
            self.keep_cookie(r)
        return r

    def set_password(self, password: str = PASSWORD) -> Reply:
        r = self.post("/api/password", {"password": password})
        if r.status == 200:
            self.keep_cookie(r)
        return r

    def set(self, service: int, name: str, value) -> Reply:
        return self.post(
            "/api/config", {"service": service, "id": name, "value": value}
        )

    def service(self, name: str) -> dict:
        if name in ("APPLICATION_TEST", "TEST_AUX"):
            uses_test_app(f"the {name} Service")
        found = [s for s in self.read("/api/services")["services"] if s["name"] == name]
        assert len(found) == 1, (name, found)
        return found[0]


@dataclass
class Web:
    """The board with its web server up. `http` is logged in, once logged_in."""

    net: Net
    http: Http
    clients: list[Http] = field(default_factory=list)

    @property
    def usb(self):
        return self.net.usb

    @property
    def uart(self):
        return self.net.uart

    @property
    def ip(self) -> str:
        return self.net.ip

    def client(self) -> Http:
        return Http(self.ip)

    def raw(self, data: bytes = b"", timeout: float = 5) -> socket.socket:
        """A plain connection, retried while refused."""
        end = time.time() + CONNECT_TRIES_S
        while True:
            try:
                s = socket.create_connection((self.ip, WEB_PORT), timeout=timeout)
                break
            except ConnectionRefusedError:
                if time.time() > end:
                    raise
                time.sleep(0.05)
        if data:
            s.sendall(data)
        return s


def read_all(s: socket.socket) -> bytes:
    """Everything until the Instrument closes the connection."""
    out = b""
    try:
        while True:
            data = s.recv(4096)
            if not data:
                return out
            out += data
    except ConnectionError:
        return out


def raw_status(reply: bytes) -> int:
    m = re.match(rb"HTTP/1\.1 (\d+) ", reply)
    assert m, reply[:80]
    return int(m.group(1))


def start_web(scpi_board, uart, login: bool = True, **kw) -> Web:
    net = start_net(scpi_board, uart, **kw)
    web = Web(net, Http(net.ip))
    wait_for("the web server", lambda: answers(web.http), 5)
    if login:
        r = web.http.post("/api/password", {"password": PASSWORD})
        if r.status == 409:  # kept in the EEPROM
            assert web.http.login().status == 200
        else:
            assert r.status == 200, r
            web.http.keep_cookie(r)
    return web


def answers(http_client: Http) -> bool:
    try:
        return http_client.get("/api/summary", timeout=2).status == 200
    except OSError:
        return False


@pytest.fixture
def web(scpi_board, uart) -> Web:
    """The test Application (config in RAM) with the password set and logged in."""
    return start_web(scpi_board, uart)


@pytest.fixture
def web_new(scpi_board, uart) -> Web:
    """The test Application as delivered: no password set."""
    return start_web(scpi_board, uart, login=False)


ROUTE = re.compile(
    r'r->(Get|Post)\(\s*"([^"]+)",\s*\w+(?:,\s*(?:gte::)?(kWebProtected))?'
)


def routes() -> list[tuple[str, str, bool]]:
    """(method, path, protected) for every endpoint the sources register, so none can
    be missed."""
    found = []
    for source in (
        REPO / "lib/services/src/gte/web_api.cc",
        REPO / "lib/services/src/gte/web_storage_api.cc",
        HERE / "apps/test/test_app.cc",
    ):
        for kind, path, protected in ROUTE.findall(source.read_text()):
            found.append((kind.upper(), path, bool(protected)))
    assert len(found) > 12, found
    return found


def served_files() -> dict[str, bytes]:
    """path served at -> the source file's bytes, for Core's and the test
    Application's static files."""
    out = {}
    for folder in (REPO / "web", HERE / "apps/test/web"):
        for p in sorted(folder.rglob("*")):
            if not p.is_file() or p.suffix == ".LICENSE":
                continue
            name = p.relative_to(folder).as_posix()
            path = "/" if name == "index.html" else "/" + name.removesuffix(".html")
            out[path] = p.read_bytes()
    return out


NO_MISSED_CHECKIN = r"watchdog|missed"


def assert_healthy(uart):
    """No Warning, error, missed check-in or restart since the capture began."""
    bad = uart.lines_matching(r"\t(WARNING|ERROR|CRITICAL)\t")
    assert not bad, [m.string for _, m in bad]
    assert len(uart.lines_matching(r"^GTE boot")) <= 1
