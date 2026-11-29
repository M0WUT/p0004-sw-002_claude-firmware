#include "gte/sd_card.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>
#include <Sd2Card.h>
#include <bsp_sd.h>

#include <cinttypes>
#include <cstdio>

#include "gte/gte.h"
#include "gte/watchdog.h"

// STM32SD's own (static) handle, for its error code.
static SD_HandleTypeDef *g_handle = nullptr;

// The LCD Board has no pull-up on CMD (PD2) and the pin table gives it none, so
// this replaces STM32SD's weak function: the same, plus an internal pull-up.
extern "C" void BSP_SD_MspInit(SD_HandleTypeDef *hsd, void *params) {
  (void)params;
  pinmap_pinout(SD_PinNames.pin_d0, PinMap_SD_DATA0);
  pinmap_pinout(SD_PinNames.pin_d1, PinMap_SD_DATA1);
  pinmap_pinout(SD_PinNames.pin_d2, PinMap_SD_DATA2);
  pinmap_pinout(SD_PinNames.pin_d3, PinMap_SD_DATA3);
  pinmap_pinout(SD_PinNames.pin_cmd, PinMap_SD_CMD);
  pinmap_pinout(SD_PinNames.pin_ck, PinMap_SD_CK);
  LL_GPIO_SetPinPull(GPIOD, LL_GPIO_PIN_2, LL_GPIO_PULL_UP);
  g_handle = hsd;
  if (hsd->Instance == SDMMC1) __HAL_RCC_SDMMC1_CLK_ENABLE();
}

// STM32SD's own also releases the pins SDMMC1 would use for a level shifter,
// which on this board are the W5500's CS (PB9), RST (PC6) and INT (PC7).
extern "C" void BSP_SD_MspDeInit(SD_HandleTypeDef *hsd, void *params) {
  (void)params;
  if (hsd->Instance == SDMMC1) __HAL_RCC_SDMMC1_CLK_DISABLE();
}

namespace gte {

namespace {

// Long enough for a card's worst write (500 ms), short enough that a Service
// waiting for it still makes its watchdog check-in.
constexpr uint32_t kTimeoutMs = 1000;
// At most this much per transfer, so each stays well inside the timeout.
constexpr uint32_t kMaxBlocks = 64;
constexpr uint32_t kYieldMs = 10;

Sd2Card g_card;

}  // namespace

void SdCard::Begin() {
  pinMode(GTE_PIN_SD_DETECT, INPUT_PULLUP);
  g_card.setDx(PC8, PC9, PC10, PC11);
  g_card.setCK(PC12);
  g_card.setCMD(PD2);
}

bool SdCard::Present() {
  return !slot_empty_ && digitalRead(GTE_PIN_SD_DETECT) == LOW;
}

bool SdCard::Open(char *why, size_t size) {
  Close();
  if (!g_card.init(SD_DETECT_NONE)) {
    const bool locked = g_handle && (g_handle->ErrorCode &
                                     HAL_SD_ERROR_LOCK_UNLOCK_FAILED) != 0;
    snprintf(why, size, locked ? "password-locked" : "no response");
    Close();
    return false;
  }
  HAL_SD_CardInfoTypeDef info;
  BSP_SD_GetCardInfo(&info);
  if (info.LogBlockSize != kBlockSize) {
    snprintf(why, size, "%" PRIu32 "-byte sectors", info.LogBlockSize);
    Close();
    return false;
  }
  blocks_ = info.LogBlockNbr;
  high_capacity_ = info.CardType == CARD_SDHC_SDXC;
  if (!WaitReady()) {
    snprintf(why, size, "not ready");
    Close();
    return false;
  }
  return true;
}

void SdCard::Close() {
  g_card.deinit();
  // A transfer cut short leaves the data path waiting: start from reset.
  __HAL_RCC_SDMMC1_FORCE_RESET();
  __HAL_RCC_SDMMC1_RELEASE_RESET();
  blocks_ = 0;
}

bool SdCard::WaitReady() {
  const uint32_t start = millis();
  while (BSP_SD_GetCardState() != MSD_OK) {
    if (millis() - start > kTimeoutMs || !Present()) return false;
    vTaskDelay(1);
  }
  return true;
}

// STM32SD's transfers poll, using the CPU throughout. A long run of them must
// still leave some for the tasks below the caller's, or they miss their
// watchdog check-ins.
void SdCard::Yield() {
  watchdog().CheckinCurrent();
  if (millis() - yield_ms_ < kYieldMs) return;
  vTaskDelay(1);
  yield_ms_ = millis();
}

bool SdCard::Read(uint32_t block, uint32_t count, uint8_t *data) {
  while (count) {
    const uint32_t n = count < kMaxBlocks ? count : kMaxBlocks;
    Yield();
    if (!Present() ||
        BSP_SD_ReadBlocks(reinterpret_cast<uint32_t *>(data), block, n,
                          kTimeoutMs) != MSD_OK ||
        !WaitReady())
      return false;
    block += n;
    count -= n;
    data += n * kBlockSize;
  }
  return true;
}

bool SdCard::Write(uint32_t block, uint32_t count, const uint8_t *data) {
  while (count) {
    const uint32_t n = count < kMaxBlocks ? count : kMaxBlocks;
    Yield();
    if (!Present() ||
        BSP_SD_WriteBlocks(
            const_cast<uint32_t *>(reinterpret_cast<const uint32_t *>(data)),
            block, n, kTimeoutMs) != MSD_OK ||
        !WaitReady())
      return false;
    block += n;
    count -= n;
    data += n * kBlockSize;
  }
  return true;
}

void SdCard::Describe(char *buf, size_t size) const {
  snprintf(buf, size, "%s, %" PRIu32 " blocks x 512 B = %" PRIu32 " MiB",
           high_capacity_ ? "SDHC/SDXC" : "SDSC", blocks_, blocks_ / 2048);
}

}  // namespace gte
