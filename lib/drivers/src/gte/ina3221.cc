#include "gte/ina3221.h"

namespace gte {

// Shunt voltage n at 0x01 + 2n (40 µV per LSB), bus voltage n at 0x02 + 2n
// (8 mV per LSB); both two's complement in bits 15-3, MSB first.
static float Reading(I2CDevice *chip, uint16_t reg, float volts_per_lsb) {
  const int16_t raw =
      static_cast<int16_t>(chip->Read16(reg, ByteOrder::kMsbFirst));
  return static_cast<float>(raw / 8) * volts_per_lsb;
}

float Ina3221::ReadBusVolts(uint8_t channel) {
  return Reading(this, 0x02 + 2 * channel, 0.008f);
}

float Ina3221::ReadShuntVolts(uint8_t channel) {
  return Reading(this, 0x01 + 2 * channel, 0.00004f);
}

}  // namespace gte
