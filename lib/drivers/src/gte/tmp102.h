// TI TMP102 temperature sensor: 12-bit, 0.0625 °C per LSB, ±0.5 °C typical
// from -25 to 85 °C. Its power-on configuration (continuous conversion, 4 Hz)
// is what Core uses, so nothing is written to it.
#pragma once
#include "gte/i2c_bus.h"

namespace gte {

class Tmp102 : public I2CDevice {
 public:
  Tmp102(I2CBus *bus, uint8_t address) : I2CDevice(bus, address) {}

  // The latest conversion in °C; false if the chip can't be read.
  bool ReadCelsius(float *celsius);
  // The same for the Fatal Error loop (interrupts masked).
  bool ReadCelsiusPolled(float *celsius);

  static float ToCelsius(const uint8_t msb_first[2]);
};

}  // namespace gte
