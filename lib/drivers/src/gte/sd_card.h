// The SD card on SDMMC1 (4-bit, issue #24), through STM32duino's STM32SD board
// support: polled transfers, so no DMA and no cache maintenance. Card detect is
// PB8, low with a card.
#pragma once
#include "gte/block_device.h"

namespace gte {

class SdCard : public BlockDevice {
 public:
  void Begin();
  // Pretend the slot is empty (DIAG), or go back to the card-detect pin.
  void SetSlotEmpty(bool empty) { slot_empty_ = empty; }

  bool Present() override;
  bool Open(char *why, size_t size) override;
  void Close() override;
  uint32_t blocks() const override { return blocks_; }
  bool Read(uint32_t block, uint32_t count, uint8_t *data) override;
  bool Write(uint32_t block, uint32_t count, const uint8_t *data) override;
  void Describe(char *buf, size_t size) const override;

 private:
  bool WaitReady();
  void Yield();
  uint32_t yield_ms_ = 0;
  volatile bool slot_empty_ = false;
  uint32_t blocks_ = 0;
  bool high_capacity_ = false;
};

}  // namespace gte
