#!/usr/bin/env python3
"""Prometheus metric names for Status Values, and the Grafana dashboard (issue #84).

The firmware serves every Status Value at GET /metrics (lib/services/src/gte/
web_api.cc). metric_name() gives the same name as the firmware does, from a Status Value
as GET /api/services describes it; hardware_tests/test_web_metrics.py checks that the
two agree.

Run it to write the dashboard for an Instrument's Services:

    scripts/gte_metrics.py http://10.42.0.9 monitoring/grafana/dashboards/gte.json

The first argument is the Instrument's address, or a file holding its /api/services
reply. Run it again whenever Services gain or lose Status Values.
"""

import json
import re
import sys
import urllib.request
from pathlib import Path

# Left out of /metrics: the licence rows never change.
SKIPPED_SERVICES = {"OSS_LICENCES"}

# A Status Value's unit: the name's suffix, how the value is scaled into it, and the
# unit Grafana shows it in. Any other unit is in the HELP text only.
UNITS = {
    "B": ("_bytes", 1.0, 0.0, "bytes"),
    "s": ("_seconds", 1.0, 0.0, "s"),
    "ms": ("_seconds", 1e-3, 0.0, "s"),
    "min": ("_seconds", 60.0, 0.0, "s"),
    "%": ("_percent", 1.0, 0.0, "percent"),
    "V": ("_volts", 1.0, 0.0, "volt"),
    "A": ("_amperes", 1.0, 0.0, "amp"),
    "W": ("_watts", 1.0, 0.0, "watt"),
    "rpm": ("_rpm", 1.0, 0.0, "rpm"),
    "°C": ("_celsius", 1.0, 0.0, "celsius"),
    # So a temperature's name doesn't change with THERMAL's temperatureUnit.
    "°F": ("_celsius", 5 / 9, -32 * 5 / 9, "celsius"),
}

DATASOURCE = {"type": "prometheus", "uid": "prometheus"}


def unit_of(value: dict):
    """The UNITS entry for a Status Value, or None."""
    if value["type"] in ("boolean", "text"):
        return None
    return UNITS.get(value.get("unit", ""))


def metric_name(service: str, value: dict) -> str:
    """ "CORE" and heapFree (unit B) give gte_core_heap_free_bytes."""
    name = "gte_" + re.sub(r"[^a-z0-9]", "_", service.lower()) + "_"
    before = ""
    for c in value["id"]:
        if c.isascii() and c.isupper() and (before.islower() or before.isdigit()):
            name += "_"
        name += c.lower() if c.isascii() and c.isalnum() else "_"
        before = c
    unit = unit_of(value)
    if unit:
        return name + unit[0]
    return name + ("_info" if value["type"] == "text" else "")


def metric_value(value: dict, scpi: str) -> float:
    """What /metrics should give for a numeric or boolean Status Value, from SCPI's
    reply to SYSTem:GTE:STATus?."""
    unit = unit_of(value)
    v = float(scpi)
    return v * unit[1] + unit[2] if unit else v


# ------------------------------------------------------------------- dashboard


def _panel(kind: str, title: str, targets: list, w: int, h: int, **extra) -> dict:
    return {
        "type": kind,
        "title": title,
        "datasource": DATASOURCE,
        "targets": targets,
        "gridPos": {"w": w, "h": h},
        **extra,
    }


def _target(ref: int, expr: str, **extra) -> dict:
    return {"refId": f"A{ref}", "datasource": DATASOURCE, "expr": expr, **extra}


def _selector(name: str) -> str:
    return f'{name}{{serial="$serial"}}'


def service_panels(service: dict) -> list[dict]:
    """A row for one Service: a graph per number, one timeline of its booleans, and a
    table of its texts."""
    name = service["name"]
    values = service["status"]
    numbers = [v for v in values if v["type"] in ("integer", "float")]
    booleans = [v for v in values if v["type"] == "boolean"]
    texts = [v for v in values if v["type"] == "text"]
    panels = [{"type": "row", "title": service["label"], "gridPos": {"w": 24, "h": 1}}]
    for v in numbers:
        unit = unit_of(v)
        panels.append(
            _panel(
                "timeseries",
                v["label"],
                [_target(0, _selector(metric_name(name, v)), legendFormat=v["label"])],
                8,
                7,
                fieldConfig={
                    "defaults": {"unit": unit[3] if unit else "none"},
                    "overrides": [],
                },
                options={"legend": {"showLegend": False}},
            )
        )
    if booleans:
        panels.append(
            _panel(
                "state-timeline",
                f"{service['label']}: yes or no",
                [
                    _target(i, _selector(metric_name(name, v)), legendFormat=v["label"])
                    for i, v in enumerate(booleans)
                ],
                24,
                2 + 2 * len(booleans),
                fieldConfig={
                    "defaults": {
                        "mappings": [
                            {
                                "type": "value",
                                "options": {
                                    "0": {"text": "No", "color": "text"},
                                    "1": {"text": "Yes", "color": "green"},
                                },
                            }
                        ],
                    },
                    "overrides": [],
                },
            )
        )
    if texts:
        # label_replace() adds the Status Value's label, so the table can show it.
        targets = [
            _target(
                i,
                f'label_replace({_selector(metric_name(name, v))}, "status", '
                f'{json.dumps(v["label"])}, "", "")',
                instant=True,
                format="table",
            )
            for i, v in enumerate(texts)
        ]
        panels.append(
            _panel(
                "table",
                f"{service['label']}: text",
                targets,
                24,
                2 + len(texts),
                transformations=[
                    {"id": "merge", "options": {}},
                    {
                        "id": "organize",
                        "options": {
                            "excludeByName": {
                                "Time": True,
                                "Value": True,
                                "__name__": True,
                                "serial": True,
                                "instance": True,
                                "job": True,
                            },
                            "indexByName": {"status": 0, "value": 1},
                            "renameByName": {
                                "status": "Status Value",
                                "value": "Value",
                            },
                        },
                    },
                ],
            )
        )
    return panels


def _place(panels: list[dict]) -> list[dict]:
    """Lays the panels out left to right, top to bottom, and numbers them."""
    x = y = row_h = 0
    for n, p in enumerate(panels, 1):
        g = p["gridPos"]
        if x + g["w"] > 24 or p["type"] == "row":
            x, y, row_h = 0, y + row_h, 0
        g["x"], g["y"] = x, y
        p["id"] = n
        x += g["w"]
        row_h = max(row_h, g["h"])
        if p["type"] == "row":
            x, y, row_h = 0, y + g["h"], 0
    return panels


def dashboard(services: list[dict]) -> dict:
    """The Grafana dashboard for every Status Value of these Services."""
    panels = []
    for s in services:
        if s["name"] not in SKIPPED_SERVICES and s["status"]:
            panels += service_panels(s)
    return {
        "uid": "gte-status",
        "title": "GTE Status Values",
        "tags": ["gte"],
        "timezone": "browser",
        "refresh": "15s",
        "time": {"from": "now-6h", "to": "now"},
        "schemaVersion": 39,
        "templating": {
            "list": [
                {
                    "name": "serial",
                    "label": "Instrument",
                    "type": "query",
                    "datasource": DATASOURCE,
                    "query": "label_values(gte_core_version_info, serial)",
                    "refresh": 2,
                }
            ]
        },
        "panels": _place(panels),
    }


def read_services(source: str) -> list[dict]:
    """/api/services from an Instrument's address, or from a saved reply."""
    if source.startswith("http://"):
        with urllib.request.urlopen(source.rstrip("/") + "/api/services") as r:
            return json.load(r)["services"]
    return json.loads(Path(source).read_text())["services"]


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    board = dashboard(read_services(argv[1]))
    Path(argv[2]).write_text(json.dumps(board, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
