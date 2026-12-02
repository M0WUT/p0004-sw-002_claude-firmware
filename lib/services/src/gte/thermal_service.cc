#include "gte/thermal_service.h"

#include <Arduino.h>

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "gte/board_helper.h"
#include "gte/core_errors.h"
#include "gte/fatal.h"
#include "gte/gte.h"
#include "gte/scpi.h"
#include "gte/tmp102.h"
#include GTE_LCD_BOARD_DEFINITION

namespace gte {

static ThermalService g_thermal;
ThermalService &thermal() { return g_thermal; }

namespace {

const char *const kUnitNames[] = {"CELSIUS", "FAHRENHEIT"};
constexpr float kMinC = -40.0f, kMaxC = 150.0f;  // what a TMP102 can read

// Fan defaults: 5 points from quiet to full speed.
constexpr float kCurveC[ThermalService::kCurvePoints] = {25, 32, 39, 46, 50};
constexpr int32_t kCurveDuty[ThermalService::kCurvePoints] = {20, 35, 55, 80,
                                                              100};
constexpr uint8_t kDetectDuty = 30;   // % while fans are detected
constexpr uint32_t kDetectMs = 3000;  // spin-up time before the tach is read
constexpr uint8_t kStallDuty = 20;    // a fan commanded above this...
constexpr uint16_t kStallRpm = 200;   // ...but slower than this...
constexpr uint32_t kStallTicks = 5;   // ...for 5 s has stalled

// The only IO Board model so far keeps its fans here.
namespace regs = io_expander::p0004_pcb_002;

}  // namespace

ThermalService::ThermalService()
    : BaseService(ServiceId::kThermal, TaskSettings{1000, 1024, 2}) {
  for (size_t f = 0; f < kMaxFans; f++)
    for (size_t p = 0; p < kCurvePoints; p++) {
      config_.curve_c[f][p] = kCurveC[p];
      config_.curve_duty[f][p] = kCurveDuty[p];
    }
}

void ThermalService::CollectSensors() {
  // Before registration, so the Boards' thresholds become the defaults.
  const TemperatureSensorList lists[] = {
      lcd_board::TemperatureSensors(),
      boards().io_board_definition()
          ? boards().io_board_definition()->temperature_sensors
          : TemperatureSensorList{}};
  for (const TemperatureSensorList &list : lists)
    for (size_t i = 0; i < list.count && sensor_count_ < kMaxTemperatureSensors;
         i++) {
      Sensor &s = sensors_[sensor_count_];
      s.def = &list.items[i];
      snprintf(s.warning_id, sizeof(s.warning_id), "%sWarning", s.def->id);
      snprintf(s.critical_id, sizeof(s.critical_id), "%sCritical", s.def->id);
      config_.warning_c[sensor_count_] = s.def->warning_c;
      config_.critical_c[sensor_count_] = s.def->critical_c;
      sensor_count_++;
    }
  const IoBoardDefinition *io = boards().io_board_definition();
  fan_count_ = io ? io->fan_count : 0;
  if (fan_count_ > kMaxFans) fan_count_ = kMaxFans;
  for (size_t f = 0; f < fan_count_; f++)
    for (size_t p = 0; p < kCurvePoints; p++) {
      snprintf(fan_ids_[f][p][0], sizeof(fan_ids_[f][p][0]), "fan%uTemp%u",
               static_cast<unsigned>(f + 1), static_cast<unsigned>(p + 1));
      snprintf(fan_ids_[f][p][1], sizeof(fan_ids_[f][p][1]), "fan%uDuty%u",
               static_cast<unsigned>(f + 1), static_cast<unsigned>(p + 1));
    }
}

void ThermalService::Initialise() {
  SetRestartCheck(kCriticalTemperature.code, RestartAllowed);
  ReadSensors();
  DetectFans();
}

// ---------------------------------------------------------------- Sensors

void ThermalService::ReadSensors() {
  for (size_t i = 0; i < sensor_count_; i++) {
    Sensor &s = sensors_[i];
    if (s.faked) {
      s.celsius = s.fake;
    } else if (!Tmp102(&i2c_internal(), s.def->address)
                    .ReadCelsius(&s.celsius)) {
      AllFansFull();  // a thermal cause: fans first (issue #11)
      FatalErrorf(errors::kI2cReadFailed, "%s (I2C4 0x%02X reg 0x00)",
                  s.def->label, s.def->address);
    }
  }
}

int ThermalService::FindSensor(const char *id) const {
  for (size_t i = 0; i < sensor_count_; i++)
    if (!strcmp(sensors_[i].def->id, id)) return static_cast<int>(i);
  return -1;
}

bool ThermalService::Fake(const char *sensor_id, float celsius) {
  Lock();
  const int i = FindSensor(sensor_id);
  if (i >= 0) {
    sensors_[i].fake = celsius;
    sensors_[i].faked = true;
  }
  Unlock();
  if (i >= 0) LogInfof("DIAG: %s faked at %.1f C", sensor_id, celsius);
  return i >= 0;
}

void ThermalService::ClearFakes() {
  Lock();
  for (size_t i = 0; i < sensor_count_; i++) sensors_[i].faked = false;
  Unlock();
  LogInfo("DIAG: fakes cleared");
}

void ThermalService::FormatTemperature(float celsius, char *buf,
                                       size_t size) const {
  snprintf(buf, size, "%.1f %s", Shown(celsius), UnitText());
}

void ThermalService::CheckTemperatures() {
  bool above = false, all_clear = true;
  size_t hot = 0;
  for (size_t i = 0; i < sensor_count_; i++) {
    const float t = sensors_[i].celsius;
    if (t > config_.critical_c[i]) RaiseCriticalTemperature(i);
    if (t > config_.warning_c[i] && !above) {
      above = true;
      hot = i;
    }
    if (t >= config_.warning_c[i] - config_.hysteresis_c) all_clear = false;
  }
  if (above && !warning_) {
    warning_ = true;
    char t[16], w[16];
    FormatTemperature(sensors_[hot].celsius, t, sizeof(t));
    FormatTemperature(config_.warning_c[hot], w, sizeof(w));
    Warnf(kWarningTemperature, "%s %s (warning %s)", sensors_[hot].def->label,
          t, w);
  } else if (warning_ && all_clear) {
    warning_ = false;
    ClearWarning(kWarningTemperature);
    LogInfo("Below every warning temperature again");
  }
}

void ThermalService::RaiseCriticalTemperature(size_t sensor) {
  AllFansFull();
  char t[16], c[16];
  FormatTemperature(sensors_[sensor].celsius, t, sizeof(t));
  FormatTemperature(config_.critical_c[sensor], c, sizeof(c));
  FatalErrorf(kCriticalTemperature, "%s %s (critical %s)",
              sensors_[sensor].def->label, t, c);
}

bool ThermalService::RestartAllowed(char *reason, size_t reason_size) {
  // The Fatal Error loop: polled reads of the real chips, never a fake.
  ThermalService &t = g_thermal;
  for (size_t i = 0; i < t.sensor_count_; i++) {
    float celsius;
    if (!Tmp102(&i2c_internal(), t.sensors_[i].def->address)
             .ReadCelsiusPolled(&celsius)) {
      snprintf(reason, reason_size, "%s not readable",
               t.sensors_[i].def->label);
      return false;
    }
    if (celsius >= t.config_.warning_c[i]) {
      char now[16], limit[16];
      t.FormatTemperature(celsius, now, sizeof(now));
      t.FormatTemperature(t.config_.warning_c[i], limit, sizeof(limit));
      snprintf(reason, reason_size, "%s, must be below %s", now, limit);
      return false;
    }
  }
  return true;
}

// ------------------------------------------------------------------- fans

void ThermalService::DetectFans() {
  if (fan_count_ == 0) return;
  I2CDevice expander = boards().io_expander();
  for (size_t f = 0; f < fan_count_; f++)
    expander.Write8(regs::REG_FAN_DUTY + f, kDetectDuty);
  delay(kDetectMs);
  for (size_t f = 0; f < fan_count_; f++) {
    fans_[f].rpm =
        expander.Read16(regs::REG_FAN_RPM + 2 * f, ByteOrder::kLsbFirst);
    fans_[f].detected = fans_[f].rpm > 0;
    fans_[f].duty = kDetectDuty;
    LogInfof("Fan %u %s (%u rpm)", static_cast<unsigned>(f + 1),
             fans_[f].detected ? "detected" : "not detected", fans_[f].rpm);
  }
}

void ThermalService::ApplyFanMapping(const FanMapping *mapping, size_t count,
                                     bool required) {
  Lock();
  for (size_t m = 0; m < count; m++) {
    const int sensor = FindSensor(mapping[m].sensor_id);
    if (sensor < 0) {
      AllFansFull();
      FatalErrorf(kMappedSensorMissing, "fan %u: %s",
                  static_cast<unsigned>(mapping[m].fan + 1),
                  mapping[m].sensor_id);
    }
    const bool fitted = mapping[m].fan < fan_count_;
    if (required && !(fitted && fans_[mapping[m].fan].detected)) {
      AllFansFull();
      FatalErrorf(kRequiredFanMissing, "fan %u",
                  static_cast<unsigned>(mapping[m].fan + 1));
    }
    if (fitted) fans_[mapping[m].fan].sensor = static_cast<uint8_t>(sensor);
  }
  fans_required_ = required;
  Unlock();
  LogInfof("Fan mapping applied: %u fan(s), %s", static_cast<unsigned>(count),
           required ? "required" : "optional");
}

float ThermalService::CurveDuty(size_t fan, float celsius) const {
  const float *t = config_.curve_c[fan];
  const int32_t *d = config_.curve_duty[fan];
  if (celsius <= t[0]) return static_cast<float>(d[0]);
  for (size_t p = 1; p < kCurvePoints; p++)
    if (celsius < t[p])
      return static_cast<float>(d[p - 1]) +
             (celsius - t[p - 1]) / (t[p] - t[p - 1]) *
                 static_cast<float>(d[p] - d[p - 1]);
  return static_cast<float>(d[kCurvePoints - 1]);
}

void ThermalService::AllFansFull() {
  if (fan_count_ == 0) return;
  I2CDevice expander = boards().io_expander();
  for (size_t f = 0; f < fan_count_; f++) {
    fans_[f].duty = 100;
    // A thermal Fatal Error comes next, so check it took rather than trust it.
    uint8_t back = 0;
    const uint8_t full = 100;
    const uint8_t reg = regs::REG_FAN_DUTY + f;
    const bool ok = expander.WriteBytes(reg, &full, 1) &&
                    expander.ReadBytes(reg, &back, 1) == 1 && back == 100;
    LogInfof("Fan %u set to 100 %%: %s", static_cast<unsigned>(f + 1),
             ok ? "read back" : "NOT confirmed");
  }
}

void ThermalService::DriveFans() {
  if (!boards().io_board().fitted) return;
  I2CDevice expander = boards().io_expander();
  if (fan_count_ == 0) {
    // Keep the IO Expander's watchdog from expiring (fan writes do it too).
    expander.Write8(io_expander::REG_WATCHDOG_KICK, 1);
    return;
  }
  const float tick_s = task_settings().tick_period_ms / 1000.0f;
  const float k = tick_s / (config_.fan_filter_s + tick_s);
  for (size_t f = 0; f < fan_count_; f++) {
    Fan &fan = fans_[f];
    if (warning_) {
      fan.duty = 100;  // bypassing the filter
    } else {
      const float target = CurveDuty(f, sensors_[fan.sensor].celsius);
      fan.duty += (target - fan.duty) * k;
    }
    const uint8_t duty = static_cast<uint8_t>(lroundf(fan.duty));
    expander.Write8(regs::REG_FAN_DUTY + f, duty);
    fan.rpm = expander.Read16(regs::REG_FAN_RPM + 2 * f, ByteOrder::kLsbFirst);
    const bool slow = fan.detected && duty > kStallDuty && fan.rpm < kStallRpm;
    fan.stalled_ticks = slow ? fan.stalled_ticks + 1 : 0;
    if (fan.stalled_ticks == kStallTicks) {
      if (fans_required_) {
        AllFansFull();
        FatalErrorf(kRequiredFanStalled, "fan %u",
                    static_cast<unsigned>(f + 1));
      }
      Warnf(kFanStalled, "fan %u", static_cast<unsigned>(f + 1));
    }
  }
}

// ------------------------------------------------------------------ tick

void ThermalService::Tick() {
  Lock();
  ReadSensors();
  CheckTemperatures();
  DriveFans();
  Unlock();
}

// ---------------------------------------------------------------- config

ConfigParam *ThermalService::DeclareTemperature(ConfigList *list,
                                                const char *id,
                                                const char *label,
                                                float *celsius) {
  ConfigParam *p = list->Number(id, label, celsius, Shown(kMinC), Shown(kMaxC),
                                0.1f, 1, UnitText());
  p->scale = Shown(1.0f) - Shown(0.0f);
  p->offset = Shown(0.0f);
  return p;
}

void ThermalService::DeclareConfig(ConfigList *list) {
  list->Enumeration("temperatureUnit", "Temperature unit", &config_.unit,
                    kUnitNames, 2);
  for (size_t i = 0; i < sensor_count_; i++) {
    static char labels[kMaxTemperatureSensors][2][32];
    snprintf(labels[i][0], sizeof(labels[i][0]), "%s warning",
             sensors_[i].def->label);
    snprintf(labels[i][1], sizeof(labels[i][1]), "%s critical",
             sensors_[i].def->label);
    DeclareTemperature(list, sensors_[i].warning_id, labels[i][0],
                       &config_.warning_c[i]);
    DeclareTemperature(list, sensors_[i].critical_id, labels[i][1],
                       &config_.critical_c[i]);
  }
  // A difference, so no offset.
  ConfigParam *h = DeclareTemperature(list, "hysteresis", "Warning hysteresis",
                                      &config_.hysteresis_c);
  h->min = 0;
  h->max = 20 * h->scale;
  h->offset = 0;
  if (fan_count_ == 0) return;
  list->Number("fanFilter", "Fan filter time constant", &config_.fan_filter_s,
               0.0f, 120.0f, 0.1f, 1, "s");
  for (size_t f = 0; f < fan_count_; f++)
    for (size_t p = 0; p < kCurvePoints; p++) {
      static char labels[kMaxFans][kCurvePoints][2][24];
      snprintf(labels[f][p][0], sizeof(labels[f][p][0]),
               "Fan %u point %u temp.", static_cast<unsigned>(f + 1),
               static_cast<unsigned>(p + 1));
      snprintf(labels[f][p][1], sizeof(labels[f][p][1]), "Fan %u point %u duty",
               static_cast<unsigned>(f + 1), static_cast<unsigned>(p + 1));
      DeclareTemperature(list, fan_ids_[f][p][0], labels[f][p][0],
                         &config_.curve_c[f][p]);
      list->Integer(fan_ids_[f][p][1], labels[f][p][1],
                    &config_.curve_duty[f][p], 0, 100, 1, "%");
    }
}

bool ThermalService::ValidateConfigField(const char *id, const ConfigValue &v,
                                         char *reason, size_t reason_size) {
  char limit[16];
  for (size_t i = 0; i < sensor_count_; i++) {
    if (!strcmp(id, sensors_[i].warning_id) &&
        v.number >= config_.critical_c[i]) {
      FormatTemperature(config_.critical_c[i], limit, sizeof(limit));
      snprintf(reason, reason_size,
               "Must be below the critical temperature, %s", limit);
      return false;
    }
    if (!strcmp(id, sensors_[i].critical_id) &&
        v.number <= config_.warning_c[i]) {
      FormatTemperature(config_.warning_c[i], limit, sizeof(limit));
      snprintf(reason, reason_size, "Must be above the warning temperature, %s",
               limit);
      return false;
    }
  }
  for (size_t f = 0; f < fan_count_; f++)
    for (size_t p = 0; p < kCurvePoints; p++) {
      if (strcmp(id, fan_ids_[f][p][0])) continue;
      const bool ascending =
          (p == 0 || v.number > config_.curve_c[f][p - 1]) &&
          (p == kCurvePoints - 1 || v.number < config_.curve_c[f][p + 1]);
      if (!ascending) {
        snprintf(reason, reason_size,
                 "Curve temperatures must be in ascending order");
        return false;
      }
    }
  return true;
}

void ThermalService::GetStatus(StatusList *list) {
  for (size_t i = 0; i < sensor_count_; i++)
    list->Number(sensors_[i].def->id, sensors_[i].def->label,
                 Shown(sensors_[i].celsius), 1, UnitText());
  list->Boolean("warningTemperature", "Warning temperature", warning_);
  list->Integer("fans", "Fans", static_cast<int64_t>(fan_count_));
  for (size_t n = 0; n < fan_count_; n++) {
    static char ids[kMaxFans][3][16], labels[kMaxFans][3][16];
    const unsigned k = static_cast<unsigned>(n + 1);
    snprintf(ids[n][0], sizeof(ids[n][0]), "fan%uDetected", k);
    snprintf(labels[n][0], sizeof(labels[n][0]), "Fan %u detected", k);
    snprintf(ids[n][1], sizeof(ids[n][1]), "fan%uSpeed", k);
    snprintf(labels[n][1], sizeof(labels[n][1]), "Fan %u speed", k);
    snprintf(ids[n][2], sizeof(ids[n][2]), "fan%uDuty", k);
    snprintf(labels[n][2], sizeof(labels[n][2]), "Fan %u duty", k);
    list->Boolean(ids[n][0], labels[n][0], fans_[n].detected);
    list->Integer(ids[n][1], labels[n][1], fans_[n].rpm, "rpm");
    list->Integer(ids[n][2], labels[n][2], lroundf(fans_[n].duty), "%");
  }
}

// ------------------------------------------------------------------ SCPI

namespace {

void DiagFake(ScpiCall *c) {
  const char *id;
  if (!c->ExpectParams(2) || !c->StringParam(0, &id)) return;
  char *end = nullptr;
  const double v = strtod(c->param(1), &end);
  if (!*c->param(1) || *end || !std::isfinite(v)) {
    c->Error(scpi_errors::kDataTypeError, "Not a number");
  } else if (v < kMinC || v > kMaxC) {
    c->Error(scpi_errors::kDataOutOfRange);
  } else if (!thermal().Fake(id, static_cast<float>(v))) {
    c->Error(scpi_errors::kIllegalParameterValue, "No such Sensor");
  }
}

void DiagFakeClear(ScpiCall *c) {
  if (c->ExpectParams(0)) thermal().ClearFakes();
}

}  // namespace

void ThermalService::RegisterScpiCommands(ScpiRegistry *r) {
  /** @scpi
   * command: DIAGnostic:THERmal:FAKE
   * form: set
   * syntax: DIAGnostic:THERmal:FAKE "<sensor>",<celsius>
   * brief: Make the THERMAL Service use a fixed temperature for one Sensor, in place of its readings.
   * details: Always in °C, whatever the Temperature unit. The warning and critical temperatures act on it as on a real reading. Restarting from the critical temperature Fatal Error still reads the real Sensors. Lasts until DIAGnostic:THERmal:FAKE:CLEar or the next restart.
   * param: sensor | string | a temperature Sensor's Status Value id, e.g. "lcdTemperature"
   * param: celsius | number -40 to 150 | the temperature to use
   * errors: -203, -104, -222, -224
   * group: Engineering
   * example: DIAG:THER:FAKE "lcdTemperature",55 | The LCD Board reads 55 °C: above its 50 °C warning temperature, so Warning 601 is raised and the fans run at full speed.
   */
  r->Register("DIAGnostic:THERmal:FAKE", DiagFake, nullptr, kScpiProtected);

  /** @scpi
   * command: DIAGnostic:THERmal:FAKE:CLEar
   * form: event
   * brief: Return every temperature Sensor to its real readings.
   * errors: -203
   * group: Engineering
   */
  r->Register("DIAGnostic:THERmal:FAKE:CLEar", DiagFakeClear, nullptr,
              kScpiProtected);
}

}  // namespace gte
