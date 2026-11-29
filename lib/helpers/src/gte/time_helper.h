// Wall-clock time for log timestamps.
//
// There is no LSE crystal or backup battery, so the clock starts at
// 1970-01-01T00:00:00.000 at power-on and counts the system Tick (HSE-derived,
// accurate), not the LSI-driven RTC. NTP sets the real time later (SetTime);
// while corrections are held (Application Logging), it waits until they are
// released.
//
// Safe from any task, and from the Fatal Error loop.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

class TimeHelper {
 public:
  uint64_t NowMs();     // ms since 1970-01-01 (or since boot, until set)
  uint64_t UptimeMs();  // ms since boot, never jumps
  // Set the clock. False if corrections are held: it's applied when released,
  // allowing for the time that passes until then.
  bool SetTime(uint64_t epoch_ms);
  // True if releasing applied a correction that was waiting.
  bool HoldCorrections(bool on);
  void Format(char *buf, size_t size);  // "YYYY-MM-DDTHH:MM:SS.mmm"
  static void FormatMs(uint64_t epoch_ms, char *buf, size_t size);

 private:
  int64_t offset_ms_ = 0;
  int64_t pending_ms_ = 0;  // the offset to apply when released
  bool held_ = false;
  bool pending_ = false;
  uint32_t last_millis_ = 0;
  uint64_t high_ = 0;
};

}  // namespace gte
