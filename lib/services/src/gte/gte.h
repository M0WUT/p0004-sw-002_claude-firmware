// GTE Core: owns startup. src/main.cpp's setup() calls gte::Start(), which
// never returns.
//
// An Instrument provides its Application through GteApplication(), which every
// firmware must define: there is no firmware without an Application (issue
// #99). It may add extra Services through GteExtraServices(), which is weak.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/application_service.h"
#include "gte/log_level.h"
#include "gte/time_helper.h"

namespace gte {

class TimeHelper;
class LoggingHelper;
class ServiceHelper;
class Watchdog;
class ConfigStorage;
class SoftKeys;
class UsbDeviceService;
class ScpiService;
class I2CBus;
class BoardHelper;

TimeHelper &time();
LoggingHelper &log();
ServiceHelper &services();
Watchdog &watchdog();
ConfigStorage &storage();
SoftKeys &keys();
UsbDeviceService &usb_device();
ScpiService &scpi();
BoardHelper &boards();
I2CBus &i2c_internal();  // I2C4: EEPROM, TMP102, IO Board, Instrument Board
I2CBus &i2c_cn7();       // I2C1, user connector CN7
I2CBus &i2c_cn8();       // I2C2, user connector CN8

// The Application Service: never nullptr once Start() has begun.
ApplicationService *application();
// The Instrument's name and version (GTE_INSTRUMENT_VERSION): the
// Application's.
const char *InstrumentName();
const char *InstrumentVersion();
// The STM32 96-bit unique ID as 24 upper-case hex digits, bytes in memory
// order: the USB serial number and *IDN?'s third field.
void UniqueIdString(char *buf, size_t size);

// Set or clear bits of the SCPI OPERation condition register (issue #15): bit
// 8 is Application Logging; bits 9-12 belong to the Application Service.
void SetOperationCondition(uint16_t mask, bool on);

// Tear down every Pending Operation that can be cancelled (issue #72), logging
// "<name> aborted from <from>" for each as `source`: the LCD's Abort key and
// the web page's Abort button. Returns how many.
size_t AbortOperations(const char *source, const char *from);

// Hold back clock corrections (while Application Logging is on, issue #30).
// One that arrives meanwhile is applied when they are released.
void HoldClockCorrections(bool on);

// The source the clock is current from (issue #88): the one in charge
// (TimeHelper::InCharge), except that NTP counts only while its last sync is
// current (NtpCurrent). CORE's timeSource and the Icon Window's clock slot show
// it.
TimeSource CurrentTimeSource();

// Restart now (reset reason: software), logging why.
[[noreturn]] void Restart(const char *source, const char *why);
// Factory Reset: rebuild config storage from scratch, then restart. The MAC is
// not touched.
[[noreturn]] void FactoryReset(const char *source);

// Stop the boot until Soft Key 4 is held for 3 s, repeating `message` on the
// log every 2 s (issue #12). The LCD shows it too once the Display Service
// exists (issue #50).
void PromptReinitialise(const char *source, const char *message);

// Log from a Helper (not a Service). Helpers follow the CORE Service's Log
// level.
void HelperLog(const char *helper, LogLevel level, const char *message);

[[noreturn]] void Start();

// Services an Instrument adds besides its Application (see GteExtraServices).
struct ServiceList {
  BaseService *const *items = nullptr;
  size_t count = 0;
};

}  // namespace gte

gte::ApplicationService *GteApplication();
gte::ServiceList GteExtraServices();
// Test hook (the test Application only): a config action pytest set over SWD
// that Core doesn't apply itself (anything but 1, "fresh"). Runs once config
// storage is loaded, before the table is checked or any Service loads its
// config.
void GteTestBeforeConfig(uint16_t action);

namespace gte {
// The bench's silent word (issue #82): runs after each Service loads its
// config, before its Initialise().
void BenchConfigLoaded(BaseService *service);
}  // namespace gte
