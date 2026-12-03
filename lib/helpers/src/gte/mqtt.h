// MQTT 3.1.1 packets (issue #53): just what a client that only publishes needs.
// CONNECT with a Last Will and credentials, QoS 0 PUBLISH, PINGREQ and
// DISCONNECT out; CONNACK and PINGRESP in. Nothing here does I/O or allocates.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

struct MqttConnectOptions {
  const char *client_id = "";
  uint16_t keep_alive_s = 0;
  const char *username = nullptr;  // nullptr or "": none
  const char *password = nullptr;  // sent only with a username
  const char *will_topic = nullptr;
  const char *will_payload = "";
  bool will_retain = false;
};

// Each writes one packet into `buf` and returns its size, or 0 if it doesn't
// fit.
size_t MqttConnect(uint8_t *buf, size_t capacity, const MqttConnectOptions &o);
size_t MqttPublish(uint8_t *buf, size_t capacity, const char *topic,
                   const char *payload, size_t payload_size, bool retain);
size_t MqttPingRequest(uint8_t *buf, size_t capacity);
size_t MqttDisconnect(uint8_t *buf, size_t capacity);

// CONNACK's return codes (0 accepted) as text, e.g. "not authorised".
const char *MqttConnackText(uint8_t code);

// Splits what the broker sends into packets. Bodies longer than the buffer are
// skipped; a client that subscribes to nothing never gets one.
class MqttReader {
 public:
  enum Type : uint8_t { kConnack = 2, kPublish = 3, kPingResponse = 13 };

  // Takes bytes until a packet is complete: then true, with type() and body()
  // that packet's, and `*used` how many bytes it took. Call again with the
  // rest.
  bool Feed(const uint8_t *data, size_t size, size_t *used);
  void Reset();

  uint8_t type() const { return first_ >> 4; }
  const uint8_t *body() const { return body_; }
  size_t body_size() const { return length_ < sizeof(body_) ? length_ : 0; }

 private:
  enum class Stage : uint8_t { kFirst, kLength, kBody };
  Stage stage_ = Stage::kFirst;
  uint8_t first_ = 0;
  uint32_t length_ = 0;
  uint8_t shift_ = 0;
  uint32_t got_ = 0;
  uint8_t body_[8] = {};
};

}  // namespace gte
