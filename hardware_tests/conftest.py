"""Shared fixtures for the GTE Core hardware test suite.

Every test runs the real firmware on a real LCD Board through an STLINK-V3:
  build (PlatformIO) -> flash and reset (OpenOCD over SWD) -> observe (debug UART via
  the STLINK VCP).

Run:          hardware_tests/.venv/bin/pytest hardware_tests -v
Skip flash:   ... --no-flash   (test whatever is already on the board)
Sound:        ... --gte-sound  (by default every test is silent, issue #82)

A run that needs the board takes a free rig at random by itself (rigs.py). Every test
belongs to one chunk (gte_chunks.py). A test may assume nothing about the state it finds
the board, its media or the network in, except that the fixtures put the right firmware
on the board: it sets up what it needs, and needn't put anything back (but for a
medium's GTE-TEST-MEDIA file, which is a person's permission to erase it).

Bring-up spikes live in bringup/ and are never part of this suite.
"""

import fcntl
import glob
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import pytest
import serial

pytest_plugins = ["gte_report", "gte_chunks", "rigs"]


def meta() -> dict:
    """The report plugin's metadata (imported lazily so pytest can load it as a plugin
    first)."""
    import gte_report

    return gte_report.META


def take_rig():
    """This run's rig, held until pytest ends (imported lazily, as meta())."""
    import rigs

    return rigs.take()


def log_dir() -> Path:
    """Where a test leaves files, by rig: two rigs' runs may share a checkout."""
    d = HERE / "logs" / take_rig().stlink
    d.mkdir(parents=True, exist_ok=True)
    return d


HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ENV = "p0004-pcb-001_v1"
PIO = Path.home() / ".platformio/penv/bin/pio"
OPENOCD_DIR = Path.home() / ".platformio/packages/tool-openocd"
STM32H7_UID_ADDR = 0x1FF1E800


def pytest_addoption(parser):
    parser.addoption(
        "--manual",
        action="store_true",
        help="also run tests that need a person (e.g. pressing the Soft Keys)",
    )
    for kind in ("io", "instrument"):
        parser.addoption(
            f"--require-{kind}-board",
            action="store_true",
            help=f"fail, rather than expect to fail, tests that need an {kind} Board",
        )
    parser.addoption(
        "--gte-sound",
        action="store_true",
        help="let the Buzzer sound as configured (by default every test is silent)",
    )
    parser.addoption(
        "--no-flash",
        action="store_true",
        help="do not flash; test what is already on the board",
    )
    parser.addoption(
        "--gte-fuzz-seed",
        type=int,
        default=1,
        metavar="N",
        help="the fuzz tests' inputs (fuzz_common.py): another number, other inputs",
    )
    parser.addoption(
        "--gte-fuzz-cases",
        default="",
        metavar="N|A-B",
        help="how many inputs each fuzz test tries, or only those numbered A to B",
    )
    parser.addoption(
        "--gte-fuzz-scale",
        type=int,
        default=1,
        metavar="K",
        help="K times as many inputs in each fuzz test as it tries by itself",
    )


def pytest_configure(config):
    config.addinivalue_line("markers", "hardware: needs the LCD Board on the STLINK-V3")
    config.addinivalue_line("markers", "manual: needs a person; run with --manual")
    config.addinivalue_line(
        "markers", "needs_boards(*kinds): needs real Boards (io, instrument) fitted"
    )
    config.addinivalue_line(
        "markers",
        "watchdog_miss: makes a task miss its watchdog check-in on purpose (issue #60)",
    )
    config.addinivalue_line(
        "markers", "sound: checks the Buzzer, so its parameters are left as configured"
    )
    _sound[0] = config.getoption("--gte-sound")


# Silent test runs (issue #82): unless --gte-sound is given or the test is marked
# sound, every reset tells the test Application to switch each Buzzer parameter OFF
# before anything can sound (SILENT_ADDR).
_sound = [False]  # --gte-sound
_silent = [True]  # for the test running now


@pytest.fixture(autouse=True)
def silent_unless_sound(request):
    _silent[0] = not (_sound[0] or request.node.get_closest_marker("sound"))
    yield
    _silent[0] = True


def pytest_collection_modifyitems(config, items):
    for item in items:
        marker = item.get_closest_marker("needs_boards")
        kinds = marker.args if marker else ()
        missing = [k for k in kinds if not config.getoption(f"--require-{k}-board")]
        if missing:
            why = f"no {' or '.join(missing)} Board to test with yet (issue #61)"
            item.add_marker(pytest.mark.xfail(reason=why, raises=pytest.fail.Exception))
    if config.getoption("--manual"):
        return
    skip = pytest.mark.skip(reason="needs a person: run with --manual")
    for item in items:
        if "manual" in item.keywords:
            item.add_marker(skip)


def openocd(commands: str, timeout: float = 60) -> str:
    rig = take_rig()
    r = subprocess.run(
        [
            str(OPENOCD_DIR / "bin/openocd"),
            "-s",
            str(OPENOCD_DIR / "openocd/scripts"),
            "-f",
            "interface/stlink.cfg",
            "-c",
            f"adapter serial {rig.stlink}",
            "-f",
            "target/stm32h7x.cfg",
            "-c",
            commands,
        ],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    out = r.stdout + r.stderr
    if "Error: open failed" in out:
        pytest.fail("STLINK-V3 not found - is it attached?")
    return out


def reset_board():
    """Reset, with nothing an earlier test left in the words pytest uses in RAM (held
    Soft Keys, a scenario, a config action, a blocked restart)."""
    reset_with()


def read_uid() -> str:
    out = openocd(
        f'init; echo "UID=[read_memory {STM32H7_UID_ADDR:#x} 32 3]"; shutdown'
    )
    m = re.search(r"UID=(\S+) (\S+) (\S+)", out)
    # Bytes in memory order, the same string TinyUSB uses as the USB serial number.
    return (
        "".join(int(w, 0).to_bytes(4, "little").hex().upper() for w in m.groups())
        if m
        else "unknown"
    )


@dataclass
class Firmware:
    env: str
    elf: Path
    version: str
    timestamp: str
    flash_used: int
    flash_total: int
    ram_used: int
    ram_total: int


RAM_LAYOUT = REPO / "lib/helpers/src/gte/ram_layout.h"
_SLOT = re.compile(r"constexpr Slot (k\w+) = (First|After|Fixed)\((.*)\);")
_ARITH = re.compile(r"[0-9a-fA-FxX*+\- ()]+")


def ram_slots(text: str) -> dict[str, tuple[str, int, int]]:
    """Each slot in ram_layout.h (issue #77): name -> (region, offset, size), worked out
    as the header's First/After/Fixed do. Raises on a Slot it can't read, so the report
    never leaves one out."""
    slots: dict[str, tuple[str, int, int]] = {}
    lines = [s for s in text.splitlines() if re.match(r"\s*constexpr Slot k", s)]
    for line in lines:
        m = _SLOT.match(line.strip())
        assert m, f"ram_layout.h: can't read {line.strip()!r}"
        name, form, args = (
            m.group(1),
            m.group(2),
            [a.strip() for a in m.group(3).split(",")],
        )
        assert all(
            _ARITH.fullmatch(a) for a in args[1:]
        ), f"ram_layout.h: {line.strip()!r}"
        nums = [eval(a, {"__builtins__": {}}) for a in args[1:]]  # arithmetic only
        if form == "First":
            assert args[0].startswith("Region::"), f"ram_layout.h: {line.strip()!r}"
            slots[name] = (args[0].removeprefix("Region::"), 0, nums[0])
        else:
            region, off, size = slots[args[0]]
            if form == "After":  # aligned to the 32-byte D-cache line
                slots[name] = (region, (off + size + 31) // 32 * 32, nums[0])
            else:
                slots[name] = (region, nums[0], nums[1])
    return slots


# DTCM, D2 SRAM1-3, D3 SRAM4: the RAM outside AXI SRAM that ram_layout.h lays out
OTHER_RAM_TOTAL = (128 + 128 + 128 + 32 + 64) * 1024


def build(env: str) -> Firmware:
    """Build env, and keep this run's own copy of the ELF: another rig's run may build
    in the same checkout."""
    # Without the outer git's GIT_* variables: under the pre-commit hook they
    # point at the commit's own index, and PlatformIO's git clone of a pinned
    # library would write into it.
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    lock = REPO / ".pio" / "gte-build.lock"
    lock.parent.mkdir(exist_ok=True)
    with open(lock, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        r = subprocess.run(
            [str(PIO), "run", "-d", str(REPO), "-e", env],
            capture_output=True,
            text=True,
            timeout=900,
            env=clean,
        )
        out = r.stdout + r.stderr
        assert r.returncode == 0, f"build of {env} failed:\n{out[-4000:]}"
        bdir = REPO / ".pio/build" / env
        elf = Path(_elf_dir.name) / f"{env}.elf"
        shutil.copy(bdir / "firmware.elf", elf)
        header = (bdir / "generated/version.h").read_text()
    ram = re.search(r"RAM:.*used (\d+) bytes from (\d+) bytes", out)
    flash = re.search(r"Flash:.*used (\d+) bytes from (\d+) bytes", out)
    assert ram and flash, f"no size summary in the {env} build output"
    ver = re.search(r'#define VERSION_STRING "([^"]+)"', header)
    stamp = re.search(r'#define BUILD_TIMESTAMP "([^"]+)"', header)
    assert ver and stamp, f"no version in {env}'s generated/version.h"
    return Firmware(
        env,
        elf,
        ver.group(1),
        stamp.group(1),
        int(flash.group(1)),
        int(flash.group(2)),
        int(ram.group(1)),
        int(ram.group(2)),
    )


_elf_dir = tempfile.TemporaryDirectory(prefix="gte-elf-")
_built: dict = {}
_on_board: dict = {}


def build_cached(env: str) -> Firmware:
    if env not in _built:
        _built[env] = build(env)
    return _built[env]


def put_on_board(request, fw: Firmware) -> Firmware:
    """Program fw unless it's already the image on the board (or --no-flash); record the
    board serial."""
    if not request.config.getoption("--no-flash") and _on_board.get("env") != fw.env:
        # The silent word first: the new image boots straight after (issue #82).
        word = SILENT if _silent[0] else 0
        out = openocd(
            f"init; mww {SILENT_ADDR:#x} {word:#x}; program {fw.elf} verify reset exit",
            timeout=180,
        )
        assert "Verified OK" in out, f"flash failed:\n{out[-3000:]}"
        time.sleep(1)  # the STLINK-V3 VCP can re-enumerate after programming
        _on_board["env"] = fw.env
    if "board_serial" not in meta():
        meta()["board_serial"] = read_uid()
    meta().setdefault("firmware_version", fw.version)
    return fw


@pytest.fixture(scope="session")
def firmware() -> Firmware:
    """The Core firmware for this LCD Board (no Application), built once per session."""
    fw = build_cached(ENV)
    meta()["firmware_version"] = fw.version
    # PlatformIO's RAM figure is AXI SRAM's static data only: the linker doesn't see
    # the other regions, whose slots come from ram_layout.h (issue #77)
    import gte_report

    other = sum(size for _, _, size in ram_slots(RAM_LAYOUT.read_text()).values())
    extra = meta().setdefault("extra", {})
    extra["Flash used"] = gte_report.usage(fw.flash_used, fw.flash_total)
    extra["AXI SRAM used (static)"] = gte_report.usage(fw.ram_used, fw.ram_total)
    extra["Other RAM reserved"] = gte_report.usage(other, OTHER_RAM_TOTAL)
    return fw


@pytest.fixture
def flashed(request, firmware, uart) -> Firmware:
    """The Core firmware, on the board, with a known config."""
    return put_core_on_board(request, uart)


def fresh_config(request, uart):
    """Start the test Application on its real EEPROM, with everything at its defaults
    (NTP off) and no last-reset record, for firmware with no config action to boot
    with next."""
    if not request.config.getoption("--no-flash"):
        put_on_board(request, build_cached(TEST_ENV))
        uart.clear()
        reset_with(SCENARIOS["normal"], config_action="fresh")
        uart.wait_for(r"(?s)Config action: fresh.*starting the scheduler", 10)


def put_core_on_board(request, uart) -> Firmware:
    """The Core firmware, with a known config."""
    fresh_config(request, uart)
    return put_on_board(request, build_cached(ENV))


@pytest.fixture
def bench_network(rig):
    """This PC's side of the rig's network, up (net_common.needs_network)."""
    import net_common

    net_common.bring_up()


MONITORING = ["docker", "compose", "-f", str(REPO / "monitoring" / "compose.yaml")]


@pytest.fixture
def no_scraping():
    """Stops the bench Prometheus (docs/monitoring.md) for the test, and starts it again
    afterwards, for a test that counts the web server's requests: a scrape is a request
    too. Does nothing if it isn't running, or there is no Docker."""
    if not shutil.which("docker"):
        yield
        return
    running = subprocess.run(
        [*MONITORING, "ps", "--status", "running", "-q", "prometheus"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not running:
        yield
        return
    subprocess.run([*MONITORING, "stop", "prometheus"], check=True, capture_output=True)
    try:
        yield
    finally:
        subprocess.run(
            [*MONITORING, "start", "prometheus"], check=True, capture_output=True
        )


@pytest.fixture(scope="session")
def home_assistant_server(rig):
    """A real Home Assistant and an MQTT broker in Docker (ha_server.py), started once
    per session. The broker is on the rig's bench address, port 1883. Skips if Docker
    isn't installed."""
    import net_common
    from ha_server import HaServer

    if not shutil.which("docker"):
        pytest.skip("Docker isn't installed")
    net_common.bring_up()
    server = HaServer(net_common.host().ip)
    try:
        server.start()
        yield server
    finally:
        server.stop()


TEST_ENV = ENV + "-test"  # real EEPROM
TEST_RAM_ENV = ENV + "-test-ram"  # DEBUG_EEPROM: config in RAM, lost at reset
TEST_V2_ENV = ENV + "-test-v2"
TEST_V3GAP_ENV = ENV + "-test-v3gap"
# The Applications that accept only some Boards (hardware_tests/apps/boards)
BOARDS_ENVS = {k: f"{ENV}-test-{k}" for k in ("io", "instrument", "both")}
KEYS_OVERRIDE_ADDR = 0x2001FFF4
CONFIG_ACTION_ADDR = 0x2001FFF8
CONFIG_ACTIONS = {"fresh": 1, "blank": 2, "corrupt_table": 3, "corrupt_aux": 4}
CONFIG_IMAGE_SIZE = 0x6000  # config area 0x0000-0x5FBF, record page 0x5FC0
PROMPT_RE = r"Hold Soft Key 4 for 3 s"
SCENARIO_ADDR = 0x2001FFF0
RESTART_BLOCK_ADDR = 0x2001FFEC
SILENT_ADDR = 0x2001FFE8
SILENT = 0x45495551  # "QUIE": the test Application silences the Buzzer at boot
# Boot scenarios of the test Application: what must be decided before SCPI exists.
# Everything else is driven over SCPI (TEST and SYST:GTE).
SCENARIOS = {
    "normal": 0,  # quiet: nothing happens on its own
    "eeprom_full": 8,
    "no_app": 9,
    "scpi_table_full": 11,
    "scpi_collision": 12,
    "scpi_short_form": 13,  # two keywords with one short form (#68)
    "no_pages": 21,  # the test Application registers no Application pages (#50)
    "no_media": 23,  # no SD card and no USB stick (#47)
    "slow_start": 22,  # the test Application's Initialise takes 6 s (#50)
    "fans_required": 24,  # its fan mapping requires fan 1 (#52)
    "mapped_sensor_missing": 25,  # its fan mapping names no real Sensor (#52)
    "many_params": 26,  # TEST_PARAMS declares 32 Config Parameters, the limit (#75)
    "too_many_params": 27,  # TEST_PARAMS declares 33 (#75)
}


def keys_value(mask: int) -> int:
    return (0x4B45 << 16) | mask if mask else 0


# The DWT cycle counter and its enable, which a debugger may change at any time
DWT_CYCCNT = 0xE0001004
DEMCR = 0xE000EDFC
DEMCR_TRCENA = 1 << 24


def disturb_cycle_counter(ms: int) -> str:
    """OpenOCD commands that take `ms`, doing what a debugger can do to the cycle
    counter: move it past 2^31, reset it to 0, then stop it for half the time."""
    return (
        f"mww {DWT_CYCCNT:#x} 0x90000000; sleep {ms // 4}; "
        f"mww {DWT_CYCCNT:#x} 0; sleep {ms // 4}; "
        f"mmw {DEMCR:#x} 0 {DEMCR_TRCENA:#x}; sleep {ms - ms // 4 * 2}; "
        f"mmw {DEMCR:#x} {DEMCR_TRCENA:#x} 0"
    )


def hold_keys(mask: int):
    """Simulate Soft Keys held down (bit 0 = Soft Key 1); 0 releases them."""
    openocd(f"init; mww {KEYS_OVERRIDE_ADDR:#x} {keys_value(mask):#x}; shutdown")


def symbol_address(elf: Path, name: str) -> int:
    nm = Path.home() / ".platformio/packages/toolchain-gccarmnoneeabi/bin"
    out = subprocess.run(
        [str(nm / "arm-none-eabi-nm"), str(elf)], capture_output=True, text=True
    ).stdout
    m = re.search(rf"^([0-9a-f]+) \w {name}$", out, re.M)
    assert m, f"{name} not in {elf}"
    return int(m.group(1), 16)


def read_config_image(fw: "Firmware") -> bytes:
    """The firmware's RAM copy of the config area (loaded from the EEPROM at boot,
    and kept in step with it)."""
    addr = symbol_address(fw.elf, "gte_config_image")
    path = log_dir() / "config_image.bin"
    openocd(f"init; dump_image {path} {addr:#x} {CONFIG_IMAGE_SIZE}; shutdown")
    return path.read_bytes()


def reset_with(
    scenario: int | None = None, keys: int = 0, config_action: str | None = None
) -> None:
    """Reset with the core held while the scenario word, the Soft Key override,
    a config action and the silent word (see the test Application) are set up over
    SWD. All of them are written every time, as they outlive a reset."""
    word = 0 if scenario is None else (0x6765 << 16) | scenario
    action = (0x4346 << 16) | CONFIG_ACTIONS[config_action] if config_action else 0
    cmds = [
        "init",
        "reset halt",
        f"mww {SCENARIO_ADDR:#x} {word:#x}",
        f"mww {KEYS_OVERRIDE_ADDR:#x} {keys_value(keys):#x}",
        f"mww {CONFIG_ACTION_ADDR:#x} {action:#x}",
        f"mww {RESTART_BLOCK_ADDR:#x} 0",
        f"mww {SILENT_ADDR:#x} {SILENT if _silent[0] else 0:#x}",
        "resume",
        "shutdown",
    ]
    openocd("; ".join(cmds))


def answer_blank_prompt(uart, timeout: float = 3) -> bool:
    """If the firmware stops at the blank/corrupt config prompt, hold Soft Key 4
    until it re-initialises. True if a prompt was answered."""
    end = time.time() + timeout
    while time.time() < end:
        if re.search(PROMPT_RE, uart.text):
            hold_keys(1 << 3)
            uart.wait_for(r"Soft Key 4 held for 3 s: re-initialising", 6)
            hold_keys(0)
            return True
        if re.search(r"starting the scheduler", uart.text):
            return False
        time.sleep(0.1)
    return False


@pytest.fixture
def app_firmware(request) -> Firmware:
    """The test Application (hardware_tests/apps/test), on the board."""
    return put_on_board(request, build_cached(TEST_ENV))


@pytest.fixture
def run_scenario(request, uart):
    """run_scenario(name, env=TEST_ENV, config="fresh") -> UartCapture.

    Puts the test Application (in env) on the board, then resets it into a
    scenario and waits for boot. The scenario word is written over SWD while the
    core is held in reset; the test Application reads and clears it in
    Initialise(). config is a config action applied before config loads
    ("fresh" = empty table), or None to keep what's stored."""

    def _run(name: str, env: str = TEST_ENV, config: str | None = "fresh"):
        put_on_board(request, build_cached(env))
        uart.clear()
        reset_with(SCENARIOS[name], config_action=config)
        uart.wait_for(BOOT_RE, 5)
        answer_blank_prompt(uart)
        if name != "no_app":
            uart.wait_for(rf"Test scenario {SCENARIOS[name]}\b", 5)
        uart.trim_before_last(BOOT_RE)
        return uart

    return _run


ANSI = re.compile(r"\x1b\[[0-9;]*m")


class UartCapture:
    """Background reader for the debug UART. Keeps every complete line with its host
    arrival time. What clear() and trim_before_last() drop is kept in `cleared`, so
    the saved log and the watchdog check see the output from before a restart too
    (issue #60)."""

    def __init__(self, port: str, baud: int = 115200):
        take_rig()
        self._s = serial.Serial(port, baud, timeout=0.05)
        self._raw = bytearray()
        self._partial = b""
        self.cleared = ""
        self.lines: list[tuple[float, str]] = []
        self._lock = threading.Lock()
        self._stop = False
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()

    def _run(self):
        while not self._stop:
            try:
                d = self._s.read(4096)
            except serial.SerialException:
                break
            if not d:
                continue
            now = time.time()
            with self._lock:
                self._raw += d
                parts = (self._partial + d).split(b"\n")
                self._partial = parts.pop()
                for p in parts:
                    self.lines.append(
                        (now, ANSI.sub("", p.rstrip(b"\r").decode("utf-8", "replace")))
                    )

    @property
    def text(self) -> str:
        with self._lock:
            return ANSI.sub(
                "", self._raw.decode("utf-8", "replace").replace("\r\n", "\n")
            )

    def clear(self):
        with self._lock:
            self.cleared += self._raw.decode("utf-8", "replace").replace("\r\n", "\n")
            self._raw.clear()
            self.lines.clear()
            self._partial = b""

    def wait_for(self, regex: str, timeout: float) -> re.Match:
        end = time.time() + timeout
        r = re.compile(regex, re.M)
        while time.time() < end:
            m = r.search(self.text)
            if m:
                return m
            time.sleep(0.05)
        pytest.fail(
            f"UART: /{regex}/ not seen within {timeout} s. "
            f"Last output:\n{self.text[-2000:]}"
        )

    def trim_before_last(self, regex: str):
        """Drop everything before the last line matching regex (e.g. stale output from
        before a reset,
        still buffered in the STLINK VCP when the capture was cleared)."""
        r = re.compile(regex)
        with self._lock:
            idx = max(
                (i for i, (_, line) in enumerate(self.lines) if r.search(line)),
                default=None,
            )
            if idx is None:
                return
            self.cleared += "".join(line + "\n" for _, line in self.lines[:idx])
            keep = self.lines[idx:]
            self.lines[:] = keep
            self._raw = bytearray(
                "\n".join(line for _, line in keep).encode() + b"\n" + self._partial
            )

    def lines_matching(self, regex: str) -> list[tuple[float, re.Match]]:
        r = re.compile(regex)
        with self._lock:
            lines = list(self.lines)
        return [(t, m) for t, line in lines if (m := r.search(line))]

    def close(self):
        self._stop = True
        self._t.join(1)
        self._s.close()


@pytest.fixture
def uart(request):
    """The debug UART (STLINK VCP). Saved to logs/<rig>/<test>.uart.log afterwards."""
    port = take_rig().vcp
    end = time.time() + 15
    while not os.path.exists(port) and time.time() < end:
        time.sleep(0.2)
    if not os.path.exists(port):
        pytest.fail("STLINK-V3 VCP not found")
    cap = UartCapture(port)
    yield cap
    cap.close()
    name = request.node.name.replace("/", "_")
    everything = cap.cleared + cap.text
    (log_dir() / f"{name}.uart.log").write_text(everything)
    own, before = watchdog_misses(everything)
    expected = bool(request.node.get_closest_marker("watchdog_miss"))
    if before and not _last_expected_miss[0]:
        _misses_before_tests.append((request.node.nodeid, before))
    _last_expected_miss[0] = expected
    if own and not expected:
        pytest.fail(
            "the UART shows a watchdog miss (issue #60):\n" + "\n".join(own[:20]),
            pytrace=False,
        )


# Lines that show a task missed its watchdog check-in (issue #60). Every test with the
# uart fixture fails on one of its own unless it is marked watchdog_miss, so a miss
# can't pass unseen in a test that doesn't look for it.
SUPERVISOR_MISS = re.compile(r"^.*\[Watchdog\]\s*\t(ERROR|WARNING)\t.*$", re.M)
BOOT_REPORT_MISS = re.compile(
    r"^.*(Last reset: watchdog|late for the watchdog).*$", re.M
)
BOOT_LINE = re.compile(r"^GTE boot ", re.M)
# Misses that happened before the test that saw them started: in the test before, or
# between tests. They fail the session, not that test (see pytest_terminal_summary).
_misses_before_tests: list[tuple[str, list[str]]] = []
_last_expected_miss = [False]  # the last test with the uart fixture was watchdog_miss


def watchdog_misses(text: str) -> tuple[list[str], list[str]]:
    """A test's UART split into (its own watchdog-miss lines, those from before it).
    Before its first boot, the output is the last firmware run's (still buffered in
    the STLINK VCP, or printed before the test reset the board); that first boot
    reports the record that run left. With no boot, all of it is the test's own."""
    boots = [m.start() for m in BOOT_LINE.finditer(text)]
    if not boots:
        return [m.group(0) for m in SUPERVISOR_MISS.finditer(text)] + [
            m.group(0) for m in BOOT_REPORT_MISS.finditer(text)
        ], []
    start = boots[0]
    first_end = boots[1] if len(boots) > 1 else len(text)
    earlier, first, rest = text[:start], text[start:first_end], text[first_end:]
    before = [m.group(0) for m in SUPERVISOR_MISS.finditer(earlier)]
    before += [m.group(0) for m in BOOT_REPORT_MISS.finditer(earlier + first)]
    own = [m.group(0) for m in SUPERVISOR_MISS.finditer(first + rest)]
    own += [m.group(0) for m in BOOT_REPORT_MISS.finditer(rest)]
    return own, before


def pytest_terminal_summary(terminalreporter):
    for nodeid, lines in _misses_before_tests:
        terminalreporter.write_line(
            f"watchdog miss from before {nodeid} started (issue #60):", red=True
        )
        for line in lines[:20]:
            terminalreporter.write_line(f"    {line}")


def pytest_sessionfinish(session, exitstatus):
    if _misses_before_tests and exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


# " built=": only a whole line, not one still arriving with half its version
BOOT_RE = r"^GTE boot env=(\S+) version=(\S+) built="


@pytest.fixture
def booted(flashed, uart):
    """Reset the board and wait for its boot line. Returns the UART capture."""
    uart.clear()
    reset_board()
    uart.wait_for(BOOT_RE, 5)
    answer_blank_prompt(uart)
    return uart


# ------------------------------------------------------------- USB device and SCPI
# From Build: USB Device CDC and SCPI (issue #44) on, tests drive the firmware over
# SCPI on the USB device port (IO Board connector D+/D-/GND to this PC).

USB_VID, USB_PID = 0xCAFE, 0x4004  # until the pid.codes PID is granted (#38, #39)
ENUM_TIMEOUT = 15  # s from reset until the CDC port can be opened
CORE_PRODUCT = "GTE Core"  # Product string and *IDN? name with no Application
TEST_PRODUCT = "GTE Test"  # the test Application's Instrument name
TEST_VERSION = "1.0-test"  # the test Application's Instrument version
DIAG_KEY = "GTE-ENGINEERING"
APP = "APPLICATION_TEST"  # the test Application's Service name
# Each Service's display name, in the test firmware's Service order (the carousel's)
SERVICE_NAMES = {
    "CORE": "Core",
    "DISPLAY": "Display",
    "UI": "User Interface",
    "THERMAL": "Thermal",
    "POWER": "Power",
    "NETWORK": "Network",
    "STORAGE": "Storage",
    "USB_HOST": "USB Host",
    "WEB": "Web",
    "USB_DEVICE": "USB Device",
    "SCPI": "SCPI",
    "HOME_ASSISTANT": "Home Assistant",
    "OSS_LICENCES": "OSS Licences",
    "TEST_AUX": "Test Aux",
    APP: "Test Application",
}
CONFIGURED_RE = r"\[USB_DEVICE\].*Configured by the Connected PC"
SESSION_RE = r"\[SCPI\].*Session opened: USB"


def cdc_path(product: str, uid: str) -> str:
    """udev's by-id name for the CDC port: every string is checked by finding it."""
    return f"/dev/serial/by-id/usb-M0WUT_{product.replace(' ', '_')}_{uid}-if00"


def board_uid() -> str:
    if "board_serial" not in meta():
        meta()["board_serial"] = read_uid()
    return meta()["board_serial"]


class ScpiError(AssertionError):
    pass


class Scpi:
    """One SCPI session on the CDC port: LF termination, 2 s timeout, DTR high."""

    def __init__(self, path: str, dtr: bool = True):
        take_rig()
        end = time.time() + 5
        while True:
            try:
                self.port = serial.Serial()
                self.port.port = path
                self.port.timeout = 2
                self.port.dtr = dtr
                self.port.open()
                break
            except serial.SerialException:
                if time.time() > end:
                    raise
                time.sleep(0.2)
        self.path = path
        self.firmware: Firmware | None = None  # what scpi_board put on the board
        self.check_queue_at_end = True
        time.sleep(0.1)
        self.port.reset_input_buffer()

    def write(self, line: str, end: str = "\n"):
        self.port.write((line + end).encode())
        self.port.flush()

    def read_line(self, timeout: float = 2) -> str:
        self.port.timeout = timeout
        raw = self.port.read_until(b"\n")
        if not raw.endswith(b"\n"):
            raise ScpiError(f"no complete reply within {timeout} s (got {raw!r})")
        return raw[:-1].decode()

    def query(self, line: str, timeout: float = 2) -> str:
        self.write(line)
        return self.read_line(timeout)

    def no_reply(self, wait: float = 0.5) -> bool:
        """True if nothing at all arrives within `wait` s."""
        self.port.timeout = wait
        return self.port.read(1) == b""

    def error(self) -> tuple[int, str]:
        reply = self.query("SYST:ERR?")
        m = re.fullmatch(r'(-?\d+),"(.*)"', reply)
        assert m, f"SYST:ERR? reply malformed: {reply!r}"
        return int(m.group(1)), m.group(2)

    def errors(self) -> list[tuple[int, str]]:
        """Drain the error queue (oldest first)."""
        out = []
        for _ in range(64):
            e = self.error()
            if e[0] == 0:
                return out
            out.append(e)
        raise ScpiError(f"error queue never empties: {out[:5]}")

    def expect_error(self, code: int):
        errs = self.errors()
        assert [e[0] for e in errs] == [code], f"expected only {code}, got {errs}"
        return errs[0]

    def ok(self, line: str):
        """Send a command that must not add an error."""
        self.write(line)
        assert self.errors() == [], f"{line!r} added errors"

    def parameter(self, service: str, name: str) -> str:
        return self.query(f'SYST:GTE:PAR? "{service}","{name}"')

    def set_parameter(self, service: str, name: str, value: str):
        self.ok(f'SYST:GTE:PAR "{service}","{name}",{value}')

    def status(self, service: str, name: str) -> str:
        return self.query(f'SYST:GTE:STAT? "{service}","{name}"')

    def warnings_active(self) -> bool:
        return bool(int(self.query("STAT:QUES:COND?")) & 512)

    def warn(self, *numbers: int, text: str = "bench") -> int:
        """Raise test Warnings (1-9) together, and check that each is queued. Returns
        the firmware ms when they had been raised."""
        line = ";".join(f'TEST:WARN {n},"{text}"' for n in numbers)
        ms = int(self.query(line + ";TEST:UPT?"))
        want = [(1400 + n, f"Test warning {n}: {text}") for n in numbers]
        assert self.errors() == want
        return ms

    def finish(self):
        """Close, checking first that the error queue is empty (unless
        check_queue_at_end is False)."""
        if not self.port.is_open:
            return
        left: list[tuple[int, str]] = []
        if self.check_queue_at_end:
            try:
                left = self.errors()
            except (ScpiError, serial.SerialException) as e:
                left = [(0, f"queue not readable: {e}")]
        self.close()
        assert left == [], f"error queue left holding {left}"

    def close(self):
        try:
            self.port.close()
        except serial.SerialException:
            pass


def wait_gone(path: str, timeout: float = 5):
    end = time.time() + timeout
    while Path(path).exists() and time.time() < end:
        time.sleep(0.05)


def open_scpi(uart, product: str, dtr: bool = True) -> Scpi:
    """Wait until the firmware reports enumeration, then open its CDC port."""
    uart.wait_for(CONFIGURED_RE, ENUM_TIMEOUT)
    path = cdc_path(product, board_uid())
    end = time.time() + ENUM_TIMEOUT
    while not Path(path).exists():
        if time.time() > end:
            found = glob.glob("/dev/serial/by-id/*")
            pytest.fail(f"{path} did not appear; by-id has {found}")
        time.sleep(0.1)
    return Scpi(path, dtr=dtr)


@pytest.fixture
def scpi_board(request, uart):
    """start(env=TEST_RAM_ENV, scenario="normal", unlock=False, config="fresh") -> Scpi

    Puts the firmware on the board, resets it (into a test Application scenario,
    unless env is the Core firmware, which gets its fresh config from the test
    Application: put_core_on_board), waits for USB and opens the SCPI session.
    Each session starts with *CLS. At the end, or when the same test starts again,
    the error queue must be empty, unless the test sets check_queue_at_end = False
    (e.g. after a restart)."""
    sessions: list[Scpi] = []

    def _start(
        env: str = TEST_RAM_ENV,
        scenario: str = "normal",
        unlock: bool = False,
        config: str | None = "fresh",
    ) -> Scpi:
        for old_session in sessions:
            old_session.finish()
        if env == ENV and config == "fresh":
            fw = put_core_on_board(request, uart)
        else:
            fw = put_on_board(request, build_cached(env))
        no_app = env == ENV or scenario == "no_app"
        product = CORE_PRODUCT if no_app else TEST_PRODUCT
        old = cdc_path(product, board_uid())
        uart.clear()
        if env == ENV:
            reset_board()
        else:
            reset_with(SCENARIOS[scenario], config_action=config)
        uart.wait_for(BOOT_RE, 5)
        answer_blank_prompt(uart)
        uart.trim_before_last(BOOT_RE)
        wait_gone(old)
        s = open_scpi(uart, product)
        s.firmware = fw
        sessions.append(s)
        if env == ENV:
            # The bench has no internet: shipping firmware would hold an NTP Warning.
            # (The test Application builds start with NTP off.)
            if s.query('SYST:GTE:PAR? "NETWORK","useNtp"') == "1":
                s.write('SYST:GTE:PAR "NETWORK","useNtp",OFF')
                time.sleep(0.2)
        if "io_board" not in meta():
            meta()["io_board"] = s.status("CORE", "ioBoard").strip('"')
            board = s.status("CORE", "instrumentBoard").strip('"')
            meta()["instrument_board"] = board
        s.write("*CLS")
        if unlock:
            s.ok(f'DIAG:UNL "{DIAG_KEY}"')
        return s

    yield _start
    for s in sessions:
        s.finish()


@pytest.fixture
def scpi_attach(uart):
    """attach() -> Scpi: a session on the test Application that is already booting
    (the UART capture must hold its boot and nothing older), with no reset."""
    sessions: list[Scpi] = []

    def _attach(product: str = TEST_PRODUCT) -> Scpi:
        s = open_scpi(uart, product)
        sessions.append(s)
        return s

    yield _attach
    for s in sessions:
        s.finish()


@pytest.fixture
def scpi(scpi_board) -> Scpi:
    """The test Application (DEBUG_EEPROM) over SCPI."""
    return scpi_board()


@pytest.fixture
def scpi_diag(scpi_board) -> Scpi:
    """As scpi, with the DIAG engineering commands unlocked."""
    return scpi_board(unlock=True)


@pytest.fixture
def core_scpi(scpi_board) -> Scpi:
    """The Core firmware (no Application) over SCPI."""
    return scpi_board(env=ENV)


def reopen(uart, old: Scpi, product: str = TEST_PRODUCT) -> Scpi:
    """After the firmware restarts itself: wait for the new boot, then reopen SCPI.
    Clear the UART capture before triggering the restart."""
    old.check_queue_at_end = False
    uart.wait_for(BOOT_RE, ENUM_TIMEOUT)  # before closing: DTR low ends the session
    old.close()
    answer_blank_prompt(uart)
    uart.trim_before_last(BOOT_RE)
    wait_gone(old.path)
    return open_scpi(uart, product)
