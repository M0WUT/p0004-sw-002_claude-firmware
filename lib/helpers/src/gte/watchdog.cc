#include "gte/watchdog.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>

#include <cinttypes>
#include <cstdio>
#include <cstring>

#include "gte/config_storage.h"
#include "gte/gte.h"

namespace gte {

int Watchdog::RegisterTask(const char *name, uint32_t deadline_ms, void *task) {
  if (count_ >= kMaxTasks) return -1;
  tasks_[count_] = Entry{name, deadline_ms, millis(), task};
  return static_cast<int>(count_++);
}

void Watchdog::Checkin(int id) {
  if (id >= 0 && static_cast<size_t>(id) < count_)
    tasks_[id].last_ms = millis();
}

void Watchdog::CheckinCurrent() {
  if (xTaskGetSchedulerState() != taskSCHEDULER_RUNNING) return;
  const void *task = xTaskGetCurrentTaskHandle();
  for (size_t i = 0; i < count_; i++)
    if (tasks_[i].task == task) tasks_[i].last_ms = millis();
}

void Watchdog::Feed() { IWDG1->KR = 0xAAAA; }

void Watchdog::Start() {
  // Freeze the IWDG while a debugger halts the core.
  DBGMCU->APB4FZ1 |= DBGMCU_APB4FZ1_DBG_IWDG1;
  // LSI ~32 kHz / 64 = 500 Hz; 2000 counts = 4 s.
  IWDG1->KR = 0xCCCC;
  IWDG1->KR = 0x5555;
  IWDG1->PR = 4;  // /64
  IWDG1->RLR = kTimeoutMs / 2;
  while (IWDG1->SR) {
  }
  Feed();
  uint32_t now = millis();
  for (size_t i = 0; i < count_; i++) tasks_[i].last_ms = now;
  xTaskCreate(Supervisor, "watchdog", 512, this, configMAX_PRIORITIES - 1,
              nullptr);
}

namespace {

// Run-time stats snapshots, one per supervisor pass (250 ms), for the last 2 s.
constexpr size_t kStatTasks = 40;
constexpr size_t kSnaps = 9;
struct Snap {
  uint32_t ms;
  uint32_t cycles;
  size_t count;
  TaskHandle_t task[kStatTasks];
  uint32_t run[kStatTasks];
};
Snap g_snaps[kSnaps];
size_t g_next = 0;
size_t g_filled = 0;
TaskStatus_t g_status[kStatTasks];  // the newest snapshot's, with names
size_t g_status_count = 0;

void Sample(uint32_t now) {
  Snap &s = g_snaps[g_next];
  uint32_t total;
  g_status_count = uxTaskGetSystemState(g_status, kStatTasks, &total);
  s.ms = now;
  s.cycles = portGET_RUN_TIME_COUNTER_VALUE();
  s.count = g_status_count;
  for (size_t i = 0; i < s.count; i++) {
    s.task[i] = g_status[i].xHandle;
    s.run[i] = g_status[i].ulRunTimeCounter;
  }
  g_next = (g_next + 1) % kSnaps;
  if (g_filled < kSnaps) g_filled++;
}

// "CPU over the last 2000 ms: DISPLAY 91%, IDLE 6%, ...": every task with at
// least 1%, most first, from the oldest snapshot to the newest.
void LogCpuShares() {
  const Snap &newest = g_snaps[(g_next + kSnaps - 1) % kSnaps];
  const Snap &oldest = g_snaps[g_filled < kSnaps ? 0 : g_next];
  char msg[200];
  const uint32_t total = newest.cycles - oldest.cycles;
  if (!g_status_count || !total) {
    HelperLog("Watchdog", LogLevel::kError,
              "CPU shares unknown (no run-time stats)");
    return;
  }
  uint32_t delta[kStatTasks];
  for (size_t i = 0; i < newest.count; i++) {
    uint32_t before = 0;
    for (size_t j = 0; j < oldest.count; j++)
      if (oldest.task[j] == newest.task[i]) before = oldest.run[j];
    delta[i] = newest.run[i] - before;
  }
  int n = snprintf(msg, sizeof(msg),
                   "CPU over the last %" PRIu32 " ms:", newest.ms - oldest.ms);
  bool used[kStatTasks] = {};
  for (;;) {
    size_t best = kStatTasks;
    for (size_t i = 0; i < newest.count; i++)
      if (!used[i] && (best == kStatTasks || delta[i] > delta[best])) best = i;
    if (best == kStatTasks) break;
    used[best] = true;
    const unsigned pct =
        static_cast<unsigned>(static_cast<uint64_t>(delta[best]) * 100 / total);
    if (pct < 1) break;
    // g_status is in the same order as the newest snapshot.
    const int m = snprintf(msg + n, sizeof(msg) - n, " %s %u%%,",
                           g_status[best].pcTaskName, pct);
    if (m < 0 || static_cast<size_t>(n + m) >= sizeof(msg)) break;
    n += m;
  }
  if (msg[n - 1] == ',') msg[n - 1] = 0;
  HelperLog("Watchdog", LogLevel::kError, msg);
}

}  // namespace

void Watchdog::Supervisor(void *arg) {
  Watchdog *self = static_cast<Watchdog *>(arg);
  uint32_t last_debug = 0;
  for (;;) {
    const uint32_t now = millis();
    Sample(now);
    self->Check(now);
    if (!self->late_mask_ && now - last_debug >= 1000) {
      last_debug = now;
      HelperLog("Watchdog", LogLevel::kDebug, "All tasks checked in; fed");
    }
    vTaskDelay(pdMS_TO_TICKS(250));
  }
}

void Watchdog::Check(uint32_t now) {
  uint32_t late = 0;
  for (size_t i = 0; i < count_; i++)
    if (now - tasks_[i].last_ms > tasks_[i].deadline_ms) late |= 1u << i;
  if (!late) {
    Feed();
    if (late_mask_) {
      // Only if the record is still this miss's (not a Fatal Error's).
      ResetRecord rec;
      if (storage().ReadRecord(&rec) && rec.kind == RecordKind::kWatchdog)
        WriteLateRecord(RecordKind::kWatchdogRecovered);
      late_mask_ = 0;
      char msg[96];
      snprintf(msg, sizeof(msg),
               "Every task checked in again %" PRIu32
               " ms after the first miss; not resetting",
               now - late_since_);
      HelperLog("Watchdog", LogLevel::kWarning, msg);
    }
    return;
  }
  const uint32_t newly = late & ~late_mask_;
  if (newly) ReportLate(now, newly);
}

void Watchdog::ReportLate(uint32_t now, uint32_t newly_late) {
  const bool first = !late_mask_;
  if (first) late_since_ = now;
  late_mask_ |= newly_late;
  for (size_t i = 0; i < count_; i++) {
    if (!(newly_late & (1u << i))) continue;
    tasks_[i].late_ms = now - tasks_[i].last_ms;
  }
  WriteLateRecord(RecordKind::kWatchdog);
  for (size_t i = 0; i < count_; i++) {
    if (!(newly_late & (1u << i))) continue;
    char msg[112];
    snprintf(msg, sizeof(msg),
             "%s missed its check-in: %" PRIu32
             " ms since its last (deadline %" PRIu32 " ms); resetting",
             tasks_[i].name, tasks_[i].late_ms, tasks_[i].deadline_ms);
    HelperLog("Watchdog", LogLevel::kError, msg);
  }
  if (first) LogCpuShares();
}

// The record names the task furthest past its deadline, and lists every late
// one with the ms since its check-in, as "OSS_LICENCES 2218,WEB 2038". Entries
// that don't fit are left out whole and counted: "...,+2".
void Watchdog::WriteLateRecord(RecordKind kind) {
  size_t worst = 0;
  uint32_t worst_over = 0;
  char text[sizeof(ResetRecord::text)] = "";
  size_t n = 0;
  unsigned left_out = 0;
  for (size_t i = 0; i < count_; i++) {
    if (!(late_mask_ & (1u << i))) continue;
    const uint32_t over = tasks_[i].late_ms - tasks_[i].deadline_ms;
    if (over >= worst_over) {
      worst = i;
      worst_over = over;
    }
    char entry[32];
    const int m = snprintf(entry, sizeof(entry), "%s%s %" PRIu32, n ? "," : "",
                           tasks_[i].name, tasks_[i].late_ms);
    // Room for this entry, and for a ",+N" after it.
    if (m > 0 && n + m + 4 < sizeof(text)) {
      memcpy(text + n, entry, m + 1);
      n += m;
    } else {
      left_out++;
    }
  }
  if (left_out) snprintf(text + n, sizeof(text) - n, ",+%u", left_out);
  storage().WriteRecord(kind, 0, tasks_[worst].name, text);
}

const char *ResetReason() {
  static const char *reason = nullptr;
  if (!reason) {
    uint32_t rsr = RCC->RSR;
    if (rsr & (RCC_RSR_IWDG1RSTF | RCC_RSR_WWDG1RSTF))
      reason = "watchdog";
    else if (rsr & RCC_RSR_BORRSTF)
      reason = "power-on";
    else if (rsr & RCC_RSR_SFTRSTF)
      reason = "software";
    else if (rsr & RCC_RSR_PINRSTF)
      reason = "pin";
    else
      reason = "unknown";
    RCC->RSR |= RCC_RSR_RMVF;
  }
  return reason;
}

}  // namespace gte
