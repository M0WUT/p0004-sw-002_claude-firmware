// Core's JSON API (issues #35, #49), and GET /metrics for Prometheus (issue
// #84). Every POST takes one flat JSON object.
#include <Arduino.h>

#include <cctype>
#include <cinttypes>
#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "generated/version.h"
#include "gte/config_storage.h"
#include "gte/gte.h"
#include "gte/logging_helper.h"
#include "gte/network_service.h"
#include "gte/pending_operations.h"
#include "gte/service_helper.h"
#include "gte/time_helper.h"
#include "gte/web_service.h"

namespace gte {

namespace {

// The most one parameter, Status Value or Warning takes, so that a piece is
// filled until less than this is left.
constexpr size_t kItemBytes = 1000;
static_assert(kItemBytes < WebCall::kPieceBytes, "a piece holds an item");

// Scratch lists: handlers all run in the WEB task.
ConfigList g_config;
StatusList g_status;

// The nth Service in ServiceId order, or nullptr.
BaseService *ServiceAt(int32_t n) {
  for (int id = 0; id < 256; id++)
    if (BaseService *s = services().Get(static_cast<ServiceId>(id)))
      if (n-- == 0) return s;
  return nullptr;
}

// The Service whose id is in `text`, or nullptr.
BaseService *ServiceOf(const char *text) {
  char *end;
  const long id = strtol(text, &end, 10);  // NOLINT(runtime/int)
  if (!*text || *end || id < 0 || id > 255) return nullptr;
  return services().Get(static_cast<ServiceId>(id));
}

// A member `service`, or an error reply and nullptr.
BaseService *ServiceField(WebCall *call) {
  char text[8];
  if (!call->Field("service", text, sizeof(text))) {
    call->Error(400, "service: a Service's id");
    return nullptr;
  }
  BaseService *s = ServiceOf(text);
  if (!s) call->Error(404, "No such Service");
  return s;
}

const char *TypeName(ParamType t) {
  switch (t) {
    case ParamType::kInteger:
      return "integer";
    case ParamType::kFloat:
      return "float";
    case ParamType::kBoolean:
      return "boolean";
    case ParamType::kText:
      return "text";
    case ParamType::kEnum:
      return "enum";
    case ParamType::kIpAddress:
      return "ip";
    case ParamType::kColour:
      return "colour";
  }
  return "?";
}

void WriteNumberText(JsonWriter *w, const char *text) {
  // "nan" and "inf" aren't JSON.
  if (strpbrk(text, "an"))
    w->Null();
  else
    w->Literal(text);
}

// The members "value" and, for a secret, "set" instead.
void WriteParamValue(JsonWriter *w, BaseService *s, const ConfigParam &p) {
  char text[kConfigValueText + 16] = "";
  s->CurrentText(p.id, text, sizeof(text));  // under the Service's lock
  if (p.secret) {
    w->Member("set", text[0] != 0);
    return;
  }
  w->Key("value");
  switch (p.type) {
    case ParamType::kInteger:
    case ParamType::kFloat:
      WriteNumberText(w, text);
      break;
    case ParamType::kBoolean:
      w->Boolean(!strcmp(text, "ON"));
      break;
    default:
      w->String(text);
  }
}

void WriteParam(JsonWriter *w, BaseService *s, const ConfigParam &p) {
  w->Open('{');
  w->Member("id", p.id);
  w->Member("label", p.label);
  w->Member("type", TypeName(p.type));
  w->Member("apply", p.apply == ApplyMode::kReset ? "reset" : "live");
  if (p.unit && *p.unit) w->Member("unit", p.unit);
  if (p.secret) w->Member("secret", true);
  if (p.type == ParamType::kInteger || p.type == ParamType::kFloat) {
    const uint8_t decimals = p.type == ParamType::kFloat ? p.decimals : 0;
    w->Key("min");
    w->Number(p.min, decimals);
    w->Key("max");
    w->Number(p.max, decimals);
    w->Key("step");
    char step[24];
    snprintf(step, sizeof(step), "%g", p.step);
    w->Literal(step);
    w->Member("decimals", static_cast<int64_t>(decimals));
  } else if (p.type == ParamType::kText) {
    w->Member("maxLength", static_cast<int64_t>(p.text_capacity - 1));
  } else if (p.type == ParamType::kEnum) {
    w->Key("options");
    w->Open('[');
    for (uint8_t i = 0; i < p.enum_count; i++) w->String(p.enum_names[i]);
    w->Close(']');
  }
  WriteParamValue(w, s, p);
  w->Close('}');
}

void WriteStatus(JsonWriter *w, const StatusValue &v) {
  static const char *const kTypes[] = {"integer", "float", "boolean", "text"};
  w->Open('{');
  w->Member("id", v.id);
  w->Member("label", v.label);
  w->Member("type", kTypes[static_cast<int>(v.type)]);
  if (v.unit && *v.unit) w->Member("unit", v.unit);
  w->Key("value");
  char text[80];
  switch (v.type) {
    case StatusType::kInteger:
      w->Integer(v.integer);
      break;
    case StatusType::kFloat:
      w->Number(static_cast<double>(v.number), v.decimals);
      break;
    case StatusType::kBoolean:
      w->Boolean(v.boolean);
      break;
    case StatusType::kText:
      w->String(v.static_text ? v.static_text : v.text);
      break;
  }
  if (v.type != StatusType::kText) {  // a text's display is its value
    v.Display(text, sizeof(text));
    w->Member("display", text);
  }
  w->Close('}');
}

// GET /api/services. cursor: 0 = which Service, 1 = its parameter or Status
// Value, 2 = 0 before it, 1 in its parameters, 2 in its Status Values.
WebPiece ServicesPiece(WebCall *call, JsonWriter *w) {
  int32_t &at = call->cursor[0], &item = call->cursor[1],
          &stage = call->cursor[2];
  if (at == 0 && stage == 0) {
    w->Open('{');
    w->Key("services");
    w->Open('[');
  }
  BaseService *loaded = nullptr;
  while (w->space() > kItemBytes) {
    BaseService *s = ServiceAt(at);
    if (!s) {
      w->Close(']');
      w->Close('}');
      return WebPiece::kDone;
    }
    if (s != loaded) {
      g_config.Clear();
      s->Config(&g_config);
      g_status = StatusList();
      s->Status(&g_status);
      loaded = s;
    }
    if (stage == 0) {
      w->Open('{');
      w->Member("service", static_cast<int64_t>(s->id()));
      w->Member("name", s->name());
      w->Member("label", s->DisplayName());
      w->Key("config");
      w->Open('[');
      stage = 1;
      item = 0;
    } else if (stage == 1) {
      if (item < static_cast<int32_t>(g_config.count())) {
        WriteParam(w, s, g_config[item++]);
        continue;
      }
      w->Close(']');
      w->Key("status");
      w->Open('[');
      stage = 2;
      item = 0;
    } else if (item < static_cast<int32_t>(g_status.count())) {
      WriteStatus(w, g_status[item++]);
    } else {
      w->Close(']');
      w->Close('}');
      at++;
      stage = 0;
    }
  }
  return WebPiece::kMore;
}

void GetServices(WebCall *call) { call->StreamJson(ServicesPiece); }

// GET /api/status?service=n. cursor: 0 = the Service's id, 1 = Status Value.
WebPiece StatusPiece(WebCall *call, JsonWriter *w) {
  int32_t &item = call->cursor[1];
  BaseService *s = services().Get(static_cast<ServiceId>(call->cursor[0]));
  if (!s) return WebPiece::kFailed;
  if (item == 0) {
    w->Open('{');
    w->Key("status");
    w->Open('[');
  }
  g_status = StatusList();
  s->Status(&g_status);
  while (w->space() > kItemBytes) {
    if (item >= static_cast<int32_t>(g_status.count())) {
      w->Close(']');
      w->Close('}');
      return WebPiece::kDone;
    }
    WriteStatus(w, g_status[item++]);
  }
  return WebPiece::kMore;
}

void GetStatus(WebCall *call) {
  char text[8];
  if (!call->Query("service", text, sizeof(text)) ||
      strspn(text, "0123456789") != strlen(text) || !text[0]) {
    call->Error(400, "service: a Service's id");
    return;
  }
  BaseService *s = ServiceOf(text);
  if (!s) {
    call->Error(404, "No such Service");
    return;
  }
  call->cursor[0] = static_cast<int32_t>(s->id());
  call->StreamJson(StatusPiece);
}

void GetSummary(WebCall *call) {
  JsonWriter *w = call->BeginJson();
  w->Open('{');
  w->Member("instrument", InstrumentName());
  w->Member("warnings", static_cast<int64_t>(log().WarningCount()));
  w->Member("restartRequired", services().restart_required());
  w->Member("loggedIn", web().LoggedIn(*call));
  // The Pending Operations (issue #72), oldest first; progress null if the
  // operation can't say.
  PendingOperations::Info ops[PendingOperations::kSlots];
  const size_t n = operations().List(ops, PendingOperations::kSlots);
  w->Key("operations");
  w->Open('[');
  for (size_t i = 0; i < n; i++) {
    w->Open('{');
    w->Member("name", ops[i].name);
    w->Key("progress");
    if (ops[i].progress < 0)
      w->Null();
    else
      w->Integer(ops[i].progress);
    w->Member("abortable", ops[i].abortable);
    w->Close('}');
  }
  w->Close(']');
  w->Close('}');
  call->FinishJson();
}

// Tear down every Pending Operation that can be cancelled (issue #72): run in
// this task, with the scheduler suspended. Allowed in remote operation.
void PostAbort(WebCall *call) {
  AbortOperations("WEB", "web");
  call->Ok();
}

WebPiece WarningsPiece(WebCall *call, JsonWriter *w) {
  static Warning active[kMaxWarnings];
  int32_t &item = call->cursor[0];
  const size_t n = log().Warnings(active, kMaxWarnings);
  if (item == 0) {
    w->Open('{');
    w->Key("warnings");
    w->Open('[');
  }
  while (w->space() > kItemBytes) {
    if (item >= static_cast<int32_t>(n)) {
      w->Close(']');
      w->Close('}');
      return WebPiece::kDone;
    }
    const Warning &a = active[item++];
    char when[32];
    time().FormatMs(a.time_ms, when, sizeof(when));
    w->Open('{');
    w->Member("code", static_cast<int64_t>(a.code));
    w->Member("message", a.message);
    w->Member("supplementary", a.supplementary);
    w->Member("source", a.source);
    w->Member("time", when);
    w->Close('}');
  }
  return WebPiece::kMore;
}

void GetWarnings(WebCall *call) { call->StreamJson(WarningsPiece); }

void ClearWarnings(WebCall *call) {
  char text[8];
  if (call->Field("all", text, sizeof(text)) && !strcmp(text, "true")) {
    log().ClearAllWarnings();
    call->Ok();
    return;
  }
  char *end;
  if (!call->Field("code", text, sizeof(text)) || !text[0]) {
    call->Error(400, "code: an Error Code, or all: true");
    return;
  }
  const long code = strtol(text, &end, 10);  // NOLINT(runtime/int)
  if (*end || code < 1 || code > 65535) {
    call->Error(400, "code: an Error Code, or all: true");
    return;
  }
  log().ClearWarning(static_cast<uint16_t>(code));
  call->Ok();
}

void GetSystem(WebCall *call) {
  char serial[32], mac_text[24] = "";
  UniqueIdString(serial, sizeof(serial));
  uint8_t mac[6];
  if (storage().ReadMac(mac))
    snprintf(mac_text, sizeof(mac_text), "%02X:%02X:%02X:%02X:%02X:%02X",
             mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
  JsonWriter *w = call->BeginJson();
  w->Open('{');
  w->Member("instrument", InstrumentName());
  w->Member("instrumentVersion", InstrumentVersion());
  w->Member("coreVersion", GTE_CORE_VERSION);
  w->Member("built", BUILD_TIMESTAMP);
  w->Member("environment", GTE_ENV_NAME);
  w->Member("serial", serial);
  w->Member("mac", mac_text);
  w->Close('}');
  call->FinishJson();
}

void PostConfig(WebCall *call) {
  BaseService *s = ServiceField(call);
  if (!s) return;
  char id[32];
  char value[kConfigValueText + 8];
  if (!call->Field("id", id, sizeof(id))) {
    call->Error(400, "id: a Config Parameter's id");
    return;
  }
  g_config.Clear();
  s->Config(&g_config);
  const ConfigParam *p = g_config.Find(id);
  if (!p) {
    call->Error(404, "No such Config Parameter");
    return;
  }
  if (!call->Field("value", value, sizeof(value))) {
    // Absent, or longer than any value.
    char why[64];
    if (!call->HasField("value"))
      snprintf(why, sizeof(why), "value: the new value");
    else if (p->type == ParamType::kText)
      snprintf(why, sizeof(why), "Longer than %u characters",
               static_cast<unsigned>(p->text_capacity - 1));
    else
      snprintf(why, sizeof(why), "Too long");
    call->Error(400, why);
    return;
  }
  const ConfigResult r = s->SetConfig(id, value);
  if (!r.ok) {
    call->Error(r.error == ConfigError::kUnknown ? 404 : 400, r.message);
    return;
  }
  JsonWriter *w = call->BeginJson();
  w->Open('{');
  w->Member("ok", true);
  w->Member("restartRequired", r.restart_required);
  w->Member("message", r.message);
  WriteParamValue(w, s, *p);
  w->Close('}');
  call->FinishJson();
}

void PostDefaults(WebCall *call) {
  BaseService *s = ServiceField(call);
  if (!s) return;
  s->ResetToDefaults();
  call->Ok();
}

// ---------------------------------------------------------- login, restart

void GetLogin(WebCall *call) {
  JsonWriter *w = call->BeginJson();
  w->Open('{');
  w->Member("instrument", InstrumentName());
  w->Member("passwordSet", web().PasswordSet());
  w->Member("loggedIn", web().LoggedIn(*call));
  w->Member("minLength", static_cast<int64_t>(WebService::kMinPassword));
  w->Close('}');
  call->FinishJson();
}

void Login(WebCall *call, const char *password) {
  char why[64];
  switch (web().Login(call, password)) {
    case WebService::LoginResult::kOk:
      call->Ok();
      return;
    case WebService::LoginResult::kWrong:
      call->Error(401, "Wrong password");
      return;
    case WebService::LoginResult::kWait:
      snprintf(why, sizeof(why), "Too many wrong passwords: wait %" PRIu32 " s",
               web().LoginWaitSeconds());
      call->Error(429, why);
      return;
    case WebService::LoginResult::kNotSet:
      call->Error(409, "Set a password first");
      return;
    case WebService::LoginResult::kNoRandom:
      call->Error(503, "Random number generator failed: try again");
      return;
  }
}

void PostLogin(WebCall *call) {
  char password[kConfigValueText];
  if (!call->Field("password", password, sizeof(password))) password[0] = 0;
  Login(call, password);
}

void PostLogout(WebCall *call) {
  web().Logout(call);
  call->Ok();
}

// The first password: works only while none is set.
void PostPassword(WebCall *call) {
  if (web().PasswordSet()) {
    call->Error(409, "A password is already set");
    return;
  }
  char password[kConfigValueText];
  if (!call->Field("password", password, sizeof(password)) || !password[0]) {
    call->Error(400, "password: the new password");
    return;
  }
  const ConfigResult r = web().SetConfig("password", password);
  if (!r.ok)
    call->Error(400, r.message);
  else
    Login(call, password);
}

void PostReboot(WebCall *call) {
  call->AfterReply([] { Restart("WEB", "Restarting from the web page"); });
  call->Ok();
}

void PostFactoryReset(WebCall *call) {
  char confirm[8];
  if (!call->Field("confirm", confirm, sizeof(confirm)) ||
      strcmp(confirm, "ERASE")) {
    call->Error(400, "confirm: must be \"ERASE\"");
    return;
  }
  call->AfterReply([] { FactoryReset("WEB"); });
  call->Ok();
}

// ------------------------------------------------------- Prometheus metrics

// GET /metrics (issue #84): every Status Value, except the licence rows, in
// Prometheus's text format 0.0.4. Each is a gauge named
// gte_<service>_<id in snake_case><unit>, with the Instrument's serial as a
// label. A boolean is 0 or 1. A text is a gauge of 1 named ..._info, with the
// text as its "value" label.

// A unit's suffix, and what turns a value into that suffix's unit.
struct MetricUnit {
  const char *unit;
  const char *suffix;
  double scale;
  double offset;  // added after scaling
};
constexpr MetricUnit kMetricUnits[] = {
    {"B", "_bytes", 1, 0},
    {"s", "_seconds", 1, 0},
    {"ms", "_seconds", 1e-3, 0},
    {"min", "_seconds", 60, 0},
    {"%", "_percent", 1, 0},
    {"V", "_volts", 1, 0},
    {"A", "_amperes", 1, 0},
    {"W", "_watts", 1, 0},
    {"rpm", "_rpm", 1, 0},
    {"°C", "_celsius", 1, 0},
    // So a temperature's name doesn't change with THERMAL's temperatureUnit.
    {"°F", "_celsius", 5.0 / 9, -32 * 5.0 / 9},
};

const MetricUnit *UnitOf(const StatusValue &v) {
  if (v.type == StatusType::kBoolean || v.type == StatusType::kText)
    return nullptr;
  for (const MetricUnit &u : kMetricUnits)
    if (v.unit && !strcmp(v.unit, u.unit)) return &u;
  return nullptr;
}

// Writes printf-style text; false if it didn't fit.
bool Put(JsonWriter *w, const char *format, ...) {
  va_list args;
  va_start(args, format);
  const int n = vsnprintf(w->end(), w->space(), format, args);
  va_end(args);
  if (n < 0 || static_cast<size_t>(n) >= w->space()) return false;
  w->Advance(static_cast<size_t>(n));
  return true;
}

// The metric's name: "CORE" and "heapFree" give gte_core_heap_free.
void MetricName(const char *service, const StatusValue &v, char *buf,
                size_t size) {
  size_t n = 0;
  auto add = [&](char c) {
    if (n + 1 < size) buf[n++] = c;
  };
  for (const char *p = "gte_"; *p; p++) add(*p);
  for (const char *p = service; *p; p++)
    add(isalnum(static_cast<unsigned char>(*p))
            ? static_cast<char>(tolower(static_cast<unsigned char>(*p)))
            : '_');
  add('_');
  char before = 0;
  for (const char *p = v.id; *p; p++) {
    const unsigned char c = static_cast<unsigned char>(*p);
    if (isupper(c) && (islower(static_cast<unsigned char>(before)) ||
                       isdigit(static_cast<unsigned char>(before))))
      add('_');
    add(isalnum(c) ? static_cast<char>(tolower(c)) : '_');
    before = *p;
  }
  const MetricUnit *u = UnitOf(v);
  const char *suffix = u                             ? u->suffix
                       : v.type == StatusType::kText ? "_info"
                                                     : "";
  for (const char *p = suffix; *p; p++) add(*p);
  buf[n] = 0;
}

// Text escaped for a HELP line, or a label value if `quotes`. Cut short to
// fit `size`.
void Escape(const char *text, bool quotes, char *buf, size_t size) {
  size_t n = 0;
  for (const char *p = text; *p; p++) {
    const char *with = *p == '\\'            ? "\\\\"
                       : *p == '\n'          ? "\\n"
                       : quotes && *p == '"' ? "\\\""
                                             : nullptr;
    const size_t len = with ? 2 : 1;
    if (n + len >= size) break;
    if (with) {
      memcpy(buf + n, with, 2);
    } else {
      buf[n] = *p;
    }
    n += len;
  }
  buf[n] = 0;
}

// A number as the text format has it.
void MetricNumber(double v, char *buf, size_t size) {
  if (std::isnan(v))
    snprintf(buf, size, "NaN");
  else if (std::isinf(v))
    snprintf(buf, size, v > 0 ? "+Inf" : "-Inf");
  else
    snprintf(buf, size, "%.9g", v);
}

// One Status Value's HELP, TYPE and sample; false if it didn't fit.
bool WriteMetric(JsonWriter *w, const char *service, const StatusValue &v,
                 const char *serial) {
  char name[96], help[128], value[300];
  MetricName(service, v, name, sizeof(name));
  const MetricUnit *u = UnitOf(v);
  // A unit the name has no suffix for is in the HELP text.
  if (!u && v.unit && *v.unit && v.type != StatusType::kText) {
    char label[96];
    snprintf(label, sizeof(label), "%s (%s)", v.label, v.unit);
    Escape(label, false, help, sizeof(help));
  } else {
    Escape(v.label, false, help, sizeof(help));
  }
  if (!Put(w, "# HELP %s %s\n# TYPE %s gauge\n", name, help, name))
    return false;
  switch (v.type) {
    case StatusType::kInteger:
      if (!u || (u->scale == 1 && u->offset == 0))
        v.Exact(value, sizeof(value));
      else
        MetricNumber(static_cast<double>(v.integer) * u->scale + u->offset,
                     value, sizeof(value));
      break;
    case StatusType::kFloat:
      MetricNumber(u ? static_cast<double>(v.number) * u->scale + u->offset
                     : static_cast<double>(v.number),
                   value, sizeof(value));
      break;
    case StatusType::kBoolean:
      snprintf(value, sizeof(value), "%d", v.boolean ? 1 : 0);
      break;
    case StatusType::kText:
      Escape(v.static_text ? v.static_text : v.text, true, value,
             sizeof(value));
      return Put(w, "%s{serial=\"%s\",value=\"%s\"} 1\n", name, serial, value);
  }
  return Put(w, "%s{serial=\"%s\"} %s\n", name, serial, value);
}

// cursor: 0 = which Service, 1 = its Status Value.
WebPiece MetricsPiece(WebCall *call, JsonWriter *w) {
  int32_t &at = call->cursor[0], &item = call->cursor[1];
  char serial[32];
  UniqueIdString(serial, sizeof(serial));
  BaseService *loaded = nullptr;
  while (w->space() > kItemBytes) {
    BaseService *s = ServiceAt(at);
    if (!s) return WebPiece::kDone;
    if (s->id() != ServiceId::kOssLicences && s != loaded) {
      g_status = StatusList();
      s->Status(&g_status);
      loaded = s;
    }
    if (s->id() == ServiceId::kOssLicences ||
        item >= static_cast<int32_t>(g_status.count())) {
      at++;
      item = 0;
      continue;
    }
    if (!WriteMetric(w, s->name(), g_status[item++], serial))
      return WebPiece::kFailed;
  }
  return WebPiece::kMore;
}

void GetMetrics(WebCall *call) {
  call->StreamText(MetricsPiece, "text/plain; version=0.0.4; charset=utf-8");
}

}  // namespace

void RegisterWebApi(WebRegistry *r) {
  r->Get("/api/services", GetServices);
  r->Get("/api/status", GetStatus);
  r->Get("/api/summary", GetSummary);
  r->Get("/api/warnings", GetWarnings);
  r->Get("/api/system", GetSystem);
  r->Get("/api/login", GetLogin);
  r->Get("/metrics", GetMetrics);
  r->Post("/api/login", PostLogin);
  r->Post("/api/logout", PostLogout);
  r->Post("/api/password", PostPassword);
  r->Post("/api/config", PostConfig, kWebProtected);
  r->Post("/api/defaults", PostDefaults, kWebProtected);
  r->Post("/api/warnings/clear", ClearWarnings, kWebProtected);
  r->Post("/api/reboot", PostReboot, kWebProtected);
  r->Post("/api/factory-reset", PostFactoryReset, kWebProtected);
  r->Post("/api/abort", PostAbort, kWebProtected);
}

}  // namespace gte
