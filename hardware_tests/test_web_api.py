"""The JSON API (issue #49), checked against SCPI in both directions."""

import math
import re
import threading
import time
from datetime import datetime, timedelta

import pytest

from conftest import (
    APP,
    BOOT_RE,
    ENUM_TIMEOUT,
    TEST_ENV,
    TEST_PRODUCT,
    answer_blank_prompt,
    build_cached,
    open_scpi,
)
from net_common import needs_network, wait_address, wait_for
from web_common import answers, assert_healthy, start_web, web, web_new

__all__ = ["web", "web_new"]  # fixtures
pytestmark = [pytest.mark.hardware, pytest.mark.web1, needs_network]

APP_ID, AUX_ID, WEB_ID, CORE_ID = 13, 14, 2, 0


def quoted(reply: str) -> list[str]:
    return re.findall(r'"([^"]*)"', reply)


def scpi_text(value, kind: str) -> str:
    """A JSON value as SCPI would report it."""
    if kind == "boolean":
        return "1" if value else "0"
    return str(value)


def par(web, name: str, service: str = APP) -> str:
    return web.usb.parameter(service, name).strip('"')


# --------------------------------------------------------------------- reading


def test_services_complete(web):
    """Every Service in ServiceId order, with every Config Parameter and Status Value:
    ids, labels, limits and values all as SCPI reports them."""
    got = web.http.read("/api/services")["services"]
    assert [s["name"] for s in got] == quoted(web.usb.query("SYST:GTE:CAT?"))
    ids = [s["service"] for s in got]
    assert ids == sorted(ids)
    for s in got:
        name = s["name"]
        catalog = web.usb.query(f'SYST:GTE:PAR:CAT? "{name}"')
        assert [p["id"] for p in s["config"]] == quoted(catalog), name
        catalog = web.usb.query(f'SYST:GTE:STAT:CAT? "{name}"')
        want = [i for i in quoted(catalog) if i]
        assert [v["id"] for v in s["status"]] == want, name
        for p in s["config"]:
            if p.get("secret"):
                assert "value" not in p and p["set"] in (True, False)
                continue
            where = f"{name} {p['id']}"
            value = p["value"]
            if p["type"] == "float":
                value = f"{value:.{p['decimals']}f}"
            elif p["type"] == "boolean":
                value = int(value)
            assert str(value) == par(web, p["id"], name), where
            if p["type"] in ("integer", "float"):
                for limit in ("min", "max"):
                    reply = web.usb.query(
                        f'SYST:GTE:PAR? "{name}","{p["id"]}",{limit.upper()}'
                    )
                    assert float(reply) == p[limit], where
    labels = [p["label"] for s in got for p in s["config"]]
    assert labels == quoted(web.usb.query("SYST:GTE:PAR:LAB?"))
    labels = [v["label"] for s in got for v in s["status"]]
    assert labels == quoted(web.usb.query("SYST:GTE:STAT:LAB?"))


def test_parameter_description(web):
    """One of each type, in full."""
    config = {p["id"]: p for p in web.http.service(APP)["config"]}
    assert config["count"] == {
        "id": "count",
        "label": "Count",
        "type": "integer",
        "apply": "live",
        "min": 0,
        "max": 100,
        "step": 5,
        "decimals": 0,
        "value": 10,
    }
    assert config["gain"] == {
        "id": "gain",
        "label": "Gain",
        "type": "float",
        "apply": "live",
        "unit": "dB",
        "min": 0,
        "max": 10,
        "step": 0.5,
        "decimals": 1,
        "value": 1.5,
    }
    assert config["enabled"]["value"] is True
    assert (config["name"]["value"], config["name"]["maxLength"]) == ("GTE", 16)
    assert config["mode"]["options"] == ["OFF", "SLOW", "FAST"]
    assert config["mode"]["value"] == "SLOW"
    assert (config["address"]["type"], config["address"]["value"]) == (
        "ip",
        "192.168.1.10",
    )
    assert config["channels"]["apply"] == "reset"
    assert (config["password"]["secret"], config["password"]["set"]) == (True, True)


AWKWARD = [
    'a"b',
    "back\\slash",
    "<b>&amp;",
    "°C µ",
    "日本",
    "a\tb",
    "{}[]:,",
    "\x01\r\n\x1f",
    "null",
]


def test_text_unchanged(web):
    """Every symbol of the editable character list comes back as written, in strict
    JSON. Text with anything else (quotes, backslashes, control characters,
    non-ASCII) is refused and the value is kept (#51)."""
    for text in ["a b.c-d_e@f!g#h", "$%&*+/:=?null"]:
        assert web.http.set(APP_ID, "name", text).status == 200, text
        config = {p["id"]: p for p in web.http.service(APP)["config"]}
        assert config["name"]["value"] == text
    for text in [t for t in AWKWARD if t != "null"]:  # "null" is all letters
        assert web.http.set(APP_ID, "name", text).status == 400, text
        config = {p["id"]: p for p in web.http.service(APP)["config"]}
        assert config["name"]["value"] == "$%&*+/:=?null"
    web.http.set(APP_ID, "name", "GTE")


def test_not_utf8(web):
    """Bytes that aren't UTF-8 (a Warning's text, set over SCPI) become U+FFFD; the
    JSON stays valid. (A text Config Parameter can't hold them, issue #51.)"""
    web.usb.port.write(b'TEST:WARN 1,"a\xffb\xc3"\n')
    time.sleep(0.2)
    # Its error queue entry holds the same bytes: read it raw
    web.usb.port.write(b"SYST:ERR?\n")
    web.usb.port.timeout = 2
    assert web.usb.port.read_until(b"\n").startswith(b'1401,"Test warning 1: a\xffb')
    got = web.http.read("/api/warnings")["warnings"]
    assert [w["supplementary"] for w in got] == ["a�b�"]


def test_secret_never_returned(web):
    """A secret's value is in no reply and on no UART line; only whether one is set."""
    secret = "s3cret-Value-1"
    r = web.http.set(APP_ID, "password", secret)
    assert r.status == 200 and r.json()["set"] is True
    new = "another-password"
    assert web.http.set(WEB_ID, "password", new).status == 200
    assert web.http.login(new).status == 200
    replies = [r.body.decode()]
    for path in (
        "/api/services",
        "/api/system",
        "/api/summary",
        "/api/login",
        "/api/warnings",
        f"/api/status?service={APP_ID}",
        f"/api/status?service={WEB_ID}",
    ):
        replies.append(web.http.get(path).body.decode())
    for value in (secret, "hunter2", new):
        assert not [r for r in replies if value in r]
        assert value not in web.uart.text
    assert web.http.set(APP_ID, "password", "").json()["set"] is False


def test_status_one_service(web):
    """One Service's Status Values equal SCPI's; the display text is for people."""
    got = web.http.read(f"/api/status?service={APP_ID}")["status"]
    assert [v["id"] for v in got] == quoted(
        web.usb.query(f'SYST:GTE:STAT:CAT? "{APP}"')
    )
    for v in got:
        reply = web.usb.status(APP, v["id"]).strip('"')
        assert scpi_text(v["value"], v["type"]) == reply, v
    by_id = {v["id"]: v for v in got}
    assert by_id["dataUsed"]["display"] == "1.2 GiB"
    assert by_id["dataUsed"]["value"] == 1288490188
    assert by_id["temperature"]["display"] == "23.5 °C"
    assert by_id["ready"]["display"] == "Yes"


def test_status_errors(web):
    """A missing or malformed service is 400; an unknown one is 404."""
    for query in ("", "?", "?service=", "?service=x", "?service=1x", "?service=-1"):
        assert web.http.get("/api/status" + query).status == 400, query
    for query in ("?service=200", "?service=300"):
        assert web.http.get("/api/status" + query).status == 404, query


def test_status_live(web):
    """A value changed over SCPI is in the next reply."""
    for n in (1, 2, 777):
        web.usb.ok(f"TEST:COUN {n}")
        got = web.http.read(f"/api/status?service={APP_ID}")["status"]
        assert {v["id"]: v["value"] for v in got}["counter"] == n


def test_not_a_number(web):
    """A Status Value that isn't finite is null, shown as text."""
    web.usb.ok("TEST:NAN 1")
    got = web.http.read(f"/api/status?service={APP_ID}")["status"]
    v = {v["id"]: v for v in got}["temperature"]
    assert v["value"] is None
    assert math.isnan(float(v["display"].split()[0]))


def test_summary(web):
    """The Instrument's name; the Warning count and restart-needed flag as they
    change."""
    got = web.http.read("/api/summary")
    assert got == {
        "instrument": TEST_PRODUCT,
        "warnings": 0,
        "restartRequired": False,
        "loggedIn": True,
    }
    web.usb.warn(1, 2)
    assert web.http.read("/api/summary")["warnings"] == 2
    web.usb.ok("TEST:WARN:CLE 1;:TEST:WARN:CLE 2")
    assert web.http.read("/api/summary")["warnings"] == 0
    web.http.set(APP_ID, "channels", 5)
    assert web.http.read("/api/summary")["restartRequired"] is True


def test_services_while_changing(web):
    """/api/services stays valid, strict JSON while values change at 1 kHz."""
    web.usb.ok("TEST:STR 10000")
    for _ in range(30):
        assert len(web.http.read("/api/services")["services"]) >= 10


def test_system(web):
    """Versions and serial number as *IDN? gives them; the MAC as NETWORK does."""
    idn = web.usb.query("*IDN?").split(",")
    got = web.http.read("/api/system")
    assert [got["instrument"], got["serial"], got["instrumentVersion"]] == idn[1:4]
    assert got["coreVersion"] == build_cached(web.usb.firmware.env).version
    assert got["mac"] == web.net.mac


# --------------------------------------------------------------------- writing


@pytest.mark.parametrize(
    "name, value, scpi, reply",
    [
        ("count", 20, "20", 20),
        ("count", "25", "25", 25),
        ("gain", 3.5, "3.5", 3.5),
        ("gain", "4.0", "4.0", 4),
        ("enabled", False, "0", False),
        ("enabled", "ON", "1", True),
        ("name", "Web name", "Web name", "Web name"),
        ("mode", "FAST", "FAST", "FAST"),
        ("address", "10.1.2.3", "10.1.2.3", "10.1.2.3"),
    ],
)
def test_config_set(web, uart, name, value, scpi, reply):
    """Each type applies at once, with its side effect, and reads back over SCPI."""
    uart.clear()
    r = web.http.set(APP_ID, name, value)
    assert r.status == 200
    assert r.json() == {
        "ok": True,
        "restartRequired": False,
        "message": "Applied",
        "value": reply,
    }
    uart.wait_for(rf"Side effect for {name}$", 2)
    assert par(web, name) == scpi


def test_config_persists(scpi_board, uart):
    """One value of each type set from the web is in the EEPROM: still there after a
    restart."""
    w = start_web(scpi_board, uart, env=TEST_ENV)
    values = {
        "count": (35, "35"),
        "gain": (3.5, "3.5"),
        "enabled": (False, "0"),
        "name": ("kept", '"kept"'),
        "mode": ("FAST", "FAST"),
        "address": ("10.1.2.3", "10.1.2.3"),
    }
    for name, (value, _) in values.items():
        assert w.http.set(APP_ID, name, value).status == 200, name
    s = scpi_board(env=TEST_ENV, config=None)
    for name, (_, scpi) in values.items():
        assert s.parameter(APP, name) == scpi


@pytest.mark.parametrize(
    "name, value, reason",
    [
        ("count", 105, "Out of range 0 to 100"),
        ("count", 12, "Must be a multiple of 5 from 0"),
        ("count", "abc", "Not an integer"),
        ("count", 10.5, "Not an integer"),
        ("count", None, "value: the new value"),
        ("gain", 9.0, "Gain above 8 dB needs Enabled OFF"),
        ("gain", "nan", "Not a number"),
        ("enabled", "maybe", "Not ON or OFF"),
        ("name", "x" * 17, "Longer than 16 characters"),
        pytest.param("name", "x" * 200, "Longer than 16 characters", id="name-long"),
        ("mode", "BOGUS", "Not one of the allowed values"),
        ("address", "1.2.3", "Not an IPv4 address"),
    ],
)
def test_config_refused(web, name, value, reason):
    """Each refusal is 400 with the reason SCPI gives, and nothing changes."""
    names = quoted(web.usb.query(f'SYST:GTE:PAR:CAT? "{APP}"'))
    names.remove("password")
    before = {n: par(web, n) for n in names}
    r = web.http.set(APP_ID, name, value)
    assert (r.status, r.error) == (400, reason)
    assert {n: par(web, n) for n in names} == before


def test_config_bad_requests(web):
    """Unknown Services and parameters are 404; missing members are 400."""
    assert web.http.set(99, "count", 5).status == 404
    assert web.http.set(APP_ID, "nope", 5).status == 404
    for body in (
        {"id": "count", "value": 5},
        {"service": APP_ID, "value": 5},
        {"service": APP_ID, "id": "count"},
        {},
    ):
        assert web.http.post("/api/config", body).status == 400, body
    assert par(web, "count") == "10"


def test_config_reset_mode(web, uart):
    """A Reset-mode parameter is saved, not applied: the reply says a restart is
    needed."""
    r = web.http.set(APP_ID, "channels", 6).json()
    assert (r["restartRequired"], r["message"], r["value"]) == (
        True,
        "Applied after restart",
        6,
    )
    assert "Side effect for channels" not in uart.text
    assert web.usb.query("SYST:GTE:RES:REQ?") == "1"


def test_config_from_both(web):
    """The web and SCPI setting one text 200 times each: it is always one of the two,
    never a mix."""
    values = ("AAAAAAAAAAAAAAAA", "BBBBBBBBBBBBBBBB")
    seen = set()
    stop = threading.Event()

    def watch():
        other = web.client()
        while not stop.is_set():
            config = {p["id"]: p for p in other.service(APP)["config"]}
            seen.add(config["name"]["value"])

    t = threading.Thread(target=watch)
    t.start()
    for _ in range(200):
        assert web.http.set(APP_ID, "name", values[0]).status == 200
        web.usb.write(f'SYST:GTE:PAR "{APP}","name","{values[1]}"')
        assert par(web, "name") in values
    stop.set()
    t.join()
    assert seen <= {*values, "GTE"}
    assert web.usb.errors() == []


def test_defaults(web):
    """One Service goes back to its defaults; others don't change."""
    web.http.set(APP_ID, "count", 50)
    web.http.set(APP_ID, "logLevel", "WARNING")
    web.http.set(AUX_ID, "rate", 9)
    assert web.http.post("/api/defaults", {"service": APP_ID}).status == 200
    assert (par(web, "count"), par(web, "logLevel")) == ("10", "INFO")
    assert par(web, "rate", "TEST_AUX") == "9"
    assert web.http.post("/api/defaults", {}).status == 400
    assert web.http.post("/api/defaults", {"service": 99}).status == 404


def test_warnings_list(web):
    """Each active Warning with its code, message, text, source and time, as logged."""
    assert web.http.read("/api/warnings") == {"warnings": []}
    web.uart.clear()
    web.usb.warn(1, 3, text="a \\ 'quote'")
    got = web.http.read("/api/warnings")["warnings"]
    assert [w["code"] for w in got] == [1401, 1403]
    for w in got:
        n = w["code"] - 1400
        assert w["message"] == f"Test warning {n}"
        assert (w["supplementary"], w["source"]) == ("a \\ 'quote'", APP)
        m = web.uart.wait_for(rf"^(\S+)\t\[{APP}\].*\t{w['code']}\t", 2)
        # Stamped just after its log line, which can wait for the UART
        logged, listed = (datetime.fromisoformat(t) for t in (m.group(1), w["time"]))
        assert timedelta(0) <= listed - logged < timedelta(milliseconds=50), w


def test_warnings_clear(web):
    """Clear one, clear one that isn't active, clear all."""
    web.usb.warn(1, 2, 3)

    def active() -> list[int]:
        return [w["code"] for w in web.http.read("/api/warnings")["warnings"]]

    web.http.write("/api/warnings/clear", {"code": 1402})
    assert active() == [1401, 1403]
    web.http.write("/api/warnings/clear", {"code": 1402})
    assert active() == [1401, 1403]
    for body in ({}, {"code": "x"}, {"code": 0}, {"all": False}):
        assert web.http.post("/api/warnings/clear", body).status == 400, body
    assert active() == [1401, 1403]
    web.http.write("/api/warnings/clear", {"all": True})
    assert active() == []
    assert not web.usb.warnings_active()


def test_warnings_reraised(web):
    """A Warning whose condition is still present comes back after being cleared."""
    web.usb.write("TEST:WARN:STIC 1")
    time.sleep(0.2)
    web.http.write("/api/warnings/clear", {"code": 1404})

    def back() -> bool:
        now = web.http.read("/api/warnings")["warnings"]
        return [w["code"] for w in now] == [1404]

    wait_for("the Warning again", back, 2)
    web.usb.write("TEST:WARN:STIC 0")
    time.sleep(0.2)
    web.usb.errors()


# -------------------------------------------------------------------- restarts


def restarted(web, uart):
    """Wait for the new boot: reopens SCPI and waits for the web server."""
    web.usb.check_queue_at_end = False
    uart.wait_for(BOOT_RE, ENUM_TIMEOUT)
    web.usb.close()
    answer_blank_prompt(uart)
    web.net.ip = web.http.ip = wait_address(uart, ENUM_TIMEOUT)
    wait_for("the web server", lambda: answers(web.http), 10)


def test_reboot(web, uart):
    """The reply arrives whole before the restart; the reset reason is software; every
    login has ended."""
    uart.clear()
    assert web.http.write("/api/reboot") == {"ok": True}
    restarted(web, uart)
    assert "Restarting from the web page" in uart.text
    uart.wait_for(r"GTE reset reason=software", 1)
    assert web.http.read("/api/login")["loggedIn"] is False


def test_factory_reset(scpi_board, uart):
    """Needs {"confirm":"ERASE"}; then every Service is at its defaults, and the
    password has to be set again."""
    w = start_web(scpi_board, uart, env=TEST_ENV)
    w.http.set(APP_ID, "count", 45)
    for body in ({}, {"confirm": "yes"}, {"confirm": True}):
        assert w.http.post("/api/factory-reset", body).status == 400, body
    time.sleep(1)
    assert par(w, "count") == "45"
    uart.clear()
    w.http.write("/api/factory-reset", {"confirm": "ERASE"})
    restarted(w, uart)
    assert "Factory Reset done; restarting" in uart.text
    assert w.http.read("/api/login")["passwordSet"] is False
    s = open_scpi(uart, TEST_PRODUCT)
    assert s.parameter(APP, "count") == "10"
    s.close()


# --------------------------------------------------------------- Application


def test_app_endpoints(web):
    """The test Application's own endpoints: a query, a body, a long reply, and its
    errors."""
    web.usb.ok("TEST:COUN 42")
    assert web.http.read("/api/app/counter") == {"counter": 42}
    got = web.http.read("/api/app/echo?text=a%20b%2Bc+%C2%B0&x=1")
    assert got == {"text": "a b+c °"}
    assert web.http.write("/api/app/echo", {"text": 'x"\\y'}) == {"text": 'x"\\y'}
    assert web.http.get("/api/app/echo").status == 400
    assert web.http.read("/api/app/rows") == list(range(2000))
    assert_healthy(web.uart)
