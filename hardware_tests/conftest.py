"""Shared fixtures for the GTE Core hardware test suite.

Every test runs the real firmware on a real LCD Board through an STLINK-V3:
  build (PlatformIO) -> flash and reset (OpenOCD over SWD) -> observe (debug UART via
  the STLINK VCP).

Run:          hardware_tests/.venv/bin/pytest hardware_tests -v
Skip flash:   ... --no-flash   (test whatever is already on the board)

A run that needs the board takes the bench lock by itself (bench_lock.py).

Bring-up spikes live in bringup/ and are never part of this suite.
"""

import glob
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import pytest
import serial

pytest_plugins = ["gte_report", "bench_lock"]


def meta() -> dict:
    """The report plugin's metadata (imported lazily so pytest can load it as a plugin
    first)."""
    import gte_report

    return gte_report.META


def take_bench():
    """Hold the bench until pytest ends (imported lazily, as meta())."""
    import bench_lock

    bench_lock.take()


HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ENV = "p0004-pcb-001_v1"
PIO = Path.home() / ".platformio/penv/bin/pio"
OPENOCD_DIR = Path.home() / ".platformio/packages/tool-openocd"
STLINK_VCP_GLOB = "/dev/serial/by-id/usb-STMicroelectronics_STLINK-V3_*-if02"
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
        "--no-flash",
        action="store_true",
        help="do not flash; test what is already on the board",
    )


def pytest_configure(config):
    config.addinivalue_line("markers", "hardware: needs the LCD Board on the STLINK-V3")
    config.addinivalue_line("markers", "manual: needs a person; run with --manual")
    config.addinivalue_line(
        "markers", "needs_boards(*kinds): needs real Boards (io, instrument) fitted"
    )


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


def stlink_present() -> bool:
    return bool(glob.glob(STLINK_VCP_GLOB))


def openocd(commands: str, timeout: float = 60) -> str:
    take_bench()
    r = subprocess.run(
        [
            str(OPENOCD_DIR / "bin/openocd"),
            "-s",
            str(OPENOCD_DIR / "openocd/scripts"),
            "-f",
            "interface/stlink.cfg",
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
    openocd("init; reset run; shutdown")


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
    flash_used: int
    flash_total: int
    ram_used: int
    ram_total: int


def build(env: str) -> Firmware:
    # Without the outer git's GIT_* variables: under the pre-commit hook they
    # point at the commit's own index, and PlatformIO's git clone of a pinned
    # library would write into it.
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    r = subprocess.run(
        [str(PIO), "run", "-d", str(REPO), "-e", env],
        capture_output=True,
        text=True,
        timeout=900,
        env=clean,
    )
    out = r.stdout + r.stderr
    assert r.returncode == 0, f"build of {env} failed:\n{out[-4000:]}"
    ram = re.search(r"RAM:.*used (\d+) bytes from (\d+) bytes", out)
    flash = re.search(r"Flash:.*used (\d+) bytes from (\d+) bytes", out)
    assert ram and flash, f"no size summary in the {env} build output"
    bdir = REPO / ".pio/build" / env
    ver = re.search(
        r'#define VERSION_STRING "([^"]+)"', (bdir / "generated/version.h").read_text()
    )
    assert ver, f"no VERSION_STRING in {env}'s generated/version.h"
    return Firmware(
        env,
        bdir / "firmware.elf",
        ver.group(1),
        int(flash.group(1)),
        int(flash.group(2)),
        int(ram.group(1)),
        int(ram.group(2)),
    )


_built: dict = {}
_on_board: dict = {}


def build_cached(env: str) -> Firmware:
    if env not in _built:
        _built[env] = build(env)
    return _built[env]


def put_on_board(request, fw: Firmware) -> Firmware:
    """Program fw unless it's already the image on the board (or --no-flash); record the
    board serial."""
    if not stlink_present():
        pytest.fail("STLINK-V3 not found - is the LCD Board attached?")
    if not request.config.getoption("--no-flash") and _on_board.get("env") != fw.env:
        out = openocd(f"program {fw.elf} verify reset exit", timeout=180)
        assert "Verified OK" in out, f"flash failed:\n{out[-3000:]}"
        time.sleep(1)  # the STLINK-V3 VCP can re-enumerate after programming
        _on_board["env"] = fw.env
    if "board_serial" not in meta():
        meta()["board_serial"] = read_uid()
    return fw


@pytest.fixture(scope="session")
def firmware() -> Firmware:
    """The Core firmware for this LCD Board (no Application), built once per session."""
    fw = build_cached(ENV)
    meta()["firmware_version"] = fw.version
    used = (
        f"{fw.flash_used:,} / {fw.flash_total:,} B, "
        f"{fw.ram_used:,} / {fw.ram_total:,} B"
    )
    meta().setdefault("extra", {})["Flash / RAM used"] = used
    return fw


@pytest.fixture
def flashed(request, firmware) -> Firmware:
    """The Core firmware, on the board."""
    return put_on_board(request, firmware)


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
# Boot scenarios of the test Application: what must be decided before SCPI exists.
# Everything else is driven over SCPI (TEST and SYST:GTE).
SCENARIOS = {
    "normal": 0,  # quiet: nothing happens on its own
    "eeprom_full": 8,
    "no_app": 9,
    "scpi_table_full": 11,
    "scpi_collision": 12,
    "no_pages": 21,  # the test Application registers no Application pages (#50)
    "no_media": 23,  # no SD card and no USB stick (#47)
    "slow_start": 22,  # the test Application's Initialise takes 6 s (#50)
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
    path = Path(HERE / "logs" / "config_image.bin")
    path.parent.mkdir(exist_ok=True)
    openocd(f"init; dump_image {path} {addr:#x} {CONFIG_IMAGE_SIZE}; shutdown")
    return path.read_bytes()


def reset_with(
    scenario: int | None = None, keys: int = 0, config_action: str | None = None
) -> None:
    """Reset with the core held while the scenario word, the Soft Key override
    and a config action (see the test Application) are set up over SWD."""
    cmds = ["init", "reset halt"]
    if scenario is not None:
        cmds.append(f"mww {SCENARIO_ADDR:#x} {(0x6765 << 16) | scenario:#x}")
    cmds.append(f"mww {KEYS_OVERRIDE_ADDR:#x} {keys_value(keys):#x}")
    if config_action:
        value = (0x4346 << 16) | CONFIG_ACTIONS[config_action]
        cmds.append(f"mww {CONFIG_ACTION_ADDR:#x} {value:#x}")
    cmds += ["resume", "shutdown"]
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
    arrival time."""

    def __init__(self, port: str, baud: int = 115200):
        take_bench()
        self._s = serial.Serial(port, baud, timeout=0.05)
        self._raw = bytearray()
        self._partial = b""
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
    """The debug UART (STLINK VCP). Saved to logs/<test>.uart.log afterwards."""
    end = time.time() + 15
    while not stlink_present() and time.time() < end:
        time.sleep(0.2)
    ports = glob.glob(STLINK_VCP_GLOB)
    if not ports:
        pytest.fail("STLINK-V3 VCP not found")
    cap = UartCapture(ports[0])
    yield cap
    cap.close()
    log = HERE / "logs" / f"{request.node.name}.uart.log"
    log.parent.mkdir(exist_ok=True)
    log.write_text(cap.text)


BOOT_RE = r"^GTE boot env=(\S+) version=(\S+)"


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
        take_bench()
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
    unless env is the Core firmware), waits for USB and opens the SCPI session.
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
