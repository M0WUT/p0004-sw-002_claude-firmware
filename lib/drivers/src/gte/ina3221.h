// TI INA3221 three-channel shunt and bus voltage monitor. Its power-on
// configuration (all channels, continuous, 1.1 ms conversions, no averaging)
// is what Core uses, so nothing is written to it.
#pragma once
#include "gte/i2c_bus.h"

namespace gte {

class Ina3221 : public I2CDevice {
 public:
  Ina3221(I2CBus *bus, uint8_t address) : I2CDevice(bus, address) {}

  // Channel 0-2. A failed read is a Fatal Error.
  float ReadBusVolts(uint8_t channel);
  float ReadShuntVolts(uint8_t channel);
};

}  // namespace gte
