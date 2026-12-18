#include "gte/image_info.h"

#include <Arduino.h>

#include <cctype>
#include <cstdlib>
#include <cstring>

#include "generated/version.h"

#ifndef GTE_INSTRUMENT
#define GTE_INSTRUMENT "GTE Core"
#endif

static_assert(sizeof(GTE_LCD_BOARD) <= 32, "LCD Board name too long");
static_assert(sizeof(GTE_INSTRUMENT) <= 32, "Instrument name too long");
static_assert(sizeof(VERSION_STRING) <= 44, "version too long");

// In its own section, which the linker script (as scripts/framework_variant.py
// writes it) places at kImageInfoOffset.
// C linkage keeps the symbol name simple.
extern "C" {
__attribute__((section(".gte_image_info"), used))
const gte::ImageInfo gte_image_info = {
    {'G', 'T', 'E', '-', 'I', 'M', 'G', 0},
    gte::kImageFormat,
    0,
    0,
    GTE_LCD_BOARD,
    GTE_INSTRUMENT,
    VERSION_STRING,
};
}

namespace gte {

const ImageInfo &OwnImageInfo() { return gte_image_info; }

static bool Terminated(const char *field, size_t size) {
  return memchr(field, 0, size) != nullptr;
}

bool ImageInfoValid(const ImageInfo &info) {
  return memcmp(info.magic, "GTE-IMG", 8) == 0 && info.format == kImageFormat &&
         Terminated(info.lcd_board, sizeof(info.lcd_board)) &&
         Terminated(info.instrument, sizeof(info.instrument)) &&
         Terminated(info.version, sizeof(info.version));
}

bool ParseVersion(const char *text, uint32_t out[3]) {
  const char *p = text;
  if (*p == 'v' || *p == 'V') p++;
  out[0] = out[1] = out[2] = 0;
  for (int i = 0; i < 3; i++) {
    if (!isdigit(static_cast<unsigned char>(*p))) return i >= 2;
    char *end;
    out[i] = static_cast<uint32_t>(strtoul(p, &end, 10));
    p = end;
    if (i < 2 && *p != '.') return i == 1;  // "1.2" is 1.2.0
    if (i < 2) p++;
  }
  // Anything after major.minor.patch must start a suffix, as "_dev1a2b".
  return *p == 0 || *p == '_' || *p == '-' || *p == '+';
}

int CompareVersions(const char *a, const char *b) {
  uint32_t va[3], vb[3];
  if (!ParseVersion(a, va)) va[0] = va[1] = va[2] = 0;
  if (!ParseVersion(b, vb)) vb[0] = vb[1] = vb[2] = 0;
  for (int i = 0; i < 3; i++)
    if (va[i] != vb[i]) return va[i] < vb[i] ? -1 : 1;
  return 0;
}

}  // namespace gte
