# Monitoring with Prometheus and Grafana

Every GTE serves its Status Values at `GET /metrics` on its web server (port 80), in
[Prometheus's text format](https://prometheus.io/docs/instrumenting/exposition_formats/)
0.0.4 ([#84](https://github.com/M0WUT/p0004-sw-002_claude-firmware/issues/84)).
Prometheus scrapes it; the GTE never sends anything by itself. `/metrics` needs no
login, like `GET /api/services`, and is always on. It answers only when the request is
addressed to the GTE's own IP address or hostname, like every other page.

## What /metrics gives

Every Service's Status Values, except the licence rows (OSS_LICENCES), each as a
gauge:

- **Name:** `gte_<service>_<id>`, all lower case with the id in snake_case, then a unit
  suffix: CORE's `heapFree` in B is `gte_core_heap_free_bytes`.

  | Unit | Suffix | Value |
  |---|---|---|
  | B | `_bytes` | as it is |
  | s, ms, min | `_seconds` | in seconds |
  | % | `_percent` | as it is (0–100) |
  | V, A, W | `_volts`, `_amperes`, `_watts` | as it is |
  | rpm | `_rpm` | as it is |
  | °C, °F | `_celsius` | always in °C, whatever THERMAL's `temperatureUnit` |

  A Status Value with any other unit has no suffix, and its unit is in the HELP text.
- **HELP:** the Status Value's label.
- **Value:** a number as it is (NaN if it is not a number), a boolean as 0 or 1. A
  text is `..._info{value="<the text>"} 1`.
- **Labels:** `serial`, the board's serial number (as `GET /api/system` gives it).

```text
# HELP gte_core_heap_free_bytes Free heap
# TYPE gte_core_heap_free_bytes gauge
gte_core_heap_free_bytes{serial="2F0034001851333436363630"} 183456
# HELP gte_core_version_info Version
# TYPE gte_core_version_info gauge
gte_core_version_info{serial="2F0034001851333436363630",value="0.7.0"} 1
```

[scripts/gte_metrics.py](../scripts/gte_metrics.py) gives the same names in Python;
[hardware_tests/test_web_metrics.py](../hardware_tests/test_web_metrics.py) checks that
it and the firmware agree.

## The bench stack

[monitoring/](../monitoring/) runs Prometheus and Grafana in Docker (see
[machine-setup.md](machine-setup.md#docker)), with the data source and the GTE
dashboard provisioned:

```sh
docker compose -f monitoring/compose.yaml up -d
```

Then open <http://127.0.0.1:3000>: the dashboard is "GTE Status Values", read-only
without a login. Both listen on 127.0.0.1 only. Prometheus keeps 90 days.

Prometheus scrapes every 15 s the addresses in
[monitoring/targets/](../monitoring/targets/). The bench GTE has a fixed address by its
DHCP reservation ([machine-setup.md](machine-setup.md#the-bench-network-per-rig)). Add a
GTE by adding its address to a file there.

The hardware tests leave Prometheus scraping: a scrape holds one of the web server's
three connections for a few milliseconds, and the tests' clients retry a refused
connection. A test that counts the web server's requests stops Prometheus while it runs
(the `no_scraping` fixture in
[hardware_tests/conftest.py](../hardware_tests/conftest.py)), since a scrape is a
request too.

## The dashboard

[monitoring/grafana/dashboards/gte.json](../monitoring/grafana/dashboards/gte.json) has a
row per Service: a graph for each number, a timeline of its booleans and a table of its
texts. The Instrument menu picks a GTE by serial. It is generated from a GTE's Services,
so write it again whenever Status Values are added or removed, from a GTE running that
firmware:

```sh
scripts/gte_metrics.py http://10.42.0.9 monitoring/grafana/dashboards/gte.json
```

Grafana picks up the new file by itself. Don't edit the dashboard in Grafana: change
the script.

## A GTE on another network

Point any Prometheus at the GTE's address, for example:

```yaml
scrape_configs:
  - job_name: gte
    static_configs:
      - targets: [gte-lab-3.example.com]
```

Use the address or hostname the GTE itself has (Network's `hostname`, with or without a
domain); any other name is refused with 403. The dashboard JSON can be imported into
that site's Grafana, with its data source's uid set to `prometheus`.
