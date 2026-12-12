// The independent watchdog (issue #37): 4 s timeout, fed by a supervisor task
// only while every registered task has checked in within its deadline. Frozen
// while a debugger halts the core. The fatal loop feeds it directly, so the
// Fatal Error screen stays up.
//
// When tasks miss their check-ins (issue #60), the supervisor logs each one
// with how long since its last, and which tasks had the CPU over the last 2 s,
// and writes a reset record naming them. If they all check in again before the
// IWDG resets the board, it logs the recovery and marks the record recovered,
// so the next boot reports a recovered miss, not a watchdog reset.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/config_storage.h"

namespace gte {

class Watchdog {
 public:
  static constexpr uint32_t kTimeoutMs = 4000;
  static constexpr uint32_t kDefaultDeadlineMs = 2000;
  static constexpr size_t kMaxTasks = 32;

  // Before Start(). `task` (a FreeRTOS handle) lets CheckinCurrent() find it.
  int RegisterTask(const char *name, uint32_t deadline_ms = kDefaultDeadlineMs,
                   void *task = nullptr);
  void Checkin(int id);
  // Check in the calling task, if it's registered. For code that may block for
  // longer than a deadline, bounded by timeouts of its own, such as card and
  // stick transfers.
  void CheckinCurrent();
  void Start();  // starts the IWDG and the supervisor task (just before the
                 // scheduler)
  static void Feed();

 private:
  static void Supervisor(void *self);
  // One pass of the supervisor: feeds the IWDG only if no task is late.
  void Check(uint32_t now);
  void ReportLate(uint32_t now, uint32_t newly_late);
  void WriteLateRecord(RecordKind kind);
  uint32_t late_mask_ = 0;   // tasks late and already reported
  uint32_t late_since_ = 0;  // millis() of the first report
  struct Entry {
    const char *name;
    uint32_t deadline_ms;
    volatile uint32_t last_ms;
    void *task;
    uint32_t late_ms;  // ms since its check-in when first reported late
  };
  Entry tasks_[kMaxTasks];
  size_t count_ = 0;
};

const char *ResetReason();  // why the last reset happened, read once from the
                            // RCC flags at boot

}  // namespace gte
