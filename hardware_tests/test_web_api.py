"""The JSON API (issue #49), checked against SCPI in both directions."""

import math
import re
import threading
import time
from datetime import datetime, timedelta

import pytest

from gte_fixtures import (
    APP,
    BOOT_RE,
    ENUM_TIMEOUT,
    TEST_ENV,
    product,
    answer_blank_prompt,
    build_cached,
    open_scpi,
)
from lcd import read_state
from net_common import needs_network, wait_address, wait_for
from update_common import UPDATE_ENV, UPDATE_VERSION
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
    """Reads every Service through the web API (GET /api/services) and compares it with
    SCPI: the Services come in ServiceId order, and every Config Parameter and Status
    Value has the same id, label, limits and value as SCPI reports."""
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


@pytest.mark.test_app
def test_parameter_description(web):
    """Reads the test Application's Config Parameters through the web API: one of each
    type (integer, float, boolean, text, choice, IP address, colour, Reset-mode and
    secret) is
    described in full, with its label, limits, step, unit and default value."""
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
    assert config["colour"] == {
        "id": "colour",
        "label": "Colour",
        "type": "colour",
        "apply": "live",
        "value": "#03A9F4",
    }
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


@pytest.mark.test_app
def test_text_unchanged(web):
    """Sets a text Config Parameter through the web API to text holding every character
    the Instrument's editor allows: it reads back exactly as written, in strict JSON.
    Text with anything else (quotes, backslashes, control characters, non-ASCII) is
    refused with 400, and the old value is kept.

    The editor's characters are from issue #51."""
    for text in ["a b.c-d_e@f!g#h", "$%&*+/:=?null"]:
        assert web.http.set(APP_ID, "name", text).status == 200, text
        config = {p["id"]: p for p in web.http.service(APP)["config"]}
        assert config["name"]["value"] == text
    for text in [t for t in AWKWARD if t != "null"]:  # "null" is all letters
        assert web.http.set(APP_ID, "name", text).status == 400, text
        config = {p["id"]: p for p in web.http.service(APP)["config"]}
        assert config["name"]["value"] == "$%&*+/:=?null"
    web.http.set(APP_ID, "name", "GTE")


@pytest.mark.test_app
def test_not_utf8(web):
    """Raises a Warning over SCPI whose text holds bytes that aren't UTF-8, then lists
    the Warnings through the web API: each bad byte shows as U+FFFD and the reply is
    still valid JSON.

    A Warning is used as a text Config Parameter can't hold such bytes (issue #51)."""
    web.usb.port.write(b'TEST:WARN 1,"a\xffb\xc3"\n')
    time.sleep(0.2)
    # Its error queue entry holds the same bytes: read it raw
    web.usb.port.write(b"SYST:ERR?\n")
    web.usb.port.timeout = 2
    assert web.usb.port.read_until(b"\n").startswith(b'1401,"Test warning 1: a\xffb')
    got = web.http.read("/api/warnings")["warnings"]
    assert [w["supplementary"] for w in got] == ["a�b�"]


@pytest.mark.test_app
def test_secret_never_returned(web):
    """Sets the test Application's secret and the web password through the web API, then
    reads every API page and the UART log: no secret appears anywhere, only whether one
    is set."""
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


@pytest.mark.test_app
def test_status_one_service(web):
    """Reads the test Application's Status Values through the web API (GET /api/status):
    each value equals what SCPI reports, and the display text is for people, such as
    "1.2 GiB", "23.5 °C" and "Yes"."""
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
    """Asks the web API for one Service's Status Values with the Service number missing
    or malformed: the reply is 400. With a number no Service has (200, 300): it is 404.
    """
    for query in ("", "?", "?service=", "?service=x", "?service=1x", "?service=-1"):
        assert web.http.get("/api/status" + query).status == 400, query
    for query in ("?service=200", "?service=300"):
        assert web.http.get("/api/status" + query).status == 404, query


@pytest.mark.test_app
def test_status_live(web):
    """Sets the test Application's counter over SCPI to 1, 2, then 777, reading its
    Status Values through the web API after each: each reply has the new value."""
    for n in (1, 2, 777):
        web.usb.ok(f"TEST:COUN {n}")
        got = web.http.read(f"/api/status?service={APP_ID}")["status"]
        assert {v["id"]: v["value"] for v in got}["counter"] == n


@pytest.mark.test_app
def test_not_a_number(web):
    """Makes the test Application's temperature not a number (NaN) over SCPI, then reads
    it through the web API: its value is null, and its display text reads nan."""
    web.usb.ok("TEST:NAN 1")
    got = web.http.read(f"/api/status?service={APP_ID}")["status"]
    v = {v["id"]: v for v in got}["temperature"]
    assert v["value"] is None
    assert math.isnan(float(v["display"].split()[0]))


@pytest.mark.test_app
def test_summary(web):
    """Reads the web API's summary (GET /api/summary) while Warnings are raised and
    cleared over SCPI and a Reset-mode parameter is set: it gives the Instrument's name,
    the number of active Warnings (0, 2, then 0), no Pending Operations, and at the end
    that a restart is needed."""
    got = web.http.read("/api/summary")
    assert got == {
        "instrument": product(),
        "warnings": 0,
        "restartRequired": False,
        "loggedIn": True,
        "operations": [],
    }
    web.usb.warn(1, 2)
    assert web.http.read("/api/summary")["warnings"] == 2
    web.usb.ok("TEST:WARN:CLE 1;:TEST:WARN:CLE 2")
    assert web.http.read("/api/summary")["warnings"] == 0
    web.http.set(APP_ID, "channels", 5)
    assert web.http.read("/api/summary")["restartRequired"] is True


@pytest.mark.test_app
def test_services_while_changing(web):
    """Reads every Service through the web API 30 times while the test Application
    changes its values at 1 kHz: every reply is complete, strict JSON."""
    web.usb.ok("TEST:STR 10000")
    for _ in range(30):
        assert len(web.http.read("/api/services")["services"]) >= 10


def test_system(web):
    """Reads the system information through the web API (GET /api/system): the
    Instrument, serial number and versions match *IDN? and the firmware build, and the
    MAC address is the one seen on the test network."""
    idn = web.usb.query("*IDN?").split(",")
    got = web.http.read("/api/system")
    assert [got["instrument"], got["serial"], got["instrumentVersion"]] == idn[1:4]
    assert got["coreVersion"] == build_cached(web.usb.firmware.env).core_version
    assert got["mac"] == web.net.mac


@pytest.mark.test_app
def test_versions_on_update_image(scpi_board, uart):
    """Boots the test Application built as Instrument version v99.0.0 and reads its
    versions: the startup screen, *IDN?, CORE's "Instrument version" and GET
    /api/system's instrumentVersion give v99.0.0, and "GTE Core version" and coreVersion
    give Core's own version.

    In Core's repo the test Application's Instrument version comes from Core's git, so
    only an image with its own version (issue #99) tells the two apart."""
    web = start_web(scpi_board, uart, login=False, env=UPDATE_ENV)
    s = web.usb
    core_version = build_cached(UPDATE_ENV).core_version
    assert core_version != UPDATE_VERSION
    assert read_state().version.startswith(f"{UPDATE_VERSION} ")
    assert s.query("*IDN?").split(",")[3] == UPDATE_VERSION
    assert s.status("CORE", "instrumentVersion") == f'"{UPDATE_VERSION}"'
    assert s.status("CORE", "coreVersion") == f'"{core_version}"'
    got = web.http.read("/api/system")
    assert (got["instrumentVersion"], got["coreVersion"]) == (
        UPDATE_VERSION,
        core_version,
    )


# --------------------------------------------------------------------- writing


@pytest.mark.test_app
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
        ("colour", "#3f51b5", "#3F51B5", "#3F51B5"),
    ],
    ids=[
        "count-number",
        "count-text",
        "gain-number",
        "gain-text",
        "enabled-false",
        "enabled-on",
        "name",
        "mode",
        "address",
        "colour",
    ],
)
def test_config_set(web, uart, name, value, scpi, reply):
    """Sets one of the test Application's Config Parameters through the web API (POST
    /api/config): the reply is 200, "Applied", with the value as stored and no restart
    needed; the parameter's side effect runs at once (logged on the UART); and SCPI
    reads the new value.

    | Case | Parameter | Value sent | SCPI reads | Value in the reply |
    |---|---|---|---|---|
    | count-number | count (integer) | 20 | 20 | 20 |
    | count-text | count (integer) | "25" | 25 | 25 |
    | gain-number | gain (float) | 3.5 | 3.5 | 3.5 |
    | gain-text | gain (float) | "4.0" | 4.0 | 4 |
    | enabled-false | enabled (boolean) | false | 0 | false |
    | enabled-on | enabled (boolean) | "ON" | 1 | true |
    | name | name (text) | "Web name" | Web name | "Web name" |
    | mode | mode (choice) | "FAST" | FAST | "FAST" |
    | address | address (IP address) | "10.1.2.3" | 10.1.2.3 | "10.1.2.3" |
    | colour | colour (colour) | "#3f51b5" | #3F51B5 | "#3F51B5" |
    """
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


@pytest.mark.test_app
def test_config_persists(scpi_board, uart):
    """Sets one Config Parameter of each type through the web API, then restarts the
    board keeping its EEPROM: SCPI reads every new value after the restart."""
    w = start_web(scpi_board, uart, env=TEST_ENV)
    values = {
        "count": (35, "35"),
        "gain": (3.5, "3.5"),
        "enabled": (False, "0"),
        "name": ("kept", '"kept"'),
        "mode": ("FAST", "FAST"),
        "address": ("10.1.2.3", "10.1.2.3"),
        "colour": ("#795548", '"#795548"'),
    }
    for name, (value, _) in values.items():
        assert w.http.set(APP_ID, name, value).status == 200, name
    s = scpi_board(env=TEST_ENV, config=None)
    for name, (_, scpi) in values.items():
        assert s.parameter(APP, name) == scpi


@pytest.mark.test_app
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
        ("name", "x" * 200, "Longer than 16 characters"),
        ("mode", "BOGUS", "Not one of the allowed values"),
        ("address", "1.2.3", "Not an IPv4 address"),
        ("colour", "#E1970Z", "Not a colour: #RRGGBB in hex"),
        ("colour", "orange", "Not a colour: #RRGGBB in hex"),
    ],
    ids=[
        "count-high",
        "count-step",
        "count-text",
        "count-fraction",
        "count-null",
        "gain-high",
        "gain-nan",
        "enabled-text",
        "name-17",
        "name-200",
        "mode-bad",
        "address-short",
        "colour-z",
        "colour-name",
    ],
)
def test_config_refused(web, name, value, reason):
    """Sets one of the test Application's Config Parameters to a bad value through the
    web API (POST /api/config): the reply is 400 with the same reason SCPI gives, and
    none of the Application's parameters change.

    | Case | Parameter | Value sent | Reason in the reply | Why it is bad |
    |---|---|---|---|---|
    | count-high | count | 105 | Out of range 0 to 100 | count runs from 0 to 100 |
    | count-step | count | 12 | Must be a multiple of 5 from 0 | count's step is 5 |
    | count-text | count | "abc" | Not an integer | text, not a number |
    | count-fraction | count | 10.5 | Not an integer | count is an integer |
    | count-null | count | null | value: the new value | the request has no value |
    | gain-high | gain | 9.0 | Gain above 8 dB needs Enabled OFF | enabled is ON |
    | gain-nan | gain | "nan" | Not a number | NaN is no number |
    | enabled-text | enabled | "maybe" | Not ON or OFF | enabled is a boolean |
    | name-17 | name | 17 letters | Longer than 16 characters | name holds 16 at most |
    | name-200 | name | 200 letters | Longer than 16 characters | a much longer text |
    | mode-bad | mode | "BOGUS" | Not one of the allowed values | not OFF, SLOW, FAST |
    | address-short | address | "1.2.3" | Not an IPv4 address | only three numbers |
    | colour-z | colour | "#E1970Z" | Not a colour: #RRGGBB in hex | Z isn't hex |
    | colour-name | colour | "orange" | Not a colour: #RRGGBB in hex | a name, not hex |
    """
    names = quoted(web.usb.query(f'SYST:GTE:PAR:CAT? "{APP}"'))
    names.remove("password")
    before = {n: par(web, n) for n in names}
    r = web.http.set(APP_ID, name, value)
    assert (r.status, r.error) == (400, reason)
    assert {n: par(web, n) for n in names} == before


@pytest.mark.test_app
def test_config_bad_requests(web):
    """Sends malformed requests to set a Config Parameter through the web API: an
    unknown Service or parameter gives 404, a request missing the Service, the parameter
    or the value gives 400, and nothing changes."""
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


@pytest.mark.test_app
def test_config_reset_mode(web, uart):
    """Sets a Reset-mode Config Parameter (channels) through the web API: it is saved
    but not applied. The reply says "Applied after restart", no side effect runs, and
    SCPI reports that a restart is needed."""
    r = web.http.set(APP_ID, "channels", 6).json()
    assert (r["restartRequired"], r["message"], r["value"]) == (
        True,
        "Applied after restart",
        6,
    )
    assert "Side effect for channels" not in uart.text
    assert web.usb.query("SYST:GTE:RES:REQ?") == "1"


@pytest.mark.test_app
def test_config_from_both(web):
    """Sets one text Config Parameter 200 times through the web API and 200 times over
    SCPI, alternating, while a second web client keeps reading it: every value read is
    one of the two written, never a mix, and SCPI reports no errors."""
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


@pytest.mark.test_app
def test_defaults(web):
    """Changes parameters of two Services, then asks the web API to reset one of them to
    its defaults: that Service's parameters go back to their defaults and the other's
    stay as set. A request naming no Service gives 400, and one naming an unknown
    Service 404."""
    web.http.set(APP_ID, "count", 50)
    web.http.set(APP_ID, "logLevel", "WARNING")
    web.http.set(AUX_ID, "rate", 9)
    assert web.http.post("/api/defaults", {"service": APP_ID}).status == 200
    assert (par(web, "count"), par(web, "logLevel")) == ("10", "INFO")
    assert par(web, "rate", "TEST_AUX") == "9"
    assert web.http.post("/api/defaults", {}).status == 400
    assert web.http.post("/api/defaults", {"service": 99}).status == 404


@pytest.mark.test_app
def test_warnings_list(web):
    """Raises two Warnings over SCPI and lists them through the web API: each has its
    code, message, text, source Service, and a time within 50 ms after its line in the
    UART log."""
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


@pytest.mark.test_app
def test_warning_time_in_primary_clock(web):
    """Sets CORE's primaryUtcOffset to -3.75 h, raises a Warning over SCPI and lists it
    through the web API: its time ends with -03:45, and names the same instant as its
    line in the UART log, to within 50 ms.

    The Primary clock is from issue #88."""
    web.usb.set_parameter("CORE", "primaryUtcOffset", "-3.75")
    web.uart.clear()
    web.usb.warn(2)
    (w,) = web.http.read("/api/warnings")["warnings"]
    assert w["time"].endswith("-03:45"), w
    m = web.uart.wait_for(rf"^(\S+)\t\[{APP}\].*\t{w['code']}\t", 2)
    logged, listed = (datetime.fromisoformat(t) for t in (m.group(1), w["time"]))
    assert timedelta(0) <= listed - logged < timedelta(milliseconds=50), w


@pytest.mark.test_app
def test_warnings_clear(web):
    """Raises three Warnings and clears them through the web API: one at a time, the
    same one again (no change), malformed requests (400, no change), then all at once,
    after which SCPI reports none active."""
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


@pytest.mark.test_app
def test_warnings_reraised(web):
    """Raises a Warning whose cause stays present, then clears it through the web API:
    it comes back within 2 s."""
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
    """Asks the web API to restart the board: the whole reply arrives before the
    restart, the board restarts with reset reason "software", and nobody is logged in
    afterwards."""
    uart.clear()
    assert web.http.write("/api/reboot") == {"ok": True}
    restarted(web, uart)
    assert "Restarting from the web page" in uart.text
    uart.wait_for(r"GTE reset reason=software", 1)
    assert web.http.read("/api/login")["loggedIn"] is False


@pytest.mark.test_app
def test_factory_reset(scpi_board, uart):
    """Asks the web API for a Factory Reset, first without {"confirm":"ERASE"} (refused
    with 400, nothing changes), then with it: the board restarts with every Service at
    its defaults and no web password set."""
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
    s = open_scpi(uart, product())
    assert s.parameter(APP, "count") == "10"
    s.close()


# --------------------------------------------------------------- Application


@pytest.mark.test_app
def test_app_endpoints(web):
    """Calls the test Application's own web API endpoints: one returns a value it holds,
    one returns text sent in the URL or the body unchanged (or 400 without any), and one
    returns 2,000 items; the board stays healthy throughout."""
    web.usb.ok("TEST:COUN 42")
    assert web.http.read("/api/app/counter") == {"counter": 42}
    got = web.http.read("/api/app/echo?text=a%20b%2Bc+%C2%B0&x=1")
    assert got == {"text": "a b+c °"}
    assert web.http.write("/api/app/echo", {"text": 'x"\\y'}) == {"text": 'x"\\y'}
    assert web.http.get("/api/app/echo").status == 400
    assert web.http.read("/api/app/rows") == list(range(2000))
    assert_healthy(web.uart)
