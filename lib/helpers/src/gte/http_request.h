// An HTTP/1.1 request, received in pieces (issue #49). Fixed size: what doesn't
// fit is refused with the right status.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

class HttpRequest {
 public:
  static constexpr size_t kMaxLine = 1400;  // holds any file's path, escaped
  static constexpr size_t kMaxHead = 3072;
  static constexpr size_t kMaxBody = 512;

  enum class Method : uint8_t { kGet, kHead, kPost, kOther };

  void Clear();
  // Where to receive the next bytes, and how many fit. After Received(), false
  // means there is more to come; otherwise the request is complete, with
  // status() 0, or the HTTP status it is refused with.
  char *buffer() { return buf_ + size_; }
  size_t space() const { return kMaxHead + kMaxBody - size_; }
  bool Received(size_t n);
  bool empty() const { return size_ == 0; }
  int status() const { return status_; }

  Method method() const { return method_; }
  // Decoded; "" until the request line has been read.
  const char *path() const { return path_; }
  // A query string's parameter, decoded. False if absent, malformed or too
  // long.
  bool Query(const char *name, char *buf, size_t size) const;
  // A header's value, or nullptr.
  const char *Header(const char *name) const;
  // A cookie's value. False if absent or too long.
  bool Cookie(const char *name, char *buf, size_t size) const;
  const char *body() const { return body_; }

 private:
  void ParseHead(size_t head_size);
  void ParseLine(char *line);
  bool Refuse(int status) {
    status_ = status;
    return true;
  }

  char buf_[kMaxHead + kMaxBody + 1] = {};
  size_t size_ = 0;
  size_t scanned_ = 0;
  int status_ = 0;
  Method method_ = Method::kOther;
  const char *path_ = "";
  const char *query_ = "";
  const char *headers_ = "";  // each "name:value" ends in a NUL; "" ends them
  bool head_done_ = false;
  char *body_ = buf_;
  size_t body_size_ = 0;
};

}  // namespace gte
