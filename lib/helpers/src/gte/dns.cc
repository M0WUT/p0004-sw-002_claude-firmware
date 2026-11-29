#include "gte/dns.h"

#include <cstring>

namespace gte {

namespace {

uint16_t Read16(const uint8_t *p) {
  return static_cast<uint16_t>(p[0] << 8 | p[1]);
}

// The offset just past the name at `at`, or 0 if it runs off the end.
size_t SkipName(const uint8_t *buf, size_t size, size_t at) {
  while (at < size) {
    if (buf[at] == 0) return at + 1;
    if ((buf[at] & 0xC0) == 0xC0) return at + 2;  // a pointer ends the name
    at += 1 + buf[at];
  }
  return 0;
}

}  // namespace

size_t BuildDnsQuery(uint8_t *buf, size_t size, uint16_t id, const char *name) {
  const size_t len = strlen(name);
  if (size < 12 + len + 2 + 4) return 0;
  memset(buf, 0, 12);
  buf[0] = static_cast<uint8_t>(id >> 8);
  buf[1] = static_cast<uint8_t>(id);
  buf[2] = 1;  // recursion desired
  buf[5] = 1;  // one question
  size_t at = 12;
  while (*name) {
    const char *dot = strchr(name, '.');
    const size_t label = dot ? static_cast<size_t>(dot - name) : strlen(name);
    if (!label || label > 63) return 0;
    buf[at++] = static_cast<uint8_t>(label);
    memcpy(buf + at, name, label);
    at += label;
    name += label + (dot ? 1 : 0);
  }
  const uint8_t end[] = {0, 0, 1, 0, 1};  // root, type A, class IN
  memcpy(buf + at, end, sizeof(end));
  return at + sizeof(end);
}

DnsResult ParseDnsReply(const uint8_t *buf, size_t size, uint16_t id,
                        uint8_t ip[4]) {
  if (size < 12 || Read16(buf) != id || !(buf[2] & 0x80))
    return DnsResult::kNotOurs;
  if (buf[3] & 0x0F) return DnsResult::kNotFound;
  size_t at = 12;
  for (uint16_t q = Read16(buf + 4); q; q--) {
    at = SkipName(buf, size, at);
    if (!at) return DnsResult::kNotFound;
    at += 4;
  }
  for (uint16_t a = Read16(buf + 6); a; a--) {
    at = SkipName(buf, size, at);
    if (!at || at + 10 > size) return DnsResult::kNotFound;
    const uint16_t type = Read16(buf + at), len = Read16(buf + at + 8);
    at += 10;
    if (at + len > size) return DnsResult::kNotFound;
    if (type == 1 && len == 4) {
      memcpy(ip, buf + at, 4);
      return DnsResult::kFound;
    }
    at += len;  // e.g. a CNAME before the address
  }
  return DnsResult::kNotFound;
}

}  // namespace gte
