"""Bring-up: the Buzzer on PB0 (TIM3 CH3, 600 Hz), issue #51. Not production tests.

Each test plays a sound, checks what the firmware measured on the pin itself (PB0's
input register follows the pin in alternate-function mode), then asks the person at the
bench, on the Soft Keys:

  Soft Key 1  it sounded right
  Soft Key 2  play it again
  Soft Key 4  it sounded wrong (the test fails)

Run with -s so the prompts show:

  hardware_tests/.venv/bin/python hardware_tests/rigs.py run -- \
    hardware_tests/.venv/bin/pytest bringup/buzzer -v -s
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

PROJECT = Path(__file__).parent
HZ = 600
DOT_MS = 50  # 24 WPM
TOL_MS = 2  # every measured segment and gap
ASK_TIMEOUT_S = 300


class Board:
    def __init__(self, uart, request):
        self.uart = uart
        self.reporter = request.config.pluginmanager.getplugin("terminalreporter")

    def send(self, cmd: str, timeout: float = 10) -> list[str]:
        """Run a command; the lines it printed before its OK."""
        self.uart.clear()
        self.uart.write(f"\n{cmd}\n".encode())
        m = self.uart.wait_for(f"^OK {cmd}\\r?$", timeout=timeout)
        text = self.uart.text[: m.start()]
        return [ln.strip() for ln in text.splitlines() if ln.strip()]

    def segments(self, cmd: str) -> list[tuple[float, float]]:
        """(start ms, length ms) of each tone the pin played."""
        segs = []
        for ln in self.send(cmd):
            m = re.fullmatch(r"SEG (\d+) (\d+)", ln)
            if m:
                segs.append((int(m.group(1)) / 1000, int(m.group(2)) / 1000))
        return segs

    def say(self, text: str) -> None:
        if self.reporter:
            self.reporter.write_line(f"\n>>> {text}")

    def confirm(self, question: str, play) -> None:
        """Play, then ask: Soft Key 1 = right, 2 = again, 4 = wrong."""
        while True:
            play()
            self.say(f"{question}  [Soft Key 1 = yes, 2 = play again, 4 = no]")
            key = self.send("ASK", timeout=ASK_TIMEOUT_S)[-1]
            if key == "KEY 2":
                continue
            assert key == "KEY 1", f"the person at the bench said no: {question}"
            return


@pytest.fixture
def board(flash, open_uart, request):
    flash(PROJECT)
    uart = open_uart()
    b = Board(uart, request)
    deadline = time.time() + 10
    while time.time() < deadline:  # the board may still be starting
        try:
            b.send("IDLE", timeout=1)
            return b
        except pytest.fail.Exception:
            pass
    pytest.fail("the bring-up firmware doesn't answer on the debug UART")


def expect(segs, wanted: list[tuple[float, float]]) -> None:
    """Each tone's start and length within TOL_MS, starts relative to the first."""
    assert len(segs) == len(wanted), f"{len(segs)} tones, wanted {len(wanted)}: {segs}"
    t0 = segs[0][0]
    for (start, length), (w_start, w_len) in zip(segs, wanted):
        assert abs((start - t0) - w_start) <= TOL_MS, f"tones at {segs}"
        assert abs(length - w_len) <= TOL_MS, f"tones {segs}, wanted {wanted}"


def test_idle_is_silent(board):
    """With the tone off, PB0 sits low: the BS170 is off, no DC through the Buzzer."""
    m = re.fullmatch(r"IDLE high=(\d+) edges=(\d+)", board.send("IDLE")[-1])
    assert m and m.group(1) == "0" and m.group(2) == "0", m


def test_tone_600hz(board):
    """A steady tone: the pin runs at 600 Hz +-1 %, 50 % duty."""
    results = []

    def play():
        board.say("Playing a steady 600 Hz tone for 2 s")
        results.append(board.send("TONE 2000")[-1])

    board.confirm("Did you hear a steady tone for 2 s?", play)
    for r in results:
        m = re.fullmatch(r"PIN hz=(\d+) duty=(\d+)", r)
        assert m, r
        assert abs(int(m.group(1)) / 10 - HZ) <= HZ * 0.01, r
        assert 480 <= int(m.group(2)) <= 520, r


def test_key_blip(board):
    """A key press: one 30 ms blip (three, 0.5 s apart, to listen to)."""
    segs = []

    def play():
        board.say("Playing three key blips (30 ms)")
        for _ in range(3):
            segs.append(board.segments("BLIP 30"))
            time.sleep(0.5)

    board.confirm("Did you hear three short blips?", play)
    for s in segs:
        expect(s, [(0, 30)])


def test_warning_blip(board):
    """A Warning: one 250 ms blip."""
    segs = []

    def play():
        board.say("Playing a Warning blip (250 ms)")
        segs.append(board.segments("BLIP 250"))

    board.confirm("Did you hear one longer blip?", play)
    for s in segs:
        expect(s, [(0, 250)])


def test_startup_morse(board):
    """The startup Morse: "?" (..--..) at 24 WPM, 50 ms dot, 150 ms dash."""
    segs = []

    def play():
        board.say('Playing Morse "?" (di-di-dah-dah-di-dit) at 24 WPM')
        segs.append(board.segments("MORSE"))

    board.confirm('Did you hear Morse "?" (..--..)?', play)
    wanted, t = [], 0
    for c in "..--..":
        length = DOT_MS if c == "." else 3 * DOT_MS
        wanted.append((t, length))
        t += length + DOT_MS
    for s in segs:
        expect(s, wanted)


def test_fatal_with_red_led(board):
    """A Fatal Error: the tone for the whole second the red LED is lit, twice."""
    segs = []

    def play():
        board.say("Playing the Fatal Error beep: 1 s on, 1 s off, twice, with red LED")
        segs.append(board.segments("FATAL"))

    board.confirm("Did it beep twice, exactly while the red LED was lit?", play)
    for s in segs:
        expect(s, [(0, 1000), (2000, 1000)])
