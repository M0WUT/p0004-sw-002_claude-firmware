#include "gte/home_assistant_service.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>

#include <cctype>
#include <cinttypes>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "gte/gte.h"
#include "gte/json.h"
#include "gte/logging_helper.h"
#include "gte/mqtt.h"
#include "gte/service_helper.h"

namespace gte {

namespace {

constexpr uint8_t kSocket = NetworkService::kMqttSocket;
constexpr uint32_t kRetryMs = 5000;
constexpr uint32_t kConnectTimeoutMs = 10000;  // TCP, then the CONNACK
constexpr uint32_t kPingMs = 5000;             // well inside the keep-alive
constexpr uint32_t kCloseTimeoutMs = 2000;
constexpr uint32_t kWorkMs = 5;    // publishing, per tick
constexpr uint32_t kPassMs = 250;  // between passes over every value
constexpr uint32_t kConnectGraceMs =
    100;                           // before a closed socket means refused
constexpr size_t kStateMax = 255;  // HA's limit for a state

HomeAssistantService g_home_assistant;

// FNV-1a
uint32_t Hash(const char *text, uint32_t h = 2166136261u) {
  for (; *text; text++) {
    h ^= static_cast<uint8_t>(*text);
    h *= 16777619u;
  }
  return h;
}

bool IsTemperature(const char *unit) {
  return unit && (!strcmp(unit, "°C") || !strcmp(unit, "°F"));
}

// Status Values' icons and device classes, by quantity (#16's table)
struct Quantity {
  const char *unit;
  const char *icon;
  const char *device_class;
};
constexpr Quantity kQuantities[] = {
    {"°C", "mdi:thermometer", "temperature"},
    {"°F", "mdi:thermometer", "temperature"},
    {"V", "mdi:flash-triangle", "voltage"},
    {"A", "mdi:current-dc", "current"},
    {"W", "mdi:lightning-bolt", "power"},
    {"rpm", "mdi:fan", nullptr},
};

const Quantity *QuantityOf(const char *unit) {
  for (const Quantity &q : kQuantities)
    if (unit && !strcmp(unit, q.unit)) return &q;
  return nullptr;
}

// A host name or IPv4 address: letters, digits, '-' and '.'.
bool IsHost(const char *s) {
  for (; *s; s++)
    if (!isalnum(static_cast<unsigned char>(*s)) && *s != '-' && *s != '.')
      return false;
  return true;
}

// A topic level prefix: no wildcards or spaces, and no '/' at either end.
bool IsPrefix(const char *s) {
  const size_t n = strlen(s);
  if (!n || s[0] == '/' || s[n - 1] == '/') return false;
  for (; *s; s++)
    if (*s == '+' || *s == '#' || isspace(static_cast<unsigned char>(*s)))
      return false;
  return true;
}

}  // namespace

HomeAssistantService &home_assistant() { return g_home_assistant; }

// One value, as Home Assistant gets it.
struct HomeAssistantService::Value {
  const char *service;  // lower case, e.g. "home_assistant"
  const char *id;
  char name[80];
  bool binary;
  bool status;  // a Status Value (not a Config Parameter)
  bool numeric;
  const char *unit;
  const char *icon;
  const char *device_class;
  char state[kStateMax + 1];
};

void HomeAssistantService::Initialise() {
  const uint8_t *m = network().mac();
  snprintf(device_, sizeof(device_), "gte_%02x%02x%02x%02x%02x%02x", m[0], m[1],
           m[2], m[3], m[4], m[5]);
  snprintf(availability_, sizeof(availability_), "%s/availability", device_);
  active_ = Config{};
}

// ------------------------------------------------------------ the connection

bool HomeAssistantService::SameConfig(const Config &a, const Config &b) {
  return a.enabled == b.enabled && !strcmp(a.broker_host, b.broker_host) &&
         a.broker_port == b.broker_port && !strcmp(a.username, b.username) &&
         !strcmp(a.password, b.password) &&
         !strcmp(a.discovery_prefix, b.discovery_prefix) &&
         a.publish_interval_s == b.publish_interval_s;
}

HomeAssistantService::Config HomeAssistantService::ConfigNow() {
  Lock();
  const Config c = config_;
  Unlock();
  return c;
}

void HomeAssistantService::Tick() {
  const uint32_t now = millis();
  const Config c = ConfigNow();
  if (!SameConfig(c, active_) && phase_ != Phase::kClosing) {
    // Only the publish interval needs no new connection.
    Config without_interval = c;
    without_interval.publish_interval_s = active_.publish_interval_s;
    if (SameConfig(without_interval, active_)) {
      active_.publish_interval_s = c.publish_interval_s;
    } else if (phase_ == Phase::kConnected) {
      StartClosing(now);
    } else {
      ApplyConfig(c, now);
    }
  }
  Poll(now);
}

void HomeAssistantService::ApplyConfig(const Config &c, uint32_t now) {
  CloseSocket();
  active_ = c;
  Lock();
  if (c.enabled && c.broker_host[0])
    snprintf(broker_, sizeof(broker_), "%s:%" PRId32, c.broker_host,
             c.broker_port);
  else
    broker_[0] = 0;
  Unlock();
  if (c.enabled && c.broker_host[0]) {
    ClearWarning(kNoBrokerHost);
    phase_ = Phase::kWaiting;
    retry_ms_ = now;
    SetStatus("connecting");
    return;
  }
  phase_ = Phase::kOff;
  ClearWarning(kBrokerRefused);
  ClearWarning(kBrokerUnreachable);
  if (c.enabled) {  // the host was cleared after enabling
    SetStatus("no broker");
    WarnOnce(kNoBrokerHost);
  } else {
    SetStatus("disabled");
    ClearWarning(kNoBrokerHost);
  }
}

void HomeAssistantService::Poll(uint32_t now) {
  switch (phase_) {
    case Phase::kOff:
      return;
    case Phase::kWaiting: {
      if (!Reached(now, retry_ms_)) return;
      if (!network().Online()) {
        SetStatus("no network");
        retry_ms_ = now + 500;
        return;
      }
      uint8_t ip[4];
      OnLookup(
          now,
          network().StartLookup(kSocket, active_.broker_host, &lookup_, ip),
          ip);
      return;
    }
    case Phase::kResolving: {
      uint8_t ip[4];
      OnLookup(now, network().PollLookup(kSocket, &lookup_, ip), ip);
      return;
    }
    case Phase::kConnecting:
      switch (network().GetTcpState(kSocket)) {
        case NetworkService::TcpState::kOpen:
          SendConnect(now);
          return;
        case NetworkService::TcpState::kBusy:
          if (Reached(now, deadline_ms_))
            Fail(now, kBrokerUnreachable, "no answer");
          return;
        default:
          // Just after the command the socket may not have left INIT yet.
          if (now - connect_ms_ >= kConnectGraceMs)
            Fail(now, kBrokerUnreachable, "connection refused");
          return;
      }
    case Phase::kAwaitingConnack:
    case Phase::kConnected:
      ReadIncoming(now);
      if (phase_ == Phase::kConnected) Publish(now);
      return;
    case Phase::kClosing:
      // `offline` and DISCONNECT as soon as there's room for them, after
      // whatever was half-sent.
      Flush();
      if (!goodbye_) goodbye_ = Send(availability_, "offline", true);
      if (goodbye_ && !disconnect_sent_)
        disconnect_sent_ = Queue(MqttDisconnect);
      Flush();
      if (network().GetTcpState(kSocket) != NetworkService::TcpState::kOpen ||
          Reached(now, deadline_ms_) ||
          (disconnect_sent_ && out_size_ == 0 &&
           network().TcpDrained(kSocket))) {
        ApplyConfig(ConfigNow(), now);  // closes the socket
        Poll(now);
      }
      return;
  }
}

void HomeAssistantService::OnLookup(uint32_t now,
                                    NetworkService::LookupResult result,
                                    const uint8_t ip[4]) {
  switch (result) {
    case NetworkService::LookupResult::kFound:
      Connect(now, ip);
      break;
    case NetworkService::LookupResult::kPending:
      phase_ = Phase::kResolving;
      break;
    case NetworkService::LookupResult::kFailed:
      Fail(now, kBrokerUnreachable, lookup_.why);
      break;
  }
}

void HomeAssistantService::Connect(uint32_t now, const uint8_t ip[4]) {
  if (!network().TcpConnect(kSocket, ip,
                            static_cast<uint16_t>(active_.broker_port))) {
    Fail(now, kBrokerUnreachable, "no network");
    return;
  }
  Lock();  // the address in use, once a name is resolved
  snprintf(broker_, sizeof(broker_), "%u.%u.%u.%u:%" PRId32, ip[0], ip[1],
           ip[2], ip[3], active_.broker_port);
  Unlock();
  phase_ = Phase::kConnecting;
  connect_ms_ = now;
  deadline_ms_ = now + kConnectTimeoutMs;
}

void HomeAssistantService::SendConnect(uint32_t now) {
  out_size_ = out_sent_ = 0;
  MqttConnectOptions o;
  o.client_id = device_;
  o.keep_alive_s = kKeepAliveS;
  o.username = active_.username;
  o.password = active_.password;
  o.will_topic = availability_;
  o.will_payload = "offline";
  o.will_retain = true;
  out_size_ = MqttConnect(out_, sizeof(out_), o);
  Flush();
  phase_ = Phase::kAwaitingConnack;
  deadline_ms_ = now + kConnectTimeoutMs;
}

void HomeAssistantService::ReadIncoming(uint32_t now) {
  const NetworkService::TcpState state = network().GetTcpState(kSocket);
  uint8_t buf[64];
  size_t n;
  while ((n = network().TcpRead(kSocket, buf, sizeof(buf))) > 0) {
    size_t at = 0;
    while (at < n) {
      size_t used;
      const bool whole = reader_.Feed(buf + at, n - at, &used);
      at += used;
      if (!whole) continue;
      if (reader_.type() == MqttReader::kConnack &&
          phase_ == Phase::kAwaitingConnack) {
        const uint8_t code =
            reader_.body_size() >= 2 ? reader_.body()[1] : 0xFF;
        if (code) {
          Fail(now, kBrokerRefused, MqttConnackText(code));
          return;
        }
        Connected(now);
      } else if (reader_.type() == MqttReader::kPingResponse) {
        ping_answered_ms_ = now;
      }
    }
  }
  if (state != NetworkService::TcpState::kOpen) {
    if (phase_ == Phase::kAwaitingConnack)
      Fail(now, kBrokerUnreachable, "closed by the broker");
    else
      Lost(now);
    return;
  }
  if (phase_ == Phase::kAwaitingConnack && Reached(now, deadline_ms_)) {
    Fail(now, kBrokerUnreachable, "no answer to CONNECT");
    return;
  }
  if (phase_ == Phase::kConnected) {
    if (now - ping_answered_ms_ > kKeepAliveS * 1000u + kPingMs) {
      LogInfo("No answer from the broker: reconnecting");
      Lost(now);
      return;
    }
    if (now - ping_ms_ >= kPingMs && Queue(MqttPingRequest)) {
      ping_ms_ = now;
    }
  }
}

void HomeAssistantService::Connected(uint32_t now) {
  phase_ = Phase::kConnected;
  ping_ms_ = ping_answered_ms_ = now;
  online_ = false;
  pass_service_ = pass_value_ = pass_entity_ = 0;
  pass_ms_ = now;
  for (size_t i = 0; i < entity_capacity_; i++) {
    entities_[i].discovered = false;
    entities_[i].has_state = false;
  }
  ClearWarning(kBrokerRefused);
  ClearWarning(kBrokerUnreachable);
  SetStatus("connected");
  LogInfof("Connected to the MQTT broker %s:%" PRId32, active_.broker_host,
           active_.broker_port);
}

void HomeAssistantService::Fail(uint32_t now, const ErrorCode &warning,
                                const char *why) {
  const bool refused = warning.code == kBrokerRefused.code;
  CloseSocket();
  phase_ = Phase::kWaiting;
  retry_ms_ = now + kRetryMs;
  SetStatus(refused ? "refused" : "unreachable");
  char text[96];
  snprintf(text, sizeof(text), "%s:%" PRId32 ": %s", active_.broker_host,
           active_.broker_port, why);
  LogDebugf("MQTT connection failed: %s", text);
  ClearWarning(refused ? kBrokerUnreachable : kBrokerRefused);
  WarnOnce(warning, text);
}

void HomeAssistantService::Lost(uint32_t now) {
  LogInfo("MQTT connection lost");
  CloseSocket();
  phase_ = Phase::kWaiting;
  retry_ms_ = now;  // straight back; a failure then waits
  SetStatus("connecting");
}

void HomeAssistantService::StartClosing(uint32_t now) {
  phase_ = Phase::kClosing;
  deadline_ms_ = now + kCloseTimeoutMs;
  goodbye_ = disconnect_sent_ = false;
}

void HomeAssistantService::CloseSocket() {
  if (phase_ == Phase::kConnected || phase_ == Phase::kClosing ||
      phase_ == Phase::kAwaitingConnack)
    network().TcpDisconnect(kSocket);
  network().TcpClose(kSocket);
  out_size_ = out_sent_ = 0;
  reader_.Reset();
}

// ------------------------------------------------------------ publishing

// Queues the packet `build` writes into the room it is given (returning its
// size, 0 if it doesn't fit); false if there's no room until more is written.
template <typename Build>
bool HomeAssistantService::Queue(Build build) {
  if (out_sent_) {  // move what's left to the front
    memmove(out_, out_ + out_sent_, out_size_ - out_sent_);
    out_size_ -= out_sent_;
    out_sent_ = 0;
  }
  const size_t n = build(out_ + out_size_, sizeof(out_) - out_size_);
  out_size_ += n;
  return n != 0;
}

bool HomeAssistantService::Send(const char *topic, const char *payload,
                                bool retain) {
  return Queue([&](uint8_t *at, size_t room) {
    return MqttPublish(at, room, topic, payload, strlen(payload), retain);
  });
}

void HomeAssistantService::Flush() {
  if (out_sent_ < out_size_)
    out_sent_ +=
        network().TcpWrite(kSocket, out_ + out_sent_, out_size_ - out_sent_);
  if (out_sent_ == out_size_) out_size_ = out_sent_ = 0;
}

void HomeAssistantService::Publish(uint32_t now) {
  const uint32_t start = millis();
  ServiceHelper &all = services();
  Flush();
  if (pass_service_ == 0 && pass_value_ == 0 && online_ &&
      now - pass_ms_ < kPassMs)
    return;
  if (pass_service_ == 0 && pass_value_ == 0) pass_ms_ = now;
  while (millis() - start < kWorkMs) {
    Flush();
    if (pass_service_ >= all.count()) {  // a whole pass done
      size_t discovered = 0;  // not one whose discovery message is too long
      for (size_t i = 0; i < pass_entity_; i++)
        discovered += entities_[i].discovered;
      Lock();
      entity_count_ = discovered;
      Unlock();
      if (!online_) {
        if (!Send(availability_, "online", true)) return;
        online_ = true;
        LogInfof("Published %u entities", static_cast<unsigned>(pass_entity_));
      }
      pass_service_ = pass_value_ = pass_entity_ = 0;
      Flush();
      return;  // the next pass starts on the next tick
    }
    BaseService *s = all.At(pass_service_);
    if (s->id() == ServiceId::kOssLicences || PublishService(now, s)) {
      pass_service_++;
      pass_value_ = 0;
    } else {
      return;  // no room: wait for the W5500
    }
  }
}

// Publishes what's due of one Service's values, from pass_value_ on; true once
// it gets to the end.
bool HomeAssistantService::PublishService(uint32_t now, BaseService *s) {
  status_list_ = StatusList();
  config_list_ = ConfigList();
  s->Status(&status_list_);
  s->Config(&config_list_);
  char service[24];
  snprintf(service, sizeof(service), "%s", s->name());
  for (char *c = service; *c; c++)
    *c = static_cast<char>(tolower(static_cast<unsigned char>(*c)));
  const size_t statuses = status_list_.count();
  const size_t total = statuses + config_list_.count();
  for (; pass_value_ < total; pass_value_++) {
    Value v;
    v.service = service;
    if (pass_value_ < statuses) {
      const StatusValue &sv = status_list_[pass_value_];
      v.id = sv.id;
      snprintf(v.name, sizeof(v.name), "%s · %s", s->DisplayName(), sv.label);
      v.status = true;
      v.binary = sv.type == StatusType::kBoolean;
      v.numeric =
          sv.type == StatusType::kInteger || sv.type == StatusType::kFloat;
      v.unit = sv.unit;
      const Quantity *q = QuantityOf(sv.unit);
      v.device_class = q ? q->device_class : nullptr;
      if (sv.hint == DisplayHint::kBytes) v.device_class = "data_size";
      if (v.binary)
        v.icon = "mdi:toggle-switch-outline";
      else if (sv.hint == DisplayHint::kBytes)
        v.icon = "mdi:harddisk";
      else if (q)
        v.icon = q->icon;
      else
        v.icon = "mdi:information-outline";
      if (v.binary)
        snprintf(v.state, sizeof(v.state), "%s", sv.boolean ? "ON" : "OFF");
      else
        sv.Exact(v.state, sizeof(v.state));
    } else {
      const ConfigParam &p = config_list_[pass_value_ - statuses];
      if (p.secret || p.link_id) continue;  // Linked: under its own Service
      v.id = p.id;
      snprintf(v.name, sizeof(v.name), "%s · %s", s->DisplayName(), p.label);
      v.status = false;
      v.binary = p.type == ParamType::kBoolean;
      v.numeric = p.type == ParamType::kInteger || p.type == ParamType::kFloat;
      v.unit = p.unit;
      v.device_class = nullptr;
      v.icon = "mdi:cog";
      p.Format(v.state, sizeof(v.state));  // booleans are ON or OFF
    }
    if (IsTemperature(v.unit)) {  // in whole degrees (issue #53)
      char *end;
      const float degrees = strtof(v.state, &end);
      if (end != v.state && std::isfinite(degrees))
        snprintf(v.state, sizeof(v.state), "%d",
                 static_cast<int>(lroundf(degrees)));
    }
    if (!PublishValue(now, v)) return false;
    pass_entity_++;
  }
  return true;
}

bool HomeAssistantService::PublishValue(uint32_t now, const Value &v) {
  char key_text[64];
  snprintf(key_text, sizeof(key_text), "%s/%c/%s", v.service,
           v.status ? 's' : 'p', v.id);
  Entity *e = EntityAt(pass_entity_, Hash(key_text));

  char state_topic[96];
  snprintf(state_topic, sizeof(state_topic), "%s/%s/%s", device_, v.service,
           v.id);
  char topic[160];
  snprintf(topic, sizeof(topic), "%s/%s/%s/%s_%s/config",
           active_.discovery_prefix, v.binary ? "binary_sensor" : "sensor",
           device_, v.service, v.id);

  char payload[768];
  char unique_id[96], hostname[32], ip[16];
  snprintf(unique_id, sizeof(unique_id), "%s_%s_%s", device_, v.service, v.id);
  network().Identity(ip, sizeof(ip), hostname, sizeof(hostname));
  JsonWriter w(payload, sizeof(payload));
  w.Open('{');
  w.Member("name", v.name);
  w.Member("unique_id", unique_id);
  w.Member("state_topic", state_topic);
  w.Member("availability_topic", availability_);
  w.Member("icon", v.icon);
  if (v.unit && *v.unit) w.Member("unit_of_measurement", v.unit);
  if (v.device_class) w.Member("device_class", v.device_class);
  if (v.status && v.numeric) w.Member("state_class", "measurement");
  if (v.binary) {
    w.Member("payload_on", "ON");
    w.Member("payload_off", "OFF");
  }
  w.Key("device");
  w.Open('{');
  w.Key("identifiers");
  w.Open('[');
  w.String(device_);
  w.Close(']');
  w.Member("manufacturer", "M0WUT");
  w.Member("model", InstrumentName());
  w.Member("sw_version", InstrumentVersion());
  w.Member("name", hostname);
  w.Close('}');
  w.Close('}');
  if (w.overflowed() || w.size() >= sizeof(payload)) {
    if (!e->too_long)
      LogInfof("Discovery message for %s too long; not published", unique_id);
    e->too_long = true;
    e->discovered = false;
    return true;
  }
  e->too_long = false;
  payload[w.size()] = 0;

  const uint32_t discovery = Hash(payload, Hash(topic));
  if (!e->discovered || e->discovery != discovery) {
    if (!Send(topic, payload, true)) return false;
    e->discovered = true;
    e->discovery = discovery;
    e->has_state = false;  // and its state with it
  }
  const uint32_t state = Hash(v.state);
  const uint32_t interval_ms =
      static_cast<uint32_t>(active_.publish_interval_s) * 1000u;
  if (!e->has_state ||
      (e->state != state && now - e->published_ms >= interval_ms)) {
    if (!Send(state_topic, v.state, true)) return false;
    e->has_state = true;
    e->state = state;
    e->published_ms = now;
  }
  return true;
}

// The record for the index-th value, which is now `key`: new (nothing
// published) if it was another value's.
HomeAssistantService::Entity *HomeAssistantService::EntityAt(size_t index,
                                                             uint32_t key) {
  if (index >= entity_capacity_) {
    const size_t capacity = entity_capacity_ ? entity_capacity_ * 2 : 256;
    Entity *grown = static_cast<Entity *>(
        pvPortMalloc(capacity * sizeof(Entity)));  // a failure is fatal
    memset(grown, 0, capacity * sizeof(Entity));
    if (entities_) {
      memcpy(grown, entities_, entity_capacity_ * sizeof(Entity));
      vPortFree(entities_);
    }
    entities_ = grown;
    entity_capacity_ = capacity;
  }
  Entity *e = &entities_[index];
  if (e->key != key) {
    *e = Entity{};
    e->key = key;
  }
  return e;
}

// ------------------------------------------------------------ status, config

void HomeAssistantService::SetStatus(const char *connection) {
  Lock();
  snprintf(connection_, sizeof(connection_), "%s", connection);
  Unlock();
}

void HomeAssistantService::DeclareConfig(ConfigList *list) {
  Config &c = config_;
  list->Boolean("enabled", "Enabled", &c.enabled);
  list->Text("brokerHost", "Broker host", c.broker_host, sizeof(c.broker_host));
  list->Integer("brokerPort", "Broker port", &c.broker_port, 1, 65535);
  list->Text("username", "Username", c.username, sizeof(c.username));
  Secret(list->Text("password", "Password", c.password, sizeof(c.password)));
  list->Text("discoveryPrefix", "Discovery prefix", c.discovery_prefix,
             sizeof(c.discovery_prefix));
  list->Integer("publishInterval", "Publish interval", &c.publish_interval_s, 1,
                3600, 1, "s");
}

bool HomeAssistantService::ValidateConfigField(const char *id,
                                               const ConfigValue &v,
                                               char *reason,
                                               size_t reason_size) {
  if (!strcmp(id, "brokerHost") && !IsHost(v.text)) {
    snprintf(reason, reason_size,
             "A host name or IPv4 address: letters, digits, '-' and '.'");
    return false;
  }
  if (!strcmp(id, "enabled") && v.boolean && !config_.broker_host[0]) {
    snprintf(reason, reason_size, "Set the broker host first");
    return false;
  }
  if (!strcmp(id, "discoveryPrefix") && !IsPrefix(v.text)) {
    snprintf(reason, reason_size,
             "Not empty, with no '+', '#' or spaces, and no '/' at either "
             "end");
    return false;
  }
  return true;
}

void HomeAssistantService::GetStatus(StatusList *list) {
  list->Text("connection", "MQTT connection", connection_);
  list->Text("broker", "Broker", broker_);
  list->Integer("entities", "Entities", static_cast<int64_t>(entity_count_));
}

}  // namespace gte
