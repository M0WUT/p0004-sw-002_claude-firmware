// DNS messages (RFC 1035), just enough to look up one IPv4 address (issue
// #46).
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

// A query for `name`'s A record; its size, or 0 if the name doesn't fit.
size_t BuildDnsQuery(uint8_t *buf, size_t size, uint16_t id, const char *name);

enum class DnsResult : uint8_t { kNotOurs, kNotFound, kFound };
DnsResult ParseDnsReply(const uint8_t *buf, size_t size, uint16_t id,
                        uint8_t ip[4]);

}  // namespace gte
