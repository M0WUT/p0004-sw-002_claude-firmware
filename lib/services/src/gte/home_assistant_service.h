// The HOME_ASSISTANT Service (issues #16, #53): every Status Value and every
// non-secret Config Parameter as a read-only Home Assistant entity, through
// MQTT discovery. Home Assistant can't change anything: config is edited only
// from the web page, SCPI and the LCD.
//
// Our own small MQTT 3.1.1 client (gte/mqtt.h) on NETWORK's socket 7, which
// never waits for the network. ArduinoHA isn't used: it is AGPL-3.0.
//
// - One HA device per Instrument: id gte_<mac>, manufacturer M0WUT, model and
//   firmware version the Instrument's, named after the hostname.
// - Each value is one entity, named "<Service> · <Label>", with unique id
//   gte_<mac>_<service>_<id>. Booleans are binary_sensors, everything else a
//   sensor. Numbers have their unit and, as Status Values, a device class
//   where the quantity has one and state_class measurement. Temperatures are
//   in THERMAL's unit, in whole degrees. Icons follow #16's table.
// - Secret Config Parameters and OSS_LICENCES aren't exported.
// - On every (re)connect: every discovery message and every state, retained,
//   then `online` on the availability topic (the Last Will is `offline`).
//   After that a value is published when its text changes, at most once per
//   publish interval; a changed label, unit or hostname is discovered again.
// - Changing any of its Config Parameters (all Apply Mode Live) ends the
//   connection cleanly and starts a new one; the publish interval alone
//   applies at once.
// - While enabled, a broker that refuses the connection is Warning 1201, and
//   one that can't be reached Warning 1202. It tries again every 5 s.
// - It can't be enabled with no broker host. Clearing the host while it is
//   enabled is Warning 1203 until a host is set or it is turned off.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/base_service.h"
#include "gte/error_code.h"
#include "gte/mqtt.h"
#include "gte/network_service.h"

namespace gte {

GTE_ERROR_CODE(kBrokerRefused, 1201, kWarning,
               "MQTT broker refused the connection");
GTE_ERROR_CODE(kBrokerUnreachable, 1202, kWarning, "MQTT broker unreachable");
GTE_ERROR_CODE(kNoBrokerHost, 1203, kWarning, "MQTT broker host not set");
static_assert(CodeBelongsTo(kBrokerRefused.code, ServiceId::kHomeAssistant),
              "HOME_ASSISTANT codes are 1201-1299");

class HomeAssistantService : public BaseService {
 public:
  static constexpr uint16_t kKeepAliveS = 10;

  HomeAssistantService()
      : BaseService(ServiceId::kHomeAssistant, TaskSettings{20, 2048, 2}) {}
  const char *DisplayName() const override { return "Home Assistant"; }

 protected:
  void Initialise() override;
  void Tick() override;
  void DeclareConfig(ConfigList *list) override;
  bool ValidateConfigField(const char *id, const ConfigValue &v, char *reason,
                           size_t reason_size) override;
  void GetStatus(StatusList *list) override;
  ConfigBlock GetConfigBlock() override {
    return {&config_, sizeof(config_), 1};
  }

 private:
  struct Config {
    bool enabled = false;
    char broker_host[48] = "";
    int32_t broker_port = 1883;
    char username[48] = "";
    char password[48] = "";
    char discovery_prefix[48] = "homeassistant";
    int32_t publish_interval_s = 5;
  };
  enum class Phase : uint8_t {
    kOff,
    kWaiting,  // to (re)connect at retry_ms_
    kResolving,
    kConnecting,
    kAwaitingConnack,
    kConnected,
    kClosing,  // `offline`, DISCONNECT, then the new settings
  };
  // What was last published for one entity.
  struct Entity {
    uint32_t key;        // which value: its Service, kind and id
    uint32_t discovery;  // hash of its discovery message
    uint32_t state;      // hash of its state
    uint32_t published_ms;
    bool discovered;
    bool has_state;
    bool too_long;  // its discovery message didn't fit: not published
  };
  // One value, ready to publish.
  struct Value;

  static bool SameConfig(const Config &a, const Config &b);
  void ApplyConfig(const Config &c, uint32_t now);
  void Poll(uint32_t now);
  void Connect(uint32_t now, const uint8_t ip[4]);
  void SendConnect(uint32_t now);
  void Connected(uint32_t now);
  void Fail(uint32_t now, const ErrorCode &warning, const char *why);
  void OnLookup(uint32_t now, NetworkService::LookupResult result,
                const uint8_t ip[4]);
  static bool Reached(uint32_t now, uint32_t when) {
    return static_cast<int32_t>(now - when) >= 0;
  }
  Config ConfigNow();  // config_, read under the lock
  void Lost(uint32_t now);
  void StartClosing(uint32_t now);
  void CloseSocket();
  void ReadIncoming(uint32_t now);
  void Publish(uint32_t now);
  bool PublishService(uint32_t now, BaseService *s);
  bool PublishValue(uint32_t now, const Value &v);
  template <typename Build>
  bool Queue(Build build);
  bool Send(const char *topic, const char *payload, bool retain);
  void Flush();
  Entity *EntityAt(size_t index, uint32_t key);
  void SetStatus(const char *connection);

  Config config_;  // as set
  Config active_;  // in use
  Phase phase_ = Phase::kOff;
  uint32_t retry_ms_ = 0;
  uint32_t deadline_ms_ = 0;
  uint32_t connect_ms_ = 0;  // TcpConnect()
  NetworkService::Lookup lookup_;
  char device_[20] = {};  // gte_<mac>
  char availability_[40] = {};

  // The connection
  uint8_t out_[2048];  // packets not yet written to the W5500
  size_t out_size_ = 0, out_sent_ = 0;
  uint32_t ping_ms_ = 0;           // last PINGREQ
  uint32_t ping_answered_ms_ = 0;  // last PINGRESP (or the CONNACK)
  bool online_ = false;            // `online` published on this connection
  bool goodbye_ = false;           // kClosing: `offline` queued
  bool disconnect_sent_ = false;   // kClosing: and DISCONNECT
  MqttReader reader_;

  // Where the publishing pass is: the Service, the value within it, and the
  // entity record (every exported value so far)
  size_t pass_service_ = 0, pass_value_ = 0, pass_entity_ = 0;
  uint32_t pass_ms_ = 0;  // when the last pass started
  Entity *entities_ = nullptr;
  size_t entity_capacity_ = 0;
  StatusList status_list_;
  ConfigList config_list_;

  // Status Values, written with the lock held
  char connection_[16] = "disabled";
  char broker_[56] = "";
  size_t entity_count_ = 0;
};

HomeAssistantService &home_assistant();

}  // namespace gte
