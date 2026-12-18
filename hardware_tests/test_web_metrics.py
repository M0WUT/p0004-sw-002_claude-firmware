"""GET /metrics (issue #84): every Status Value for Prometheus, checked against SCPI.

The names come from scripts/gte_metrics.py, which the Grafana dashboard is built from,
so these tests also check that the dashboard asks for the names the firmware gives.
"""

import math
import sys

import pytest
from prometheus_client.parser import text_string_to_metric_families

from gte_fixtures import REPO
from net_common import needs_network
from test_thermal import wait_status
from web_common import web

sys.path.insert(0, str(REPO / "scripts"))
from gte_metrics import (  # noqa: E402
    SKIPPED_SERVICES,
    metric_name,
    metric_value,
)

__all__ = ["web"]  # fixtures
pytestmark = [pytest.mark.hardware, pytest.mark.web1, needs_network]

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


def scrape(web) -> dict:
    """GET /metrics, parsed: {name: family}."""
    r = web.http.get("/metrics")
    assert r.status == 200, r
    assert r.headers["content-type"] == CONTENT_TYPE
    families = {}
    for f in text_string_to_metric_families(r.body.decode()):
        assert f.name not in families, f"{f.name} twice"
        families[f.name] = f
    return families


def scpi_values(web, wanted: dict) -> dict:
    """SYSTem:GTE:STATus? for every (service, value) in `wanted`."""
    return {
        name: web.usb.status(service, v["id"]) for name, (service, v) in wanted.items()
    }


def unquote(reply: str) -> str:
    assert reply.startswith('"') and reply.endswith('"'), reply
    return reply[1:-1].replace('""', '"')


def tolerance(scpi: str, value: dict) -> float:
    """Half the last digit SCPI shows, in the metric's unit."""
    decimals = len(scpi.split(".")[1]) if "." in scpi else 0
    half = metric_value(value, f"{0.5 * 10**-decimals}") - metric_value(value, "0")
    return abs(half) * 1.001 + 1e-9  # and float32's rounding


def test_every_status_value(web):
    """Reads GET /metrics and every Status Value over SCPI: each Status Value but the
    licence rows is there once, as a gauge named from its Service and id, with the
    board's serial, and equals what SCPI reads (a text as its value label, a boolean as
    0 or 1).

    A Status Value that changes between the two SCPI reads around the scrape (free heap,
    say) is checked for its name and type only.
    """
    services = web.http.read("/api/services")["services"]
    serial = web.http.read("/api/system")["serial"]
    wanted = {}
    for s in services:
        if s["name"] in SKIPPED_SERVICES:
            continue
        for v in s["status"]:
            name = metric_name(s["name"], v)
            assert name not in wanted, f"{name}: two Status Values"
            wanted[name] = (s["name"], v)
    before = scpi_values(web, wanted)
    families = scrape(web)
    after = scpi_values(web, wanted)
    assert sorted(families) == sorted(wanted)
    for name, (service, v) in wanted.items():
        f = families[name]
        assert f.type == "gauge", name
        assert f.documentation.startswith(v["label"]), name
        assert len(f.samples) == 1, name
        sample = f.samples[0]
        assert sample.labels["serial"] == serial, name
        if before[name] != after[name]:
            continue  # changing
        if v["type"] == "text":
            assert sample.labels == {"serial": serial, "value": unquote(after[name])}
            assert sample.value == 1, name
        else:
            assert sample.labels == {"serial": serial}, name
            want = metric_value(v, after[name])
            assert abs(sample.value - want) <= tolerance(after[name], v), (
                name,
                sample.value,
                after[name],
            )


@pytest.mark.test_app
def test_test_application(web):
    """Reads GET /metrics for the test Application's fixed Status Values: data used is
    1288490188 bytes, temperature 23.5 °C, ready 1 and label "TEST"."""
    families = scrape(web)

    def value(name: str):
        return families[name].samples[0]

    assert value("gte_application_test_data_used_bytes").value == 1288490188
    assert value("gte_application_test_temperature_celsius").value == 23.5
    assert value("gte_application_test_ready").value == 1
    assert value("gte_application_test_label_info").labels["value"] == "TEST"


@pytest.mark.test_app
def test_not_a_number(web):
    """Makes the test Application's temperature not a number over SCPI (TEST:NAN 1):
    GET /metrics gives it as NaN, which Prometheus accepts."""
    web.usb.ok("TEST:NAN 1")
    try:
        sample = scrape(web)["gte_application_test_temperature_celsius"].samples[0]
        assert math.isnan(sample.value)
    finally:
        web.usb.ok("TEST:NAN 0")


def test_fahrenheit(web):
    """Sets THERMAL's temperature unit to FAHRENHEIT and fakes the LCD Board's sensor at
    45 °C (below its warning temperature): SCPI reads 113 °F, and GET /metrics still
    gives gte_thermal_lcd_temperature_celsius as 45, so the name never changes with the
    unit.
    """
    s = web.usb
    s.set_parameter("THERMAL", "temperatureUnit", "FAHRENHEIT")
    s.ok('DIAG:THER:FAKE "lcdTemperature",45')
    try:
        wait_status(s, "lcdTemperature", "113.0")
        name = "gte_thermal_lcd_temperature_celsius"
        f = scrape(web)[name]
        assert abs(f.samples[0].value - 45) <= 0.1
        assert "°" not in f.documentation
    finally:
        s.ok("DIAG:THER:FAKE:CLE")
        s.set_parameter("THERMAL", "temperatureUnit", "CELSIUS")
