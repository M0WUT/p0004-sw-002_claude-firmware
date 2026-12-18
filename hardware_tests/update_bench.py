"""The board for the Update tests (issue #94): test_update_install.py and
test_update_trial.py.

The board starts each test on the test Application (A) with fresh config, from bank 1.
Update images are the test Application built as v99.0.0 (B) and the same with config
version 2 (B2), put on the stick or card through PC Access as T-*.bin, so the storage
fixture removes them afterwards. Installing is mostly over SCPI
(SYSTem:UPDate:INSTall); CORE's Status Values show what happens. Afterwards the banks
are put back over the STLINK, and the next test's fresh config clears the Update
record.

"Power lost" is a reset over the STLINK: the rig can't cut power. Nothing the Trial
needs is kept in RAM, so a reset is a fair stand-in.
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

import gte_fixtures
from gte_fixtures import (
    BOOT_RE,
    DIAG_KEY,
    TEST_ENV,
    Scpi,
    build_cached,
    openocd,
    reopen,
    reset_with,
)
from storage_common import Vol, wait_until
from update_common import UPDATE_VERSION

CORE = "CORE"
APP = "APPLICATION_TEST"
TRIAL_S = 60
FLASH_OPTSR_CUR = 0x5200201C
FLASH_OPTSR_SWAP = 0x80000000  # SWAP_BANK in FLASH_OPTSR_CUR / _PRG
HANG_ADDR = 0x2001FFE4  # the test Application hangs in Initialise (test_app.cc)
HANG = 0x474E4148  # "HANG"
WARNING_RE = r"109\tUpdate failed its Trial and was rolled back: "
MIGRATED_RE = r"Config migrated v1 -> v2"
OFFER_B = f"USB:/T-B.bin {UPDATE_VERSION}"  # B on the stick, as updateFile shows it


def image(env: str) -> bytes:
    fw = build_cached(env)
    assert fw.image is not None
    return fw.image.read_bytes()


def version(env: str) -> str:
    return build_cached(env).version


def banks_swapped() -> bool:
    out = openocd(
        f'init; echo "OPTSR=[read_memory {FLASH_OPTSR_CUR:#x} 32 1]"; shutdown'
    )
    m = re.search(r"OPTSR=(0x[0-9a-f]+)", out)
    assert m, f"can't read the option bytes:\n{out[-2000:]}"
    return bool(int(m.group(1), 16) & FLASH_OPTSR_SWAP)


def unswap_banks():
    """Bank 1 runs again, as after flashing: SWAP_BANK cleared over the STLINK, and
    no hang left for the next image to find."""
    openocd(
        "init; reset halt; "
        f"mww {HANG_ADDR:#x} 0; "
        f"stm32h7x option_write 0 0x20 0 {FLASH_OPTSR_SWAP:#x}; "
        "reset run; shutdown"
    )


class Bench:
    """One test's board: the SCPI session, the Volumes, and the UART."""

    def __init__(self, scpi_board, storage, uart):
        self.scpi_board, self.storage, self.uart = scpi_board, storage, uart
        self._s: Scpi | None = None
        self.rollback_errors: list[tuple[int, str]] = []
        self.bank_1_written = False  # an Update installed from the swapped bank

    @property
    def s(self) -> Scpi:
        assert self._s is not None, "start() first"
        return self._s

    def start(self, env: str = TEST_ENV) -> Scpi:
        """The firmware in env, from bank 1, with fresh config on the real EEPROM."""
        s = self.scpi_board(env=env, unlock=True, config="fresh")
        assert s is not None
        self._s = s
        return s

    def volume(self, spec) -> Vol:
        """The stick or card, GTE's and with no test files on it."""
        return self.storage(spec, self.s)

    def put(self, spec, files: dict[str, bytes]) -> Vol:
        """Write files to the stick or card's root through PC Access, then give it back
        to GTE, which reads them once it has mounted it."""
        v = self.volume(spec)
        root = v.give()
        for name, data in files.items():
            (Path(root) / name).write_bytes(data)
        v.take()
        time.sleep(3)  # CORE scans each second
        return v

    def state(self) -> str:
        return self.s.status(CORE, "updateState").strip('"')

    def offered(self) -> str:
        return self.s.status(CORE, "updateFile").strip('"')

    def wait_offer(self, text: str, timeout: float = 20):
        wait_until(f"{text} offered", lambda: self.offered() == text, timeout)

    def wait_state(self, pred, what: str, timeout: float = 30, interval: float = 0.1):
        wait_until(what, lambda: pred(self.state()), timeout, interval)

    def refused(self, command: str, *words: str, code: int = -221):
        """The command is refused with `code`, and the reason holds every word."""
        self.s.write(command)
        got, text = self.s.error()
        assert got == code, f"{command}: {got} {text}"
        for w in words:
            assert w in text, f"{command}: {text!r} lacks {w!r}"
        assert self.s.errors() == []

    def restarted(self) -> Scpi:
        """After the firmware restarts itself: the new session, unlocked. Clear the
        UART capture before what restarts it."""
        self._s = reopen(self.uart, self.s)
        self._s.ok(f'DIAG:UNL "{DIAG_KEY}"')
        return self._s

    def install(self, command: str = "SYST:UPD:INST") -> Scpi:
        """Install: the board copies, checks and restarts into the Update's Trial."""
        self.uart.clear()
        self.s.ok(command)
        return self.restarted()

    def boot_version(self) -> str:
        m = re.findall(BOOT_RE, self.uart.text, re.M)
        assert m, "no boot line"
        return m[-1][1]

    def trial_passes(self):
        self.uart.wait_for(r"Trial passed: \S+ kept", TRIAL_S + 30)

    def reset(self) -> Scpi:
        """A reset over the STLINK, as a power cut would be, keeping the config."""
        self.uart.clear()
        self.s.check_queue_at_end = False
        reset_with()
        return self.restarted()

    def rolled_back(self, wait_for: str, timeout: float) -> Scpi:
        """Once `wait_for` is logged: back on A after a Rollback, with a session."""
        self.uart.wait_for(wait_for, timeout)
        a = re.escape(version(TEST_ENV))
        self.uart.wait_for(rf"^GTE boot env=\S+ version={a} ", 30)
        self.uart.trim_before_last(BOOT_RE)
        self._s = reopen(self.uart, self.s)
        self._s.write(f'DIAG:UNL "{DIAG_KEY}"')
        self.rollback_errors = self._s.errors()  # Warning 109, as it was raised
        return self._s


@pytest.fixture
def banks():
    """Bank 1 again at the end, however the test left the banks."""
    yield
    unswap_banks()


@pytest.fixture
def bench(banks, scpi_board, storage, uart):
    """The board; if the test installed into bank 1, the next test flashes it again."""
    b = Bench(scpi_board, storage, uart)
    yield b
    if b.bank_1_written:
        gte_fixtures._on_board.pop("env", None)
