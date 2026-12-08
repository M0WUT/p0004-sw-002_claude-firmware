// A ring of text records with one writer side (any task) and several readers,
// each at its own place. Adding a record never waits for a reader: one that has
// fallen a whole ring behind loses its oldest records, and is told how many.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

class RecordRing {
 public:
  static constexpr size_t kMaxReaders = 4;
  static constexpr size_t kMaxRecord = 1024;

  // `size` is a power of two. `tags[i]`: reader i gets records whose tag has
  // any of these bits.
  void Begin(char *buffer, uint32_t size, const uint8_t *tags, size_t readers);
  // Any task, or before the scheduler starts. Not from an interrupt.
  void Append(const char *text, size_t length, uint8_t tag);
  // As many whole records as fit, and how many; 0 if there are none, or the
  // next is longer than `capacity`.
  size_t Read(size_t reader, char *out, size_t capacity, uint32_t *records);
  // Is there anything for this reader?
  bool Pending(size_t reader);
  // Forget everything up to now.
  void Skip(size_t reader);
  // How many records this reader has lost since the last call.
  uint32_t TakeLost(size_t reader);
  // The most this reader has had waiting (bytes, with each record's 4-byte
  // header) since Begin() or ResetMostHeld(): what sizes the ring (issue #77).
  uint32_t MostHeld(size_t reader);
  // Starts again from what the reader has waiting now.
  void ResetMostHeld(size_t reader);
  uint32_t size() const { return size_; }

 private:
  struct Header {
    uint16_t length;
    uint8_t tag;
    uint8_t spare;
  };
  class Guard;
  struct Reader {
    uint32_t at = 0;
    uint32_t lost = 0;
    uint8_t tags = 0;
    uint32_t most_held = 0;
  };
  void CopyIn(const void *data, size_t n);
  void CopyOut(uint32_t at, void *data, size_t n) const;
  // Steps past records that aren't this reader's; false at the end.
  bool Next(Reader *r, Header *h) const;

  char *buffer_ = nullptr;
  uint32_t size_ = 0;
  uint32_t head_ = 0;  // counts up for ever; its low bits are the place
  Reader readers_[kMaxReaders];
  size_t reader_count_ = 0;
  void *mutex_ = nullptr;
};

}  // namespace gte
