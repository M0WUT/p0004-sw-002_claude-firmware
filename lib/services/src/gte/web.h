// The web API as Services see it (issues #35, #49). Core serves /config and
// the JSON API; an Application adds static files (its page at "/") and
// endpoints under /api/app/ (see application_service.h).
//
// A handler runs in the WEB task, with no lock held, and makes exactly one
// reply: Json(), Error(), Redirect(), or one of the streams.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/http_request.h"
#include "gte/json.h"
#include "gte/volume.h"

namespace gte {

// A file in flash, gzipped by scripts/web_files.py.
struct WebFile {
  const char *path;
  const char *type;
  const uint8_t *gzip;
  size_t size;
  const char *etag;  // quoted
};

struct WebFileList {
  const WebFile *items = nullptr;
  size_t count = 0;
};

class WebCall;
using WebHandler = void (*)(WebCall *call);

// A stream's next piece: up to `out`'s space. cursor[] holds where it has got
// to. kFailed closes the connection, so the client can tell it is incomplete.
enum class WebPiece : uint8_t { kMore, kDone, kFailed };
using WebGenerator = WebPiece (*)(WebCall *call, JsonWriter *out);

class WebCall {
 public:
  // Every stream piece has at least this much room.
  static constexpr size_t kPieceBytes = 2048;

  void *context() const { return context_; }  // as given to the registry
  bool is_post() const {
    return request_.method() == HttpRequest::Method::kPost;
  }
  const char *path() const { return request_.path(); }
  bool Query(const char *name, char *buf, size_t size) const {
    return request_.Query(name, buf, size);
  }
  // A member of the POST body's JSON object, as text.
  bool Field(const char *name, char *buf, size_t size) const {
    return JsonMember(request_.body(), name, buf, size);
  }

  bool HasField(const char *name) const {
    return JsonHasMember(request_.body(), name);
  }

  // A JSON reply that fits in kPieceBytes: write it, then FinishJson().
  JsonWriter *BeginJson(int status = 200);
  void FinishJson();
  // {"ok":true}
  void Ok();
  // {"ok":false,"error":"<why>"}
  void Error(int status, const char *why);
  void Redirect(const char *path);
  // A JSON reply of any length.
  void StreamJson(WebGenerator next) { StreamText(next, "application/json"); }
  // A reply of any length and Content-Type. A generator writes text that
  // isn't JSON at out->end(), then out->Advance().
  void StreamText(WebGenerator next, const char *type);
  // A download of exactly `size` bytes. `end` runs once, however it ends.
  void StreamFile(WebGenerator next, uint64_t size, const char *name,
                  WebHandler end);
  // A header for the reply to come, e.g. "Set-Cookie: ...". One per reply.
  void SetHeader(const char *line);
  // Run once the reply has been delivered (e.g. to restart).
  void AfterReply(void (*fn)()) { after_ = fn; }

  const char *peer() const { return peer_; }  // "10.0.0.2"

  // For generators, all 0 at the start.
  int32_t cursor[4] = {};
  File file;  // being sent

 private:
  friend class WebService;
  static constexpr size_t kHeadBytes = 1200;
  static constexpr int64_t kChunked = -1, kNoLength = -2;
  static constexpr size_t kChunkBytes = 8;  // "\r\n" and a chunk's size line

  void Reset();
  // Puts a head in front of the reply in body(), ready to send.
  void Head(int status, const char *type, const char *extra, int64_t length);
  void SendFile(const WebFile &file, int status);
  bool NextPiece();  // false: the stream failed
  char *body() { return out_ + kHeadBytes; }

  HttpRequest request_;
  char peer_[16] = {};
  void *context_ = nullptr;
  JsonWriter json_{nullptr, 0};
  int json_status_ = 200;
  char header_[96] = {};
  void (*after_)() = nullptr;
  WebGenerator next_ = nullptr;
  WebHandler end_ = nullptr;
  bool chunked_ = false;
  char json_last_ = 0;
  uint64_t left_ = 0;  // of a StreamFile

  char out_[kHeadBytes + kPieceBytes + kChunkBytes + 8];
  const char *send_ = nullptr;  // in out_
  size_t send_size_ = 0;
  const uint8_t *file_ = nullptr;  // in flash, after out_
  size_t file_size_ = 0;
  bool replied_ = false;
};

// Registration flags.
constexpr uint8_t kWebProtected = 1;  // needs a login
// Asked for by itself, about once a second: doesn't keep a login in use.
constexpr uint8_t kWebPolled = 2;

class WebRegistry {
 public:
  // path: from flash, e.g. "/api/app/reading". A full table, a path
  // outside /api/app/ or one registered twice is a Fatal Error.
  virtual void Get(const char *path, WebHandler handler, uint8_t flags = 0,
                   void *context = nullptr) = 0;
  virtual void Post(const char *path, WebHandler handler, uint8_t flags = 0,
                    void *context = nullptr) = 0;

 protected:
  ~WebRegistry() = default;
};

}  // namespace gte
