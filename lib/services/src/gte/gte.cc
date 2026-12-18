#include "gte/gte.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>

#include <cinttypes>
#include <cstdio>
#include <cstring>

#include "generated/version.h"
#include "gte/board_helper.h"
#include "gte/buzzer.h"
#include "gte/config_storage.h"
#include "gte/core_errors.h"
#include "gte/core_service.h"
#include "gte/display_service.h"
#include "gte/fatal.h"
#include "gte/home_assistant_service.h"
#include "gte/i2c_bus.h"
#include "gte/logging_helper.h"
#include "gte/network_service.h"
#include "gte/oss_licences_service.h"
#include "gte/power_service.h"
#include "gte/scpi_service.h"
#include "gte/service_helper.h"
#include "gte/soft_keys.h"
#include "gte/storage_service.h"
#include "gte/thermal_service.h"
#include "gte/time_helper.h"
#include "gte/ui_service.h"
#include "gte/update.h"
#include "gte/usb_device_service.h"
#include "gte/usb_host_service.h"
#include "gte/watchdog.h"
#include "gte/web_service.h"

namespace gte {

static TimeHelper g_time;
static LoggingHelper g_log;
static ServiceHelper g_services;
static Watchdog g_watchdog;
static CoreService g_core;
static OssLicencesService g_oss_licences;
static I2CBus g_i2c("I2C4", GTE_PIN_I2C_INT_SDA, GTE_PIN_I2C_INT_SCL);
static I2CBus g_i2c_cn7("I2C1", GTE_PIN_I2C_CN7_SDA, GTE_PIN_I2C_CN7_SCL);
static I2CBus g_i2c_cn8("I2C2", GTE_PIN_I2C_CN8_SDA, GTE_PIN_I2C_CN8_SCL);
static BoardHelper g_boards;
static ConfigStorage g_storage;
static SoftKeys g_keys;
static UsbDeviceService g_usb_device;
static ScpiService g_scpi;
static ApplicationService *g_app = nullptr;

TimeHelper &time() { return g_time; }
LoggingHelper &log() { return g_log; }
ServiceHelper &services() { return g_services; }
Watchdog &watchdog() { return g_watchdog; }
ConfigStorage &storage() { return g_storage; }
SoftKeys &keys() { return g_keys; }
UsbDeviceService &usb_device() { return g_usb_device; }
ScpiService &scpi() { return g_scpi; }
BoardHelper &boards() { return g_boards; }
I2CBus &i2c_internal() { return g_i2c; }
I2CBus &i2c_cn7() { return g_i2c_cn7; }
I2CBus &i2c_cn8() { return g_i2c_cn8; }
ApplicationService *application() { return g_app; }

const char *InstrumentName() {
  return g_app ? g_app->instrument_name() : "GTE Core";
}

const char *InstrumentVersion() {
  return g_app ? g_app->instrument_version() : VERSION_STRING;
}

void UniqueIdString(char *buf, size_t size) {
  const uint8_t *uid = reinterpret_cast<const uint8_t *>(UID_BASE);
  static const char kHex[] = "0123456789ABCDEF";
  size_t n = 0;
  for (size_t i = 0; i < 12 && n + 2 < size; i++) {
    buf[n++] = kHex[uid[i] >> 4];
    buf[n++] = kHex[uid[i] & 0xF];
  }
  if (size) buf[n < size ? n : size - 1] = 0;
}

void HoldClockCorrections(bool on) {
  if (g_time.HoldCorrections(on))
    HelperLog("TimeHelper", LogLevel::kInfo, "Held clock correction applied");
}

TimeSource CurrentTimeSource() {
  const TimeSource source = g_time.InCharge();
  if (source == TimeSource::kNtp && !network().NtpCurrent())
    return TimeSource::kNone;
  return source;
}

void SetOperationCondition(uint16_t mask, bool on) {
  g_scpi.status().SetOperCondition(mask, on);
}

size_t AbortOperations(const char *source, const char *from) {
  PendingOperations::Info aborted[PendingOperations::kSlots];
  const size_t n = operations().Abort(aborted, PendingOperations::kSlots);
  for (size_t i = 0; i < n && i < PendingOperations::kSlots; i++) {
    char line[PendingOperations::kNameSize + 32];
    snprintf(line, sizeof(line), "%s aborted from %s", aborted[i].name, from);
    g_log.Log(source, LogLevel::kInfo, 0, line);
  }
  return n;
}

ApplicationService::OperationHandle ApplicationService::BeginOperation(
    const char *name, OperationTeardown teardown, OperationProgress progress,
    void *context) {
  const OperationHandle h =
      operations().Begin(this->name(), name, teardown, progress, context);
  if (!h.valid())
    g_scpi.PushError(scpi_errors::kExecutionError,
                     "Too many pending operations");
  return h;
}

void Restart(const char *source, const char *why) {
  g_log.Log(source, LogLevel::kInfo, 0, why);
  // Once only: a late task doesn't cut the restart short, but if the restart
  // itself hangs the watchdog still resets.
  Watchdog::Feed();
  storage_service().Shutdown();
  network().Shutdown();
  // With a timeout: without one, flush() never returns if another task logs
  // meanwhile, as it waits for the buffer to drain to exactly where it ended.
  Serial.flush(100);
  delay(20);
  NVIC_SystemReset();
  for (;;) {
  }
}

void FactoryReset(const char *source) {
  g_storage.Format();
  g_storage.ClearRecord();
  Restart(source, "Factory Reset done; restarting");
}

void PromptReinitialise(const char *source, const char *message) {
  // Boot code only (before the scheduler), so it may draw on the LCD.
  constexpr uint32_t kHoldMs = 3000;
  display().BootPrompt(message, 4, "Confirm", kHoldMs);
  uint32_t last = 0;
  bool first = true;
  for (;;) {
    if (first || millis() - last >= 2000) {
      first = false;
      last = millis();
      g_log.Log(source, LogLevel::kError, 0, message);
    }
    if (g_keys.IsDown(4) && g_keys.HeldFor(1u << 3, kHoldMs, [](uint32_t held) {
          display().BootHold(1u << 3, held, kHoldMs);
        })) {
      g_log.Log(source, LogLevel::kInfo, 0,
                "Soft Key 4 held for 3 s: re-initialising");
      display().BootEndPrompt();
      return;
    }
    display().BootHold(0, 0, kHoldMs);  // released early: no progress
    delay(20);
  }
}

static void CheckFactoryReset() {
  // Runs before any Service loads its config, so a board stuck on a migration
  // Fatal Error can always be recovered (issue #12).
  const uint8_t keys14 = (1u << 0) | (1u << 3);
  if ((g_keys.Mask() & keys14) != keys14) return;
  g_log.Log(
      "CORE", LogLevel::kInfo, 0,
      "Soft Keys 1+4 held at power-on: keep holding for 5 s to Factory Reset");
  display().BootFactoryReset(5000);
  if (!g_keys.HeldFor(keys14, 5000, [](uint32_t held) {
        display().BootHold((1u << 0) | (1u << 3), held, 5000);
      })) {
    g_log.Log("CORE", LogLevel::kInfo, 0,
              "Factory Reset cancelled (keys released)");
    display().BootEndPrompt();
    display().BootLine("Factory Reset cancelled");
    return;
  }
  display().BootLine("Factory Reset done; restarting");
  FactoryReset("CORE");
}

static void CheckTable() {
  switch (g_storage.GetTableState()) {
    case TableState::kOk:
      return;
    case TableState::kBlank:
      PromptReinitialise("ConfigStorage",
                         "Blank EEPROM detected. Initialise with defaults? "
                         "Hold Soft Key 4 for 3 s to confirm.");
      break;
    case TableState::kCorrupt:
      PromptReinitialise("ConfigStorage",
                         "Config allocation table corrupt (CRC failed). Hold "
                         "Soft Key 4 for 3 s "
                         "to re-initialise the whole table to defaults.");
      break;
  }
  g_storage.Format();
  g_log.Log("ConfigStorage", LogLevel::kInfo, 0,
            "Config table initialised; every Service starts at defaults");
}

static void ReportLastReset() {
  ResetRecord rec;
  if (!g_storage.ReadRecord(&rec)) return;
  char msg[192];  // the record's text after a long message
  if (rec.kind == RecordKind::kFatal) {
    snprintf(msg, sizeof(msg), "Last Fatal Error: %u %s (%s)", rec.code,
             rec.text, rec.source);
    g_log.Log("CORE", LogLevel::kInfo, 0, msg);
  } else if (rec.kind == RecordKind::kWatchdog &&
             strcmp(ResetReason(), "watchdog") == 0) {
    snprintf(msg, sizeof(msg), "Last reset: watchdog, Service %s", rec.source);
    g_log.Log("CORE", LogLevel::kInfo, 0, msg);
    if (rec.text[0]) {
      snprintf(msg, sizeof(msg), "Late at the reset (ms since check-in): %s",
               rec.text);
      g_log.Log("CORE", LogLevel::kInfo, 0, msg);
    }
    char supp[40];
    snprintf(supp, sizeof(supp), "Service %s", rec.source);
    g_log.RaiseWarning("CORE", errors::kRecoveredWatchdog, supp);
  } else if (rec.kind == RecordKind::kWatchdogRecovered) {
    snprintf(msg, sizeof(msg),
             "Before the last (%s) reset, tasks were late for the watchdog, "
             "then recovered (ms since check-in): %s",
             ResetReason(), rec.text);
    g_log.Log("CORE", LogLevel::kWarning, 0, msg);
  } else if (rec.kind == RecordKind::kWatchdog) {
    // A miss was still open when something else restarted the board (issue
    // #60): the watchdog didn't reset it, so it isn't reported as if it had.
    snprintf(msg, sizeof(msg),
             "Before the last (%s) reset, tasks were late for the watchdog "
             "(ms since check-in): %s",
             ResetReason(), rec.text[0] ? rec.text : rec.source);
    g_log.Log("CORE", LogLevel::kWarning, 0, msg);
  }
  g_storage.ClearRecord();
}

void HelperLog(const char *helper, LogLevel level, const char *message) {
  BaseService *core = g_services.Get(ServiceId::kCore);
  LogLevel threshold = core ? core->log_level() : LogLevel::kInfo;
  if (level >= threshold) g_log.Log(helper, level, 0, message);
}

static const char *PllSource() {
  switch (RCC->PLLCKSELR & RCC_PLLCKSELR_PLLSRC) {
    case RCC_PLLCKSELR_PLLSRC_HSE:
      return "HSE";
    case RCC_PLLCKSELR_PLLSRC_CSI:
      return "CSI";
    case RCC_PLLCKSELR_PLLSRC_HSI:
      return "HSI";
    default:
      return "NONE";
  }
}

static const char *SysclkSource() {
  switch (RCC->CFGR & RCC_CFGR_SWS) {
    case RCC_CFGR_SWS_PLL1:
      return "PLL1";
    case RCC_CFGR_SWS_HSE:
      return "HSE";
    case RCC_CFGR_SWS_CSI:
      return "CSI";
    default:
      return "HSI";
  }
}

static int VoltageScale() {
  // VOS0 = VOS1 in PWR_D3CR plus the overdrive bit SYSCFG_PWRCR.ODEN.
  uint32_t vos = (PWR->D3CR & PWR_D3CR_VOS) >>
                 PWR_D3CR_VOS_Pos;  // 3 = scale 1 ... 1 = scale 3
  if (vos == 3 && (SYSCFG->PWRCR & SYSCFG_PWRCR_ODEN)) return 0;
  return 4 - static_cast<int>(vos);
}

static const char *UsbSource() {
  switch ((RCC->D2CCIP2R & RCC_D2CCIP2R_USBSEL) >> RCC_D2CCIP2R_USBSEL_Pos) {
    case 1:
      return "PLL1Q";
    case 2:
      return "PLL3Q";
    case 3:
      return "HSI48";
    default:
      return "OFF";
  }
}

void Start() {
  Serial.begin(115200);
  Serial.printf("\r\nGTE boot env=%s version=%s built=%s\r\n", GTE_ENV_NAME,
                VERSION_STRING, BUILD_TIMESTAMP);
  PLL1_ClocksTypeDef pll1;
  HAL_RCCEx_GetPLL1ClockFreq(&pll1);
  Serial.printf("GTE clocks pllsrc=%s hserdy=%d sws=%s sysclk=%" PRIu32
                " vos=%d usbsel=%s "
                "usbclk=%" PRIu32 "\r\n",
                PllSource(), (RCC->CR & RCC_CR_HSERDY) ? 1 : 0, SysclkSource(),
                HAL_RCC_GetSysClockFreq(), VoltageScale(), UsbSource(),
                pll1.PLL1_Q_Frequency);
  Serial.printf("GTE reset reason=%s\r\n", ResetReason());

  g_log.Begin(&g_time);
  // From the first line: they're kept until a Volume can be written.
  storage_service().log_files().Begin(&storage_service());
  g_keys.Begin();
  // The Buzzer first: a Fatal Error from here on sounds (errorBeep's default).
  buzzer().Begin();
  SetFatalTone(UiService::FatalTone);
  display().Begin();  // first, so everything after can show on the LCD
  g_i2c.Begin();
  g_i2c_cn7.Begin();
  g_i2c_cn8.Begin();
  g_storage.Begin(&g_i2c);
  uint8_t mac[6];
  if (g_storage.ReadMac(mac)) {
    char m[40];
    snprintf(m, sizeof(m), "MAC %02X:%02X:%02X:%02X:%02X:%02X", mac[0], mac[1],
             mac[2], mac[3], mac[4], mac[5]);
    g_log.Log("CORE", LogLevel::kInfo, 0, m);
    network().SetMac(mac);
  } else {
    Fatal("ConfigStorage", errors::kI2cReadFailed, "MAC");
  }
  CheckFactoryReset();
  GteTestBeforeConfig();
  CheckTable();
  // Before the reset record is read: a Rollback leaves it for the old firmware.
  update().Boot();
  ReportLastReset();

  // Before registration: THERMAL's defaults come from the Boards.
  g_boards.Begin(&g_i2c);
  thermal().CollectSensors();

  g_services.RegisterService(&g_core);
  g_services.RegisterService(&display());
  g_services.RegisterService(&ui());
  g_services.RegisterService(&thermal());
  g_services.RegisterService(&power());
  g_services.RegisterService(&network());
  g_services.RegisterService(&storage_service());
  g_services.RegisterService(&usb_host());
  g_services.RegisterService(&web());
  g_services.RegisterService(&g_usb_device);
  g_services.RegisterService(&g_scpi);
  g_services.RegisterService(&home_assistant());
  g_services.RegisterService(&g_oss_licences);
  ServiceList extra = GteExtraServices();
  for (size_t i = 0; i < extra.count; i++)
    g_services.RegisterService(extra.items[i]);
  ApplicationService *app = GteApplication();
  g_oss_licences.SetApplication(app);
  g_app = app;
  if (app) {
    g_services.RegisterService(app);
    char msg[80];
    snprintf(msg, sizeof(msg), "Application: %s", app->name());
    HelperLog("ServiceHelper", LogLevel::kInfo, msg);
  } else {
    HelperLog("ServiceHelper", LogLevel::kInfo, "No Application");
  }

  if (app)
    g_boards.CheckAccepted(app->instrument_name(), app->AcceptedIoBoards(),
                           app->AcceptedInstrumentBoards());

  g_services.InitialiseAll([](BaseService *s) {
    char line[48];
    snprintf(line, sizeof(line), "Starting %s service...", s->DisplayName());
    display().BootLine(line);
  });
  if (app && g_boards.instrument_board().fitted) {
    if (!app->ValidateInstrumentBoard())
      Fatal("CORE", errors::kInstrumentBoardRejected, app->name());
    HelperLog("ServiceHelper", LogLevel::kInfo,
              "Instrument Board accepted by the Application");
  }
  g_scpi.RegisterServiceCommands();
  web().AddApplication(app);
  display().BootLine("Initialisation complete");
  ui().StartCarousel(app);  // no deliberate delay: straight to the first page
  g_keys.StartTask();
  g_services.Start();
}

}  // namespace gte

__attribute__((weak)) gte::ApplicationService *GteApplication() {
  return nullptr;
}
__attribute__((weak)) gte::ServiceList GteExtraServices() { return {}; }
__attribute__((weak)) void GteTestBeforeConfig() {}
__attribute__((weak)) void GteTestConfigLoaded(gte::BaseService *) {}

// The STM32duino FreeRTOS library defines these hooks non-weak; platformio.ini
// wraps them
// (-Wl,--wrap=...) so the kernel calls these instead.
extern "C" void __wrap_vApplicationStackOverflowHook(TaskHandle_t task,
                                                     char *name) {
  gte::BaseService *s = gte::services().ForTask(task);
  gte::Fatal("CORE", gte::errors::kStackOverflow, s ? s->name() : name);
}

extern "C" void __wrap_vApplicationMallocFailedHook(void) {
  gte::Fatal("CORE", gte::errors::kOutOfMemory);
}
