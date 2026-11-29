"""The LCD side of the hardware suite (Build: Display and navigation, issue #50).

Everything goes over SWD (OpenOCD), so the tests don't depend on SCPI (#44):
- Soft Key presses: the Soft Key override word. One press or hold is one OpenOCD
  call (press, sleep, release), so its length is accurate.
- What is on screen: the UI state block, which the Display task keeps up to date
  in DTCM (never cached, so SWD reads see current data). Every change is time-
  stamped with the firmware's own milliseconds.
- Snapshot (test firmware only): a shadow of every pixel flushed to the panel,
  also in DTCM. It's saved as a PNG under logs/ for a person to look at.
- Test mailbox: words the test Application polls in its Tick, to raise Warnings,
  change values, or raise a Fatal Error while running.

The layouts here mirror lib/services/src/gte/ui_state.h.
"""

from __future__ import annotations

import re
import struct
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from conftest import HERE, KEYS_OVERRIDE_ADDR, keys_value, openocd

W, H = 320, 170
STATE_ADDR = 0x2001C000
STATE_SIZE = 0xE00
STATE_MAGIC = 0x49555447  # "GTUI"
SHADOW_ADDR = 0x20000000
SHADOW_SIZE = W * H * 2
MAILBOX_ADDR = 0x2001FFE0  # arg0, arg1, cmd
MAILBOX_MAGIC = 0x5445

LOGS = HERE / "logs"

# Screens, page kinds and modes (ui_state.h)
STARTUP, PROMPT, FACTORY_RESET, PAGE, FATAL = 1, 2, 3, 4, 5
APP_PAGE, SERVICE_PAGE, WARNINGS_PAGE = 0, 1, 2
BROWSE, SELECT = 0, 1

# Legend labels as drawn (Montserrat's FontAwesome symbols)
UP, DOWN, WARNING_SIGN = "", "", ""

# sw-001 colours (colours.h) and the ones #17 added
BACKGROUND = 0x080808
ORANGE = 0xE1970C
WHITE = 0xFFFFFF
AMBER = 0xFFC107  # LV_PALETTE_AMBER: Warnings
RED = 0xF44336  # LV_PALETTE_RED: Fatal Errors

# Test mailbox operations (hardware_tests/apps/test/test_app.cc)
OP_RAISE = 1  # arg0 = Warning 1-9, arg1 = 0 "mailbox" / 1 "updated"
OP_CLEAR = 2  # arg0 = Warning 1-9
OP_RAISE_THREE = 3  # Warnings 1, 2 and 3 together
OP_STICKY = 4  # Warning 4, whose condition stays present (re-raised if cleared)
OP_UNSTICK = 5
OP_COUNTER = 6  # the "counter" Status Value = arg0
OP_FATAL = 7
OP_SET_COUNT = 8  # Config Parameter "count" = arg0, set from TEST_AUX's task
OP_STORM = 9  # two tasks change Status Values at ~1 kHz for arg0 ms
OP_FATAL_IN_FLUSH = 10  # Fatal Error from inside the next DMA flush
OP_BACKLIGHT = 11  # DISPLAY's "backlight" Config Parameter = arg0 (via SetConfig)
OP_RAISE_MANY = 12  # Warnings 1..arg0
OP_FATAL_BLOCKABLE = 13  # Fatal Error 1451, whose restart the test can block

# While this word holds RESTART_BLOCKED, the test Application's restart check for
# Fatal Error 1451 refuses (reason "Test condition present").
RESTART_BLOCK_ADDR = 0x2001FFEC
RESTART_BLOCKED = 0x424C4B31  # "BLK1"


def rgb565(rgb: int) -> int:
    r, g, b = (rgb >> 16) & 0xFF, (rgb >> 8) & 0xFF, rgb & 0xFF
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def _cstr(b: bytes) -> str:
    return b.split(b"\0", 1)[0].decode("utf-8", "replace")


def _text(b: bytes, base: int, size: int, i: int = 0) -> str:
    """The i-th C string of `size` bytes in an array starting at `base`."""
    start = base + size * i
    end = start + size
    return _cstr(b[start:end])


@dataclass
class UiState:
    """One read of the UI state block. Times are firmware milliseconds."""

    raw: bytes
    seq: int
    screen: int
    changed_ms: int
    page_index: int
    page_count: int
    page_kind: int
    page_changed_ms: int
    mode: int
    selected: int
    scroll: int
    row_count: int
    visible_rows: int
    legend_visible: bool
    legend_changed_ms: int
    last_key_ms: int
    held_key: int
    hold_progress: int
    popup_code: int
    popup_shown_ms: int
    popup_queue: int
    warning_indicator: int
    flushes: int
    dma_flushes: int
    dma_errors: int
    full_frame_us: int
    first_frame_ms: int
    backlight_on_ms: int
    page_changes: int
    now_ms: int
    full_frames: int
    rows_changed_ms: int
    backlight_percent: int
    title: str
    status_text: str
    legend: list[str]
    legend_hold: list[str]
    popup: list[str]
    version: str
    rows: list[str]
    boot_lines: list[tuple[int, str]]
    fatal: list[str]
    popup_log: list[tuple[int, int, int]] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)

    @staticmethod
    def parse(b: bytes) -> "UiState":
        u = struct.unpack_from("<32I", b, 0)
        magic = u[0]
        assert magic == STATE_MAGIC, f"no UI state block (magic {magic:#x})"
        boot_count = u[28]
        rows_n = min(u[11], 24)
        boot_ms = struct.unpack_from("<24I", b, 2736)
        popup_count = struct.unpack_from("<I", b, 3024)[0]
        popup_log = [
            struct.unpack_from("<3I", b, 3028 + 12 * i)
            for i in range(min(popup_count, 16))
        ]
        action_count = struct.unpack_from("<I", b, 3220)[0]
        actions = [_text(b, 3224, 16, i) for i in range(min(action_count, 16))]
        extra = struct.unpack_from("<4I", b, 3480)
        return UiState(
            raw=b,
            seq=u[1],
            screen=u[2],
            changed_ms=u[3],
            page_index=u[4],
            page_count=u[5],
            page_kind=u[6],
            page_changed_ms=u[7],
            mode=u[8],
            selected=u[9],
            scroll=u[10],
            row_count=u[11],
            visible_rows=u[12],
            legend_visible=bool(u[13]),
            legend_changed_ms=u[14],
            last_key_ms=u[15],
            held_key=u[16],
            hold_progress=u[17],
            popup_code=u[18],
            popup_shown_ms=u[19],
            popup_queue=u[20],
            warning_indicator=u[21],
            flushes=u[22],
            dma_flushes=u[23],
            dma_errors=u[24],
            full_frame_us=u[25],
            first_frame_ms=u[26],
            backlight_on_ms=u[27],
            page_changes=u[29],
            now_ms=u[30],
            full_frames=extra[0],
            rows_changed_ms=extra[1],
            backlight_percent=extra[2],
            title=_cstr(b[128:160]),
            status_text=_cstr(b[160:256]),
            legend=[_text(b, 256, 16, i) for i in range(4)],
            legend_hold=[_text(b, 320, 16, i) for i in range(4)],
            popup=[_text(b, 384, 64, i) for i in range(3)],
            version=_cstr(b[576:624]),
            rows=[_text(b, 624, 48, i) for i in range(rows_n)],
            boot_lines=[
                (boot_ms[i], _text(b, 1776, 40, i)) for i in range(min(boot_count, 24))
            ],
            fatal=[_text(b, 2832, 64, i) for i in range(3)],
            popup_log=popup_log,
            actions=actions,
        )

    def row(self, label: str) -> str:
        """The value shown for a row, by its label."""
        for r in self.rows:
            k, _, v = r.partition("\t")
            if k == label:
                return v
        raise AssertionError(f"no row {label!r} on {self.title!r}: {self.rows}")


def read_state(retries: int = 20) -> UiState:
    """Read the state block consistently: the seq word is read again after the
    dump, and the read is retried if it changed or was odd (mid-write)."""
    path = LOGS / "ui_state.bin"
    path.parent.mkdir(exist_ok=True)
    for _ in range(retries):
        out = openocd(
            f"init; dump_image {path} {STATE_ADDR:#x} {STATE_SIZE}; "
            f'echo "SEQ=[read_memory {STATE_ADDR + 4:#x} 32 1]"; shutdown'
        )
        m = re.search(r"SEQ=(\S+)", out)
        assert m, f"state block not read over SWD:\n{out[-1500:]}"
        b = path.read_bytes()
        seq_after = int(m.group(1), 0)
        st = UiState.parse(b)
        if st.seq == seq_after and not st.seq & 1:
            return st
    pytest.fail("UI state block kept changing while being read")


def wait_state(pred, timeout: float, what: str) -> UiState:
    end = time.time() + timeout
    st = None
    while time.time() < end:
        try:
            st = read_state()
        except AssertionError:  # not created yet (just after a reset)
            time.sleep(0.1)
            continue
        if pred(st):
            return st
        time.sleep(0.05)
    shown = f"title={st.title!r} screen={st.screen}" if st else "no state block"
    pytest.fail(f"UI: {what} not seen within {timeout} s ({shown})")


def wait_page(timeout: float = 8) -> UiState:
    """Wait until the carousel is showing (startup is over)."""
    return wait_state(lambda s: s.screen == PAGE, timeout, "the first page")


# ------------------------------------------------------------------ Soft Keys


def press(key: int, ms: int = 120, gap_ms: int = 150) -> None:
    """Press Soft Key `key` (1-4) for `ms`, then leave `gap_ms` released."""
    v = keys_value(1 << (key - 1))
    openocd(
        f"init; mww {KEYS_OVERRIDE_ADDR:#x} {v:#x}; sleep {ms}; "
        f"mww {KEYS_OVERRIDE_ADDR:#x} 0; sleep {gap_ms}; shutdown"
    )


def presses(keys: list[int], ms: int = 120, gap_ms: int = 150) -> None:
    """Several presses in one OpenOCD session."""
    cmds = ["init"]
    for k in keys:
        cmds += [
            f"mww {KEYS_OVERRIDE_ADDR:#x} {keys_value(1 << (k - 1)):#x}",
            f"sleep {ms}",
            f"mww {KEYS_OVERRIDE_ADDR:#x} 0",
            f"sleep {gap_ms}",
        ]
    cmds.append("shutdown")
    openocd("; ".join(cmds), timeout=60 + len(keys) * (ms + gap_ms) / 1000)


def hold_sampling(
    key: int,
    ms: int,
    sample_at: list[int],
    after_press: str = "",
    after_press_ms: int = 0,
) -> list[UiState]:
    """Hold `key` for `ms`, dumping the state block at each time in sample_at
    (ms from the press; times past `ms` are taken after the release). `after_press`
    is OpenOCD commands to run straight after the press, taking `after_press_ms`
    (which must be no later than the first sample)."""
    cmds = ["init", f"mww {KEYS_OVERRIDE_ADDR:#x} {keys_value(1 << (key - 1)):#x}"]
    t = 0
    if after_press:
        cmds.append(after_press)
        t = after_press_ms
    released = False
    files = []
    for i, at in enumerate(sorted(sample_at)):
        if not released and at >= ms:
            cmds += [f"sleep {ms - t}", f"mww {KEYS_OVERRIDE_ADDR:#x} 0"]
            t, released = ms, True
        cmds.append(f"sleep {at - t}")
        t = at
        f = LOGS / f"ui_state_{i}.bin"
        files.append(f)
        cmds.append(f"dump_image {f} {STATE_ADDR:#x} {STATE_SIZE}")
    if not released:
        cmds += [f"sleep {max(0, ms - t)}", f"mww {KEYS_OVERRIDE_ADDR:#x} 0"]
    cmds.append("shutdown")
    LOGS.mkdir(exist_ok=True)
    openocd("; ".join(cmds), timeout=60 + max(sample_at + [ms]) / 1000)
    return [UiState.parse(f.read_bytes()) for f in files]


def goto_page(title: str, max_presses: int = 12) -> UiState:
    """Press Next until the page titled `title` shows."""
    st = read_state()
    for _ in range(max_presses):
        if st.title == title and st.mode == BROWSE:
            return st
        press(1)
        st = read_state()
    pytest.fail(f"page {title!r} not reached; last {st.title!r}")


# -------------------------------------------------------------- test mailbox


def mailbox(op: int, arg0: int = 0, arg1: int = 0, timeout: float = 3) -> int:
    """Run a test-mailbox operation; returns the firmware ms when it was done."""
    cmd = (MAILBOX_MAGIC << 16) | op
    openocd(
        f"init; mww {MAILBOX_ADDR:#x} {arg0:#x}; mww {MAILBOX_ADDR + 4:#x} {arg1:#x}; "
        f"mww {MAILBOX_ADDR + 8:#x} {cmd:#x}; shutdown"
    )
    end = time.time() + timeout
    while time.time() < end:
        out = openocd(f'init; echo "MB=[read_memory {MAILBOX_ADDR:#x} 32 3]"; shutdown')
        m = re.search(r"MB=(\S+) (\S+) (\S+)", out)
        if m and int(m.group(3), 0) == 0:
            return int(m.group(2), 0)  # arg1 holds the done time
        time.sleep(0.05)
    pytest.fail(f"test mailbox op {op} not taken within {timeout} s")


def mailbox_nowait(op: int, arg0: int = 0, arg1: int = 0) -> None:
    """Post a mailbox operation that never completes (a Fatal Error)."""
    cmd = (MAILBOX_MAGIC << 16) | op
    openocd(
        f"init; mww {MAILBOX_ADDR:#x} {arg0:#x}; mww {MAILBOX_ADDR + 4:#x} {arg1:#x}; "
        f"mww {MAILBOX_ADDR + 8:#x} {cmd:#x}; shutdown"
    )


def write_word(addr: int, value: int) -> None:
    openocd(f"init; mww {addr:#x} {value:#x}; shutdown")


# ------------------------------------------------------------------ snapshots


class Snapshot:
    """The shadow of what was flushed to the panel: 320 x 170 RGB565."""

    def __init__(self, data: bytes):
        assert len(data) == SHADOW_SIZE
        # RGB565_SWAPPED: big-endian, as sent over SPI
        self.px = struct.unpack(f">{W * H}H", data)
        self.data = data

    def at(self, x: int, y: int) -> int:
        return self.px[y * W + x]

    def count(self, rgb: int, x0: int, y0: int, x1: int, y1: int) -> int:
        """Pixels exactly `rgb` (after RGB565 rounding) in [x0, x1) x [y0, y1)."""
        c = rgb565(rgb)
        return sum(
            1 for y in range(y0, y1) for x in range(x0, x1) if self.at(x, y) == c
        )

    def non_background(self, x0: int, y0: int, x1: int, y1: int) -> int:
        c = rgb565(BACKGROUND)
        return sum(
            1 for y in range(y0, y1) for x in range(x0, x1) if self.at(x, y) != c
        )

    def region(self, x0: int, y0: int, x1: int, y1: int) -> list[int]:
        return [self.at(x, y) for y in range(y0, y1) for x in range(x0, x1)]

    def save_png(self, path: Path) -> None:
        rows = bytearray()
        for y in range(H):
            rows.append(0)
            for x in range(W):
                p = self.at(x, y)
                r, g, b = (p >> 11) & 0x1F, (p >> 5) & 0x3F, p & 0x1F
                rows += bytes(
                    ((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2))
                )

        def chunk(kind: bytes, body: bytes) -> bytes:
            c = kind + body
            return struct.pack(">I", len(body)) + c + struct.pack(">I", zlib.crc32(c))

        png = b"\x89PNG\r\n\x1a\n"
        png += chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
        png += chunk(b"IDAT", zlib.compress(bytes(rows), 9))
        png += chunk(b"IEND", b"")
        path.write_bytes(png)


def snapshot(name: str) -> Snapshot:
    """Dump the shadow framebuffer; saved as logs/<name>.png."""
    LOGS.mkdir(exist_ok=True)
    raw = LOGS / f"{name}.rgb565"
    openocd(f"init; dump_image {raw} {SHADOW_ADDR:#x} {SHADOW_SIZE}; shutdown")
    snap = Snapshot(raw.read_bytes())
    snap.save_png(LOGS / f"{name}.png")
    raw.unlink()
    return snap


def read_words(addr: int, count: int = 1) -> list[int]:
    out = openocd(f'init; echo "W=[read_memory {addr:#x} 32 {count}]"; shutdown')
    m = re.search(r"W=(.*)", out)
    assert m, f"{addr:#x} not read over SWD:\n{out[-1500:]}"
    return [int(w, 0) for w in m.group(1).split()]
