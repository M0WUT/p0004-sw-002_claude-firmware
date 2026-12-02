// LCD Board P0004-PCB-001 v1: its Sensors (issue #11). It has no INA3221.
#pragma once
#include "gte/sensors.h"

namespace gte::lcd_board {

constexpr TemperatureSensorDefinition kTemperatureSensors[] = {
    {"lcdTemperature", "LCD Board", 0x48, 50.0f, 60.0f},
};

constexpr TemperatureSensorList TemperatureSensors() {
  return ListOf(kTemperatureSensors);
}

constexpr PowerChannelList PowerChannels() { return {}; }

}  // namespace gte::lcd_board
