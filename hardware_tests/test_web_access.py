"""Who may do what (issue #49): the mandatory password, sessions, and requests from
other web sites."""

import re
import time

import pytest

from conftest import APP, TEST_ENV, Scpi
from net_common import host as host_network, needs_network
from web_common import (
    PASSWORD,
    Http,
    assert_healthy,
    routes,
    served_files,
    start_web,
    web,
    web_new,
)

__all__ = ["web", "web_new"]  # fixtures
pytestmark = [pytest.mark.hardware, pytest.mark.web1, needs_network]

APP_ID, WEB_ID = 13, 2
PROTECTED = [(m, p) for m, p, protected in routes() if protected]
OPEN_READS = [p for m, p, protected in routes() if m == "GET" and not protected]
QUERY = {
    "/api/status": "?service=0",
    "/api/app/echo": "?text=x",
    "/api/files": "?volume=sd&path=",
    "/api/file": "?volume=sd&path=no-such-file",
}


def state(usb: Scpi) -> list[str]:
    """What an unauthorised request must not change."""
    values = [usb.parameter(APP, n) for n in ("count", "gain", "name", "channels")]
    values.append(usb.query("STAT:QUES:COND?"))
    values.append(usb.query("SYST:GTE:RES:REQ?"))
    values.append("up" if int(usb.query("TEST:UPT?")) > 3000 else "restarted")
    return values


BODIES = {
    "/api/config": {"service": APP_ID, "id": "count", "value": 55},
    "/api/defaults": {"service": APP_ID},
    "/api/warnings/clear": {"all": True},
    "/api/factory-reset": {"confirm": "ERASE"},
    "/api/app/private": {"text": "x"},
    "/api/format": {"volume": "sd", "confirm": "ERASE"},
}
RISKY = ("/api/reboot", "/api/factory-reset", "/api/format")  # tested elsewhere


def try_protected(client: Http, usb: Scpi):
    """Every protected route is refused, and nothing changes."""
    usb.set_parameter(APP, "count", "20")
    usb.write('TEST:WARN 1,"stays"')
    usb.errors()
    before = state(usb)
    for method, path in PROTECTED:
        if method == "GET":
            r = client.get(path + QUERY.get(path, ""))
        else:
            r = client.post(path, BODIES.get(path))
        assert r.status == 401, (method, path, r)
        assert set(r.json()) == {"ok", "error"}, (method, path)
    r = client.get("/config")
    assert (r.status, r.headers["location"], r.body) == (302, "/login", b"")
    time.sleep(0.5)
    assert state(usb) == before
    usb.write("TEST:WARN:CLE 1")


# ------------------------------------------------------------ the first password


def test_no_password_refuses_everything(web_new):
    """As delivered, with no password: every protected route is refused, and nothing
    logs in."""
    assert web_new.http.read("/api/login")["passwordSet"] is False
    assert web_new.usb.status("WEB", "passwordSet") == "0"
    for password in ("", "anything at all"):
        assert web_new.http.login(password).status == 409
    try_protected(web_new.http, web_new.usb)


def test_set_first_password(web_new):
    """Too short or too long is refused, as is a character outside the editable
    character list (#51); a good one works, once only, and logs in."""
    c = web_new.http
    for body in ({}, {"password": ""}, {"password": None}):
        assert c.post("/api/password", body).status == 400, body
    r = c.post("/api/password", {"password": "1234567"})
    assert r.status == 400
    assert r.error == "At least 8 characters (or none, to clear it)"
    r = c.post("/api/password", {"password": "\u00e9\u00e9\u00e9\u00e9"})  # 8 bytes
    assert r.status == 400
    assert r.error.startswith("Only A-Z a-z 0-9"), r.error
    assert c.post("/api/password", {"password": "x" * 32}).status == 400
    assert c.read("/api/login")["passwordSet"] is False
    r = c.set_password("12345678")
    assert r.status == 200
    assert c.read("/api/login") == {
        "instrument": "GTE Test",
        "passwordSet": True,
        "loggedIn": True,
        "minLength": 8,
    }
    assert c.get("/config").status == 200
    r = web_new.client().post("/api/password", {"password": "someone else's"})
    assert r.status == 409
    assert web_new.client().login("someone else's").status == 401
    assert web_new.client().login("12345678").status == 200


def test_longest_password(web_new):
    """31 characters, including every symbol of the editable character list (one of
    which JSON may escape), set and used; one outside the list is refused (#51)."""
    assert web_new.http.set_password("caf\u00e9-password").status == 400
    password = " .-_@!#$%&*+/:=?" + "x" * 15  # 31 bytes
    assert web_new.http.set_password(password).status == 200
    assert web_new.client().login(password).status == 200
    assert web_new.client().login(password[:-1]).status == 401
    assert web_new.client().login(password + "x").status == 401


def test_first_password_cross_site(web_new):
    """Another web site's page can't set the first password."""
    r = web_new.http.post(
        "/api/password",
        {"password": PASSWORD},
        headers={"Origin": "http://evil.example"},
    )
    assert r.status == 403
    assert web_new.http.read("/api/login")["passwordSet"] is False


# ------------------------------------------------------------- with a password


def test_guarded(web):
    """Password set, not logged in: every protected route is refused with 401,
    /config goes to the login page, and nothing is changed or revealed."""
    try_protected(web.client(), web.usb)


def test_allowed_when_logged_in(web):
    """The same routes work once logged in (restarts are tested elsewhere)."""
    for method, path in PROTECTED:
        if path in RISKY:
            continue
        if method == "GET":
            r = web.http.get(path + QUERY.get(path, ""))
            # With no such file, or no Volume fitted, the route has still answered
            assert r.status in ((404, 409) if path == "/api/file" else (200, 409)), path
        else:
            assert web.http.post(path, BODIES.get(path)).status == 200, path
    assert web.http.get("/config").status == 200


def test_still_open(web):
    """Read-only API calls and the Application's page need no login."""
    c = web.client()
    for path in OPEN_READS:
        assert c.get(path + QUERY.get(path, "")).status == 200, path
    for path in served_files():
        if path != "/config":
            assert c.get(path).status == 200, path
    assert c.read("/api/summary")["loggedIn"] is False


def test_login_logout(web):
    """The cookie is HttpOnly and SameSite=Strict; a wrong password gives none; logout
    kills it."""
    c = web.client()
    r = c.login("wrong-password")
    assert (r.status, r.error) == (401, "Wrong password")
    assert "set-cookie" not in r.headers
    r = c.login()
    assert r.status == 200
    flags = r.headers["set-cookie"].split("; ")
    assert re.fullmatch(r"gte=[0-9a-f]{32}", flags[0])
    assert {"HttpOnly", "SameSite=Strict", "Path=/"} <= set(flags[1:])
    assert c.get("/config").status == 200
    assert c.post("/api/logout").status == 200
    assert c.get("/config").status == 302
    assert web.http.get("/config").status == 200  # another session, untouched


def test_forged_cookie(web):
    """Made-up, truncated, extended and empty cookies are refused; tokens differ at
    each login."""
    good = web.http.cookie
    value = good.removeprefix("gte=")
    tokens = {value}
    for _ in range(3):
        c = web.client()
        c.login()
        tokens.add(c.cookie.removeprefix("gte="))
    assert len(tokens) == 4
    c = web.client()
    for forged in (
        "0" * 32,
        value[:-1],
        value + "0",
        "",
        value.upper() if value.upper() != value else value[::-1],
        "x" * 500,
    ):
        c.cookie = "gte=" + forged
        assert c.get("/config").status == 302, forged
    c.cookie = "other=1; " + good
    assert c.get("/config").status == 200


def test_session_idle(web):
    """A login ends after its idle time (3 s here). Using it keeps it alive; what a page
    asks for by itself, about once a second, doesn't."""
    web.usb.ok("DIAG:WEB:IDLE 3")
    for _ in range(4):
        time.sleep(2)
        assert web.http.get("/config").status == 200
    assert web.usb.status("WEB", "sessions") == "1"
    for _ in range(5):
        web.http.read("/api/summary")
        web.http.read(f"/api/status?service={APP_ID}")
        web.http.get("/api/volumes")
        time.sleep(1)
    assert web.http.get("/config").status == 302
    assert web.usb.status("WEB", "sessions") == "0"


def test_session_ends_at_restart(scpi_board, uart):
    """The password survives a restart; logins don't."""
    w = start_web(scpi_board, uart, env=TEST_ENV)
    cookie = w.http.cookie
    w = start_web(scpi_board, uart, login=False, env=TEST_ENV, config=None)
    w.http.cookie = cookie
    assert w.http.read("/api/login")["passwordSet"] is True
    assert w.http.get("/config").status == 302
    assert w.http.login().status == 200


def test_password_change_ends_sessions(web):
    """Changing the password, over SCPI or the web, ends every session."""
    other = web.client()
    other.login()
    web.usb.set_parameter("WEB", "password", '"changed-over-scpi"')
    assert web.http.get("/config").status == 302
    assert other.get("/config").status == 302
    assert web.http.login().status == 401
    assert web.http.login("changed-over-scpi").status == 200
    assert web.http.set(WEB_ID, "password", "changed-again").status == 200
    assert web.http.get("/config").status == 302
    assert web.http.login("changed-again").status == 200


def test_password_rules(web):
    """Shorter than 8 characters is refused over SCPI and the web alike."""
    web.usb.write('SYST:GTE:PAR "WEB","password","1234567"')
    error = web.usb.expect_error(-221)
    reason = "At least 8 characters (or none, to clear it)"
    assert error[1].endswith(reason)
    r = web.http.set(WEB_ID, "password", "1234567")
    assert (r.status, r.error) == (400, reason)
    assert web.http.get("/config").status == 200  # still logged in


def test_too_many_sessions(web):
    """Four logins work at once; a fifth ends the least recently used."""
    others = [web.client() for _ in range(3)]
    for c in others:
        assert c.login().status == 200
    everyone = [web.http, *others]
    for c in everyone:
        assert c.get("/config").status == 200
        time.sleep(0.05)
    assert web.http.get("/config").status == 200  # now others[0] is the oldest
    fifth = web.client()
    assert fifth.login().status == 200
    assert others[0].get("/config").status == 302
    for c in (web.http, others[1], others[2], fifth):
        assert c.get("/config").status == 200


def test_guessing_slowed(web):
    """After 5 wrong passwords every login is refused for 30 s, even the right one;
    other requests aren't delayed, existing logins still work, and there is no
    Warning."""
    c = web.client()
    for _ in range(5):
        assert c.login("a wrong guess").status == 401
    start = time.time()
    r = c.login()
    assert r.status == 429
    assert re.fullmatch(r"Too many wrong passwords: wait (30|29) s", r.error)
    for _ in range(5):
        begin = time.time()
        assert web.http.get("/config").status == 200
        assert time.time() - begin < 0.5
    time.sleep(max(0, 28 - (time.time() - start)))
    assert c.login().status == 429
    time.sleep(3)
    assert c.login().status == 200
    assert_healthy(web.uart)


def test_wrong_logins_forgotten(web):
    """A right password starts the count again."""
    c = web.client()
    for _ in range(3):
        for _ in range(4):
            assert c.login("a wrong guess").status == 401
        assert c.login().status == 200


# ------------------------------------------------------------ other web sites


def test_cross_site_write_refused(web):
    """A POST from another site's page, or that isn't JSON, changes nothing, even with
    the cookie."""
    body = BODIES["/api/config"]
    for origin in (
        "http://evil.example",
        "null",
        f"https://{web.ip}",
        f"http://{web.ip}:8080",
        f"http://{web.ip}.evil.example",
    ):
        r = web.http.post("/api/config", body, headers={"Origin": origin})
        assert r.status == 403, origin
    for kind in (
        "text/plain",
        "application/x-www-form-urlencoded",
        "application/jsonx",
    ):
        r = web.http.post("/api/config", body, headers={"Content-Type": kind})
        assert r.status == 415, kind
    # A browser's question before another site may send JSON
    r = web.http.request("OPTIONS", "/api/config", body=b"")
    assert r.status == 405
    assert not [h for h in r.headers if h.startswith("access-control")]
    assert web.usb.parameter(APP, "count") == "10"
    ours = {"Origin": f"http://{web.ip}", "Content-Type": "application/json; x=y"}
    assert web.http.post("/api/config", body, headers=ours).status == 200


def test_foreign_host_refused(web):
    """Only the address and the hostname (with or without a domain) are answered."""
    name = web.net.par("hostname").strip('"')
    for host in (
        web.ip,
        f"{web.ip}:80",
        name,
        name.upper(),
        f"{name}:80",
        f"{name}.lan",
        f"{name}.home.arpa:80",
    ):
        r = web.http.get("/api/summary", headers={"Host": host})
        assert r.status == 200, host
    for host in (
        "evil.example",
        f"{web.ip}.evil.example",
        f"x{name}",
        f"{name}x",
        f"{web.ip}:8080",
        host_network().ip,
        "",
        "localhost",
    ):
        for path in ("/", "/api/summary", "/config"):
            r = web.http.get(path, headers={"Host": host})
            assert r.status == 403, (host, path)


# ------------------------------------------------------------------- elsewhere


def test_password_recovery(web):
    """A forgotten password is cleared over SCPI; the next visitor sets a new one."""
    web.usb.set_parameter("WEB", "password", '""')
    assert web.http.get("/config").status == 302
    assert web.http.read("/api/login")["passwordSet"] is False
    assert web.http.set_password("a new password").status == 200
    assert web.http.get("/config").status == 200


def test_defaults_clear_password(web):
    """Resetting WEB to its defaults clears the password and ends every login."""
    assert web.http.post("/api/defaults", {"service": WEB_ID}).status == 200
    assert web.http.get("/config").status == 302
    assert web.http.read("/api/login")["passwordSet"] is False


def test_scpi_tcp_still_open(web):
    """SCPI over TCP needs no password."""
    web.net.free_session()
    tcp = web.net.tcp()
    assert tcp.query("SYST:VERS?") == "1999.0"
    tcp.close()
