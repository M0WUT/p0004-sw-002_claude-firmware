"""The rig's USB logic analyser (a Saleae Logic, 8 channels D0-D7), through sigrok-cli.

capture() records all eight channels to a .sr file; samples() gives one byte per sample
(bit n = Dn); decode() runs a sigrok protocol decoder over a capture and returns its
annotations' text.
"""

import subprocess
from pathlib import Path

DRIVER = "fx2lafw"


def _run(args: list[str], timeout: float = 60) -> bytes:
    r = subprocess.run(["sigrok-cli", *args], capture_output=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"sigrok-cli {' '.join(args)}:\n{r.stderr.decode()}")
    return r.stdout


def capture(path: Path, samplerate: int, ms: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "-d",
            DRIVER,
            "--config",
            f"samplerate={samplerate}",
            "--time",
            f"{ms}ms",
            "-o",
            str(path),
        ]
    )
    return path


def samples(path: Path) -> bytes:
    return _run(["-i", str(path), "-O", "binary"])


def decode(path: Path, decoder: str, annotations: str) -> list[str]:
    """decoder: e.g. "uart:rx=D0:baudrate=115200"; annotations: e.g. "uart=rx-data"."""
    out = _run(["-i", str(path), "-P", decoder, "-A", annotations])
    # each line is "<decoder>-1: <text>", e.g. "uart-1: 47"
    return [ln.partition(": ")[2] for ln in out.decode().splitlines() if ": " in ln]


def runs(data: bytes, mask: int, min_len: int) -> list[int]:
    """The levels (masked) that held for at least min_len samples, in order, with
    repeats merged."""
    out: list[int] = []
    start = 0
    for i in range(1, len(data) + 1):
        if i == len(data) or (data[i] & mask) != (data[start] & mask):
            if i - start >= min_len:
                level = data[start] & mask
                if not out or out[-1] != level:
                    out.append(level)
            start = i
    return out
