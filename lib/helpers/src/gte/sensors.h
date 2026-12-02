// Sensors as Board definitions declare them (issue #11): plain data, collected
// by the Thermal and Power Services in their own Initialise(). Each Sensor
// becomes one Status Value, with the id and label given here.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

// A TMP102 on the internal I2C bus (I2C4).
struct TemperatureSensorDefinition {
  const char *id;  // its Status Value; its threshold Config Parameters are
                   // <id>Warning and <id>Critical
  const char *label;
  uint8_t address;
  float warning_c;   // default warning temperature
  float critical_c;  // default critical temperature
};

struct TemperatureSensorList {
  const TemperatureSensorDefinition *items = nullptr;
  size_t count = 0;
};

// One channel of an INA3221 on the internal I2C bus: three Sensors, the bus
// voltage, and the current and power computed from the shunt.
struct PowerChannelDefinition {
  const char *id;  // its Status Values are <id>Voltage, <id>Current, <id>Power
  const char *label;
  uint8_t address;
  uint8_t channel;  // 0-2
  float shunt_ohms;
};

struct PowerChannelList {
  const PowerChannelDefinition *items = nullptr;
  size_t count = 0;
};

template <size_t N>
constexpr TemperatureSensorList ListOf(
    const TemperatureSensorDefinition (&items)[N]) {
  return {items, N};
}

}  // namespace gte
