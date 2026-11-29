// A storage medium as numbered 512-byte blocks: the SD card (SdCard) or the USB
// stick (the USB_HOST Service). Every call blocks for a bounded time, and only
// one task may use a device at a time (a Volume's lock sees to that).
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

class BlockDevice {
 public:
  static constexpr uint32_t kBlockSize = 512;

  // A medium is there (it may still not be usable). Cheap; any task.
  virtual bool Present() = 0;
  // Start the medium up. False, with why, if it can't be used.
  virtual bool Open(char *why, size_t size) = 0;
  virtual void Close() = 0;
  // While open:
  virtual uint32_t blocks() const = 0;
  virtual bool Read(uint32_t block, uint32_t count, uint8_t *data) = 0;
  virtual bool Write(uint32_t block, uint32_t count, const uint8_t *data) = 0;
  // What it is, for the log.
  virtual void Describe(char *buf, size_t size) const = 0;

 protected:
  ~BlockDevice() = default;
};

}  // namespace gte
