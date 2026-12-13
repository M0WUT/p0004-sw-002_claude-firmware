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

constexpr uint64_t kGnssStaleMs = 10'000;

}  // namespace

const char *TimeSourceName(TimeSource source) {
  switch (source) {
    case TimeSource::kNtp:
      return "NTP";
    case TimeSource::kGnss:
      return "GNSS";
    default:
      return "None";
  }
}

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

TimeSource TimeHelper::InCharge() {
  IrqLock lock;
  if (gnss_set_ && UptimeMs() - gnss_at_ms_ <= kGnssStaleMs)
    return TimeSource::kGnss;
  return ntp_set_ ? TimeSource::kNtp : TimeSource::kNone;
}

SetTimeResult TimeHelper::SetTime(uint64_t epoch_ms, TimeSource source) {
  IrqLock lock;
  if (source < InCharge()) return SetTimeResult::kOutranked;
  const uint64_t uptime = UptimeMs();
  if (source == TimeSource::kGnss) {
    gnss_set_ = true;
    gnss_at_ms_ = uptime;
  } else if (source == TimeSource::kNtp) {
    ntp_set_ = true;
  }
  const int64_t offset =
      static_cast<int64_t>(epoch_ms) - static_cast<int64_t>(uptime);
  if (held_) {
    pending_ms_ = offset;
    pending_ = true;
    return SetTimeResult::kHeld;
  }
  offset_ms_ = offset;
  last_set_ms_ = epoch_ms;
  return SetTimeResult::kApplied;
}

void TimeHelper::SourceLost(TimeSource source) {
  IrqLock lock;
  if (source == TimeSource::kGnss) gnss_set_ = false;
}

uint64_t TimeHelper::LastSetMs() {
  IrqLock lock;
  return last_set_ms_;
}

bool TimeHelper::HoldCorrections(bool on) {
  IrqLock lock;
  held_ = on;
  const bool apply = !on && pending_;
  if (apply) {
    offset_ms_ = pending_ms_;
    last_set_ms_ =
        static_cast<uint64_t>(static_cast<int64_t>(UptimeMs()) + offset_ms_);
    pending_ = false;
  }
  return apply;
}

void TimeHelper::SetPrimaryClock(int32_t offset_min, bool auto_bst) {
  IrqLock lock;
  primary_offset_min_ = offset_min;
  auto_bst_ = auto_bst;
}

bool TimeHelper::PrimaryAutoBst() {
  IrqLock lock;
  return auto_bst_;
}

int32_t TimeHelper::OffsetMinutes(uint64_t epoch_ms) {
  IrqLock lock;
  return auto_bst_ ? UkOffsetMinutes(epoch_ms) : primary_offset_min_;
}

CivilTime TimeHelper::PrimaryTime(uint64_t epoch_ms) {
  return Civil(static_cast<int64_t>(epoch_ms) +
               OffsetMinutes(epoch_ms) * 60'000LL);
}

void TimeHelper::Format(char *buf, size_t size) {
  FormatMs(NowMs(), buf, size);
}

void TimeHelper::FormatMs(uint64_t epoch_ms, char *buf, size_t size) {
  FormatAt(epoch_ms, OffsetMinutes(epoch_ms), buf, size);
}

namespace {

// Days since 1970-01-01 of a date (Howard Hinnant's days_from_civil).
int64_t DaysFromCivil(int32_t y, uint32_t m, uint32_t d) {
  y -= m <= 2;
  const int64_t era = (y >= 0 ? y : y - 399) / 400;
  const uint32_t yoe = static_cast<uint32_t>(y - era * 400);
  const uint32_t doy = (153 * (m > 2 ? m - 3 : m + 9) + 2) / 5 + d - 1;
  const uint32_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  return era * 146097 + static_cast<int64_t>(doe) - 719468;
}

// 01:00 UTC on the last Sunday of `month` (31 days long), in ms since 1970.
uint64_t LastSunday1am(int32_t year, uint32_t month) {
  const int64_t last = DaysFromCivil(year, month, 31);
  const int64_t weekday = (last + 4) % 7;  // 1970-01-01 was a Thursday; 0 Sun
  return static_cast<uint64_t>((last - weekday) * 86'400'000LL + 3'600'000LL);
}

}  // namespace

int32_t TimeHelper::UkOffsetMinutes(uint64_t epoch_ms) {
  const int32_t year = Civil(static_cast<int64_t>(epoch_ms)).year;
  return epoch_ms >= LastSunday1am(year, 3) &&
                 epoch_ms < LastSunday1am(year, 10)
             ? 60
             : 0;
}

CivilTime TimeHelper::Civil(int64_t ms) {
  // Floor division: before 1970 (a negative offset before the clock is set)
  // counts back from 1970-01-01 like any other date.
  auto floor_div = [](int64_t a, int64_t b) {
    return a / b - (a % b != 0 && (a < 0) != (b < 0));
  };
  CivilTime t;
  const int64_t secs = floor_div(ms, 1000);
  const int64_t days = floor_div(secs, 86400);
  const int64_t of_day = secs - days * 86400;
  t.ms = static_cast<uint32_t>(ms - secs * 1000);
  t.second = static_cast<uint32_t>(of_day % 60);
  t.minute = static_cast<uint32_t>(of_day / 60 % 60);
  t.hour = static_cast<uint32_t>(of_day / 3600);
  // Civil-from-days (Howard Hinnant).
  const int64_t z = days + 719468;
  const int64_t era = floor_div(z, 146097);
  const uint32_t doe = static_cast<uint32_t>(z - era * 146097);
  const uint32_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
  const uint32_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
  const uint32_t mp = (5 * doy + 2) / 153;
  t.day = doy - (153 * mp + 2) / 5 + 1;
  t.month = mp < 10 ? mp + 3 : mp - 9;
  t.year = static_cast<int32_t>(static_cast<int64_t>(yoe) + era * 400 +
                                (t.month <= 2));
  return t;
}

void TimeHelper::FormatAt(uint64_t epoch_ms, int32_t offset_min, char *buf,
                          size_t size) {
  const CivilTime t =
      Civil(static_cast<int64_t>(epoch_ms) + offset_min * 60'000LL);
  char offset[8];
  FormatOffset(offset_min, offset, sizeof(offset));
  snprintf(buf, size, "%04d-%02u-%02uT%02u:%02u:%02u.%03u%s",
           static_cast<int>(t.year), static_cast<unsigned>(t.month),
           static_cast<unsigned>(t.day), static_cast<unsigned>(t.hour),
           static_cast<unsigned>(t.minute), static_cast<unsigned>(t.second),
           static_cast<unsigned>(t.ms), offset);
}

void TimeHelper::FormatOffset(int32_t offset_min, char *buf, size_t size) {
  const uint32_t off =
      static_cast<uint32_t>(offset_min < 0 ? -offset_min : offset_min);
  snprintf(buf, size, "%c%02u:%02u", offset_min < 0 ? '-' : '+',
           static_cast<unsigned>(off / 60), static_cast<unsigned>(off % 60));
}

}  // namespace gte
