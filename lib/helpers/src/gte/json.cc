#include "gte/json.h"

#include <cmath>
#include <cstdio>
#include <cstring>
#include <initializer_list>

namespace gte {

namespace {

// The length of the valid UTF-8 sequence at s, or 0.
size_t Utf8Length(const char *s) {
  const uint8_t *p = reinterpret_cast<const uint8_t *>(s);
  if (p[0] < 0x80) return 1;
  auto more = [p](size_t i) { return (p[i] & 0xC0) == 0x80; };
  if (p[0] >= 0xC2 && p[0] <= 0xDF) return more(1) ? 2 : 0;
  if ((p[0] & 0xF0) == 0xE0) {
    if (p[0] == 0xE0 && p[1] < 0xA0) return 0;  // overlong
    if (p[0] == 0xED && p[1] > 0x9F) return 0;  // a surrogate
    return more(1) && more(2) ? 3 : 0;
  }
  if (p[0] >= 0xF0 && p[0] <= 0xF4) {
    if (p[0] == 0xF0 && p[1] < 0x90) return 0;
    if (p[0] == 0xF4 && p[1] > 0x8F) return 0;
    return more(1) && more(2) && more(3) ? 4 : 0;
  }
  return 0;
}

}  // namespace

// ------------------------------------------------------------- JsonWriter

void JsonWriter::Put(char c) {
  if (size_ >= capacity_) {
    overflowed_ = true;
    return;
  }
  buf_[size_++] = c;
  last_ = c;
}

void JsonWriter::Put(const char *text, size_t n) {
  for (size_t i = 0; i < n; i++) Put(text[i]);
}

void JsonWriter::Separate() {
  if (last_ && !strchr("{[:,", last_)) Put(',');
}

void JsonWriter::Open(char bracket) {
  Separate();
  Put(bracket);
}

void JsonWriter::Close(char bracket) { Put(bracket); }

void JsonWriter::Quote(const char *text) {
  Put('"');
  for (const char *p = text; *p;) {
    const char c = *p;
    if (c == '"' || c == '\\') {
      Put('\\');
      Put(c);
      p++;
    } else if (static_cast<uint8_t>(c) < 0x20) {
      char escape[8];
      snprintf(escape, sizeof(escape), "\\u%04x", c);
      Put(escape, 6);
      p++;
    } else if (const size_t n = Utf8Length(p)) {
      Put(p, n);
      p += n;
    } else {
      Put("\\ufffd", 6);
      p++;
    }
  }
  Put('"');
}

void JsonWriter::Key(const char *key) {
  Separate();
  Quote(key);
  Put(':');
}

void JsonWriter::String(const char *text) {
  Separate();
  Quote(text ? text : "");
}

void JsonWriter::Integer(int64_t v) {
  // newlib-nano's printf has no 64-bit integers.
  char tmp[24];
  size_t n = sizeof(tmp);
  uint64_t u =
      v < 0 ? static_cast<uint64_t>(-(v + 1)) + 1 : static_cast<uint64_t>(v);
  do {
    tmp[--n] = static_cast<char>('0' + u % 10);
    u /= 10;
  } while (u);
  if (v < 0) tmp[--n] = '-';
  Separate();
  Put(tmp + n, sizeof(tmp) - n);
}

void JsonWriter::Number(double v, uint8_t decimals) {
  if (!std::isfinite(v)) {
    Null();
    return;
  }
  char tmp[64];
  snprintf(tmp, sizeof(tmp), "%.*f", decimals, v);
  Literal(tmp);
}

void JsonWriter::Boolean(bool v) { Literal(v ? "true" : "false"); }

void JsonWriter::Null() { Literal("null"); }

void JsonWriter::Literal(const char *json) {
  Separate();
  Put(json, strlen(json));
}

// ------------------------------------------------------------------ reader

namespace {

const char *SkipSpace(const char *p) {
  while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
  return p;
}

int HexDigit(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

// Collects text; `ok` is false once it doesn't fit.
struct Sink {
  char *buf;
  size_t size;
  size_t n = 0;
  bool ok = true;
  void Put(char c) {
    if (!buf) return;
    if (n + 1 >= size) {
      ok = false;
      return;
    }
    buf[n++] = c;
  }
  void PutUtf8(uint32_t c) {
    if (c < 0x80) {
      Put(static_cast<char>(c));
    } else if (c < 0x800) {
      Put(static_cast<char>(0xC0 | (c >> 6)));
      Put(static_cast<char>(0x80 | (c & 0x3F)));
    } else if (c < 0x10000) {
      Put(static_cast<char>(0xE0 | (c >> 12)));
      Put(static_cast<char>(0x80 | ((c >> 6) & 0x3F)));
      Put(static_cast<char>(0x80 | (c & 0x3F)));
    } else {
      Put(static_cast<char>(0xF0 | (c >> 18)));
      Put(static_cast<char>(0x80 | ((c >> 12) & 0x3F)));
      Put(static_cast<char>(0x80 | ((c >> 6) & 0x3F)));
      Put(static_cast<char>(0x80 | (c & 0x3F)));
    }
  }
};

bool ReadHex4(const char **p, uint32_t *v) {
  *v = 0;
  for (int i = 0; i < 4; i++) {
    const int d = HexDigit(**p);
    if (d < 0) return false;
    *v = *v << 4 | static_cast<uint32_t>(d);
    (*p)++;
  }
  return true;
}

// Reads a string (p is at its opening quote); nullptr if it is malformed.
const char *ReadString(const char *p, Sink *out) {
  for (p++; *p != '"'; p++) {
    if (static_cast<uint8_t>(*p) < 0x20) return nullptr;  // includes the end
    if (*p != '\\') {
      out->Put(*p);
      continue;
    }
    p++;
    static const char kFrom[] = "\"\\/bfnrt", kTo[] = "\"\\/\b\f\n\r\t";
    if (*p == 'u') {
      p++;
      uint32_t c, low;
      if (!ReadHex4(&p, &c) || c == 0) return nullptr;  // no NULs in text
      if (c >= 0xDC00 && c <= 0xDFFF) return nullptr;
      if (c >= 0xD800 && c <= 0xDBFF) {
        if (p[0] != '\\' || p[1] != 'u') return nullptr;
        p += 2;
        if (!ReadHex4(&p, &low) || low < 0xDC00 || low > 0xDFFF) return nullptr;
        c = 0x10000 + ((c - 0xD800) << 10) + (low - 0xDC00);
      }
      out->PutUtf8(c);
      p--;
      continue;
    }
    const char *at = *p ? strchr(kFrom, *p) : nullptr;
    if (!at) return nullptr;
    out->Put(kTo[at - kFrom]);
  }
  return p + 1;
}

const char *SkipDigits(const char *p) {
  if (*p < '0' || *p > '9') return nullptr;
  while (*p >= '0' && *p <= '9') p++;
  return p;
}

// Reads a number, true, false or null.
const char *ReadLiteral(const char *p, Sink *out) {
  const char *start = p;
  for (const char *word : {"true", "false", "null"}) {
    const size_t n = strlen(word);
    if (strncmp(p, word, n)) continue;
    for (size_t i = 0; i < n; i++) out->Put(word[i]);
    return p + n;
  }
  if (*p == '-') p++;
  if (p[0] == '0' && p[1] >= '0' && p[1] <= '9') return nullptr;
  p = SkipDigits(p);
  if (p && *p == '.') p = SkipDigits(p + 1);
  if (p && (*p == 'e' || *p == 'E')) {
    p++;
    if (*p == '+' || *p == '-') p++;
    p = SkipDigits(p);
  }
  if (!p) return nullptr;
  for (const char *c = start; c < p; c++) out->Put(*c);
  return p;
}

// Walks a flat object. With a key, stops at that member's value (in `value`).
bool Walk(const char *p, const char *key, Sink *value) {
  p = SkipSpace(p);
  if (*p++ != '{') return false;
  p = SkipSpace(p);
  if (*p == '}') return !key && !*SkipSpace(p + 1);
  for (;;) {
    p = SkipSpace(p);
    if (*p != '"') return false;
    char name[32];
    Sink name_out{name, sizeof(name)};
    p = ReadString(p, &name_out);
    if (!p) return false;
    name[name_out.n] = 0;
    p = SkipSpace(p);
    if (*p++ != ':') return false;
    p = SkipSpace(p);
    const bool wanted = key && name_out.ok && !strcmp(name, key);
    Sink ignored{nullptr, 0};
    Sink *out = wanted ? value : &ignored;
    const bool null = !strncmp(p, "null", 4);
    p = *p == '"' ? ReadString(p, out) : ReadLiteral(p, out);
    if (!p) return false;
    if (wanted && null) return false;
    if (wanted) {
      if (value->buf) value->buf[value->n] = 0;
      return value->ok;
    }
    p = SkipSpace(p);
    if (*p == '}') return !key && !*SkipSpace(p + 1);
    if (*p++ != ',') return false;
  }
}

}  // namespace

bool JsonIsFlatObject(const char *text) { return Walk(text, nullptr, nullptr); }

bool JsonHasMember(const char *object, const char *key) {
  Sink ignored{nullptr, 0};
  return Walk(object, key, &ignored);
}

bool JsonMember(const char *object, const char *key, char *buf, size_t size) {
  Sink out{buf, size};
  return size && Walk(object, key, &out);
}

}  // namespace gte
