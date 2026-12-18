"""Image details (issue #94): what every built image carries at a fixed place, so that
GTE can tell whether a file on a USB stick or SD card suits it before installing it.
Runs on this PC only: it builds the image and reads the file."""

import zlib

import pytest

from gte_fixtures import TEST_ENV, build_cached
from update_common import (
    INFO_OFFSET,
    UPDATE_ENV,
    UPDATE_VERSION,
    read_info,
)

pytestmark = [pytest.mark.core1, pytest.mark.test_app]


def test_image_details():
    """Builds the test Application as Instrument version v99.0.0 and reads its .bin
    file: at offset 0x400 it names LCD Board "P0004-PCB-001 v1", Instrument "GTE Test"
    and v99.0.0, the Instrument's version, with the file's length and its CRC-32; the
    build's GTE Core version is still Core's own.

    The CRC-32 is zlib's, over the whole file with the CRC's own four bytes read as 0
    (decided on #94). The image carries the Instrument's version, not Core's (#99)."""
    fw = build_cached(UPDATE_ENV)
    assert fw.image is not None
    data = fw.image.read_bytes()
    info = read_info(data)
    assert info.magic == b"GTE-IMG\0"
    assert info.lcd_board == "P0004-PCB-001 v1"
    assert info.instrument == "GTE Test"
    assert info.version == UPDATE_VERSION
    assert fw.core_version == build_cached(TEST_ENV).core_version != UPDATE_VERSION
    assert info.length == len(data)
    crc_at = INFO_OFFSET + 16
    zeroed = data[:crc_at] + bytes(4) + data[crc_at + 4 :]  # noqa: E203
    assert info.crc == zlib.crc32(zeroed)
    assert len(data) < 1024 * 1024  # fits in one flash bank
