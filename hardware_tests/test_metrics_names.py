"""scripts/gte_metrics.py (issue #84): metric names and the Grafana dashboard, without a
board. test_web_metrics.py checks the same names against the firmware's /metrics."""

import json
import sys

import pytest

from gte_fixtures import REPO

sys.path.insert(0, str(REPO / "scripts"))
from gte_metrics import dashboard, metric_name, metric_value  # noqa: E402

pytestmark = pytest.mark.web1


@pytest.mark.parametrize(
    "service, value, name",
    [
        (
            "CORE",
            {"id": "heapFree", "type": "integer", "unit": "B"},
            "gte_core_heap_free_bytes",
        ),
        ("CORE", {"id": "i2cCn7", "type": "text"}, "gte_core_i2c_cn7_info"),
        ("USB_HOST", {"id": "vbusFault", "type": "boolean"}, "gte_usb_host_vbus_fault"),
        (
            "DISPLAY",
            {"id": "frameTime", "type": "float", "unit": "ms"},
            "gte_display_frame_time_seconds",
        ),
        (
            "THERMAL",
            {"id": "lcdTemperature", "type": "float", "unit": "°F"},
            "gte_thermal_lcd_temperature_celsius",
        ),
        (
            "APPLICATION_TEST",
            {"id": "gain", "type": "float", "unit": "dB"},
            "gte_application_test_gain",
        ),
        ("POWER", {"id": "usbPdState", "type": "text"}, "gte_power_usb_pd_state_info"),
    ],
    ids=[
        "bytes",
        "digits",
        "service-underscore",
        "ms",
        "fahrenheit",
        "other-unit",
        "acronym",
    ],
)
def test_metric_name(service, value, name):
    """Names a Status Value as /metrics does: gte_, the Service, the id in snake_case,
    then a unit suffix or _info for a text.

    | Case | Status Value |
    |---|---|
    | bytes | CORE heapFree, in B: _bytes |
    | digits | CORE i2cCn7, a text: digits stay with their word |
    | service-underscore | USB_HOST vbusFault, a boolean: no suffix |
    | ms | DISPLAY frameTime, in ms: _seconds |
    | fahrenheit | a temperature in °F: still _celsius |
    | other-unit | a value in dB, which has no suffix: none |
    | acronym | POWER usbPdState, a text |
    """
    assert metric_name(service, value) == name


def test_metric_value():
    """Converts SCPI readings into the metric's unit: 20 ms is 0.02 s, 212 °F is 100 °C
    and 5 min is 300 s; a boolean's 1 stays 1."""
    assert metric_value({"type": "float", "unit": "ms"}, "20") == pytest.approx(0.02)
    assert metric_value({"type": "float", "unit": "°F"}, "212") == pytest.approx(100)
    assert metric_value({"type": "integer", "unit": "min"}, "5") == 300
    assert metric_value({"type": "boolean"}, "1") == 1


SERVICES = [
    {
        "name": "CORE",
        "label": "Core",
        "status": [
            {
                "id": "instrumentVersion",
                "label": "Instrument version",
                "type": "text",
            },
            {"id": "heapFree", "label": "Free heap", "type": "integer", "unit": "B"},
        ],
    },
    {
        "name": "USB_HOST",
        "label": "USB host",
        "status": [
            {"id": "vbusFault", "label": "USB-A power fault", "type": "boolean"}
        ],
    },
    {
        "name": "OSS_LICENCES",
        "label": "Licences",
        "status": [{"id": "lvgl", "label": "LVGL", "type": "text"}],
    },
]


@pytest.mark.test_app
def test_dashboard():
    """Builds the Grafana dashboard from two Services and the licences: a row for each
    of the two, a graph in bytes for free heap, a timeline for the boolean, a table for
    the text, and nothing for the licences; panels don't overlap."""
    board = dashboard(SERVICES)
    panels = board["panels"]
    assert [p["type"] for p in panels] == [
        "row",
        "timeseries",
        "table",
        "row",
        "state-timeline",
    ]
    text = json.dumps(board)
    assert (
        'max without (instance) (gte_core_heap_free_bytes{serial=\\"$serial\\"})'
        in text
    )
    assert "gte_core_instrument_version_info" in text
    assert "gte_usb_host_vbus_fault" in text
    assert "lvgl" not in text
    assert panels[1]["fieldConfig"]["defaults"]["unit"] == "bytes"
    cells = set()
    for p in panels:
        g = p["gridPos"]
        assert g["x"] + g["w"] <= 24
        for x in range(g["x"], g["x"] + g["w"]):
            for y in range(g["y"], g["y"] + g["h"]):
                assert (x, y) not in cells, p["title"]
                cells.add((x, y))
    assert len({p["id"] for p in panels}) == len(panels)
