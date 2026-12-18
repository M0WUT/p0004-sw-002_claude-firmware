// The H743's two 1 MB flash banks (issue #94, from the prototype of #93). The
// running image is always at 0x08000000 and the spare bank at 0x08100000:
// the SWAP_BANK option bit chooses which physical bank is which, and takes
// effect at the next reset. In the HAL, FLASH_BANK_2 always means the spare
// bank. Writing the spare bank doesn't stall code running from the other.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte::flash_bank {

constexpr uint32_t kSpare = 0x08100000;
constexpr uint32_t kBankSize = 1024 * 1024;
constexpr uint32_t kSectorSize = 128 * 1024;

// Whether the banks are swapped now (physical bank 2 is running).
bool Swapped();

// Programs the spare bank from its start, in order, erasing each 128 KB sector
// as it is reached (about 1 s each). Not for two tasks at once.
class SpareWriter {
 public:
  void Begin();
  bool Write(const uint8_t *data, size_t size);  // false: too long, or failed
  bool Finish();                                 // the last part-word
  uint32_t written() const { return at_ + fill_; }

 private:
  bool Flush();
  alignas(32) uint32_t word_[8];  // one flash word: 256 bits
  size_t fill_ = 0;
  uint32_t at_ = 0;
};

// CRC-32 (zlib's) of the spare bank's first `length` bytes, with the 4 bytes
// at `zero_at` read as 0, using the CRC unit.
uint32_t SpareCrc(uint32_t length, uint32_t zero_at);

// Programs SWAP_BANK to the other bank, for the next reset. Polled, so it also
// works before the scheduler and with interrupts masked (the Fatal Error).
bool Swap();

}  // namespace gte::flash_bank
