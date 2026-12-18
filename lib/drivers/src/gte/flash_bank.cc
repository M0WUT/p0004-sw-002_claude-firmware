#include "gte/flash_bank.h"

#include <Arduino.h>

#include <cstring>

namespace gte::flash_bank {

bool Swapped() { return (FLASH->OPTCR & FLASH_OPTCR_SWAP_BANK) != 0; }

void SpareWriter::Begin() {
  fill_ = 0;
  at_ = 0;
}

bool SpareWriter::Write(const uint8_t *data, size_t size) {
  while (size) {
    const size_t n =
        size < sizeof(word_) - fill_ ? size : sizeof(word_) - fill_;
    memcpy(reinterpret_cast<uint8_t *>(word_) + fill_, data, n);
    fill_ += n;
    data += n;
    size -= n;
    if (fill_ == sizeof(word_) && !Flush()) return false;
  }
  return true;
}

bool SpareWriter::Finish() {
  if (!fill_) return true;
  memset(reinterpret_cast<uint8_t *>(word_) + fill_, 0xFF,
         sizeof(word_) - fill_);
  return Flush();
}

bool SpareWriter::Flush() {
  if (at_ >= kBankSize) return false;
  HAL_FLASH_Unlock();
  bool ok = true;
  if (at_ % kSectorSize == 0) {
    FLASH_EraseInitTypeDef e = {};
    e.TypeErase = FLASH_TYPEERASE_SECTORS;
    e.Banks = FLASH_BANK_2;  // the spare bank, swapped or not
    e.Sector = at_ / kSectorSize;
    e.NbSectors = 1;
    e.VoltageRange = FLASH_VOLTAGE_RANGE_4;
    uint32_t bad = 0;
    ok = HAL_FLASHEx_Erase(&e, &bad) == HAL_OK;
  }
  ok = ok && HAL_FLASH_Program(FLASH_TYPEPROGRAM_FLASHWORD, kSpare + at_,
                               reinterpret_cast<uint32_t>(word_)) == HAL_OK;
  HAL_FLASH_Lock();
  at_ += sizeof(word_);
  fill_ = 0;
  return ok;
}

uint32_t SpareCrc(uint32_t length, uint32_t zero_at) {
  if (length > kBankSize) length = kBankSize;
  // What was just programmed may still be in the D-cache's old view.
  SCB_InvalidateDCache_by_Addr(reinterpret_cast<uint32_t *>(kSpare),
                               static_cast<int32_t>((length + 31) & ~31u));
  __HAL_RCC_CRC_CLK_ENABLE();
  // zlib's CRC-32: polynomial 0x04C11DB7, reflected in (by byte) and out,
  // starting at all ones, the result inverted.
  CRC->POL = 0x04C11DB7;
  CRC->INIT = 0xFFFFFFFF;
  CRC->CR = CRC_CR_REV_IN_0 | CRC_CR_REV_OUT | CRC_CR_RESET;
  volatile uint8_t *const dr = reinterpret_cast<volatile uint8_t *>(&CRC->DR);
  const uint8_t *p = reinterpret_cast<const uint8_t *>(kSpare);
  for (uint32_t i = 0; i < length; i++)
    *dr = (i >= zero_at && i < zero_at + 4) ? 0 : p[i];
  return CRC->DR ^ 0xFFFFFFFF;
}

bool Swap() {
  FLASH_OBProgramInitTypeDef ob = {};
  ob.OptionType = OPTIONBYTE_USER;
  ob.USERType = OB_USER_SWAP_BANK;
  ob.USERConfig = Swapped() ? OB_SWAP_BANK_DISABLE : OB_SWAP_BANK_ENABLE;
  HAL_FLASH_Unlock();
  HAL_FLASH_OB_Unlock();
  const bool ok =
      HAL_FLASHEx_OBProgram(&ob) == HAL_OK && HAL_FLASH_OB_Launch() == HAL_OK;
  HAL_FLASH_OB_Lock();
  HAL_FLASH_Lock();
  return ok;
}

}  // namespace gte::flash_bank
