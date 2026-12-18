"""Image details and Update images for the tests of issue #94.

An image carries its details at INFO_OFFSET (lib/helpers/src/gte/image_info.h):

    0   magic       8   "GTE-IMG\\0"
    8   format      4   1
    12  length      4   the image's length in bytes
    16  crc         4   CRC-32 (zlib's) of the whole image, these 4 bytes read as 0
    20  lcd_board   32  e.g. "P0004-PCB-001 v1", NUL-padded
    52  instrument  32  e.g. "GTE Test"
    84  version     44  e.g. "v99.0.0"

scripts/image_stamp.py writes length and crc into each build's firmware.bin.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, replace

INFO_OFFSET = 0x400
INFO_FORMAT = "<8sIII32s32s44s"
INFO_SIZE = struct.calcsize(INFO_FORMAT)  # 128
CRC_AT = INFO_OFFSET + 16

UPDATE_ENV = "p0004-pcb-001_v1-test-update"  # the test Application as v99.0.0
UPDATE_V2_ENV = "p0004-pcb-001_v1-test-update-v2"  # the same, with config version 2
UPDATE_VERSION = "v99.0.0"


@dataclass(frozen=True)
class ImageInfo:
    magic: bytes
    format: int
    length: int
    crc: int
    lcd_board: str
    instrument: str
    version: str


def _text(b: bytes) -> str:
    return b.split(b"\0", 1)[0].decode()


def read_info(data: bytes) -> ImageInfo:
    f = struct.unpack_from(INFO_FORMAT, data, INFO_OFFSET)
    return ImageInfo(f[0], f[1], f[2], f[3], _text(f[4]), _text(f[5]), _text(f[6]))


def crc(data: bytes) -> int:
    """The CRC an image's details must hold."""
    return zlib.crc32(data[:CRC_AT] + bytes(4) + data[CRC_AT + 4 :])  # noqa: E203


def with_info(data: bytes, **changes) -> bytes:
    """The image with some of its details changed (lcd_board, instrument, version),
    and its length and CRC made right again."""
    info = replace(read_info(data), **changes)
    head = struct.pack(
        INFO_FORMAT,
        info.magic,
        info.format,
        len(data),
        0,
        info.lcd_board.encode(),
        info.instrument.encode(),
        info.version.encode(),
    )
    out = data[:INFO_OFFSET] + head + data[INFO_OFFSET + INFO_SIZE :]  # noqa: E203
    return out[:CRC_AT] + struct.pack("<I", crc(out)) + out[CRC_AT + 4 :]  # noqa: E203


def corrupted(data: bytes) -> bytes:
    """The image with one byte of its code changed, and its details left as they
    were: its CRC no longer matches."""
    at = len(data) // 2
    return data[:at] + bytes([data[at] ^ 0xFF]) + data[at + 1 :]  # noqa: E203
