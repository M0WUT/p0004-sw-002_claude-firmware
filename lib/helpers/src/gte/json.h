// JSON (issue #49): a writer into a caller's buffer, and a reader for the flat
// objects the web API receives. Neither allocates.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

// Writes values in order; commas are added as needed. A long document is
// written in pieces: give each piece's writer the last character of the one
// before.
class JsonWriter {
 public:
  JsonWriter(char *buf, size_t capacity, char last = 0)
      : buf_(buf), capacity_(capacity), last_(last) {}

  void Open(char bracket);  // '{' or '['
  void Close(char bracket);
  void Key(const char *key);
  void String(const char *text);
  void Integer(int64_t v);
  void Number(double v, uint8_t decimals);  // null if not finite
  void Boolean(bool v);
  void Null();
  // Text that is already a JSON value.
  void Literal(const char *json);

  void Member(const char *key, const char *text) {
    Key(key);
    String(text);
  }
  void Member(const char *key, bool v) {
    Key(key);
    Boolean(v);
  }
  void Member(const char *key, int64_t v) {
    Key(key);
    Integer(v);
  }

  // For anything that isn't JSON: write at end(), then Advance().
  char *end() { return buf_ + size_; }
  void Advance(size_t n) { size_ += n; }

  size_t size() const { return size_; }
  size_t space() const { return capacity_ - size_; }
  char last() const { return last_; }
  bool overflowed() const { return overflowed_; }

 private:
  void Separate();
  void Put(char c);
  void Put(const char *text, size_t n);
  void Quote(const char *text);

  char *buf_;
  size_t capacity_;
  size_t size_ = 0;
  char last_;
  bool overflowed_ = false;
};

// True if `text` is one flat JSON object: members are strings, numbers,
// booleans or null.
bool JsonIsFlatObject(const char *text);
// A member of a flat object as text (a string's contents, or "20", "true";
// never null). False if there is no such member, it is null or it doesn't fit.
bool JsonHasMember(const char *object, const char *key);
bool JsonMember(const char *object, const char *key, char *buf, size_t size);

}  // namespace gte
