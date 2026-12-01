// Core's JSON API (issues #35, #49). Every POST takes one flat JSON object.
#include <Arduino.h>

#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "generated/version.h"
#include "gte/config_storage.h"
#include "gte/gte.h"
#include "gte/logging_helper.h"
#include "gte/network_service.h"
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
      g_config = ConfigList();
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
  w->Close('}');
  call->FinishJson();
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
    TimeHelper::FormatMs(a.time_ms, when, sizeof(when));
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
  w->Member("coreVersion", VERSION_STRING);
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
  g_config = ConfigList();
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

}  // namespace

void RegisterWebApi(WebRegistry *r) {
  r->Get("/api/services", GetServices);
  r->Get("/api/status", GetStatus);
  r->Get("/api/summary", GetSummary);
  r->Get("/api/warnings", GetWarnings);
  r->Get("/api/system", GetSystem);
  r->Get("/api/login", GetLogin);
  r->Post("/api/login", PostLogin);
  r->Post("/api/logout", PostLogout);
  r->Post("/api/password", PostPassword);
  r->Post("/api/config", PostConfig, kWebProtected);
  r->Post("/api/defaults", PostDefaults, kWebProtected);
  r->Post("/api/warnings/clear", ClearWarnings, kWebProtected);
  r->Post("/api/reboot", PostReboot, kWebProtected);
  r->Post("/api/factory-reset", PostFactoryReset, kWebProtected);
}

}  // namespace gte
