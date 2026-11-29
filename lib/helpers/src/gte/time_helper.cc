#include "gte/time_helper.h"

#include <Arduino.h>

#include <cstdio>

namespace gte {

namespace {

// A short critical section. PRIMASK is put back as it was, so it also works in
// the Fatal Error loop, where interrupts stay masked.
class IrqLock {
 public:
  IrqLock() : primask_(__get_PRIMASK()) { __disable_irq(); }
  ~IrqLock() { __set_PRIMASK(primask_); }
  IrqLock(const IrqLock &) = delete;
  IrqLock &operator=(const IrqLock &) = delete;

 private:
  uint32_t primask_;
};

}  // namespace

uint64_t TimeHelper::UptimeMs() {
  IrqLock lock;
  // Extend millis() past its 49-day wrap.
  uint32_t m = millis();
  if (m < last_millis_) high_ += 1ULL << 32;
  last_millis_ = m;
  return high_ + m;
}

uint64_t TimeHelper::NowMs() {
  IrqLock lock;
  return static_cast<uint64_t>(static_cast<int64_t>(UptimeMs()) + offset_ms_);
}

bool TimeHelper::SetTime(uint64_t epoch_ms) {
  IrqLock lock;
  const int64_t offset =
      static_cast<int64_t>(epoch_ms) - static_cast<int64_t>(UptimeMs());
  if (held_) {
    pending_ms_ = offset;
    pending_ = true;
    return false;
  }
  offset_ms_ = offset;
  return true;
}

bool TimeHelper::HoldCorrections(bool on) {
  IrqLock lock;
  held_ = on;
  const bool apply = !on && pending_;
  if (apply) {
    offset_ms_ = pending_ms_;
    pending_ = false;
  }
  return apply;
}

void TimeHelper::Format(char *buf, size_t size) {
  FormatMs(NowMs(), buf, size);
}

void TimeHelper::FormatMs(uint64_t epoch_ms, char *buf, size_t size) {
  uint64_t secs = epoch_ms / 1000;
  unsigned ms = static_cast<unsigned>(epoch_ms % 1000);
  unsigned sec = secs % 60, min = (secs / 60) % 60, hour = (secs / 3600) % 24;
  // Civil-from-days (Howard Hinnant), valid for any date after 1970.
  int64_t z = static_cast<int64_t>(secs / 86400) + 719468;
  int64_t era = z / 146097;
  unsigned doe = static_cast<unsigned>(z - era * 146097);
  unsigned yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
  int64_t y = static_cast<int64_t>(yoe) + era * 400;
  unsigned doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
  unsigned mp = (5 * doy + 2) / 153;
  unsigned d = doy - (153 * mp + 2) / 5 + 1;
  unsigned m = mp < 10 ? mp + 3 : mp - 9;
  if (m <= 2) y++;
  snprintf(buf, size, "%04d-%02u-%02uT%02u:%02u:%02u.%03u", static_cast<int>(y),
           m, d, hour, min, sec, ms);
}

}  // namespace gte
