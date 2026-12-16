// An IPv4 address in dotted decimal: four numbers 0 to 255, digits only. Not
// sscanf's %u, which also took " 1", "+1" and "-0" as numbers.
#pragma once
#include <cstdint>

namespace gte {

inline bool ParseIpv4(const char *text, uint8_t ip[4]) {
  uint8_t out[4];
  for (int i = 0; i < 4; i++) {
    if (i && *text++ != '.') return false;
    unsigned v = 0;
    int digits = 0;
    for (; *text >= '0' && *text <= '9'; text++) {
      if (++digits > 3) return false;
      v = v * 10 + static_cast<unsigned>(*text - '0');
    }
    if (!digits || v > 255) return false;
    out[i] = static_cast<uint8_t>(v);
  }
  if (*text) return false;
  for (int i = 0; i < 4; i++) ip[i] = out[i];
  return true;
}

}  // namespace gte
