"""The LCD side of the hardware suite (Build: Display and navigation, issue #50).

The UI goes over SWD (OpenOCD), which works before SCPI starts and on the Fatal
Error screen:
- Soft Key presses: the Soft Key override word. One press or hold is one OpenOCD
  call (press, sleep, release), so its length is accurate.
- What is on screen: the UI state block, which the Display task keeps up to date
  in DTCM (never cached, so SWD reads see current data). Every change is time-
  stamped with the firmware's own milliseconds.
- Snapshot (test firmware only): a shadow of every pixel flushed to the panel,
  also in DTCM. It's saved as a PNG under logs/ for a person to look at.

Warnings, value changes and Fatal Errors are made over SCPI (gte_fixtures.Scpi and the
test Application's TEST commands, issue #56).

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

from gte_fixtures import (
    KEYS_OVERRIDE_ADDR,
    Scpi,
    keys_value,
    log_dir,
    openocd,
    uses_test_app,
)

W, H = 320, 170
STATE_ADDR = 0x2001C000
STATE_SIZE = 0x1000
STATE_MAGIC = 0x49555447  # "GTUI"
SHADOW_ADDR = 0x20000000
SHADOW_SIZE = W * H * 2


# Screens, page kinds and modes (ui_state.h)
STARTUP, PROMPT, FACTORY_RESET, PAGE, FATAL = 1, 2, 3, 4, 5
APP_PAGE, SERVICE_PAGE, WARNINGS_PAGE = 0, 1, 2
BROWSE, SELECT, EDIT = 0, 1, 2
NO_DIALOG, CONFIRM, PROGRESS, MESSAGE, RESTART = 0, 1, 2, 3, 4
# The open editor's kind (ui_state.h, issue #51)
(
    NO_EDITOR,
    NUMBER_EDITOR,
    BOOLEAN_EDITOR,
    ENUM_EDITOR,
    TEXT_EDITOR,
    IP_EDITOR,
    COLOUR_EDITOR,
) = range(7)

# The editable character list (gte/editable_chars.h, issue #51 Q14), in order
EDITABLE = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 .-_@!#$%&*+/:=?"
)
IP_CHARS = "0123456789."
RIGHT = "\uf054"  # LV_SYMBOL_RIGHT

# Legend labels as drawn (Montserrat's FontAwesome symbols)
UP, DOWN = "", ""

# sw-001 colours (colours.h) and the ones #17 added
BACKGROUND = 0x080808
ORANGE = 0xE1970C
WHITE = 0xFFFFFF
AMBER = 0xFFC107  # LV_PALETTE_AMBER: Warnings
RED = 0xF44336  # LV_PALETTE_RED: Fatal Errors
# The Channel Colours (issue #89), Channel 1 to 8: M0WUT orange, then LVGL's
# LIGHT_BLUE, LIGHT_GREEN, PINK, YELLOW and PURPLE, mint (Material's TEAL A400)
# and LVGL's INDIGO
CHANNEL_COLOURS = (
    ORANGE,
    0x03A9F4,
    0x8BC34A,
    0xE91E63,
    0xFFEB3B,
    0x9C27B0,
    0x1DE9B6,
    0x3F51B5,
)

# While the word at gte_fixtures.RESTART_BLOCK_ADDR holds this, the test Application's
# restart check for Fatal Error 1451 refuses (reason "Test condition present").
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


# The Icon Window (issue #71): 170 x 20 px at the top right of every carousel page,
# nine fixed slots left to right (application_page.h; ui_state.h's UiIconSlot).
ICON_WINDOW = (150, 0, 320, 20)  # x0, y0, x1, y1 (exclusive)
ICON_SLOT_WIDTHS = (26, 16, 16, 16, 24, 16, 16, 16, 24)
REMOTE_ICON, LOGGING_ICON, PC_ICON, ETHERNET_ICON, CLOCK_ICON = range(5)
SD_ICON, USB_ICON, TEMPERATURE_ICON, WARNINGS_ICON = range(5, 9)
ICONS_OFFSET, ICON_SIZE = 3932, 12
TITLE_WIDTH = 142  # Core's page titles, from x = 6
GREEN = 0x4CAF50  # LV_PALETTE_GREEN: a Volume the PC has


def icon_slot(i: int) -> tuple[int, int, int, int]:
    """Slot i's rectangle: x0, y0, x1, y1 (exclusive)."""
    x0 = ICON_WINDOW[0] + sum(ICON_SLOT_WIDTHS[:i])
    return x0, ICON_WINDOW[1], x0 + ICON_SLOT_WIDTHS[i], ICON_WINDOW[3]


@dataclass
class Icon:
    """One slot of the Icon Window, as drawn."""

    shown: bool
    colour: int  # 0xRRGGBB
    text: str  # "REM", "NTP", the Warning count; "" for a glyph alone

    @staticmethod
    def parse(b: bytes, at: int) -> "Icon":
        shown, colour, text = struct.unpack_from("<2I4s", b, at)
        return Icon(bool(shown), colour, _cstr(text))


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
    dialog: int
    dialog_percent: int
    dialog_text: str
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
    edit_kind: int = NO_EDITOR
    edit_cursor: int = 0
    edit_id: str = ""
    edit_text: str = ""
    dialog_message: str = ""
    icons: list["Icon"] = field(default_factory=list)

    @staticmethod
    def parse(b: bytes) -> "UiState":
        u = struct.unpack_from("<31I", b, 0)
        magic = u[0]
        assert magic == STATE_MAGIC, f"no UI state block (magic {magic:#x})"
        boot_count = u[27]
        rows_n = min(u[11], 28)
        boot_ms = struct.unpack_from("<24I", b, 2924)
        popup_count = struct.unpack_from("<I", b, 3212)[0]
        popup_log = [
            struct.unpack_from("<3I", b, 3216 + 12 * i)
            for i in range(min(popup_count, 16))
        ]
        action_count = struct.unpack_from("<I", b, 3408)[0]
        actions = [_text(b, 3412, 16, i) for i in range(min(action_count, 16))]
        extra = struct.unpack_from("<4I", b, 3668)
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
            flushes=u[21],
            dma_flushes=u[22],
            dma_errors=u[23],
            full_frame_us=u[24],
            first_frame_ms=u[25],
            backlight_on_ms=u[26],
            page_changes=u[28],
            now_ms=u[29],
            full_frames=extra[0],
            rows_changed_ms=extra[1],
            backlight_percent=extra[2],
            dialog=u[30],
            dialog_percent=extra[3],
            dialog_text=_text(b, 3684, 64),
            title=_cstr(b[124:156]),
            status_text=_cstr(b[156:252]),
            legend=[_text(b, 252, 16, i) for i in range(4)],
            legend_hold=[_text(b, 316, 16, i) for i in range(4)],
            popup=[_text(b, 380, 64, i) for i in range(3)],
            version=_cstr(b[572:620]),
            rows=[_text(b, 620, 48, i) for i in range(rows_n)],
            boot_lines=[
                (boot_ms[i], _text(b, 1964, 40, i)) for i in range(min(boot_count, 24))
            ],
            fatal=[_text(b, 3020, 64, i) for i in range(3)],
            popup_log=popup_log,
            actions=actions,
            edit_kind=struct.unpack_from("<I", b, 3748)[0],
            edit_cursor=struct.unpack_from("<I", b, 3752)[0],
            edit_id=_text(b, 3756, 32),
            edit_text=_text(b, 3788, 48),
            dialog_message=_text(b, 3836, 96),
            icons=[Icon.parse(b, ICONS_OFFSET + ICON_SIZE * i) for i in range(9)],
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
    path = log_dir() / "ui_state.bin"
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


def local_operation(s: Scpi) -> None:
    """SYST:LOC: the Soft Keys work while the session stays open for the test's
    queries (in remote operation only Local does, issue #68)."""
    s.ok("SYST:LOC")


def hold_local() -> None:
    """Hold Local (Soft Key 4 in remote operation) for its 3 s, and release."""
    hold_sampling(4, 3400, [3500])


def open_lcd(scpi_board, scenario: str = "normal", **kw) -> Scpi:
    """scpi_board(), then wait for the first page, in local operation
    (local_operation). An Application page's legend has been counting down, so Soft
    Key 4 (unlabelled on the first page) restarts it: the test's first press then
    acts, rather than only waking it."""
    s = scpi_board(scenario=scenario, **kw)
    local_operation(s)
    if wait_page().page_kind == APP_PAGE:
        press(4)
        assert read_state().legend_visible
    return s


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
        f = log_dir() / f"ui_state_{i}.bin"
        files.append(f)
        cmds.append(f"dump_image {f} {STATE_ADDR:#x} {STATE_SIZE}")
    if not released:
        cmds += [f"sleep {max(0, ms - t)}", f"mww {KEYS_OVERRIDE_ADDR:#x} 0"]
    cmds.append("shutdown")
    openocd("; ".join(cmds), timeout=60 + max(sample_at + [ms]) / 1000)
    return [UiState.parse(f.read_bytes()) for f in files]


def goto_page(title: str, max_presses: int = 20) -> UiState:
    """Press Next until the page titled `title` shows."""
    st = read_state()
    for _ in range(max_presses):
        if st.title == title and st.mode == BROWSE:
            return st
        press(1)
        st = read_state()
    if st.title == title and st.mode == BROWSE:
        return st
    pytest.fail(f"page {title!r} not reached; last {st.title!r}")


def write_word(addr: int, value: int) -> None:
    """Writes one of the test Application's SWD words (RESTART_BLOCK_ADDR)."""
    uses_test_app(f"the SWD word at {addr:#x}")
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
    uses_test_app("the shadow framebuffer (GTE_TEST_HOOKS)")
    raw = log_dir() / f"{name}.rgb565"
    openocd(f"init; dump_image {raw} {SHADOW_ADDR:#x} {SHADOW_SIZE}; shutdown")
    snap = Snapshot(raw.read_bytes())
    snap.save_png(log_dir() / f"{name}.png")
    raw.unlink()
    return snap


def read_words(addr: int, count: int = 1) -> list[int]:
    out = openocd(f'init; echo "W=[read_memory {addr:#x} 32 {count}]"; shutdown')
    m = re.search(r"W=(.*)", out)
    assert m, f"{addr:#x} not read over SWD:\n{out[-1500:]}"
    return [int(w, 0) for w in m.group(1).split()]


# ---------------------------------------------------------------- the Buzzer

BUZZER_LOG_ADDR = 0x2001D000
BUZZER_LOG_MAGIC = 0x5A425447  # "GTBZ"
BUZZER_LOG_SIZE = 32
# What each sound was played for (buzzer.h)
KEY_SOUND, WARNING_SOUND, MORSE_SOUND, REMOTE_START_SOUND, REMOTE_STOP_SOUND = (
    1,
    2,
    3,
    4,
    5,
)


@dataclass
class Beep:
    """One tone the Buzzer played: firmware ms."""

    start_ms: int
    length_ms: int
    sound: int


def read_buzzer() -> tuple[int, list[Beep]]:
    """The buzzer log: how many tones have been played since boot, and the last 32
    (oldest first). The driver writes each one when the tone stops."""
    words = read_words(BUZZER_LOG_ADDR, 2 + 3 * BUZZER_LOG_SIZE)
    assert words[0] == BUZZER_LOG_MAGIC, f"no buzzer log (magic {words[0]:#x})"
    count = words[1]
    triples = zip(words[2::3], words[3::3], words[4::3])
    entries = [Beep(*t) for t in triples]
    first = max(0, count - BUZZER_LOG_SIZE)
    return count, [entries[i % BUZZER_LOG_SIZE] for i in range(first, count)]


def beeps_since(count: int) -> list[Beep]:
    """Tones played since read_buzzer() returned `count`."""
    now, entries = read_buzzer()
    assert now - count <= BUZZER_LOG_SIZE, "buzzer log overran"
    new = now - count
    return entries[-new:] if new > 0 else []


# --------------------------------------------------------------- the editors


def select_row(label: str) -> UiState:
    """On a Service page (browsing), open the selection list and move to the row
    `label`."""
    st = read_state()
    if st.mode != SELECT:
        press(4)  # Edit
        st = read_state()
    labels = [r.partition("\t")[0] for r in st.rows]
    assert label in labels, f"no row {label!r} on {st.title!r}: {labels}"
    want = labels.index(label)
    for _ in range(abs(want - st.selected)):
        press(2 if want > st.selected else 1)
    st = read_state()
    assert st.mode == SELECT and st.selected == want, (st.mode, st.selected)
    return st


def open_editor(label: str, page: str = "Test Application") -> UiState:
    """Go to `page` (unless its selection list is already open), select the Config
    Parameter `label` and press Edit."""
    st = read_state()
    if not (st.title == page and st.mode == SELECT):
        goto_page(page)
    select_row(label)
    press(3)  # Edit
    st = read_state()
    assert st.mode == EDIT, f"no editor for {label!r}: mode {st.mode}"
    return st
