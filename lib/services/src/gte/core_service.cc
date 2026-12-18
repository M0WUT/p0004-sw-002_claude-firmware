#include "gte/core_service.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>

#include <cinttypes>
#include <cmath>
#include <cstdio>
#include <cstring>

#include "gte/board_helper.h"
#include "gte/gte.h"
#include "gte/heap.h"
#include "gte/logging_helper.h"
#include "gte/time_helper.h"
#include "gte/update.h"

namespace gte {

void CoreService::Initialise() {
  if (config_.power_on_count < INT32_MAX) {
    config_.power_on_count++;
    SaveConfig();
  }
  ScanBuses();
  ApplyPrimaryClock();
}

void CoreService::ScanBuses() {
  I2CBus *const buses[kBuses] = {&i2c_internal(), &i2c_cn7(), &i2c_cn8()};
  const uint32_t start = millis();
  for (size_t b = 0; b < kBuses; b++) {
    char *text = devices_[b];
    const size_t size = sizeof(devices_[b]);
    uint8_t found[I2CBus::kMaxFound];
    const int n = buses[b]->Scan(found);
    size_t len = 0;
    for (int i = 0; i < n; i++)
      len +=
          snprintf(text + len, size - len, "%s0x%02X", i ? "," : "", found[i]);
    if (n == I2CBus::kNoPullUps)
      snprintf(text, size, "no pull-ups");
    else if (n == I2CBus::kStuck)
      snprintf(text, size, "bus stuck");
    else if (n == 0)
      snprintf(text, size, "none");
  }
  LogInfof("I2C scan: internal %s; CN7 %s; CN8 %s; %" PRIu32 " ms", devices_[0],
           devices_[1], devices_[2], millis() - start);
}

void CoreService::DeclareConfig(ConfigList *list) {
  list->Integer("powerOnCount", "Power-on count", &config_.power_on_count, 0,
                INT32_MAX);
  list->Number("primaryUtcOffset", "Primary clock UTC offset",
               &config_.primary_utc_offset_h, -12, 14, 0.25F, 2, "h");
  list->Boolean("primaryAutoBst", "Primary clock Auto-BST",
                &config_.primary_auto_bst);
}

bool CoreService::ValidateConfigField(const char *id, const ConfigValue &v,
                                      char *reason, size_t reason_size) {
  (void)v;
  if (!strcmp(id, "primaryUtcOffset") && config_.primary_auto_bst) {
    snprintf(reason, reason_size, "Set by Auto-BST: turn primaryAutoBst off");
    return false;
  }
  return true;
}

void CoreService::OnConfigChanged(const char *id) {
  (void)id;
  ApplyPrimaryClock();
}

void CoreService::ApplyPrimaryClock() {
  Lock();
  const int32_t minutes =
      static_cast<int32_t>(lroundf(config_.primary_utc_offset_h * 60));
  const bool auto_bst = config_.primary_auto_bst;
  if (minutes != applied_offset_min_ || auto_bst != applied_auto_bst_) {
    applied_offset_min_ = minutes;
    applied_auto_bst_ = auto_bst;
    ticked_ms_ = 0;  // set by hand, not a clock change
  }
  time().SetPrimaryClock(minutes, auto_bst);
  Unlock();
}

void CoreService::NoteClockChange() {
  Lock();
  const uint64_t now = time().NowMs();
  const int32_t offset = time().OffsetMinutes(now);
  // Only as the clock runs through a change: not when it is set (a step of
  // more than a few seconds), or when the settings change (ApplyPrimaryClock).
  if (ticked_ms_ && offset != ticked_offset_min_ && time().PrimaryAutoBst() &&
      now >= ticked_ms_ && now - ticked_ms_ < 5000)
    LogInfof("Clocks changed to %s (UTC+%02d:00)", offset ? "BST" : "GMT",
             static_cast<int>(offset / 60));
  ticked_ms_ = now;
  ticked_offset_min_ = offset;
  Unlock();
}

void CoreService::GetStatus(StatusList *list) {
  list->Text("instrumentVersion", "Instrument version", InstrumentVersion());
  list->Text("coreVersion", "GTE Core version", GTE_CORE_VERSION);
  list->Text("built", "Built", BUILD_TIMESTAMP);
  list->Text("lcdBoard", "LCD Board", GTE_LCD_BOARD);

  const BoardIdentity &io = boards().io_board();
  char revision[12], serial[12], firmware[12];
  snprintf(revision, sizeof(revision), "%u", io.revision);
  snprintf(serial, sizeof(serial), "%" PRIu32, io.serial);
  snprintf(firmware, sizeof(firmware), "%u.%u",
           boards().io_board_firmware().major,
           boards().io_board_firmware().minor);
  list->Text("ioBoard", "IO Board", boards().io_board_name());
  list->Text("ioBoardRevision", "IO Board revision",
             io.fitted ? revision : kNotFitted);
  list->Text("ioBoardSerial", "IO Board serial",
             io.fitted ? serial : kNotFitted);
  list->Text("ioBoardFirmware", "IO Board firmware",
             io.fitted ? firmware : kNotFitted);

  const BoardIdentity &instrument = boards().instrument_board();
  snprintf(revision, sizeof(revision), "%u", instrument.revision);
  snprintf(serial, sizeof(serial), "%" PRIu32, instrument.serial);
  list->Text("instrumentBoard", "Instrument Board",
             boards().instrument_board_name());
  list->Text("instrumentBoardRevision", "Inst. Board revision",
             instrument.fitted ? revision : kNotFitted);
  list->Text("instrumentBoardSerial", "Inst. Board serial",
             instrument.fitted ? serial : kNotFitted);

  list->StaticText("i2cInternal", "Internal I2C", devices_[0]);
  list->StaticText("i2cCn7", "CN7 I2C", devices_[1]);
  list->StaticText("i2cCn8", "CN8 I2C", devices_[2]);

  list->Integer("heapFree", "Free heap", static_cast<int64_t>(HeapFree()), "B",
                DisplayHint::kBytes);
  list->Integer("heapLowest", "Lowest free heap",
                static_cast<int64_t>(HeapLowest()), "B", DisplayHint::kBytes);
  list->Integer("activeWarnings", "Active Warnings",
                static_cast<int64_t>(log().WarningCount()));

  list->Text("timeSource", "Time source", TimeSourceName(CurrentTimeSource()));
  char when[40];
  const uint64_t last = time().LastSetMs();
  if (last)
    time().FormatMs(last, when, sizeof(when));
  else
    snprintf(when, sizeof(when), "Never");
  list->Text("lastTimeSet", "Last time set", when);
  // The Primary clock's offset in effect: "+01:00 (BST)", "-03:45".
  const int32_t offset = time().OffsetMinutes(time().NowMs());
  char zone[24];
  TimeHelper::FormatOffset(offset, zone, 8);
  if (time().PrimaryAutoBst())
    snprintf(zone + 6, sizeof(zone) - 6, " (%s)", offset ? "BST" : "GMT");
  list->Text("primaryOffset", "Primary clock offset", zone);

  char state[64];
  update().StateText(state, sizeof(state));
  list->Text("updateState", "Update", state);
  char path[Update::kPathSize], version[sizeof(ImageInfo::version)];
  bool confirm = false;
  update().Offered(path, sizeof(path), version, sizeof(version), &confirm);
  char offered[Update::kPathSize + sizeof(version) + 2];
  if (path[0])
    snprintf(offered, sizeof(offered), "%s %s", path, version);
  else
    snprintf(offered, sizeof(offered), "None");
  list->Text("updateFile", "Update file", offered);
  list->Text("rolledBackVersion", "Rolled back",
             update().rolled_back()[0] ? update().rolled_back() : "None");
}

size_t CoreService::GetActions(ServiceAction *out, size_t max) {
  return update().Actions(out, max);
}

bool CoreService::DoAction(const char *id) { return update().RunAction(id); }

void CoreService::Tick() {
  ApplyPrimaryClock();  // also after a reset to defaults
  NoteClockChange();
  update().Tick();  // may copy an Update for some seconds
  LogDebugf("Heartbeat: %u B heap free, %u Warnings active",
            static_cast<unsigned>(HeapFree()),
            static_cast<unsigned>(log().WarningCount()));
}

}  // namespace gte
