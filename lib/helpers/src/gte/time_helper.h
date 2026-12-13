// Wall-clock time for log timestamps.
//
// The clock keeps UTC. Everything GTE shows or records is in the primary
// clock's time (issue #88): UTC plus CORE's primaryUtcOffset, or, with
// primaryAutoBst on, GMT or BST by UK rules for each instant. Text timestamps
// carry their offset ("2026-07-01T14:00:00.000+01:00"), so a file that spans a
// clock change stays unambiguous.
//
// There is no LSE crystal or backup battery, so the clock starts at
// 1970-01-01T00:00:00.000 at power-on and counts the system Tick (HSE-derived,
// accurate), not the LSI-driven RTC. Time sources set the real time later
// (SetTime); while corrections are held (Application Logging), a correction
// waits until they are released.
//
// Time sources are ranked (issue #88): GNSS outranks NTP. A source's time is
// ignored while a higher-ranked source is in charge. GNSS is in charge while
// it has set the time within the last 10 s and hasn't been reported lost; NTP
// is in charge once it has set the time.
//
// Safe from any task, from an interrupt (a GNSS Receiver's PPS edge), and from
// the Fatal Error loop.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

// In rank order, lowest first.
enum class TimeSource : uint8_t { kNone, kNtp, kGnss };
const char *TimeSourceName(TimeSource source);  // "None", "NTP", "GNSS"

// A date and time of day, broken down.
struct CivilTime {
  int32_t year;
  uint32_t month, day, hour, minute, second, ms;  // month and day from 1
};

enum class SetTimeResult : uint8_t {
  kApplied,
  kHeld,       // applied when corrections are released
  kOutranked,  // ignored: a higher-ranked source is in charge
};

class TimeHelper {
 public:
  uint64_t NowMs();     // ms since 1970-01-01 (or since boot, until set)
  uint64_t UptimeMs();  // ms since boot, never jumps
  // Set the clock from `source`. A GNSS Receiver with PPS calls it on the
  // edge, with the whole second. A held correction is applied when released,
  // allowing for the time that passes until then.
  SetTimeResult SetTime(uint64_t epoch_ms, TimeSource source);
  // `source` can no longer tell the time (a GNSS Receiver lost its fix): it
  // stops being in charge now, rather than 10 s after its last SetTime.
  void SourceLost(TimeSource source);
  TimeSource InCharge();
  // The time the clock was last set to, when it was set; 0 if never.
  uint64_t LastSetMs();
  // True if releasing applied a correction that was waiting.
  bool HoldCorrections(bool on);

  // The Primary clock, from CORE's Config Parameters.
  void SetPrimaryClock(int32_t offset_min, bool auto_bst);
  bool PrimaryAutoBst();
  // The Primary clock's offset from UTC at `epoch_ms`, in minutes.
  int32_t OffsetMinutes(uint64_t epoch_ms);
  // The Primary clock's time at `epoch_ms`.
  CivilTime PrimaryTime(uint64_t epoch_ms);
  // Now, or `epoch_ms`, in the Primary clock's time, with its offset:
  // "YYYY-MM-DDTHH:MM:SS.mmm+hh:mm" (kFormatSize with the terminator).
  static constexpr size_t kFormatSize = 30;
  void Format(char *buf, size_t size);
  void FormatMs(uint64_t epoch_ms, char *buf, size_t size);

  // UK rules: 60 (BST) from 01:00 UTC on the last Sunday in March to 01:00 UTC
  // on the last Sunday in October, otherwise 0 (GMT).
  static int32_t UkOffsetMinutes(uint64_t epoch_ms);
  // ms since 1970-01-01 (negative: before it), as a date.
  static CivilTime Civil(int64_t ms);
  static void FormatAt(uint64_t epoch_ms, int32_t offset_min, char *buf,
                       size_t size);
  // An offset from UTC as ISO 8601 writes it: "+01:00", "-03:45".
  static void FormatOffset(int32_t offset_min, char *buf, size_t size);

 private:
  int64_t offset_ms_ = 0;
  int64_t pending_ms_ = 0;  // the offset to apply when released
  bool held_ = false;
  bool pending_ = false;
  bool ntp_set_ = false;
  bool gnss_set_ = false;    // set, and not reported lost
  uint64_t gnss_at_ms_ = 0;  // uptime at its last SetTime
  uint64_t last_set_ms_ = 0;
  int32_t primary_offset_min_ = 0;
  bool auto_bst_ = false;
  uint32_t last_millis_ = 0;
  uint64_t high_ = 0;
};

}  // namespace gte
