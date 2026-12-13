// Config Parameters: declared by each Service in DeclareConfig(), each pointing
// at the place in the Service's config struct where its value lives. Generic
// code parses, range/step-checks, writes and saves them; the Service only adds
// custom rules (validate_config_field) and side effects (on_config_changed).
// Decided in "The Service contract" (issue #9).
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

enum class ParamType : uint8_t {
  kInteger,
  kFloat,
  kBoolean,
  kText,
  kEnum,
  kIpAddress,
  kColour  // RGB, "#RRGGBB" as text (issue #90)
};
enum class ApplyMode : uint8_t { kLive, kReset };

// Per Service, logLevel included (issue #75). ServiceHelper stops at boot with
// a Fatal Error if a Service declares more.
constexpr size_t kMaxConfigParams = 32;
constexpr size_t kConfigValueText = 48;  // longest display or text value

struct ConfigParam {
  const char *id =
      nullptr;  // stable: the web page, SCPI and Home Assistant use it
  const char *label = nullptr;
  ParamType type = ParamType::kInteger;
  void *value = nullptr;  // int32_t / float / bool / char[text_capacity] /
                          // uint8_t / uint8_t[4] / lv_color_t
  double min = 0, max = 0, step = 0;  // Float: in shown units (see scale)
  // Float only: shown and entered as value * scale + offset, but stored, and
  // handed to validate_config_field, as is (a temperature kept in °C and
  // shown in °F, issue #52).
  double scale = 1, offset = 0;
  uint8_t decimals = 0;  // Float display
  const char *unit = "";
  ApplyMode apply = ApplyMode::kLive;
  bool secret = false;  // write-only: masked everywhere
  const char *const *enum_names = nullptr;
  uint8_t enum_count = 0;
  size_t text_capacity = 0;  // Text: buffer size including the terminator

  void Format(char *buf, size_t size)
      const;  // current value as text (secrets: real value)
  void Display(char *buf, size_t size)
      const;  // value + unit for printing (secrets masked)
};

// A parsed, range-checked candidate value, handed to validate_config_field
// before it's written.
struct ConfigValue {
  ParamType type = ParamType::kInteger;
  int32_t integer = 0;
  float number = 0;
  bool boolean = false;
  uint8_t enum_index = 0;
  uint8_t ip[4] = {};
  uint32_t colour = 0;  // 0xRRGGBB
  char text[kConfigValueText] = {};
};

class ConfigList {
 public:
  ConfigParam *Integer(const char *id, const char *label, int32_t *v,
                       int32_t min, int32_t max, int32_t step = 1,
                       const char *unit = "");
  ConfigParam *Number(const char *id, const char *label, float *v, float min,
                      float max, float step, uint8_t decimals,
                      const char *unit = "");
  ConfigParam *Boolean(const char *id, const char *label, bool *v);
  ConfigParam *Text(const char *id, const char *label, char *v,
                    size_t capacity);
  ConfigParam *Enumeration(const char *id, const char *label, uint8_t *v,
                           const char *const *names, uint8_t count);
  ConfigParam *Ip(const char *id, const char *label, uint8_t *v);
  // A Colour Parameter: v is an lv_color_t, stored as RGB. Its default is
  // whatever the struct starts with, typically a Channel Colour:
  // lv_color_t colour = ChannelColour(2). A template only so that this header
  // needn't include LVGL, which the drivers and helpers libraries don't see.
  template <typename LvColor>
  ConfigParam *Colour(const char *id, const char *label, LvColor *v) {
    static_assert(sizeof(LvColor) == 3, "a Colour Parameter is an lv_color_t");
    return Add(id, label, ParamType::kColour, v);
  }

  size_t count() const { return count_; }
  size_t declared() const { return declared_; }  // kept or not
  // Empty again, in place: assigning a fresh ConfigList() can put a whole
  // temporary list on the stack.
  void Clear() { count_ = declared_ = 0; }
  const ConfigParam &operator[](size_t i) const { return params_[i]; }
  const ConfigParam *Find(const char *id) const;

 private:
  ConfigParam *Add(const char *id, const char *label, ParamType type,
                   void *value);
  ConfigParam params_[kMaxConfigParams];
  ConfigParam overflow_;
  size_t count_ = 0;
  size_t declared_ = 0;
};

// Modifiers for a declared parameter, e.g. ResetMode(list->Integer(...)),
// Secret(list->Text(...)).
inline ConfigParam *ResetMode(ConfigParam *p) {
  p->apply = ApplyMode::kReset;
  return p;
}
inline ConfigParam *Secret(ConfigParam *p) {
  p->secret = true;
  return p;
}

// Why a value was refused, for interfaces that report errors by number (SCPI).
enum class ConfigError : uint8_t {
  kNone,
  kUnknown,     // no such parameter
  kType,        // not a value of the parameter's type
  kRange,       // outside min-max
  kStep,        // not on the step
  kTooLong,     // text longer than its capacity
  kNotAllowed,  // not one of an enumeration's names, or not "#RRGGBB"
  kRefused,     // the Service's own rule (validate_config_field)
};

struct ConfigResult {
  bool ok = false;
  ConfigError error = ConfigError::kNone;
  bool restart_required = false;
  char message[96] = {};
};

bool ParseConfigValue(const ConfigParam &p, const char *text, ConfigValue *out,
                      char *error, size_t error_size,
                      ConfigError *kind = nullptr);
void WriteConfigValue(const ConfigParam &p, const ConfigValue &v);

}  // namespace gte
