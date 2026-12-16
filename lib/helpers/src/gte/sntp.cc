#include "gte/sntp.h"

#include <cstring>

namespace gte {

namespace {

constexpr uint64_t kEpochOffsetS = 2'208'988'800ULL;  // 1900 to 1970

uint64_t Read64(const uint8_t *p) {
  uint64_t v = 0;
  for (int i = 0; i < 8; i++) v = v << 8 | p[i];
  return v;
}

// NTP timestamp to ms since 1970. Seconds wrap in 2036: values in the lower
// half of the range are in the era after that (RFC 4330 section 3).
int64_t ToEpochMs(uint64_t ntp) {
  uint64_t seconds = ntp >> 32;
  if (!(seconds & 0x80000000ULL)) seconds += 1ULL << 32;
  const uint64_t ms = ((ntp & 0xFFFFFFFFULL) * 1000) >> 32;
  return static_cast<int64_t>((seconds - kEpochOffsetS) * 1000 + ms);
}

}  // namespace

void BuildSntpRequest(uint8_t buf[kSntpSize], uint64_t cookie) {
  memset(buf, 0, kSntpSize);
  buf[0] = 0x23;  // version 4, client
  for (int i = 0; i < 8; i++)
    buf[40 + i] = static_cast<uint8_t>(cookie >> (56 - 8 * i));
}

SntpResult ParseSntpReply(const uint8_t *buf, size_t size, uint64_t cookie,
                          uint32_t round_trip_ms, uint64_t *epoch_ms) {
  if (size < kSntpSize || (buf[0] & 7) != 4 || Read64(buf + 24) != cookie)
    return SntpResult::kIgnore;
  if (buf[1] == 0) return SntpResult::kRefused;
  const uint64_t received = Read64(buf + 32), sent = Read64(buf + 40);
  if ((buf[0] >> 6) == 3 || buf[1] > 15 || !sent) return SntpResult::kIgnore;
  const int64_t t2 = ToEpochMs(received), t3 = ToEpochMs(sent);
  // 1900 to 1970 in the era before 2036: no clock of ours goes back so far.
  if (t3 < 0) return SntpResult::kIgnore;
  int64_t delay = static_cast<int64_t>(round_trip_ms) - (t3 - t2);
  if (!received || t3 < t2 || delay < 0) delay = 0;
  *epoch_ms = static_cast<uint64_t>(t3 + delay / 2);
  return SntpResult::kOk;
}

}  // namespace gte
