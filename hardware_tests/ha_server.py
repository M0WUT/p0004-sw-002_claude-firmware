"""A real Home Assistant with an MQTT broker, in Docker (issue #53), for the
home_assistant_server fixture in gte_fixtures.py: started once per session.

hardware_tests/ha/compose.yaml runs Mosquitto and Home Assistant on the host's network.
Mosquitto listens on the rig's bench address, port 1883, for the GTE, and on a free
port on 127.0.0.1 for Home Assistant, which itself listens on another free port on
127.0.0.1 only. Home Assistant starts from scratch each session: its onboarding API
makes a user, and its config flow adds the MQTT integration.

Talk to it through HaServer: get/post on its REST API, render() for templates (how
entities' devices are read without the websocket API), entities() for the MQTT ones.
"""

from __future__ import annotations

import json
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMPOSE = HERE / "ha" / "compose.yaml"
MQTT_PORT = 1883  # on the bench address, for the GTE
START_TIMEOUT = 180  # s for Home Assistant to answer after `up`
USER, PASSWORD = "gte", "gte-hardware-tests"


class HaError(Exception):
    pass


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class HaServer:
    def __init__(self, bench_ip: str):
        self.bench_ip = bench_ip
        self.http_port = free_port()
        self.local_mqtt_port = free_port()
        self.url = f"http://127.0.0.1:{self.http_port}"
        self.client_id = self.url + "/"
        self.project = f"gte-ha-{bench_ip.replace('.', '-')}"
        self.dir = Path(tempfile.mkdtemp(prefix="gte-ha-"))
        self.token = ""
        self.refresh_token = ""

    # ------------------------------------------------------------ containers

    def compose(self, *args: str, check: bool = True) -> str:
        env = {
            "PATH": "/usr/bin:/bin:/usr/local/bin",
            "GTE_MOSQUITTO_CONF": str(self.dir / "mosquitto.conf"),
            "GTE_HA_CONFIGURATION": str(self.dir / "configuration.yaml"),
        }
        done = subprocess.run(
            ["docker", "compose", "-f", str(COMPOSE), "-p", self.project, *args],
            capture_output=True,
            text=True,
            env=env,
        )
        if check and done.returncode:
            raise HaError(f"docker compose {' '.join(args)}:\n{done.stderr}")
        return done.stdout

    def start(self):
        (self.dir / "mosquitto.conf").write_text(
            f"listener {MQTT_PORT} {self.bench_ip}\n"
            f"listener {self.local_mqtt_port} 127.0.0.1\n"
            "allow_anonymous true\n"
            "persistence false\n"
        )
        (self.dir / "configuration.yaml").write_text(
            "homeassistant:\n"
            "  name: GTE tests\n"
            "  unit_system: metric\n"
            "  time_zone: UTC\n"
            "http:\n"
            "  server_host: 127.0.0.1\n"
            f"  server_port: {self.http_port}\n"
            "api:\n"
            "onboarding:\n"
            "frontend:\n"
            "logger:\n"
            "  default: warning\n"
        )
        for f in self.dir.iterdir():
            f.chmod(0o644)
        self.dir.chmod(0o755)
        self.compose("down", "-v", check=False)  # anything a crashed run left
        self.compose("up", "-d", "--quiet-pull")
        self.wait_started()
        self.onboard()
        self.add_mqtt()

    def stop(self):
        self.compose("down", "-v", check=False)

    def logs(self) -> str:
        return self.compose("logs", "--no-color", "homeassistant", check=False)

    # ------------------------------------------------------------ HTTP

    def request(self, method: str, path: str, body=None, form: bool = False):
        data = None
        headers = {}
        if body is not None and form:
            data = urllib.parse.urlencode(body).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if self.token and not path.startswith("/auth/"):
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.url + path, data, headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read().decode()
        except urllib.error.HTTPError as e:
            if e.code == 401 and self.refresh_token and not path.startswith("/auth/"):
                self.refresh()
                return self.request(method, path, body, form)
            raise HaError(f"{method} {path}: {e.code} {e.read().decode()}") from e
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw

    def get(self, path: str):
        return self.request("GET", path)

    def post(self, path: str, body=None, form: bool = False):
        return self.request("POST", path, body if body is not None else {}, form)

    def wait_started(self):
        end = time.time() + START_TIMEOUT
        while time.time() < end:
            try:
                self.get("/api/onboarding")
                return
            except (HaError, OSError):
                time.sleep(1)
        raise HaError(
            f"Home Assistant didn't answer within {START_TIMEOUT} s:\n{self.logs()}"
        )

    def onboard(self):
        code = self.post(
            "/api/onboarding/users",
            {
                "client_id": self.client_id,
                "name": "GTE tests",
                "username": USER,
                "password": PASSWORD,
                "language": "en",
            },
        )["auth_code"]
        tokens = self.post(
            "/auth/token",
            {
                "grant_type": "authorization_code",
                "code": code,
                "client_id": self.client_id,
            },
            form=True,
        )
        self.token = tokens["access_token"]
        self.refresh_token = tokens["refresh_token"]

    def refresh(self):
        tokens = self.post(
            "/auth/token",
            {
                "grant_type": "refresh_token",
                "refresh_token": self.refresh_token,
                "client_id": self.client_id,
            },
            form=True,
        )
        self.token = tokens["access_token"]

    def add_mqtt(self):
        """The MQTT integration, on Mosquitto's local listener, with discovery on."""
        step = self.post("/api/config/config_entries/flow", {"handler": "mqtt"})
        for _ in range(5):
            if step.get("type") == "create_entry":
                return
            if step.get("type") != "form":
                raise HaError(f"MQTT config flow: {step}")
            answer = {}
            if step.get("step_id") == "broker":
                answer = {
                    "broker": "127.0.0.1",
                    "port": self.local_mqtt_port,
                    "protocol": "5",
                    "other_settings": {
                        "set_client_cert": False,
                        "set_ca_cert": "off",
                        "transport": "tcp",
                    },
                }
            step = self.post(
                f"/api/config/config_entries/flow/{step['flow_id']}", answer
            )
        raise HaError(f"MQTT config flow didn't finish: {step}")

    # ------------------------------------------------------------ reading

    def render(self, template: str):
        """A template, rendered by Home Assistant (JSON if it is JSON)."""
        out = self.post("/api/template", {"template": template})
        if isinstance(out, str):
            try:
                return json.loads(out)
            except json.JSONDecodeError:
                return out
        return out

    def entities(self) -> dict[str, dict]:
        """Every MQTT entity's state object, by entity id."""
        ids = set(self.render("{{ integration_entities('mqtt') | tojson }}"))
        return {
            s["entity_id"]: s for s in self.get("/api/states") if s["entity_id"] in ids
        }

    def device(self, entity_id: str) -> dict:
        """The entity's device: name, manufacturer, model, sw_version."""
        fields = ("name", "manufacturer", "model", "sw_version")
        return {
            f: self.render(f"{{{{ device_attr('{entity_id}', '{f}') }}}}")
            for f in fields
        }

    def errors(self) -> list[str]:
        """Warnings and errors Home Assistant logged about MQTT."""
        return [
            line
            for line in self.logs().splitlines()
            if ("WARNING" in line or "ERROR" in line) and "mqtt" in line.lower()
        ]
