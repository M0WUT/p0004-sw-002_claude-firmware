#include "gte/http_request.h"

#include <strings.h>

#include <cctype>
#include <cstdlib>
#include <cstring>

namespace gte {

namespace {

int HexDigit(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

// Decodes %XX (and '+' as a space in a query) from [p, end). False if it is
// malformed, holds a NUL or doesn't fit. Decoding in place is fine.
bool Decode(const char *p, const char *end, bool query, char *out,
            size_t size) {
  size_t n = 0;
  while (p < end) {
    char c = *p++;
    if (c == '%') {
      if (end - p < 2) return false;
      const int high = HexDigit(p[0]), low = HexDigit(p[1]);
      if (high < 0 || low < 0) return false;
      c = static_cast<char>(high << 4 | low);
      if (!c) return false;
      p += 2;
    } else if (c == '+' && query) {
      c = ' ';
    }
    if (n + 1 >= size) return false;
    out[n++] = c;
  }
  out[n] = 0;
  return true;
}

bool IsToken(const char *s) {
  if (!*s) return false;
  for (; *s; s++)
    if (!isalnum(static_cast<unsigned char>(*s)) &&
        !strchr("!#$%&'*+-.^_`|~", *s))
      return false;
  return true;
}

}  // namespace

void HttpRequest::Clear() {
  size_ = scanned_ = body_size_ = 0;
  status_ = 0;
  method_ = Method::kOther;
  path_ = query_ = headers_ = "";
  head_done_ = false;
  body_ = buf_;
}

bool HttpRequest::Received(size_t n) {
  size_ += n;
  buf_[size_] = 0;
  if (!head_done_) {
    // The head ends with an empty line; a bare LF is accepted as a line end.
    size_t head = 0;
    for (; scanned_ < size_ && !head; scanned_++) {
      if (buf_[scanned_] != '\n') continue;
      if (scanned_ >= 1 && buf_[scanned_ - 1] == '\n')
        head = scanned_ + 1;
      else if (scanned_ >= 2 && buf_[scanned_ - 1] == '\r' &&
               buf_[scanned_ - 2] == '\n')
        head = scanned_ + 1;
    }
    const char *line_end = static_cast<const char *>(memchr(buf_, '\n', size_));
    const size_t line = line_end ? static_cast<size_t>(line_end - buf_) : size_;
    if (line > kMaxLine) return Refuse(414);
    if (head > kMaxHead || (!head && size_ >= kMaxHead)) return Refuse(431);
    if (!head) return false;
    if (memchr(buf_, 0, head)) return Refuse(400);
    body_ = buf_ + head;
    ParseHead(head);
    head_done_ = true;
    if (status_) return true;
  }
  const size_t have = size_ - static_cast<size_t>(body_ - buf_);
  if (have < body_size_) return false;
  // Anything after the body is ignored: one request per connection.
  body_[body_size_] = 0;
  return true;
}

void HttpRequest::ParseHead(size_t head_size) {
  // Split into lines, NUL-terminated and packed.
  char *line = buf_;
  char *const end = buf_ + head_size;
  bool first = true;
  headers_ = "";
  char *out = nullptr;
  int lengths = 0;
  while (line < end) {
    char *eol = static_cast<char *>(memchr(line, '\n', end - line));
    if (!eol) break;
    char *last = eol;
    if (last > line && last[-1] == '\r') last--;
    *last = 0;
    if (memchr(line, '\r', last - line)) {
      status_ = 400;
      return;
    }
    if (first) {
      first = false;
      ParseLine(line);
      if (status_) return;
      out = eol + 1;
      headers_ = out;
    } else if (last == line) {
      *out = 0;
      break;
    } else {
      char *colon = strchr(line, ':');
      if (!colon) {
        status_ = 400;
        return;
      }
      *colon = 0;
      if (!IsToken(line)) {  // also refuses folded lines
        status_ = 400;
        return;
      }
      *colon = ':';
      if (!strncasecmp(line, "content-length:", 15)) lengths++;
      const size_t n = static_cast<size_t>(last - line) + 1;
      memmove(out, line, n);
      out += n;
    }
    line = eol + 1;
  }
  if (!Header("host")) {
    status_ = 400;
  } else if (Header("transfer-encoding")) {
    status_ = 501;
  } else if (const char *text = Header("content-length")) {
    char *stop;
    const unsigned long v = strtoul(text, &stop, 10);  // NOLINT(runtime/int)
    if (lengths > 1 || !isdigit(static_cast<unsigned char>(*text)) || *stop)
      status_ = 400;
    else if (v > kMaxBody)
      status_ = 413;
    else
      body_size_ = v;
  } else if (method_ == Method::kPost) {
    status_ = 411;
  }
}

void HttpRequest::ParseLine(char *line) {
  char *target = strchr(line, ' ');
  char *version = target ? strchr(target + 1, ' ') : nullptr;
  if (!version || strchr(version + 1, ' ')) {
    status_ = 400;
    return;
  }
  *target++ = 0;
  *version++ = 0;
  if (strcmp(version, "HTTP/1.1")) {
    status_ = strncmp(version, "HTTP/", 5) ? 400 : 505;
    return;
  }
  if (!IsToken(line) || *target != '/') {
    status_ = 400;
    return;
  }
  if (!strcmp(line, "GET"))
    method_ = Method::kGet;
  else if (!strcmp(line, "HEAD"))
    method_ = Method::kHead;
  else if (!strcmp(line, "POST"))
    method_ = Method::kPost;
  char *q = strchr(target, '?');
  char *path_end = q ? q : target + strlen(target);
  if (q) query_ = q + 1;
  if (!Decode(target, path_end, false, target, path_end - target + 1)) {
    status_ = 400;
    return;
  }
  path_ = target;
  // No path in the firmware has "." or ".." in it.
  for (const char *p = path_; (p = strchr(p, '/')); p++)
    if (!strcmp(p, "/.") || !strcmp(p, "/..") || !strncmp(p, "/./", 3) ||
        !strncmp(p, "/../", 4))
      status_ = 400;
}

bool HttpRequest::Query(const char *name, char *buf, size_t size) const {
  const size_t name_size = strlen(name);
  for (const char *p = query_; *p;) {
    const char *end = strchr(p, '&');
    if (!end) end = p + strlen(p);
    if (!strncmp(p, name, name_size) && p[name_size] == '=')
      return Decode(p + name_size + 1, end, true, buf, size);
    p = *end ? end + 1 : end;
  }
  return false;
}

const char *HttpRequest::Header(const char *name) const {
  const size_t n = strlen(name);
  for (const char *p = headers_; *p; p += strlen(p) + 1) {
    if (strncasecmp(p, name, n) || p[n] != ':') continue;
    p += n + 1;
    while (*p == ' ' || *p == '\t') p++;
    return p;
  }
  return nullptr;
}

bool HttpRequest::Cookie(const char *name, char *buf, size_t size) const {
  const char *p = Header("cookie");
  const size_t n = strlen(name);
  while (p && *p) {
    while (*p == ' ') p++;
    const size_t len = strcspn(p, ";");
    if (!strncmp(p, name, n) && p[n] == '=') {
      const size_t value = len - n - 1;
      if (value >= size) return false;
      memcpy(buf, p + n + 1, value);
      buf[value] = 0;
      return true;
    }
    p += len;
    if (*p) p++;
  }
  return false;
}

}  // namespace gte
