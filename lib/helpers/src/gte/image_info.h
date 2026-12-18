// Image details (issue #94): every image carries its LCD Board, Instrument,
// version, length and CRC-32 at a fixed place, kImageInfoOffset, so GTE can
// tell whether an image suits it before installing it. The linker puts them
// there (scripts/framework_variant.py adds the section to the linker script);
// scripts/image_stamp.py writes the length and CRC into firmware.bin after the
// link, so an image flashed from the ELF holds
// 0 in both. hardware_tests/update_common.py reads the same layout.
//
// The Instrument is GTE_INSTRUMENT, a build flag that every env sets (gte.ini),
// to the name its Application's instrument_name() returns. The version is the
// Instrument's, GTE_INSTRUMENT_VERSION (issue #99): what Updates compare.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

struct ImageInfo {
  char magic[8];  // "GTE-IMG\0"
  uint32_t format;
  uint32_t length;  // of the whole image, bytes
  uint32_t crc;     // CRC-32 (zlib's) of the image, these 4 bytes read as 0
  char lcd_board[32];
  char instrument[32];
  char version[44];
};
static_assert(sizeof(ImageInfo) == 128, "update_common.py's layout");

constexpr uint32_t kImageInfoOffset = 0x400;
constexpr uint32_t kImageCrcOffset = kImageInfoOffset + 16;
constexpr uint32_t kImageFormat = 1;
// One flash bank: there is no bootloader, so an image runs from a whole bank.
constexpr uint32_t kMaxImageSize = 1024 * 1024;

// This image's own details (length and CRC 0 unless it came from a .bin).
const ImageInfo &OwnImageInfo();

// The magic and format are right, and every text ends inside its field.
bool ImageInfoValid(const ImageInfo &info);

// A version's major.minor.patch: "v1.2.3", "1.2", and "v1.2.3_dev1a2b3c" (a
// development build counts as its base version). False if it has none, as an
// untagged build's commit hash.
bool ParseVersion(const char *text, uint32_t out[3]);
// <0, 0 or >0 as a is lower than, the same as, or higher than b. A version
// with no major.minor.patch counts as 0.0.0.
int CompareVersions(const char *a, const char *b);

}  // namespace gte
