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
from dataclasses import dataclass

import pytest

from conftest import APP, TEST_ENV, TEST_PRODUCT, TEST_VERSION, reopen
from mqtt_common import ACCEPTED, NOT_AUTHORISED, Broker
from net_common import DNS_NAME, Net, bench_dns, host, needs_network, start_net
from test_scpi_diag import MIN_STACK_WORDS, stacks

pytestmark = [pytest.mark.hardware, pytest.mark.home_assistant1, needs_network]

SERVICE = "HOME_ASSISTANT"
SENSOR = "lcdTemperature"  # THERMAL's TMP102 on LCD Board v1
PASSWORD = "Ha-Secret-53"
APP_PASSWORD = "App-Secret-53"
USERNAME = "gte-user"
REFUSED, UNREACHABLE = 1201, 1202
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
        self.set("brokerHost", f'"{host().ip}"')
        self.set("brokerPort", str(port or self.broker.port))
        self.set("username", f'"{USERNAME}"')
        self.set("password", f'"{password}"')
        self.set("publishInterval", str(interval))
        self.set("enabled", "ON")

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


def exported(s) -> list[tuple[str, str, str]]:
    """(service, kind, id) for everything that should be an entity, from SCPI."""
    out = []
    for service in quoted_list(s.query("SYST:GTE:CAT?")):
        if service in NOT_EXPORTED:
            continue
        for sid in quoted_list(s.query(f'SYST:GTE:STAT:CAT? "{service}"')):
            out.append((service, "status", sid))
        for pid in quoted_list(s.query(f'SYST:GTE:PAR:CAT? "{service}"')):
            if (service, pid) not in SECRETS:
                out.append((service, "parameter", pid))
    return out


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
    deadline = time.time() + timeout
    seen = []
    while (now := ha.status("connection")) != want:
        if not seen or seen[-1] != now:
            seen.append(now)
        assert time.time() < deadline, f"never {want}: was {seen}"
        time.sleep(0.5)


def labels_of(s) -> dict[tuple[str, str], str]:
    """(service, id) -> label, for every exported value, from SCPI."""
    labels = {}
    for service in quoted_list(s.query("SYST:GTE:CAT?")):
        if service in NOT_EXPORTED:
            continue
        keyword = SERVICE_KEYWORDS[service]
        for header in ("STAT", "PAR"):
            ids = quoted_list(s.query(f'SYST:GTE:{header}:CAT? "{service}"'))
            text = quoted_list(s.query(f"SYST:GTE:{keyword}:{header}:LAB?"))
            for fid, label in zip(ids, text):
                if (service, fid) not in SECRETS:
                    labels[(service, fid)] = label
    return labels


def entity_names(s) -> dict[tuple[str, str], str]:
    """(service, id) -> its entity's name, "<Service> · <Label>"."""
    return {
        (svc, fid): f"{DISPLAY_NAMES[svc]} · {label}"
        for (svc, fid), label in labels_of(s).items()
    }


def drain_warnings(s, *codes: int):
    """Read the error queue, which holds only these Warnings (each at least once)."""
    got = s.errors()
    assert {c for c, _ in got} == set(codes), got
    return got


# ---------------------------------------------------------------- settings


def test_parameters(scpi):
    """#16's settings with their defaults; the password is Secret."""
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
    """Set up but not enabled: no connection at all."""
    ha.set("brokerHost", f'"{host().ip}"')
    ha.set("brokerPort", str(ha.broker.port))
    time.sleep(15)
    assert ha.broker.sessions == []
    assert ha.status("connection") == "disabled"


# ---------------------------------------------------------------- connecting


def test_connect(ha):
    """CONNECT carries the client id, credentials, a keep-alive and the Last Will;
    then `online` is published, retained."""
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
    """Nothing to publish for two keep-alive periods: PINGREQs keep it up."""
    ha.enable(interval=60)
    session = ha.connected()
    time.sleep(2 * KEEP_ALIVE + 2)
    assert session.closed_at is None
    assert len(session.pings) >= 2
    assert len(ha.broker.accepted_sessions()) == 1


def test_refused(ha):
    """A refused CONNECT is Warning 1201, retried no faster than every 5 s; once the
    broker accepts, the Warning clears."""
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
    """Nothing listening on the port is Warning 1202, and it keeps trying."""
    ha.broker.stop_listening()
    ha.enable(port=ha.broker.port)
    wait_connection(ha, "unreachable")
    drain_warnings(ha.s, UNREACHABLE)
    ha.broker.listen(ha.broker.port)
    ha.connected()
    assert int(ha.s.query("STAT:QUES:COND?")) & 512 == 0, "Warning still active"


def test_disabled_clears_warning(ha):
    """Turning the export off clears its Warning: a broker that isn't used isn't
    a problem."""
    ha.broker.stop_listening()
    ha.enable(port=ha.broker.port)
    wait_connection(ha, "unreachable")
    ha.s.errors()
    ha.set("enabled", "OFF")
    time.sleep(0.5)
    assert ha.status("connection") == "disabled"
    assert int(ha.s.query("STAT:QUES:COND?")) & 512 == 0, "Warning still active"


def test_broker_hostname(ha):
    """The broker host as a name, resolved through the bench DNS; the "broker"
    Status Value gives the address in use."""
    if bench_dns() == "0.0.0.0":
        pytest.skip("the bench network has no DNS server")
    ha.enable()
    ha.set("brokerHost", f'"{DNS_NAME}"')
    ha.connected()
    assert ha.status("broker") == f"{host().ip}:{ha.broker.port}"


# ---------------------------------------------------------------- discovery


def test_discovery_complete(ha):
    """One retained discovery message per Status Value and non-secret Config
    Parameter of every Service but OSS_LICENCES, and nothing else. No two share an
    id or a name."""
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


def test_discovery_payload(ha):
    """Every entity's name, ids, topics, icon and device; read-only."""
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
        assert c["name"] == f"{DISPLAY_NAMES[service]} · {labels[(service, fid)]}"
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
            "model": TEST_PRODUCT,
            "sw_version": TEST_VERSION,
            "name": hostname,
        }
        if e.component == "binary_sensor":
            assert c["payload_on"] == "ON" and c["payload_off"] == "OFF"


def test_entity_kinds(ha):
    """Booleans are binary_sensors; temperatures have their unit, a device class and
    a state class; Config Parameters have the cog icon and no device class."""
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


@pytest.mark.needs_boards("io")
def test_power_and_fan_icons(ha):
    """Voltage, current, power and fan speed icons (no such Sensors on LCD Board
    v1)."""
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


def test_states_match_scpi(ha):
    """Every entity's retained state is the value SCPI gives (temperatures in whole
    degrees, booleans ON/OFF)."""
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


def test_secrets_never_sent(ha):
    """No Secret Config Parameter is an entity, and no password is ever sent except
    HOME_ASSISTANT's own, in CONNECT."""
    ha.s.set_parameter(APP, "password", f'"{APP_PASSWORD}"')
    ha.enable()
    ha.connected()
    for service, fid in SECRETS:
        assert f"{ha.device}_{service.lower()}_{fid}" not in ha.entities()
    with ha.broker.lock:
        raw = bytes(ha.broker.raw)
    assert raw.count(PASSWORD.encode()) == 1  # CONNECT's password field
    assert APP_PASSWORD.encode() not in raw


def test_warning_count(ha):
    """CORE's active Warning count is an entity, and follows Warnings."""
    ha.enable()
    ha.connected()
    assert ha.state("CORE", "activeWarnings") == "0"
    ha.s.warn(1)
    ha.wait_state("CORE", "activeWarnings", "1", 3)
    ha.s.ok("TEST:WARN:CLE 1")
    ha.wait_state("CORE", "activeWarnings", "0", 3)


# ---------------------------------------------------------------- publishing


def test_publish_on_change(ha):
    """A changed value is published within the interval; unchanged ones aren't
    published again."""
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
    """A value changing every 200 ms is published at most once per interval, and
    its last value within an interval of the last change."""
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
    """A temperature is published in whole degrees, so a change that doesn't move
    the whole degree isn't published."""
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
    """The broker drops the connection: the GTE reconnects and publishes everything
    again."""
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
    """The link drops and comes back: reconnect with a full publish."""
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


def test_live_settings(ha):
    """A new discovery prefix: `offline`, a clean disconnect, and everything
    discovered again under the new prefix. No restart."""
    ha.enable()
    first = ha.connected()
    ha.set("discoveryPrefix", '"gte-test"')
    second = ha.connected(after=first.number)
    assert first.disconnected
    offline = ha.broker.published(f"{ha.device}/availability", since=0)
    assert any(
        m.payload == b"offline" and m.connection == first.number for m in offline
    )
    assert len(ha.entities("gte-test")) == len(ha.entities())
    # New credentials do the same.
    ha.set("username", '"another-user"')
    third = ha.connected(after=second.number)
    assert second.disconnected
    assert third.connect.username == "another-user"
    # And a new port: a broker of its own.
    other = Broker(host().ip)
    try:
        ha.set("brokerPort", str(other.port))
        other.wait_connected(CONNECT_TIMEOUT)
        ha.broker.wait("the disconnect", lambda: third.closed_at, 5)
        assert third.disconnected
    finally:
        other.close()


def test_disable(ha):
    """Turning it off publishes `offline` and disconnects cleanly, for good; on
    again connects."""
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
    """After a hostname change and a restart, the HA device is named after the new
    hostname, and the unique ids stay the same."""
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
    """With THERMAL in Fahrenheit, temperatures are rediscovered in °F and published
    in whole °F."""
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
    """HOME_ASSISTANT's own Status Values."""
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
    """After two full publishes (connect, broker drop, reconnect), the
    HOME_ASSISTANT task has at least MIN_STACK_WORDS of its stack never used, and
    its entity records take no more than HEAP_SHARE of the heap."""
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


# Service names as #16's entity names show them, and their SCPI keywords
DISPLAY_NAMES = {
    "CORE": "Core",
    "NETWORK": "Network",
    "WEB": "Web",
    "DISPLAY": "Display",
    "UI": "User Interface",
    "THERMAL": "Thermal",
    "POWER": "Power",
    "STORAGE": "Storage",
    "USB_DEVICE": "USB Device",
    "USB_HOST": "USB Host",
    "SCPI": "SCPI",
    "HOME_ASSISTANT": "Home Assistant",
    APP: "Test Application",
    "TEST_AUX": "Test Aux",
}
SERVICE_KEYWORDS = {
    "CORE": "CORE",
    "NETWORK": "NETW",
    "WEB": "WEB",
    "DISPLAY": "DISP",
    "UI": "UI",
    "THERMAL": "THER",
    "POWER": "POW",
    "STORAGE": "STOR",
    "USB_DEVICE": "USBD",
    "USB_HOST": "USBH",
    "SCPI": "SCPI",
    "HOME_ASSISTANT": "HOME",
    APP: "APPL",
    "TEST_AUX": "AUX",
}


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
        end = time.time() + timeout
        while (got := self.entity(service, field)["state"]) != want:
            if time.time() > end:
                pytest.fail(f"{service} {field}: {got!r}, not {want!r}, in HA")
            time.sleep(0.5)


@pytest.fixture
def real(scpi_board, uart, home_assistant_server) -> RealHa:
    """The test Application exporting to the real Home Assistant, every entity there."""
    from ha_server import MQTT_PORT

    net = start_net(scpi_board, uart)
    s = net.usb
    s.set_parameter(SERVICE, "brokerHost", f'"{host().ip}"')
    s.set_parameter(SERVICE, "brokerPort", str(MQTT_PORT))
    s.set_parameter(SERVICE, "publishInterval", "1")
    s.set_parameter(SERVICE, "enabled", "ON")
    r = RealHa(net, home_assistant_server)
    names = {f"{r.hostname} {n}" for n in r.names.values()}

    def available() -> set[str]:
        return {n for n, e in r.by_name().items() if e["state"] != "unavailable"}

    deadline = time.time() + REAL_TIMEOUT
    while not names <= available():
        if time.time() > deadline:
            missing = sorted(names - available())
            pytest.fail(
                f"{len(missing)} of {len(names)} entities not in Home Assistant "
                f"within {REAL_TIMEOUT} s, e.g. {missing[:5]}; "
                f"GTE connection {s.status(SERVICE, 'connection')}, "
                f"entities {s.status(SERVICE, 'entities')}; "
                f"HA's MQTT log: {r.server.errors()[-10:]}; "
                f"HA has {len(r.by_name())} MQTT entities, e.g. "
                f"{sorted(r.by_name())[:5]}"
            )
        time.sleep(1)
    return r


def test_real_entities(real):
    """Home Assistant accepts every discovery message: exactly one entity per
    exported value, each named after its device and then "<Service> · <Label>".
    Nothing about MQTT in its log."""
    found = real.by_name()
    assert set(found) == {f"{real.hostname} {n}" for n in real.names.values()}
    assert real.server.errors() == []


def test_real_device(real):
    """Every entity is on one HA device: id gte_<mac>, manufacturer M0WUT, model
    and software version the Instrument's, named after the hostname."""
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
            "model": TEST_PRODUCT,
            "sw_version": TEST_VERSION,
        }
    ]


# One value of each kind: (service, id, HA domain, state, unit, device class, icon).
# None: the attribute must be absent.
KINDS = {
    "boolean status": (
        APP,
        "ready",
        "binary_sensor",
        "on",
        None,
        None,
        "mdi:toggle-switch-outline",
    ),
    "integer status": (
        "THERMAL",
        "fans",
        "sensor",
        "0",
        None,
        None,
        "mdi:information-outline",
    ),
    "bytes status": (
        APP,
        "dataUsed",
        "sensor",
        "1288490188",
        "B",
        "data_size",
        "mdi:harddisk",
    ),
    "temperature status": (
        APP,
        "temperature",
        "sensor",
        "24",
        "°C",
        "temperature",
        "mdi:thermometer",
    ),
    "text status": (
        APP,
        "label",
        "sensor",
        "TEST",
        None,
        None,
        "mdi:information-outline",
    ),
    "integer parameter": (APP, "count", "sensor", "{count}", None, None, "mdi:cog"),
    "float parameter": (APP, "gain", "sensor", "{gain}", "dB", None, "mdi:cog"),
    "boolean parameter": (
        APP,
        "enabled",
        "binary_sensor",
        "{enabled}",
        None,
        None,
        "mdi:cog",
    ),
    "text parameter": (APP, "name", "sensor", "{name}", None, None, "mdi:cog"),
    "enumeration parameter": (APP, "mode", "sensor", "{mode}", None, None, "mdi:cog"),
    "IP address parameter": (
        APP,
        "address",
        "sensor",
        "{address}",
        None,
        None,
        "mdi:cog",
    ),
    "temperature parameter": (
        "THERMAL",
        f"{SENSOR}Warning",
        "sensor",
        "50",
        "°C",
        None,
        "mdi:cog",
    ),
}


@pytest.mark.parametrize("kind", KINDS)
def test_real_value_kinds(real, kind):
    """Each kind of value as Home Assistant shows it: its domain, state, unit,
    device class, state class and icon. Booleans are on/off binary sensors,
    temperatures whole degrees, and Status Values with a number are measurements.
    A Config Parameter's state is its SCPI value."""
    service, fid, domain, state, unit, device_class, icon = KINDS[kind]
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
    assert a.get("unit_of_measurement") == unit
    assert a.get("device_class") == device_class
    numeric_status = kind in ("integer status", "bytes status", "temperature status")
    assert a.get("state_class") == ("measurement" if numeric_status else None)
    assert a.get("icon") == icon


def test_real_values(real):
    """Changes reach Home Assistant: a temperature in whole degrees, a Config
    Parameter, and the active Warning count."""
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


def test_real_unavailable(real):
    """The link drops: the broker publishes the Last Will and every entity goes
    unavailable. The link comes back: every entity is available again."""
    s = real.s

    def states() -> set[str]:
        return {e["state"] for e in real.by_name().values()}

    s.ok("DIAG:NETW:LINK 0")
    end = time.time() + 40
    while states() != {"unavailable"}:
        assert time.time() < end, "not every entity went unavailable"
        time.sleep(1)
    s.ok("DIAG:NETW:LINK 1")
    end = time.time() + REAL_TIMEOUT
    while "unavailable" in states():
        assert time.time() < end, "not every entity came back"
        time.sleep(1)
