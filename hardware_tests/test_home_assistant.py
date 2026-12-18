"""The HOME_ASSISTANT Service (issue #53): every Status Value and every non-secret
Config Parameter as a read-only Home Assistant entity, over MQTT discovery.

The broker is in the test (mqtt_common.Broker), on the rig's bench network, so each
test sees exactly what the GTE sent. No real Home Assistant is involved: the discovery
messages are checked against what HA's MQTT sensor and binary_sensor platforms accept.
DIAG:THERmal:FAKE stands in for a changing number, and SYST:GTE:PAR for everything
else.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass

import pytest

from gte_fixtures import APP, SERVICE_NAMES, TEST_ENV, product, app_version, reopen
from mqtt_common import ACCEPTED, NOT_AUTHORISED, Broker, Session
from net_common import (
    DNS_NAME,
    Net,
    bench_dns,
    host,
    needs_network,
    start_net,
    wait_for,
)
from test_scpi_diag import MIN_STACK_WORDS, stacks
from test_scpi_gte import KEYWORDS

pytestmark = [pytest.mark.hardware, pytest.mark.home_assistant1, needs_network]

SERVICE = "HOME_ASSISTANT"
SENSOR = "lcdTemperature"  # THERMAL's TMP102 on LCD Board v1
PASSWORD = "Ha-Secret-53"
APP_PASSWORD = "App-Secret-53"
USERNAME = "gte-user"
REFUSED, UNREACHABLE, NO_HOST = 1201, 1202, 1203
KEEP_ALIVE = 10  # s
CONNECT_TIMEOUT = 15  # s from enabling (or an address) to CONNECT
HEAP_SHARE = 6 * 1024  # B: 256 entity records of 20 B, measured 5,432 B (#53)
NOT_EXPORTED = {"OSS_LICENCES"}
SECRETS = {("HOME_ASSISTANT", "password"), ("WEB", "password"), (APP, "password")}

# #16's icon table
ICONS = {
    "°C": "mdi:thermometer",
    "°F": "mdi:thermometer",
    "V": "mdi:flash-triangle",
    "A": "mdi:current-dc",
    "W": "mdi:lightning-bolt",
    "rpm": "mdi:fan",
}


# ---------------------------------------------------------------- helpers


@dataclass
class Entity:
    """One discovery message, as the broker holds it."""

    topic: str
    component: str  # sensor or binary_sensor
    config: dict

    @property
    def unique_id(self) -> str:
        return self.config["unique_id"]


class Ha:
    """The test Application on the bench network, with a broker of its own."""

    def __init__(self, net: Net, broker: Broker):
        self.net, self.broker = net, broker
        self.s = net.usb

    @property
    def device(self) -> str:
        return "gte_" + self.net.mac.replace(":", "").lower()

    def par(self, name: str) -> str:
        return self.s.parameter(SERVICE, name)

    def set(self, name: str, value: str):
        self.s.set_parameter(SERVICE, name, value)

    def status(self, name: str) -> str:
        return self.s.status(SERVICE, name).strip('"')

    def enable(self, interval: int = 1, password: str = PASSWORD, port: int = 0):
        """Point it at the broker and turn it on."""
        enable_export(self.s, port or self.broker.port, interval, USERNAME, password)

    def connected(self, after: int = 0):
        """Wait for a connection and its full publish (the last discovery message
        and every state, then `online`)."""
        session = self.broker.wait_connected(CONNECT_TIMEOUT, after)
        self.broker.wait_message(
            f"{self.device}/availability",
            30,
            since=session.connect.at if session.connect else 0,
            payload=b"online",
        )
        return session

    def entities(self, prefix: str = "homeassistant") -> dict[str, Entity]:
        """Retained discovery messages under `prefix`, by unique id."""
        out = {}
        pattern = re.compile(
            rf"{re.escape(prefix)}/(sensor|binary_sensor)/{self.device}/([^/]+)/config"
        )
        with self.broker.lock:
            retained = dict(self.broker.retained)
        for topic, payload in retained.items():
            m = pattern.fullmatch(topic)
            if m:
                e = Entity(topic, m.group(1), json.loads(payload))
                out[e.unique_id] = e
        return out

    def entity(self, service: str, field: str) -> Entity:
        uid = f"{self.device}_{service.lower()}_{field}"
        found = self.entities()
        assert uid in found, f"no entity {uid}"
        return found[uid]

    def state(self, service: str, field: str) -> str | None:
        topic = self.entity(service, field).config["state_topic"]
        with self.broker.lock:
            payload = self.broker.retained.get(topic)
        return None if payload is None else payload.decode()

    def wait_state(self, service: str, field: str, want: str, timeout: float = 5):
        topic = self.entity(service, field).config["state_topic"]
        return self.broker.wait(
            f"{topic} = {want}",
            lambda: self.broker.retained.get(topic) == want.encode(),
            timeout,
        )


def enable_export(
    s, port: int, interval: int = 1, username: str = "", password: str = ""
):
    """Point HOME_ASSISTANT at a broker on this PC and turn it on."""
    s.set_parameter(SERVICE, "brokerHost", f'"{host().ip}"')
    s.set_parameter(SERVICE, "brokerPort", str(port))
    s.set_parameter(SERVICE, "username", f'"{username}"')
    s.set_parameter(SERVICE, "password", f'"{password}"')
    s.set_parameter(SERVICE, "publishInterval", str(interval))
    s.set_parameter(SERVICE, "enabled", "ON")


@pytest.fixture
def broker():
    b = Broker(host().ip)
    yield b
    b.close()


@pytest.fixture
def ha(scpi_board, uart, broker) -> Ha:
    """The test Application (RAM config) with an address, DIAG unlocked."""
    return Ha(start_net(scpi_board, uart), broker)


def quoted_list(reply: str) -> list[str]:
    return [x for x in re.findall(r'"([^"]*)"', reply) if x]


def catalog(s) -> Iterator[tuple[str, str, list[str]]]:
    """(service, "STAT" or "PAR", ids) for each exported Service, from SCPI; the
    ids include Secret ones."""
    for service in quoted_list(s.query("SYST:GTE:CAT?")):
        if service in NOT_EXPORTED:
            continue
        for header in ("STAT", "PAR"):
            yield service, header, quoted_list(
                s.query(f'SYST:GTE:{header}:CAT? "{service}"')
            )


def exported(s) -> list[tuple[str, str, str]]:
    """(service, kind, id) for everything that should be an entity, from SCPI."""
    return [
        (service, "status" if header == "STAT" else "parameter", fid)
        for service, header, ids in catalog(s)
        for fid in ids
        if (service, fid) not in SECRETS
    ]


def scpi_text(reply: str) -> str:
    """A SCPI reply as HA should show it: strings unquoted."""
    if len(reply) >= 2 and reply[0] == reply[-1] == '"':
        return reply[1:-1].replace('""', '"')
    return reply


def expected_state(s, service: str, kind: str, field: str, e: Entity) -> str:
    """What the entity's state should be, from SCPI and the entity's kind."""
    if kind == "status":
        reply = s.status(service, field)
    else:
        reply = s.parameter(service, field)
    if e.component == "binary_sensor":
        assert reply in ("0", "1"), f"{service} {field} is not a boolean: {reply}"
        return "ON" if reply == "1" else "OFF"
    unit = e.config.get("unit_of_measurement", "")
    if unit in ("°C", "°F"):
        return str(round(float(reply)))
    return scpi_text(reply)


def wait_connection(ha: Ha, want: str, timeout: float = CONNECT_TIMEOUT):
    """Wait for HOME_ASSISTANT's connection Status Value."""
    seen = []

    def reached() -> bool:
        now = ha.status("connection")
        if not seen or seen[-1] != now:
            seen.append(now)
        return now == want

    wait_for(lambda: f"never {want}: was {seen}", reached, timeout, 0.5)


def labels_of(s) -> dict[tuple[str, str], str]:
    """(service, id) -> label, for every exported value, from SCPI."""
    labels = {}
    for service, header, ids in catalog(s):
        keyword = KEYWORDS[service][1]
        text = quoted_list(s.query(f"SYST:GTE:{keyword}:{header}:LAB?"))
        for fid, label in zip(ids, text):
            if (service, fid) not in SECRETS:
                labels[(service, fid)] = label
    return labels


def entity_names(s) -> dict[tuple[str, str], str]:
    """(service, id) -> its entity's name, "<Service> · <Label>"."""
    return {
        (svc, fid): f"{SERVICE_NAMES[svc]} · {label}"
        for (svc, fid), label in labels_of(s).items()
    }


def drain_warnings(s, *codes: int):
    """Read the error queue, which holds only these Warnings (each at least once)."""
    got = s.errors()
    assert {c for c, _ in got} == set(codes), got
    return got


# ---------------------------------------------------------------- settings


def test_parameters(scpi):
    """Reads HOME_ASSISTANT's Config Parameters over SCPI: they are the agreed settings,
    with their defaults (off, no broker host, port 1883, prefix homeassistant, every 5
    s), and the password can't be read back (-221).

    The settings were agreed in #16; the HOME_ASSISTANT Service is from issue #53. The
    broker is in the test."""
    s = scpi
    assert quoted_list(s.query(f'SYST:GTE:PAR:CAT? "{SERVICE}"')) == [
        "logLevel",
        "enabled",
        "brokerHost",
        "brokerPort",
        "username",
        "password",
        "discoveryPrefix",
        "publishInterval",
    ]
    assert s.parameter(SERVICE, "enabled") == "0"
    assert s.parameter(SERVICE, "brokerHost") == '""'
    assert s.parameter(SERVICE, "brokerPort") == "1883"
    assert s.parameter(SERVICE, "username") == '""'
    assert s.parameter(SERVICE, "discoveryPrefix") == '"homeassistant"'
    assert s.parameter(SERVICE, "publishInterval") == "5"
    s.write(f'SYST:GTE:PAR? "{SERVICE}","password"')
    assert s.expect_error(-221)
    s.set_parameter(SERVICE, "password", f'"{PASSWORD}"')


def test_disabled(ha):
    """Sets the test broker's host and port but leaves the export off, and waits 15 s:
    there is no connection at all, and the connection Status Value reads "disabled"."""
    ha.set("brokerHost", f'"{host().ip}"')
    ha.set("brokerPort", str(ha.broker.port))
    time.sleep(15)
    assert ha.broker.sessions == []
    assert ha.status("connection") == "disabled"


# ---------------------------------------------------------------- connecting


def test_connect(ha):
    """Turns the export on and reads the test broker's CONNECT: it carries the client
    id, the username and password, a 10 s keep-alive, a clean session and the Last Will
    (offline, retained); then "online" is published, retained, and there is no error."""
    ha.enable()
    session = ha.connected()
    c = session.connect
    assert c.client_id == ha.device
    assert c.username == USERNAME and c.password == PASSWORD.encode()
    assert c.keep_alive == KEEP_ALIVE
    assert c.clean_session
    assert c.will_topic == f"{ha.device}/availability"
    assert c.will_payload == b"offline" and c.will_retain
    with ha.broker.lock:
        assert ha.broker.retained[f"{ha.device}/availability"] == b"online"
    assert ha.status("connection") == "connected"
    assert ha.status("broker") == f"{host().ip}:{ha.broker.port}"
    assert ha.s.errors() == []


def test_keep_alive(ha):
    """Connects with nothing to publish for two 10 s keep-alive periods: PINGREQs keep
    the one connection up."""
    ha.enable(interval=60)
    session = ha.connected()
    time.sleep(2 * KEEP_ALIVE + 2)
    assert session.closed_at is None
    assert len(session.pings) >= 2
    assert len(ha.broker.accepted_sessions()) == 1


def test_refused(ha):
    """Has the test broker refuse the CONNECT (not authorised), then accept: the refusal
    is Warning 1201, retries come no faster than every 5 s, and once the broker accepts
    the Warning clears."""
    ha.broker.connack_code = NOT_AUTHORISED
    ha.enable()
    first = ha.broker.wait("a CONNECT", lambda: ha.broker.sessions, CONNECT_TIMEOUT)[0]
    ha.broker.wait("a second CONNECT", lambda: len(ha.broker.sessions) >= 2, 12)
    second = ha.broker.sessions[1]
    assert second.connect.at - first.connect.at >= 4.5
    assert ha.status("connection") == "refused"
    got = drain_warnings(ha.s, REFUSED)
    assert "not authorised" in got[0][1]
    ha.broker.connack_code = ACCEPTED
    ha.connected()
    assert not any(c == REFUSED for c, _ in ha.s.errors())
    assert ha.status("connection") == "connected"
    assert int(ha.s.query("STAT:QUES:COND?")) & 512 == 0, "Warning still active"


def test_unreachable(ha):
    """Turns the export on with nothing listening on the broker's port, then starts
    listening: it is Warning 1202, it keeps trying, and it connects and clears the
    Warning once the broker is there."""
    ha.broker.stop_listening()
    ha.enable(port=ha.broker.port)
    wait_connection(ha, "unreachable")
    drain_warnings(ha.s, UNREACHABLE)
    ha.broker.listen(ha.broker.port)
    ha.connected()
    assert int(ha.s.query("STAT:QUES:COND?")) & 512 == 0, "Warning still active"


def test_disabled_clears_warning(ha):
    """With the broker unreachable (Warning 1202), turns the export off: the Warning
    clears and the connection reads "disabled"."""
    ha.broker.stop_listening()
    ha.enable(port=ha.broker.port)
    wait_connection(ha, "unreachable")
    ha.s.errors()
    ha.set("enabled", "OFF")
    time.sleep(0.5)
    assert ha.status("connection") == "disabled"
    assert int(ha.s.query("STAT:QUES:COND?")) & 512 == 0, "Warning still active"


def test_enable_needs_broker_host(scpi):
    """Turns the export on with no broker host set: it is refused with -221 naming the
    broker host, and stays off."""
    scpi.write(f'SYST:GTE:PAR "{SERVICE}","enabled",ON')
    _, text = scpi.expect_error(-221)
    assert "broker host" in text
    assert scpi.parameter(SERVICE, "enabled") == "0"


def test_no_broker_host(ha):
    """Clears the broker host while connected, then sets it again: while empty there is
    no connection and Warning 1203; with a host again it connects and the Warning
    clears."""
    ha.enable()
    first = ha.connected()
    ha.set("brokerHost", '""')
    wait_connection(ha, "no broker")
    drain_warnings(ha.s, NO_HOST)
    assert ha.s.warnings_active()
    ha.set("brokerHost", f'"{host().ip}"')
    ha.connected(after=first.number)
    assert not ha.s.warnings_active(), "Warning still active"


def test_broker_hostname(ha):
    """If the bench network has DNS, gives the broker host as a name: it is looked up
    and connects, and the broker Status Value gives the address in use."""
    if bench_dns() == "0.0.0.0":
        pytest.skip("the bench network has no DNS server")
    ha.enable()
    ha.set("brokerHost", f'"{DNS_NAME}"')
    ha.connected()
    assert ha.status("broker") == f"{host().ip}:{ha.broker.port}"


# ---------------------------------------------------------------- discovery


@pytest.mark.test_app
def test_discovery_complete(ha):
    """Connects and reads the retained discovery messages: there is one per Status Value
    and non-secret Config Parameter of every Service but OSS_LICENCES, and nothing else;
    no two share an id or a name; and the entities Status Value counts them."""
    ha.enable()
    ha.connected()
    ids = [f"{ha.device}_{svc.lower()}_{fid}" for svc, _, fid in exported(ha.s)]
    want = set(ids)
    assert len(want) == len(ids), "two values of one Service share an id"
    names = [e.config["name"] for e in ha.entities().values()]
    shared = sorted({n for n in names if names.count(n) > 1})
    assert shared == [], "entities with the same name"
    got = ha.entities()
    assert set(got) == want
    for uid, e in got.items():
        service_field = uid[len(ha.device) + 1 :]  # noqa: E203
        assert e.topic.endswith(f"/{ha.device}/{service_field}/config")
    assert int(ha.status("entities")) == len(want)


@pytest.mark.test_app
def test_discovery_payload(ha):
    """Reads every discovery message: each entity's name is "<Service> · <Label>", with
    its ids, topics, icon (a cog for a Config Parameter) and device (manufacturer M0WUT,
    model and version the Instrument's, named after the hostname), and none can be
    written to."""
    ha.enable()
    ha.connected()
    hostname = ha.net.par("hostname").strip('"')
    labels = labels_of(ha.s)
    exported_ids = exported(ha.s)
    for uid, e in ha.entities().items():
        c = e.config
        service, fid = next(
            (svc, f) for (svc, f) in labels if uid == f"{ha.device}_{svc.lower()}_{f}"
        )
        assert c["name"] == f"{SERVICE_NAMES[service]} · {labels[(service, fid)]}"
        assert c["state_topic"] == f"{ha.device}/{service.lower()}/{fid}"
        assert c["availability_topic"] == f"{ha.device}/availability"
        assert "command_topic" not in c
        kinds = {k for (svc, k, f) in exported_ids if (svc, f) == (service, fid)}
        if kinds == {"parameter"}:
            assert c["icon"] == "mdi:cog", uid
        else:
            assert c["icon"].startswith("mdi:") and c["icon"] != "mdi:cog", uid
        assert c["device"] == {
            "identifiers": [ha.device],
            "manufacturer": "M0WUT",
            "model": product(),
            "sw_version": app_version(),
            "name": hostname,
        }
        if e.component == "binary_sensor":
            assert c["payload_on"] == "ON" and c["payload_off"] == "OFF"


@pytest.mark.test_app
def test_entity_kinds(ha):
    """Reads the discovery messages of chosen values: booleans are binary sensors;
    temperatures have their unit, a device class and a state class; bytes have their
    unit and class; and Config Parameters have the cog icon and no device or state
    class."""
    ha.enable()
    ha.connected()
    warning = ha.entity("THERMAL", "warningTemperature")
    assert warning.component == "binary_sensor"
    assert warning.config["icon"] == "mdi:toggle-switch-outline"
    t = ha.entity("THERMAL", SENSOR).config
    assert t["unit_of_measurement"] == "°C"
    assert t["device_class"] == "temperature"
    assert t["state_class"] == "measurement"
    assert t["icon"] == "mdi:thermometer"
    used = ha.entity("STORAGE", "sdBytesUsed").config
    assert used["icon"] == "mdi:harddisk" and used["unit_of_measurement"] == "B"
    assert used["device_class"] == "data_size"
    mac = ha.entity("NETWORK", "mac")
    assert mac.component == "sensor" and mac.config["icon"] == "mdi:information-outline"
    assert "unit_of_measurement" not in mac.config
    for fid in ("count", "gain", "enabled", "name", "mode", "address"):
        e = ha.entity(APP, fid)
        kind = "binary_sensor" if fid == "enabled" else "sensor"
        assert e.component == kind and e.config["icon"] == "mdi:cog", fid
        assert "device_class" not in e.config and "state_class" not in e.config
    assert ha.entity(APP, "gain").config["unit_of_measurement"] == "dB"


@pytest.mark.test_app
@pytest.mark.needs_boards("io")
def test_power_and_fan_icons(ha):
    """With an IO Board fitted, reads the discovery messages: voltage, current, power
    and fan speed entities exist, each with its own icon."""
    ha.enable()
    ha.connected()
    seen = {e.config.get("unit_of_measurement") for e in ha.entities().values()}
    missing = [unit for unit in ("V", "A", "W", "rpm") if unit not in seen]
    if missing:
        pytest.fail(f"no entities in {missing}")
    for e in ha.entities().values():
        unit = e.config.get("unit_of_measurement")
        if unit in ICONS and e.config["icon"] != "mdi:cog":  # a Status Value
            assert e.config["icon"] == ICONS[unit], e.unique_id


@pytest.mark.test_app
def test_colour_entity(ha):
    """Sets the test Application's Colour to #123456 and connects: its entity is a
    read-only sensor with the cog icon and state "#123456", and setting #3F51B5 over
    SCPI publishes "#3F51B5".

    Issue #90: a Colour Parameter goes to Home Assistant as its "#RRGGBB" text."""
    ha.s.set_parameter(APP, "colour", '"#123456"')
    ha.enable()
    ha.connected()
    e = ha.entity(APP, "colour")
    assert (e.component, e.config["icon"]) == ("sensor", "mdi:cog")
    assert "command_topic" not in e.config
    assert ha.state(APP, "colour") == "#123456"
    ha.s.set_parameter(APP, "colour", '"#3F51B5"')
    ha.wait_state(APP, "colour", "#3F51B5")


@pytest.mark.test_app
def test_states_match_scpi(ha):
    """With the temperature faked at 31.4 °C, connects and reads every entity's retained
    state: each is the value SCPI gives (temperatures in whole degrees, so 31, booleans
    ON or OFF)."""
    ha.s.ok(f'DIAG:THER:FAKE "{SENSOR}",31.4')  # a steady temperature
    ha.enable()
    ha.connected()
    time.sleep(2)  # anything that changed since is published
    entities = ha.entities()

    def mismatches(values) -> dict:
        wrong = {}
        for service, kind, fid in values:
            e = entities[f"{ha.device}_{service.lower()}_{fid}"]
            want = expected_state(ha.s, service, kind, fid, e)
            got = ha.state(service, fid)
            if got != want:
                wrong[(service, kind, fid)] = (got, want)
        return wrong

    wrong = mismatches(exported(ha.s))
    if wrong:  # a value that changes on its own: published within an interval
        time.sleep(2)
        wrong = mismatches(wrong)
    assert wrong == {}
    assert ha.state("THERMAL", SENSOR) == "31"
    ha.s.ok("DIAG:THER:FAKE:CLE")


@pytest.mark.test_app
def test_secrets_never_sent(ha):
    """Sets the test Application's secret, connects, and reads everything sent to the
    broker: no secret Config Parameter is an entity, and no password is sent except
    HOME_ASSISTANT's own, once, in CONNECT."""
    ha.s.set_parameter(APP, "password", f'"{APP_PASSWORD}"')
    ha.enable()
    ha.connected()
    for service, fid in SECRETS:
        assert f"{ha.device}_{service.lower()}_{fid}" not in ha.entities()
    with ha.broker.lock:
        raw = bytes(ha.broker.raw)
    assert raw.count(PASSWORD.encode()) == 1  # CONNECT's password field
    assert APP_PASSWORD.encode() not in raw


@pytest.mark.test_app
def test_warning_count(ha):
    """Raises and clears a Warning while connected: CORE's active Warning count entity
    goes from 0 to 1 and back to 0."""
    ha.enable()
    ha.connected()
    assert ha.state("CORE", "activeWarnings") == "0"
    ha.s.warn(1)
    ha.wait_state("CORE", "activeWarnings", "1", 3)
    ha.s.ok("TEST:WARN:CLE 1")
    ha.wait_state("CORE", "activeWarnings", "0", 3)


# ---------------------------------------------------------------- publishing


@pytest.mark.test_app
def test_publish_on_change(ha):
    """With a 2 s publish interval, changes Count over SCPI: it is published once,
    retained, within the interval, and values that didn't change aren't published again.
    """
    ha.enable(interval=2)
    ha.connected()
    time.sleep(3)
    since = time.time()
    ha.s.set_parameter(APP, "count", "35")
    topic = ha.entity(APP, "count").config["state_topic"]
    m = ha.broker.wait_message(topic, 3, since=since, payload=b"35")
    assert m.retain
    time.sleep(3)
    still = {
        x.topic
        for x in ha.broker.published(since=since)
        if not x.topic.startswith("homeassistant/")
    }
    assert ha.entity(APP, "gain").config["state_topic"] not in still
    assert ha.entity(APP, "name").config["state_topic"] not in still
    assert len(ha.broker.published(topic, since=since)) == 1


def test_rate_limit(ha):
    """With a 2 s publish interval, changes the temperature every 200 ms for 8 s, then
    to 42: it is published at most once per interval, and 42 within an interval of the
    last change."""
    ha.enable(interval=2)
    ha.connected()
    topic = ha.entity("THERMAL", SENSOR).config["state_topic"]
    since = time.time()
    for i in range(40):  # 8 s of a new whole degree every 200 ms
        ha.s.ok(f'DIAG:THER:FAKE "{SENSOR}",{20 + i % 10}')
        time.sleep(0.2)
    ha.s.ok(f'DIAG:THER:FAKE "{SENSOR}",42')
    last_change = time.time()
    ha.broker.wait_message(topic, 4, since=last_change - 0.1, payload=b"42")
    times = [m.at for m in ha.broker.published(topic, since=since)]
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert gaps and min(gaps) >= 1.8, gaps
    assert len(times) <= 6
    ha.s.ok("DIAG:THER:FAKE:CLE")


def test_change_threshold(ha):
    """Fakes the temperature at 30.2 °C, then 30.4 and 31.2: as temperatures are
    published in whole degrees, 30.4 isn't published and 31.2 is, as 31."""
    ha.s.ok(f'DIAG:THER:FAKE "{SENSOR}",30.2')
    ha.enable(interval=1)
    ha.connected()
    ha.wait_state("THERMAL", SENSOR, "30")
    topic = ha.entity("THERMAL", SENSOR).config["state_topic"]
    since = time.time()
    ha.s.ok(f'DIAG:THER:FAKE "{SENSOR}",30.4')
    time.sleep(3)
    assert ha.broker.published(topic, since=since) == []
    ha.s.ok(f'DIAG:THER:FAKE "{SENSOR}",31.2')
    ha.broker.wait_message(topic, 3, since=since, payload=b"31")
    ha.s.ok("DIAG:THER:FAKE:CLE")


# ---------------------------------------------------------------- reconnecting


def full_publish(ha: Ha, since: float) -> set[str]:
    """Topics published since `since`."""
    return {m.topic for m in ha.broker.published(since=since)}


def test_reconnect(ha):
    """Has the test broker drop the connection: the board reconnects and publishes every
    discovery message and state again."""
    ha.enable()
    first = ha.connected()
    count = len(ha.entities())
    since = time.time()
    ha.broker.drop()
    ha.connected(after=first.number)
    topics = full_publish(ha, since)
    for e in ha.entities().values():
        assert e.topic in topics
        assert e.config["state_topic"] in topics
    assert len(ha.entities()) == count


def test_link_loss(ha):
    """Takes the Ethernet link down for 3 s and brings it back: the board reconnects and
    publishes every discovery message again."""
    ha.enable()
    first = ha.connected()
    ha.s.ok("DIAG:NETW:LINK 0")
    time.sleep(3)
    since = time.time()
    ha.s.ok("DIAG:NETW:LINK 1")
    ha.connected(after=first.number)
    topics = full_publish(ha, since)
    for e in ha.entities().values():
        assert e.topic in topics


def assert_ended_cleanly(ha: Ha, session: Session):
    """The board ended this connection itself: it published "offline", then sent MQTT's
    DISCONNECT."""
    ha.broker.wait("the disconnect", lambda: session.closed_at, 5)
    assert session.disconnected
    offline = ha.broker.published(f"{ha.device}/availability")
    assert any(
        m.payload == b"offline" and m.connection == session.number for m in offline
    )


def test_discovery_prefix_change(ha):
    """Changes the discovery prefix to gte-test while connected: with no restart, the
    board publishes "offline", ends the connection cleanly, connects again and
    rediscovers every entity under the new prefix."""
    ha.enable()
    first = ha.connected()
    ha.set("discoveryPrefix", '"gte-test"')
    ha.connected(after=first.number)
    assert_ended_cleanly(ha, first)
    assert len(ha.entities("gte-test")) == len(ha.entities()) > 0


def test_username_change(ha):
    """Changes the MQTT username while connected: with no restart, the board publishes
    "offline", ends the connection cleanly, and connects again with the new username."""
    ha.enable()
    first = ha.connected()
    ha.set("username", '"another-user"')
    second = ha.connected(after=first.number)
    assert_ended_cleanly(ha, first)
    assert second.connect.username == "another-user"


def test_broker_port_change(ha):
    """Changes the broker port to a second broker's while connected: with no restart,
    the board publishes "offline", ends the old connection cleanly, and connects to the
    second broker."""
    ha.enable()
    first = ha.connected()
    other = Broker(host().ip)
    try:
        ha.set("brokerPort", str(other.port))
        other.wait_connected(CONNECT_TIMEOUT)
        assert_ended_cleanly(ha, first)
    finally:
        other.close()


def test_disable(ha):
    """Turns the export off, waits 7 s, then turns it on: off publishes "offline" and
    disconnects cleanly, with no reconnecting; on connects again."""
    ha.enable()
    first = ha.connected()
    ha.set("enabled", "OFF")
    ha.broker.wait("the disconnect", lambda: first.closed_at, 5)
    assert first.disconnected
    with ha.broker.lock:
        assert ha.broker.retained[f"{ha.device}/availability"] == b"offline"
    time.sleep(7)
    assert len(ha.broker.sessions) == 1
    assert ha.status("connection") == "disabled"
    ha.set("enabled", "ON")
    ha.connected(after=first.number)


def test_hostname(scpi_board, uart, broker):
    """With the real EEPROM, changes the hostname and restarts: the Home Assistant
    device is named after the new hostname, and the unique ids stay the same."""
    ha = Ha(start_net(scpi_board, uart, env=TEST_ENV), broker)
    ha.enable()
    first = ha.connected()
    before = set(ha.entities())
    ha.net.set("hostname", '"gte-renamed"')
    uart.clear()
    ha.s.write("SYST:REB")
    s = reopen(uart, ha.s)
    ha.s = ha.net.usb = s
    ha.connected(after=first.number)
    entities = ha.entities()
    assert set(entities) == before
    for e in entities.values():
        assert e.config["device"]["name"] == "gte-renamed"


def test_temperature_unit(ha):
    """With the temperature faked at 30 °C, sets THERMAL to Fahrenheit: temperatures are
    rediscovered in °F and published in whole °F (86 for the reading, 122 for the
    warning temperature)."""
    ha.s.ok(f'DIAG:THER:FAKE "{SENSOR}",30')
    ha.enable()
    ha.connected()
    ha.wait_state("THERMAL", SENSOR, "30")
    ha.s.set_parameter("THERMAL", "temperatureUnit", "FAHRENHEIT")
    topic = ha.entity("THERMAL", SENSOR).topic
    ha.broker.wait(
        "°F rediscovery",
        lambda: json.loads(ha.broker.retained[topic])["unit_of_measurement"] == "°F",
        5,
    )
    ha.wait_state("THERMAL", SENSOR, "86")
    warning = ha.entity("THERMAL", f"{SENSOR}Warning")
    assert warning.config["unit_of_measurement"] == "°F"
    ha.wait_state("THERMAL", f"{SENSOR}Warning", "122")
    ha.s.set_parameter("THERMAL", "temperatureUnit", "CELSIUS")
    ha.s.ok("DIAG:THER:FAKE:CLE")


def test_status_values(ha):
    """Reads HOME_ASSISTANT's own Status Values before and after connecting: connection,
    broker and entities read "disabled", "", 0, then the broker's address and the number
    of entities."""
    assert quoted_list(ha.s.query(f'SYST:GTE:STAT:CAT? "{SERVICE}"')) == [
        "connection",
        "broker",
        "entities",
    ]
    assert ha.status("connection") == "disabled"
    assert ha.status("broker") == ""
    assert ha.status("entities") == "0"
    ha.enable()
    ha.connected()
    assert ha.status("broker") == f"{host().ip}:{ha.broker.port}"
    assert int(ha.status("entities")) == len(ha.entities())


def test_memory(ha):
    """Connects, has the broker drop the connection and reconnects (two full publishes),
    then reads the stack and heap: the HOME_ASSISTANT task has at least 64 words of
    stack never used, and its entity records take no more than 6 KiB of the heap.

    The limit is from the 5,432 B measured for #53."""
    before = int(ha.s.status("CORE", "heapFree"))
    ha.enable()
    first = ha.connected()
    ha.broker.drop()
    ha.connected(after=first.number)
    words = stacks(ha.s)[SERVICE]
    used = before - int(ha.s.status("CORE", "heapFree"))
    print(f"{SERVICE}: {words} stack words never used, {used} B of heap")
    assert words >= MIN_STACK_WORDS
    assert used <= HEAP_SHARE


# ---------------------------------------------------------------- a real Home Assistant
# Against Home Assistant itself (the home_assistant_server fixture: Docker, once per
# session), through Mosquitto: does HA accept every discovery message, as one device,
# and show each kind of value as it should? HA shows each entity's name after its
# device's (the hostname).

REAL_TIMEOUT = 60  # s for every entity to reach Home Assistant


class RealHa:
    """The test Application exporting to the real Home Assistant."""

    def __init__(self, net: Net, server):
        self.net, self.server, self.s = net, server, net.usb
        self.hostname = net.par("hostname").strip('"')
        self.names = entity_names(self.s)  # (service, id) -> our entity name

    def by_name(self) -> dict[str, dict]:
        """MQTT entities' states by HA's friendly name."""
        return {
            e["attributes"].get("friendly_name", ""): e
            for e in self.server.entities().values()
        }

    def entity(self, service: str, field: str) -> dict:
        """One value's entity, as HA shows it."""
        name = f"{self.hostname} {self.names[(service, field)]}"
        found = self.by_name()
        assert name in found, f"no entity {name!r} in Home Assistant"
        return found[name]

    def wait_state(self, service: str, field: str, want: str, timeout: float = 10):
        def state() -> str:
            return self.entity(service, field)["state"]

        wait_for(
            lambda: f"{service} {field}: {state()!r}, not {want!r}, in HA",
            lambda: state() == want,
            timeout,
            0.5,
        )


@pytest.fixture
def real(scpi_board, uart, home_assistant_server) -> RealHa:
    """The test Application exporting to the real Home Assistant, every entity there."""
    from ha_server import MQTT_PORT

    net = start_net(scpi_board, uart)
    s = net.usb
    enable_export(s, MQTT_PORT)
    r = RealHa(net, home_assistant_server)
    names = {f"{r.hostname} {n}" for n in r.names.values()}

    def available() -> set[str]:
        return {n for n, e in r.by_name().items() if e["state"] != "unavailable"}

    def missing() -> str:
        gone = sorted(names - available())
        return (
            f"{len(gone)} of {len(names)} entities in Home Assistant, e.g. "
            f"{gone[:5]}; GTE connection {s.status(SERVICE, 'connection')}, "
            f"entities {s.status(SERVICE, 'entities')}; "
            f"HA's MQTT log: {r.server.errors()[-10:]}; "
            f"HA has {len(r.by_name())} MQTT entities, e.g. "
            f"{sorted(r.by_name())[:5]}"
        )

    wait_for(missing, lambda: names <= available(), REAL_TIMEOUT, 1)
    return r


@pytest.mark.test_app
def test_real_entities(real):
    """Exports to a real Home Assistant server: it accepts every discovery message,
    making exactly one entity per exported value, each named after the device and then
    "<Service> · <Label>", with nothing about MQTT in its log."""
    found = real.by_name()
    assert set(found) == {f"{real.hostname} {n}" for n in real.names.values()}
    assert real.server.errors() == []


@pytest.mark.test_app
def test_real_device(real):
    """Exports to a real Home Assistant server: every entity is on one device, with id
    gte_<mac>, manufacturer M0WUT, the Instrument's model and version, named after the
    hostname."""
    mac = real.net.mac.replace(":", "").lower()
    devices = set()
    for e in real.by_name().values():
        entity_id = e["entity_id"]
        devices.add(
            json.dumps(
                {
                    "identifiers": real.server.render(
                        f"{{{{ device_attr('{entity_id}', 'identifiers') | list "
                        "| map('list') | list | tojson }}"
                    ),
                    **real.server.device(entity_id),
                },
                sort_keys=True,
            )
        )
    assert [json.loads(d) for d in devices] == [
        {
            "identifiers": [["mqtt", f"gte_{mac}"]],
            "name": real.hostname,
            "manufacturer": "M0WUT",
            "model": product(),
            "sw_version": app_version(),
        }
    ]


@dataclass
class Kind:
    """One value of a kind, as Home Assistant should show it. None: the attribute
    must be absent. A state in braces is the value's SCPI value."""

    service: str
    id: str
    domain: str
    state: str
    icon: str
    unit: str | None = None
    device_class: str | None = None


KINDS = {
    "boolean status": Kind(
        APP, "ready", "binary_sensor", "on", "mdi:toggle-switch-outline"
    ),
    "integer status": Kind("THERMAL", "fans", "sensor", "0", "mdi:information-outline"),
    "bytes status": Kind(
        APP, "dataUsed", "sensor", "1288490188", "mdi:harddisk", "B", "data_size"
    ),
    "temperature status": Kind(
        APP, "temperature", "sensor", "24", "mdi:thermometer", "°C", "temperature"
    ),
    "text status": Kind(APP, "label", "sensor", "TEST", "mdi:information-outline"),
    "integer parameter": Kind(APP, "count", "sensor", "{count}", "mdi:cog"),
    "float parameter": Kind(APP, "gain", "sensor", "{gain}", "mdi:cog", "dB"),
    "boolean parameter": Kind(APP, "enabled", "binary_sensor", "{enabled}", "mdi:cog"),
    "text parameter": Kind(APP, "name", "sensor", "{name}", "mdi:cog"),
    "enumeration parameter": Kind(APP, "mode", "sensor", "{mode}", "mdi:cog"),
    "IP address parameter": Kind(APP, "address", "sensor", "{address}", "mdi:cog"),
    "temperature parameter": Kind(
        "THERMAL", f"{SENSOR}Warning", "sensor", "50", "mdi:cog", "°C"
    ),
}


@pytest.mark.test_app
@pytest.mark.parametrize("kind", KINDS)
def test_real_value_kinds(real, kind):
    """Exports to a real Home Assistant server and reads the entity below: its domain,
    state, unit, device class, state class (measurement for a numeric Status Value) and
    icon are as shown. A Config Parameter's state is its SCPI value.

    | Case | Value | Domain | State | Unit and device class | Icon |
    |---|---|---|---|---|---|
    | boolean status | ready | binary_sensor | on | - | toggle-switch-outline |
    | integer status | THERMAL fans | sensor | 0 | - | information-outline |
    | bytes status | dataUsed | sensor | 1288490188 | B, data_size | harddisk |
    | temperature status | temperature | sensor | 24 | °C, temperature | thermometer |
    | text status | label | sensor | TEST | - | information-outline |
    | integer parameter | count | sensor | its SCPI value | - | cog |
    | float parameter | gain | sensor | its SCPI value | dB | cog |
    | boolean parameter | enabled | binary_sensor | on or off | - | cog |
    | text parameter | name | sensor | its SCPI value | - | cog |
    | enumeration parameter | mode | sensor | its SCPI value | - | cog |
    | IP address parameter | address | sensor | its SCPI value | - | cog |
    | temperature parameter | LCD Board warning | sensor | 50 | °C | cog |
    """
    k = KINDS[kind]
    service, fid, domain, state = k.service, k.id, k.domain, k.state
    if "{" in state:
        reply = scpi_text(real.s.parameter(service, fid))
        state = state.format(
            **{
                fid: (
                    {"1": "on", "0": "off"}[reply]
                    if domain == "binary_sensor"
                    else reply
                )
            }
        )
    e = real.entity(service, fid)
    a = e["attributes"]
    assert e["entity_id"].split(".")[0] == domain
    assert e["state"] == state
    assert a.get("unit_of_measurement") == k.unit
    assert a.get("device_class") == k.device_class
    numeric_status = kind in ("integer status", "bytes status", "temperature status")
    assert a.get("state_class") == ("measurement" if numeric_status else None)
    assert a.get("icon") == k.icon


@pytest.mark.test_app
def test_real_values(real):
    """Exports to a real Home Assistant server and changes values over SCPI: the
    temperature (33.4 °C shown as 33), Count, and the active Warning count all reach it.
    """
    s = real.s
    s.ok(f'DIAG:THER:FAKE "{SENSOR}",33.4')
    real.wait_state("THERMAL", SENSOR, "33")
    s.set_parameter(APP, "count", "35")
    real.wait_state(APP, "count", "35")
    s.warn(1)
    real.wait_state("CORE", "activeWarnings", "1")
    s.ok("TEST:WARN:CLE 1")
    real.wait_state("CORE", "activeWarnings", "0")
    s.ok("DIAG:THER:FAKE:CLE")
    assert real.server.errors() == []


@pytest.mark.test_app
def test_real_unavailable(real):
    """Exports to a real Home Assistant server, takes the Ethernet link down, then
    brings it back: the broker publishes the Last Will and every entity goes
    unavailable, then every entity is available again."""
    s = real.s

    def states() -> set[str]:
        return {e["state"] for e in real.by_name().values()}

    s.ok("DIAG:NETW:LINK 0")
    wait_for("every entity unavailable", lambda: states() == {"unavailable"}, 40, 1)
    s.ok("DIAG:NETW:LINK 1")
    wait_for(
        "every entity back",
        lambda: "unavailable" not in states(),
        REAL_TIMEOUT,
        1,
    )
