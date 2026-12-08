#include "gte/ram_layout.h"

#include <Arduino.h>

namespace gte {
namespace ram {

void Enable(const Slot &slot) {
  switch (slot.region) {
    case Region::kD2Sram1:
      __HAL_RCC_D2SRAM1_CLK_ENABLE();
      break;
    case Region::kD2Sram2:
      __HAL_RCC_D2SRAM2_CLK_ENABLE();
      break;
    case Region::kD2Sram3:
      __HAL_RCC_D2SRAM3_CLK_ENABLE();
      break;
    case Region::kDtcm:
    case Region::kD3Sram4:
      break;  // always clocked
  }
}

}  // namespace ram
}  // namespace gte
