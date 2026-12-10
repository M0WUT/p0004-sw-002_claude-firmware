"""Bring-up scratch checks for the user expansion connectors CN6-CN11, with the logic
analyser. Not production tests.

Clip the analyser to ONE connector at a time: GND to pin 1, D0 to pin 2, D1 to pin 3,
and so on. Then run that connector's checks, e.g.

  python hardware_tests/rigs.py run -- \
    hardware_tests/.venv/bin/pytest bringup/expansion -v -k CN9

Every connector gets the GPIO walk (each pin driven on its own). The 3-, 4- and 5-pin
connectors also run in their primary function: UART4 on CN6, I2C1/I2C2 on CN7/CN8,
SPI6 on CN9. Captures are kept in bringup/logs/ for PulseView.
"""

import time
from pathlib import Path

import pytest

import logic

PROJECT = Path(__file__).parent
LOGS = PROJECT.parent / "logs"

# connector -> its signals, pin 2 upwards (= D0 upwards)
CONNECTORS = {
    "CN6": ["PA0 UART4_TX", "PA1 UART4_RX"],
    "CN7": ["PB6 I2C1_SCL", "PB7 I2C1_SDA", "PB5 ~I2C1_ALERT"],
    "CN8": ["PB10 I2C2_SCL", "PB11 I2C2_SDA", "PB12 ~I2C2_ALERT"],
    "CN9": ["PA4 ~SPI6_CS", "PA5 SPI6_SCK", "PA6 SPI6_MISO", "PA7 SPI6_MOSI"],
    "CN10": ["PC13", "PA2", "PB1", "PC3_C", "PB2"],
    "CN11": ["PA3", "PC5", "PC0", "PC15", "PC14"],
}


@pytest.fixture
def board(flash, open_uart):
    """send(cmd): give the expansion firmware a command and wait for its OK."""
    flash(PROJECT)
    uart = open_uart()

    def send(cmd: str):
        uart.clear()
        uart.write(f"\n{cmd}\n".encode())
        uart.wait_for(f"^OK {cmd}\\r?$", timeout=3)
        time.sleep(0.05)  # a few cycles before capturing

    yield send
    send("STOP")


def _channel(connector: str, i: int) -> str:
    return f"D{i} = {connector}.{i + 2} {CONNECTORS[connector][i]}"


@pytest.mark.parametrize("connector", CONNECTORS)
def test_gpio_walk(board, connector, request):
    """All high, each pin alone high, all low: finds open pins, shorts and swaps."""
    signals = CONNECTORS[connector]
    n = len(signals)
    mask = (1 << n) - 1
    board(f"WALK {connector}")
    path = logic.capture(LOGS / f"{request.node.name}.sr", 1_000_000, 100)
    data = logic.samples(path)
    seen = logic.runs(data, mask, min_len=500)  # 1 ms slots at 1 MHz

    cycle = [mask] + [1 << i for i in range(n)] + [0]
    problems = []
    for i in range(n):
        levels = {(b >> i) & 1 for b in data}
        if levels != {0, 1}:
            problems.append(
                f"{_channel(connector, i)}: stuck {'high' if 1 in levels else 'low'}"
            )
    for level in sorted(set(seen) - set(cycle)):
        high = [_channel(connector, i) for i in range(n) if level >> i & 1]
        problems.append(
            f"unexpected level {level:0{n}b}: high together: {high or 'none'}"
        )
    if not problems:
        # the levels must come round in the walk's order
        start = seen.index(mask)
        got = seen[start : start + 3 * len(cycle)]  # noqa: E203
        want = (cycle * 3)[: len(got)]
        if got != want or len(got) < 2 * len(cycle):
            problems.append(f"order: got {[f'{v:0{n}b}' for v in got]}")
    assert not problems, f"{connector} walk ({path}):\n  " + "\n  ".join(problems)


def test_uart4_CN6(board, request):
    """TX only: the analyser can't drive RX (the walk checks RX's wiring)."""
    board("UART4")
    path = logic.capture(LOGS / f"{request.node.name}.sr", 4_000_000, 100)
    data = logic.decode(path, "uart:rx=D0:baudrate=115200", "uart=rx-data")
    text = bytes(int(h, 16) for h in data if len(h) == 2).decode("ascii", "replace")
    assert "GTE UART4 " in text, f"decoded on D0 ({path}): {text!r}"


def test_uart4_loopback_CN6(flash, open_uart):
    """CN6 with TX (pin 2) wired to RX (pin 3); no analyser needed. The GPIO walk
    fails on CN6 while the loopback is fitted (the two pins are joined)."""
    flash(PROJECT)
    uart = open_uart()
    uart.clear()
    uart.write(b"\nLOOP4\n")
    got = uart.wait_for(r"^LOOP4 (.*?)\r?$", timeout=3).group(1)
    assert got == "GTE LOOPBACK 0123456789 ~!@#", f"UART4 RX got {got!r}"


def test_spi6_loopback_CN9(flash, open_uart):
    """CN9 with MOSI (pin 5) wired to MISO (pin 4); no analyser needed. The GPIO walk
    fails on CN9 while the loopback is fitted (the two pins are joined)."""
    flash(PROJECT)
    uart = open_uart()
    uart.clear()
    uart.write(b"\nLOOP6\n")
    got = uart.wait_for(r"^LOOP6 (.*?)\r?$", timeout=3).group(1)
    assert got == "GTE SPI LOOPBACK 0123456789 ~!@#", f"SPI6 MISO got {got!r}"


@pytest.mark.parametrize("connector", ["CN7", "CN8"])
def test_i2c_pullups(board, connector, request):
    """SCL and SDA stay high against the MCU's weak pull-down. (The analyser reads a
    floating input as high, so the idle bus alone proves nothing.)"""
    board(f"PULLDOWN {connector}")
    path = logic.capture(LOGS / f"{request.node.name}.sr", 1_000_000, 20)
    raw = logic.samples(path)
    missing = [
        _channel(connector, i) for i in (0, 1) if not all(b >> i & 1 for b in raw)
    ]
    assert not missing, f"no pull-up on: {missing} ({path})"


@pytest.mark.parametrize("bus,connector", [("I2C1", "CN7"), ("I2C2", "CN8")])
def test_i2c(board, bus, connector, request):
    """A write to 0x2A (nothing there, so NACK) and ~ALERT toggling as a GPIO."""
    board(bus)
    path = logic.capture(LOGS / f"{request.node.name}.sr", 4_000_000, 100)
    raw = logic.samples(path)
    ann = logic.decode(path, "i2c:scl=D0:sda=D1", "i2c")
    assert any(
        "Address write: 2A" in a for a in ann
    ), f"no write to 0x2A decoded ({path}): {ann[:20]}"
    alert = {b >> 2 & 1 for b in raw}
    assert alert == {0, 1}, f"{_channel(connector, 2)} didn't toggle"


def test_spi6_CN9(board, request):
    """MOSI, SCK and ~CS; MISO only reads back (pulled up, so FF)."""
    board("SPI6")
    path = logic.capture(LOGS / f"{request.node.name}.sr", 8_000_000, 100)
    ann = logic.decode(path, "spi:cs=D0:clk=D1:miso=D2:mosi=D3", "spi=mosi-data")
    text = bytes(int(h, 16) for h in ann if len(h) == 2).decode("ascii", "replace")
    assert "GTE SPI6" in text, f"decoded MOSI on D3 ({path}): {text!r}"
