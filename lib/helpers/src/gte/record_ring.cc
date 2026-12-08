#include "gte/record_ring.h"

#include <STM32FreeRTOS.h>
#include <semphr.h>

#include <cstring>

namespace gte {

class RecordRing::Guard {
 public:
  explicit Guard(void *mutex)
      : mutex_(xTaskGetSchedulerState() == taskSCHEDULER_RUNNING ? mutex
                                                                 : nullptr) {
    if (mutex_)
      xSemaphoreTake(static_cast<SemaphoreHandle_t>(mutex_), portMAX_DELAY);
  }
  ~Guard() {
    if (mutex_) xSemaphoreGive(static_cast<SemaphoreHandle_t>(mutex_));
  }
  Guard(const Guard &) = delete;
  Guard &operator=(const Guard &) = delete;

 private:
  void *mutex_;
};

void RecordRing::Begin(char *buffer, uint32_t size, const uint8_t *tags,
                       size_t readers) {
  mutex_ = xSemaphoreCreateMutex();
  size_ = size;
  reader_count_ = readers < kMaxReaders ? readers : kMaxReaders;
  for (size_t i = 0; i < reader_count_; i++) readers_[i].tags = tags[i];
  buffer_ = buffer;
}

void RecordRing::CopyIn(const void *data, size_t n) {
  const uint32_t at = head_ & (size_ - 1);
  const size_t first = n < size_ - at ? n : size_ - at;
  memcpy(buffer_ + at, data, first);
  memcpy(buffer_, static_cast<const char *>(data) + first, n - first);
  head_ += n;
}

void RecordRing::CopyOut(uint32_t from, void *data, size_t n) const {
  const uint32_t at = from & (size_ - 1);
  const size_t first = n < size_ - at ? n : size_ - at;
  memcpy(data, buffer_ + at, first);
  memcpy(static_cast<char *>(data) + first, buffer_, n - first);
}

bool RecordRing::Next(Reader *r, Header *h) const {
  while (r->at != head_) {
    CopyOut(r->at, h, sizeof(*h));
    if (h->tag & r->tags) return true;
    r->at += sizeof(*h) + h->length;
  }
  return false;
}

void RecordRing::Append(const char *text, size_t length, uint8_t tag) {
  if (!buffer_ || !length || length > kMaxRecord) return;
  Guard guard(mutex_);
  const uint32_t need = sizeof(Header) + length;
  for (size_t i = 0; i < reader_count_; i++) {
    Reader &r = readers_[i];
    while (head_ + need - r.at > size_) {
      Header h;
      CopyOut(r.at, &h, sizeof(h));
      if (h.tag & r.tags) r.lost++;
      r.at += sizeof(h) + h.length;
    }
  }
  const Header h = {static_cast<uint16_t>(length), tag, 0};
  CopyIn(&h, sizeof(h));
  CopyIn(text, length);
  for (size_t i = 0; i < reader_count_; i++) {
    Reader &r = readers_[i];
    if (head_ - r.at > r.most_held) r.most_held = head_ - r.at;
  }
}

size_t RecordRing::Read(size_t reader, char *out, size_t capacity,
                        uint32_t *records) {
  Guard guard(mutex_);
  Reader &r = readers_[reader];
  size_t n = 0;
  *records = 0;
  Header h;
  while (Next(&r, &h) && n + h.length <= capacity) {
    CopyOut(r.at + sizeof(h), out + n, h.length);
    n += h.length;
    ++*records;
    r.at += sizeof(h) + h.length;
  }
  return n;
}

bool RecordRing::Pending(size_t reader) {
  Guard guard(mutex_);
  Header h;
  return Next(&readers_[reader], &h);
}

void RecordRing::Skip(size_t reader) {
  Guard guard(mutex_);
  readers_[reader].at = head_;
  readers_[reader].lost = 0;
}

uint32_t RecordRing::TakeLost(size_t reader) {
  Guard guard(mutex_);
  const uint32_t lost = readers_[reader].lost;
  readers_[reader].lost = 0;
  return lost;
}

uint32_t RecordRing::MostHeld(size_t reader) {
  Guard guard(mutex_);
  return readers_[reader].most_held;
}

void RecordRing::ResetMostHeld(size_t reader) {
  Guard guard(mutex_);
  readers_[reader].most_held = head_ - readers_[reader].at;
}

}  // namespace gte
