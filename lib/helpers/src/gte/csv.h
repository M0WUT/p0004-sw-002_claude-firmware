// CSV fields as RFC 4180 has them, built into a fixed buffer (issue #30).
#pragma once
#include <cstddef>
#include <cstring>

namespace gte {

// One line at a time. A line that doesn't fit is cut short inside a field, but
// its quotes are always closed and its line end is always there.
class CsvLine {
 public:
  CsvLine(char *buf, size_t size) : buf_(buf), size_(size) {}

  // A field made of up to two parts, joined by ": " if the second isn't empty.
  void Field(const char *text, const char *more = nullptr) {
    if (truncated_ || (!first_ && !Put(','))) return;
    first_ = false;
    const bool both = more && *more;
    const bool quote = NeedsQuotes(text) || (both && NeedsQuotes(more));
    if (quote && !Put('"')) return;
    Text(text, quote);
    if (both) {
      Text(": ", quote);
      Text(more, quote);
    }
    // Put() keeps back enough room for this and for the line end.
    if (quote) buf_[length_++] = '"';
  }
  // Ends the line; its length.
  size_t End() {
    buf_[length_++] = '\r';
    buf_[length_++] = '\n';
    return length_;
  }
  bool truncated() const { return truncated_; }

 private:
  static constexpr size_t kReserve = 4;  // a quote, CR, LF and one spare

  static bool NeedsQuotes(const char *s) {
    return strpbrk(s, ",\"\r\n") != nullptr;
  }
  bool Put(char c) {
    if (length_ + kReserve >= size_) {
      truncated_ = true;
      return false;
    }
    buf_[length_++] = c;
    return true;
  }
  void Text(const char *s, bool quoted) {
    for (; *s && !truncated_; s++) {
      if (quoted && *s == '"') {
        if (length_ + 1 + kReserve >= size_) {  // both quotes, or neither
          truncated_ = true;
          return;
        }
        Put('"');
      }
      Put(*s);
    }
  }

  char *buf_;
  size_t size_;
  size_t length_ = 0;
  bool first_ = true;
  bool truncated_ = false;
};

}  // namespace gte
