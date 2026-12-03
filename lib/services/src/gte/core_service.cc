#include "gte/core_service.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>

#include <cinttypes>
#include <cstdio>

#include "gte/board_helper.h"
#include "gte/gte.h"
#include "gte/heap.h"
#include "gte/logging_helper.h"

namespace gte {

void CoreService::Initialise() {
  if (config_.power_on_count < INT32_MAX) {
    config_.power_on_count++;
    SaveConfig();
  }
  ScanBuses();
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
}

void CoreService::GetStatus(StatusList *list) {
  list->Text("version", "Version", VERSION_STRING);
  list->Text("built", "Built", BUILD_TIMESTAMP);
  list->Text("environment", "Environment", GTE_ENV_NAME);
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
}

void CoreService::Tick() {
  LogDebugf("Heartbeat: %u B heap free, %u Warnings active",
            static_cast<unsigned>(HeapFree()),
            static_cast<unsigned>(log().WarningCount()));
}

}  // namespace gte
