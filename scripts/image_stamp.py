"""PlatformIO post-script: writes the image's length and CRC-32 into its details in
firmware.bin (issue #94, lib/helpers/src/gte/image_info.h), once the .bin is made.
scripts/framework_variant.py puts the details at 0x400.

The details sit at 0x400. The CRC is zlib's CRC-32 of the whole file with the CRC's own
four bytes read as 0. The ELF keeps 0 in both: only the .bin is an Update image.
"""

import struct
import zlib
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # SCons provides Import() when PlatformIO runs this script

    def Import(*names: str) -> None: ...


Import("env")
env: Any = globals()["env"]  # put there by Import("env")

INFO = 0x400
MAGIC = b"GTE-IMG\0"
MAX_SIZE = 1024 * 1024  # one flash bank


def stamp(target, source, env):
    path = Path(str(target[0]))
    data = bytearray(path.read_bytes())
    if data[INFO : INFO + 8] != MAGIC:  # noqa: E203
        raise SystemExit(f"image_stamp.py: no image details at 0x400 in {path}")
    if len(data) > MAX_SIZE:
        raise SystemExit(f"image_stamp.py: {path} is {len(data)} B, over one bank")
    struct.pack_into("<II", data, INFO + 12, len(data), 0)
    crc = zlib.crc32(bytes(data))
    struct.pack_into("<I", data, INFO + 16, crc)
    path.write_bytes(bytes(data))
    print(f"Image details stamped: {len(data)} B, CRC-32 {crc:08X}")


env.AddPostAction("$BUILD_DIR/${PROGNAME}.bin", stamp)
