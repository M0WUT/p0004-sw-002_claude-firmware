#include "gte/random_source.h"

#include <Arduino.h>

namespace gte {

namespace {

constexpr uint32_t kTimeoutMs = 10;

bool Start() {
  if (RNG->CR & RNG_CR_RNGEN) return true;
  // Its own kernel clock, HSI48, whatever the rest of the clock tree does.
  RCC->CR = RCC->CR | RCC_CR_HSI48ON;
  const uint32_t start = millis();
  while (!(RCC->CR & RCC_CR_HSI48RDY))
    if (millis() - start > kTimeoutMs) return false;
  __HAL_RCC_RNG_CONFIG(RCC_RNGCLKSOURCE_HSI48);
  __HAL_RCC_RNG_CLK_ENABLE();
  RNG->CR = RNG_CR_RNGEN;
  return true;
}

}  // namespace

bool RandomBytes(uint8_t *buf, size_t size) {
  if (!Start()) return false;
  while (size) {
    const uint32_t start = millis();
    while (!(RNG->SR & RNG_SR_DRDY)) {
      if (!(RNG->SR & (RNG_SR_SECS | RNG_SR_CECS)) &&
          millis() - start <= kTimeoutMs)
        continue;
      RNG->SR = 0;  // the error flags; the next call starts it afresh
      RNG->CR = 0;
      return false;
    }
    const uint32_t v = RNG->DR;
    for (int i = 0; i < 4 && size; i++, size--)
      *buf++ = static_cast<uint8_t>(v >> (8 * i));
  }
  return true;
}

}  // namespace gte
