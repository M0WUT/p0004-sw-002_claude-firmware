// SNTP messages (RFC 4330 / RFC 5905 client mode), issue #46.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

constexpr size_t kSntpSize = 48;

// `cookie` goes out as our transmit timestamp and must come back as the
// origin: it is random, not the time, so a reply can't be forged blind.
void BuildSntpRequest(uint8_t buf[kSntpSize], uint64_t cookie);

enum class SntpResult : uint8_t { kIgnore, kRefused, kOk };
// kRefused: a kiss-o'-death. On kOk, *epoch_ms is the time now, allowing for a
// symmetric network delay within the measured `round_trip_ms`.
SntpResult ParseSntpReply(const uint8_t *buf, size_t size, uint64_t cookie,
                          uint32_t round_trip_ms, uint64_t *epoch_ms);

}  // namespace gte
