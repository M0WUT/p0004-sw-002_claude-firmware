#include "gte/tmp102.h"

namespace gte {

constexpr uint8_t kTemperatureReg = 0x00;

float Tmp102::ToCelsius(const uint8_t msb_first[2]) {
  // Left-justified two's complement: the top 12 bits.
  const int16_t raw = static_cast<int16_t>(msb_first[0] << 8 | msb_first[1]);
  return static_cast<float>(raw / 16) * 0.0625f;
}

bool Tmp102::ReadCelsius(float *celsius) {
  uint8_t d[2];
  if (ReadBytes(kTemperatureReg, d, 2) < 0) return false;
  *celsius = ToCelsius(d);
  return true;
}

bool Tmp102::ReadCelsiusPolled(float *celsius) {
  uint8_t d[2];
  if (ReadBytesPolled(kTemperatureReg, d, 2) < 0) return false;
  *celsius = ToCelsius(d);
  return true;
}

}  // namespace gte
