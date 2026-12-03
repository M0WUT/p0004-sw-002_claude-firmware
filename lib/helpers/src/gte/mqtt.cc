#include "gte/mqtt.h"

#include <cstring>

namespace gte {

namespace {

constexpr uint8_t kConnect = 1, kPublish = 3, kPingRequest = 12,
                  kDisconnect = 14;
constexpr uint8_t kUsername = 0x80, kPassword = 0x40, kWillRetain = 0x20,
                  kWill = 0x04, kCleanSession = 0x02;

// Writes into a buffer, remembering if anything didn't fit.
class Writer {
 public:
  Writer(uint8_t *buf, size_t capacity) : buf_(buf), capacity_(capacity) {}

  void Byte(uint8_t b) {
    if (size_ < capacity_)
      buf_[size_] = b;
    else
      overflowed_ = true;
    size_++;
  }
  void Bytes(const void *data, size_t n) {
    const uint8_t *p = static_cast<const uint8_t *>(data);
    for (size_t i = 0; i < n; i++) Byte(p[i]);
  }
  void U16(size_t v) {
    Byte(static_cast<uint8_t>(v >> 8));
    Byte(static_cast<uint8_t>(v));
  }
  // A UTF-8 string or binary field: its length, then it.
  void Field(const void *data, size_t n) {
    if (n > 0xFFFF) overflowed_ = true;
    U16(n);
    Bytes(data, n);
  }
  void Field(const char *text) { Field(text, strlen(text)); }
  // The fixed header: type and flags, then the remaining length.
  void Header(uint8_t first, size_t remaining) {
    Byte(first);
    do {
      uint8_t b = remaining & 0x7F;
      remaining >>= 7;
      Byte(remaining ? (b | 0x80) : b);
    } while (remaining);
  }

  size_t Result() const { return overflowed_ ? 0 : size_; }

 private:
  uint8_t *buf_;
  size_t capacity_;
  size_t size_ = 0;
  bool overflowed_ = false;
};

bool Present(const char *s) { return s && *s; }

}  // namespace

size_t MqttConnect(uint8_t *buf, size_t capacity, const MqttConnectOptions &o) {
  const bool will = Present(o.will_topic);
  const bool user = Present(o.username);
  const bool pass = user && o.password;
  uint8_t flags = kCleanSession;
  size_t remaining = 10 + 2 + strlen(o.client_id);
  if (will) {
    flags |= kWill | (o.will_retain ? kWillRetain : 0);
    remaining += 2 + strlen(o.will_topic) + 2 + strlen(o.will_payload);
  }
  if (user) {
    flags |= kUsername;
    remaining += 2 + strlen(o.username);
  }
  if (pass) {
    flags |= kPassword;
    remaining += 2 + strlen(o.password);
  }
  Writer w(buf, capacity);
  w.Header(kConnect << 4, remaining);
  w.Field("MQTT");
  w.Byte(4);  // protocol level: 3.1.1
  w.Byte(flags);
  w.U16(o.keep_alive_s);
  w.Field(o.client_id);
  if (will) {
    w.Field(o.will_topic);
    w.Field(o.will_payload);
  }
  if (user) w.Field(o.username);
  if (pass) w.Field(o.password);
  return w.Result();
}

size_t MqttPublish(uint8_t *buf, size_t capacity, const char *topic,
                   const char *payload, size_t payload_size, bool retain) {
  Writer w(buf, capacity);
  w.Header(static_cast<uint8_t>(kPublish << 4 | (retain ? 1 : 0)),
           2 + strlen(topic) + payload_size);
  w.Field(topic);
  w.Bytes(payload, payload_size);
  return w.Result();
}

size_t MqttPingRequest(uint8_t *buf, size_t capacity) {
  Writer w(buf, capacity);
  w.Header(kPingRequest << 4, 0);
  return w.Result();
}

size_t MqttDisconnect(uint8_t *buf, size_t capacity) {
  Writer w(buf, capacity);
  w.Header(kDisconnect << 4, 0);
  return w.Result();
}

const char *MqttConnackText(uint8_t code) {
  switch (code) {
    case 0:
      return "accepted";
    case 1:
      return "protocol version not supported";
    case 2:
      return "client id rejected";
    case 3:
      return "server unavailable";
    case 4:
      return "bad user name or password";
    case 5:
      return "not authorised";
    default:
      return "unknown reason";
  }
}

void MqttReader::Reset() {
  stage_ = Stage::kFirst;
  length_ = got_ = 0;
  shift_ = 0;
}

bool MqttReader::Feed(const uint8_t *data, size_t size, size_t *used) {
  size_t i = 0;
  while (i < size) {
    const uint8_t b = data[i++];
    switch (stage_) {
      case Stage::kFirst:
        first_ = b;
        length_ = got_ = 0;
        shift_ = 0;
        stage_ = Stage::kLength;
        break;
      case Stage::kLength:
        length_ |= static_cast<uint32_t>(b & 0x7F) << shift_;
        shift_ = static_cast<uint8_t>(shift_ + 7);
        if (b & 0x80 && shift_ < 28) break;
        stage_ = Stage::kBody;
        if (length_ == 0) {
          stage_ = Stage::kFirst;
          *used = i;
          return true;
        }
        break;
      case Stage::kBody:
        if (got_ < sizeof(body_)) body_[got_] = b;
        if (++got_ == length_) {
          stage_ = Stage::kFirst;
          *used = i;
          return true;
        }
        break;
    }
  }
  *used = i;
  return false;
}

}  // namespace gte
