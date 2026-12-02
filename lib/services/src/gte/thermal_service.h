// The THERMAL Service (issues #11, #52): temperature Sensors, the warning and
// critical temperatures, and the fans.
//
// Its temperature Sensors are the LCD Board's (GTE_LCD_BOARD_DEFINITION), then
// the fitted IO Board model's, each a TMP102 read every second. Each has a
// warning and a critical temperature Config Parameter, defaulting to its Board
// definition's:
// - above its warning temperature: Warning 601, and every fan at 100 %. It
//   clears once every Sensor is below its warning temperature minus the
//   hysteresis.
// - above its critical temperature: every fan at 100 %, then Fatal Error 602.
//   Restarting from it is refused while any Sensor reads at or above its
//   warning temperature, or can't be read.
//
// Fans are the IO Board model's, through its IO Expander. Each has a 5-point
// curve (temperature to duty, linear between points, clamped outside them)
// driven by one temperature Sensor, and a first-order filter on the duty.
//
// Temperatures are kept in °C everywhere. The "Temperature unit" Config
// Parameter only changes how they are shown and entered: Status Values,
// Config Parameters, Warning and Fatal Error text and the restart reason.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/base_service.h"
#include "gte/error_code.h"
#include "gte/sensors.h"

namespace gte {

GTE_ERROR_CODE(kWarningTemperature, 601, kWarning, "Warning temperature");
GTE_ERROR_CODE(kCriticalTemperature, 602, kFatal, "Critical temperature");
GTE_ERROR_CODE(kRequiredFanMissing, 603, kFatal, "Required fan not detected");
GTE_ERROR_CODE(kMappedSensorMissing, 604, kFatal,
               "Fan mapped to a Sensor that isn't present");
GTE_ERROR_CODE(kFanStalled, 605, kWarning, "Fan stalled");
GTE_ERROR_CODE(kRequiredFanStalled, 606, kFatal, "Required fan stalled");
static_assert(CodeBelongsTo(kWarningTemperature.code, ServiceId::kThermal),
              "THERMAL codes are 601-699");

// One fan's temperature Sensor, in an Application's compiled-in mapping.
struct FanMapping {
  uint8_t fan;            // 0 = the IO Board model's first fan
  const char *sensor_id;  // a temperature Sensor's id
};

class ThermalService : public BaseService {
 public:
  static constexpr size_t kMaxTemperatureSensors = 8;
  static constexpr size_t kMaxFans = 4;
  static constexpr size_t kCurvePoints = 5;

  ThermalService();
  const char *DisplayName() const override { return "Thermal"; }
  // Take the Sensors and fans from the LCD Board's and the fitted IO Board's
  // definitions. Core calls it once the Board Helper has read the Boards and
  // before registering this Service, so the Boards' thresholds are the
  // defaults.
  void CollectSensors();
  void RegisterScpiCommands(ScpiRegistry *registry) override;

  // From the Application's first Tick() (issue #11): which Sensor drives each
  // fan, and whether the fans are required. A mapped fan that is required but
  // wasn't detected, or a Sensor that isn't present, is a Fatal Error. Fans
  // not in the mapping keep following the LCD Board's first Sensor.
  void ApplyFanMapping(const FanMapping *mapping, size_t count, bool required);

  // DIAG: use `celsius` in place of a Sensor's readings until cleared or the
  // next restart. False if there is no such Sensor.
  bool Fake(const char *sensor_id, float celsius);
  void ClearFakes();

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
  // Temperatures in °C, whatever the unit.
  struct Config {
    uint8_t unit = kCelsius;  // a Unit
    float hysteresis_c = 5.0f;
    float warning_c[kMaxTemperatureSensors] = {};
    float critical_c[kMaxTemperatureSensors] = {};
    float fan_filter_s = 10.0f;
    float curve_c[kMaxFans][kCurvePoints] = {};
    int32_t curve_duty[kMaxFans][kCurvePoints] = {};
  };
  struct Sensor {
    const TemperatureSensorDefinition *def = nullptr;
    float celsius = 0;
    float fake = 0;
    bool faked = false;
    char warning_id[24] = "";
    char critical_id[24] = "";
  };
  struct Fan {
    bool detected = false;
    uint8_t sensor = 0;  // index into sensors_
    float duty = 100;    // what the filter has reached, %
    uint16_t rpm = 0;
    uint32_t stalled_ticks = 0;
  };

  enum Unit : uint8_t { kCelsius, kFahrenheit };  // as kUnitNames
  // A temperature in the user's unit, and that unit.
  float Shown(float celsius) const {
    return config_.unit == kFahrenheit ? celsius * 1.8f + 32.0f : celsius;
  }
  const char *UnitText() const {
    return config_.unit == kFahrenheit ? "°F" : "°C";
  }
  // A temperature in the user's unit with it, as "52.0 °C".
  void FormatTemperature(float celsius, char *buf, size_t size) const;
  ConfigParam *DeclareTemperature(ConfigList *list, const char *id,
                                  const char *label, float *celsius);
  int FindSensor(const char *id) const;
  void ReadSensors();
  void CheckTemperatures();
  void DetectFans();
  void DriveFans();
  void AllFansFull();
  float CurveDuty(size_t fan, float celsius) const;
  [[noreturn]] void RaiseCriticalTemperature(size_t sensor);
  static bool RestartAllowed(char *reason, size_t reason_size);

  Config config_;
  Sensor sensors_[kMaxTemperatureSensors];
  size_t sensor_count_ = 0;
  Fan fans_[kMaxFans];
  size_t fan_count_ = 0;
  bool fans_required_ = false;
  bool warning_ = false;
  char fan_ids_[kMaxFans][kCurvePoints][2][12] = {};
};

ThermalService &thermal();

}  // namespace gte
