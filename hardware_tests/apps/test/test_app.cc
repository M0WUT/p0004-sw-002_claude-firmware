// Test Application for the hardware suite (never shipped). Two Services
// exercise the Service framework and config storage (issues #42 and #43). It
// is quiet: nothing happens on its own after startup. The tests drive it over
// SCPI (issues #44 and #56), where it is "GTE Test" version 1.0-test with a
// TEST command subtree. Its @scpi blocks are checked by test_scpi_docs.py and
// kept out of the published manual (hardware_tests/.scpi-ignore).
//
// What has to be chosen before SCPI exists is written by pytest over SWD, with
// the core held in reset (DTCM is unused by the linker and untouched by startup
// code): a boot scenario (kScenarioAddr) and a config action
// (kConfigActionAddr).
//
// TEST_CONFIG_VERSION (1 by default) selects the config structs, so the
// migration tests can build version 2 (with 1->2 steps) and version 3 (with
// only the 2->3 step for APPLICATION_TEST).
//
// For the LCD tests (issue #50) it has two Application pages and a "Counter"
// Status Value.
//
// The test operation (issue #72): TEST:OPERation:STARt begins a Pending
// Operation that runs in this Application's task for the time given, with its
// percentage as progress. Its teardown writes "Test operation torn down" on the
// debug UART, polled.
#include <Arduino.h>
#include <STM32FreeRTOS.h>

#include <cinttypes>
#include <cmath>
#include <cstring>

#include "generated/web_app_files.h"
#include "gte/application_service.h"
#include "gte/config_storage.h"
#include "gte/display_service.h"
#include "gte/fatal.h"
#include "gte/flash_bank.h"
#include "gte/gte.h"
#include "gte/i2c_bus.h"
#include "gte/logging_helper.h"
#include "gte/scpi.h"
#include "gte/scpi_service.h"
#include "gte/service_helper.h"
#include "gte/storage_service.h"
#include "gte/thermal_service.h"
#include "gte/time_helper.h"
#include "gte/ui_service.h"
#include "gte/usb_host_service.h"
#include "gte/watchdog.h"

using gte::ApplicationService;
using gte::BaseService;
using gte::ConfigList;
using gte::ConfigValue;
using gte::DisplayHint;
using gte::ErrorCode;
using gte::log;
using gte::ServiceId;
using gte::services;
using gte::StatusList;
using gte::TaskSettings;

GTE_ERROR_CODE(kTestWarning1, 1401, kWarning, "Test warning 1");
GTE_ERROR_CODE(kTestWarning2, 1402, kWarning, "Test warning 2");
GTE_ERROR_CODE(kTestWarning3, 1403, kWarning, "Test warning 3");
GTE_ERROR_CODE(kTestWarning4, 1404, kWarning, "Test warning 4");
GTE_ERROR_CODE(kTestWarning5, 1405, kWarning, "Test warning 5");
GTE_ERROR_CODE(kTestWarning6, 1406, kWarning, "Test warning 6");
GTE_ERROR_CODE(kTestWarning7, 1407, kWarning, "Test warning 7");
GTE_ERROR_CODE(kTestWarning8, 1408, kWarning, "Test warning 8");
GTE_ERROR_CODE(kTestWarning9, 1409, kWarning, "Test warning 9");
GTE_ERROR_CODE(kTestFatal, 1450, kFatal, "Test fatal error");
GTE_ERROR_CODE(kTestFatalBlockable, 1451, kFatal,
               "Test fatal error (restart can be blocked)");
static_assert(CodeBelongsTo(kTestWarning1.code, ServiceId::kApplicationTest),
              "codes are 1401-1499");

static const ErrorCode *const kWarnings[] = {
    &kTestWarning1, &kTestWarning2, &kTestWarning3,
    &kTestWarning4, &kTestWarning5, &kTestWarning6,
    &kTestWarning7, &kTestWarning8, &kTestWarning9};

// Boot scenarios: what must be decided before SCPI exists.
enum Scenario : uint16_t {
  kNormal = 0,
  kEepromFull = 8,
  kNoApp = 9,
  kScpiTableFull = 11,
  kScpiCollision = 12,
  kScpiShortForm = 13,        // two keywords with one short form (#68)
  kNoPages = 21,              // no Application pages (issue #50)
  kNoMedia = 23,              // no SD card and no USB stick (issue #47)
  kFansRequired = 24,         // the fan mapping says fans are required (#52)
  kMappedSensorMissing = 25,  // the fan mapping names a Sensor that isn't there
  kManyParams = 26,     // TEST_PARAMS: 32 Config Parameters, the limit (#75)
  kTooManyParams = 27,  // TEST_PARAMS: 33, a Fatal Error at boot
  kSlowStart = 22       // Initialise() takes 6 s: the startup screen stays up
};

// Fatal Error 1451's restart check (issue #50): refused while pytest holds
// "BLK1" in kRestartBlockAddr, as the Thermal Service will refuse while the
// board is above its warning temperature (#52). Polled: interrupts are masked.
static volatile uint32_t *const kRestartBlockAddr =
    reinterpret_cast<volatile uint32_t *>(0x2001FFEC);
static bool RestartAllowed(char *reason, size_t size) {
  if (*kRestartBlockAddr != 0x424C4B31) return true;
  snprintf(reason, size, "Test condition present");
  return false;
}

// What a TEST command leaves for a Service's own task to do, so it happens
// there rather than in the SCPI task.
enum class Pending : uint8_t {
  kNone,
  kFatal,           // in APPLICATION_TEST
  kFatalBlockable,  // in APPLICATION_TEST
  kHang,            // in TEST_AUX
  kStackOverflow    // in TEST_AUX
};
static volatile Pending g_app_pending = Pending::kNone;
static volatile Pending g_aux_pending = Pending::kNone;

static volatile int32_t g_counter = 0;
static volatile bool g_nan = false;
static volatile uint32_t g_storm[2] = {0, 0};
static volatile bool g_storm_running[2] = {false, false};
static volatile bool g_sticky = false;

static void StormTask(void *arg) {
  const uint32_t which = reinterpret_cast<uint32_t>(arg) & 1;
  const uint32_t ms = reinterpret_cast<uint32_t>(arg) >> 1;
  const uint32_t start = millis();
  while (millis() - start < ms) {
    g_storm[which] = g_storm[which] + 1;
    vTaskDelay(1);
  }
  g_storm_running[which] = false;
  vTaskDelete(nullptr);
}

// TEST:HOG (issue #60): keep the CPU at priority 2 without yielding, so the
// priority-1 tasks (OSS_LICENCES among them) miss their watchdog check-ins,
// while priority-2 tasks still share the CPU with it.
static void HogTask(void *arg) {
  const uint32_t ms = reinterpret_cast<uint32_t>(arg);
  const uint32_t start = millis();
  while (millis() - start < ms) {
  }
  vTaskDelete(nullptr);
}

// The test operation (issue #72).
enum class OpState : uint8_t { kIdle, kRunning, kOk, kAborted };
static volatile OpState g_op_state = OpState::kIdle;
static gte::PendingOperations::Handle g_op;
static volatile uint32_t g_op_start_ms = 0, g_op_length_ms = 1;
static volatile int g_op_aborted_percent = 0;  // where the teardown stopped it

static int OpPercent() {
  switch (g_op_state) {
    case OpState::kIdle:
      return 0;
    case OpState::kOk:
      return 100;
    case OpState::kAborted:
      return g_op_aborted_percent;
    default: {
      const uint64_t p = static_cast<uint64_t>(millis() - g_op_start_ms) * 100 /
                         g_op_length_ms;
      return p > 99 ? 99 : static_cast<int>(p);
    }
  }
}

static int OpProgress(void *) { return OpPercent(); }

// A real teardown's rules: polled, no RTOS calls. Interrupts are masked while
// it writes, so the UART's own interrupt doesn't send between its characters.
static void OpTeardown(void *) {
  const uint32_t primask = __get_PRIMASK();
  __disable_irq();
  for (const char *c = "\r\nTest operation torn down\r\n"; *c; c++) {
    while (!(USART2->ISR & USART_ISR_TXE_TXFNF)) {
    }
    USART2->TDR = static_cast<uint8_t>(*c);
  }
  while (!(USART2->ISR & USART_ISR_TC)) {
  }
  __set_PRIMASK(primask);
  g_op_aborted_percent = OpPercent();
  g_op_state = OpState::kAborted;
}

static void FatalInFlush() {
  gte::Fatal("APPLICATION_TEST", kTestFatal, "during a flush");
}

// The Application pages: a counter, and Soft Keys that count their presses.
// Page B also shows the Channel Colours.
class TestPage : public gte::ApplicationPage {
 public:
  TestPage(const char *title, const char *k2, const char *k3, const char *k4,
           bool swatches = false)
      : title_(title), keys_{k2, k3, k4}, swatches_(swatches) {}
  const char *Title() const override { return title_; }
  void Create(lv_obj_t *screen) override {
    lv_obj_t *t = lv_label_create(screen);
    lv_obj_set_style_text_color(t, gte::ColourOrange(), LV_PART_MAIN);
    lv_label_set_text(t, title_);
    lv_obj_set_pos(t, 6, 3);
    value_ = lv_label_create(screen);
    lv_obj_set_style_text_color(value_, lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_text_font(value_, &lv_font_montserrat_16, LV_PART_MAIN);
    lv_obj_set_pos(value_, 6, 40);
    // Magenta under the whole Icon Window, which must cover it (issue #71).
    lv_obj_t *corner = lv_obj_create(screen);
    lv_obj_remove_style_all(corner);
    lv_obj_set_size(corner, gte::kIconWindowW, gte::kIconWindowH);
    lv_obj_set_pos(corner, gte::kIconWindowX, gte::kIconWindowY);
    lv_obj_set_style_bg_color(corner, lv_color_hex(0xFF00FF), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(corner, LV_OPA_COVER, LV_PART_MAIN);
    // A swatch of each Channel Colour, Channel -1 to 9, 24 x 24 px from
    // (6, 90), 28 px apart (test_display.py::test_channel_colours).
    if (swatches_) {
      for (int channel = -1; channel <= 9; channel++) {
        lv_obj_t *swatch = lv_obj_create(screen);
        lv_obj_remove_style_all(swatch);
        lv_obj_set_size(swatch, 24, 24);
        lv_obj_set_pos(swatch, 6 + 28 * (channel + 1), 90);
        lv_obj_set_style_bg_color(swatch, gte::ChannelColour(channel),
                                  LV_PART_MAIN);
        lv_obj_set_style_bg_opa(swatch, LV_OPA_COVER, LV_PART_MAIN);
      }
    }
    Refresh();
  }
  void Refresh() override {
    if (shown_ == g_counter && value_text_set_) return;
    shown_ = g_counter;
    value_text_set_ = true;
    lv_label_set_text_fmt(value_, "Counter %" PRId32, shown_);
  }
  const char *KeyLabel(int key) const override { return keys_[key - 2]; }
  void OnKey(int key) override {
    presses_[key - 2] = presses_[key - 2] + 1;
    if (keys_[key - 2] && !strcmp(keys_[key - 2], "Count+"))
      g_counter = g_counter + 1;
  }
  uint32_t presses(int key) const { return presses_[key - 2]; }

 private:
  const char *title_;
  const char *keys_[3];
  bool swatches_;
  volatile uint32_t presses_[3] = {};
  lv_obj_t *value_ = nullptr;
  int32_t shown_ = 0;
  bool value_text_set_ = false;
};

static TestPage g_page_a("Test page A", "Log", "Count+", nullptr);
static TestPage g_page_b("Test page B", "Hello", nullptr, "Mark",
                         /*swatches=*/true);

#ifndef TEST_CONFIG_VERSION
#define TEST_CONFIG_VERSION 1
#endif

static volatile uint32_t *const kScenarioAddr =
    reinterpret_cast<volatile uint32_t *>(0x2001FFF0);
static uint16_t g_scenario = kNormal;

// Config actions, set by pytest over SWD and applied before config loads:
// 1 = fresh (empty table, no last-reset record), 2 = blank, 3 = corrupt the
// allocation table, 4 = corrupt TEST_AUX's block.
static volatile uint32_t *const kConfigActionAddr =
    reinterpret_cast<volatile uint32_t *>(0x2001FFF8);
extern "C" uint8_t gte_config_image[];

void GteTestBeforeConfig() {
  uint32_t v = *kConfigActionAddr;
  *kConfigActionAddr = 0;
  if ((v >> 16) != 0x4346) return;
  gte::ConfigStorage &s = gte::storage();
  const uint16_t action = v & 0xFFFF;
  switch (action) {
    case 1: {
      s.Format();
      s.ClearRecord();
      uint8_t none[gte::ConfigStorage::kUpdateRecordSize];
      memset(none, 0xFF, sizeof(none));
      s.WriteUpdateRecord(none);  // no Update or Rollback (issue #94)
      break;
    }
    case 2: {
      const uint8_t blank[3] = {0xFF, 0xFF, 0xFF};
      s.Poke(0, blank, sizeof(blank));
      break;
    }
    case 3: {
      const uint8_t b = gte_config_image[4] ^ 0x01;
      s.Poke(4, &b, 1);
      break;
    }
    case 4: {
      const uint16_t base =
          s.BlockAddress(static_cast<uint8_t>(ServiceId::kTestAux));
      if (base != 0xFFFF) {
        const uint8_t b = gte_config_image[base + 5] ^ 0xFF;
        s.Poke(base + 5, &b, 1);
      }
      break;
    }
    default:
      break;
  }
  log().Log("TEST", gte::LogLevel::kInfo, 0,
            action == 1 ? "Config action: fresh" : "Config action: damage");
}

// A hang in Initialise(), before the usual watchdog starts (issue #94): while
// pytest has "HANG" here, the test Application hangs once there, but only when
// it runs from the swapped bank, which is where an Update's new image runs.
static volatile uint32_t *const kHangAddr =
    reinterpret_cast<volatile uint32_t *>(0x2001FFE4);
constexpr uint32_t kHang = 0x474E4148;  // "HANG"

// Silent test runs (issue #82): while pytest has "QUIE" here, every Buzzer
// parameter that isn't OFF is switched OFF (and saved) as soon as the UI
// Service has loaded its config, before anything can sound. The word outlives
// a reset, so a restart during a test stays silent too.
static volatile uint32_t *const kSilentAddr =
    reinterpret_cast<volatile uint32_t *>(0x2001FFE8);
constexpr uint32_t kSilent = 0x45495551;  // "QUIE"

void GteTestConfigLoaded(gte::BaseService *service) {
  if (*kSilentAddr != kSilent || service != &gte::ui()) return;
  for (const char *id :
       {"startupBeep", "keyBeep", "warningBeep", "errorBeep", "remoteBeep"}) {
    char now[8] = "";
    service->CurrentText(id, now, sizeof(now));
    if (strcmp(now, "OFF") != 0) service->SetConfig(id, "OFF");  // saved once
  }
}

static uint16_t PeekScenario() {
  uint32_t v = *kScenarioAddr;
  return (v >> 16) == 0x6765 ? static_cast<uint16_t>(v & 0xFFFF) : kNormal;
}

static uint16_t TakeScenario() {
  uint32_t v = *kScenarioAddr;
  const uint16_t s =
      (v >> 16) == 0x6765 ? static_cast<uint16_t>(v & 0xFFFF) : kNormal;
  // One-shot: a later reset (e.g. by the watchdog) runs kNormal.
  *kScenarioAddr = 0;
  return s;
}

// TEST_AUX config: version 2 adds a 40-byte tag, so its block grows and every
// block after it has to shift.
struct AuxConfigV1 {
  int32_t rate = 5;
};
struct AuxConfigV2 {
  int32_t rate = 5;
  char tag[40] = "AUX";
};
#if TEST_CONFIG_VERSION >= 2
using AuxConfig = AuxConfigV2;
constexpr uint8_t kAuxVersion = 2;
#else
using AuxConfig = AuxConfigV1;
constexpr uint8_t kAuxVersion = 1;
#endif

class TestAux : public BaseService {
 public:
  TestAux() : BaseService(ServiceId::kTestAux, TaskSettings{250, 1024, 2}) {}
  const char *DisplayName() const override { return "Test Aux"; }

 protected:
  void Initialise() override { LogInfo("Aux initialise"); }

  gte::ConfigBlock GetConfigBlock() override {
    return {&c_, sizeof(c_), kAuxVersion};
  }

  void DeclareConfig(ConfigList *l) override {
    l->Integer("rate", "Rate", &c_.rate, 1, 100, 1);
#if TEST_CONFIG_VERSION >= 2
    l->Text("tag", "Tag", c_.tag, sizeof(c_.tag));
#endif
  }

  int MigrateConfig(uint8_t from_version, const uint8_t *in, size_t in_size,
                    uint8_t *out, size_t out_capacity) override {
    if (from_version != 1 || in_size != sizeof(AuxConfigV1) ||
        out_capacity < sizeof(AuxConfigV2))
      return -1;
    AuxConfigV1 v1;
    memcpy(&v1, in, sizeof(v1));
    AuxConfigV2 v2;
    v2.rate = v1.rate;
    snprintf(v2.tag, sizeof(v2.tag), "MIGRATED");
    memcpy(out, &v2, sizeof(v2));
    return sizeof(v2);
  }

  void Tick() override {
    n_++;
    LogDebugf("aux debug %" PRIu32, n_);
    LogInfof("aux tick %" PRIu32, n_);
    switch (g_aux_pending) {
      case Pending::kHang:
        LogInfo("Hanging on purpose");
        for (;;) vTaskDelay(pdMS_TO_TICKS(1000));
      case Pending::kStackOverflow:
        LogInfo("Overflowing the stack on purpose");
        Recurse(0);
        break;
      default:
        break;
    }
  }

 private:
  static uint32_t Recurse(uint32_t depth) {
    volatile uint8_t pad[256];
    for (auto &b : pad) b = static_cast<uint8_t>(depth);
    vTaskDelay(1);  // context switch: lets FreeRTOS check the stack
    return Recurse(depth + 1) + pad[depth % sizeof(pad)];
  }
  AuxConfig c_;
  uint32_t n_ = 0;
};

// Big enough not to fit in the config area: registered only for kEepromFull.
class TestBig : public BaseService {
 public:
  TestBig() : BaseService(ServiceId::kTestBig, TaskSettings{1000, 512, 2}) {}
  const char *DisplayName() const override { return "Test Big"; }

 protected:
  void Initialise() override {}
  gte::ConfigBlock GetConfigBlock() override {
    return {blob_, sizeof(blob_), 1};
  }

 private:
  uint8_t blob_[30000] = {};
};

// Config Parameters up to the limit (issue #75): logLevel and "p1".."p31", or
// one more. Registered only for kManyParams (no test uses it: it is for
// measuring stacks by hand with DIAG:MEM:STAC?) and kTooManyParams.
class TestParams : public BaseService {
 public:
  static constexpr size_t kMost = 32;  // the limit, with logLevel
  TestParams() : BaseService(ServiceId::kTestParams) {}
  const char *DisplayName() const override { return "Test Params"; }
  void set_too_many(bool on) { too_many_ = on; }

 protected:
  void Initialise() override {}
  gte::ConfigBlock GetConfigBlock() override {
    return {values_, sizeof(values_), 1};
  }
  void DeclareConfig(ConfigList *l) override {
    static const char *const kIds[kMost] = {
        "p1",  "p2",  "p3",  "p4",  "p5",  "p6",  "p7",  "p8",
        "p9",  "p10", "p11", "p12", "p13", "p14", "p15", "p16",
        "p17", "p18", "p19", "p20", "p21", "p22", "p23", "p24",
        "p25", "p26", "p27", "p28", "p29", "p30", "p31", "p32"};
    const size_t n = too_many_ ? kMost : kMost - 1;
    for (size_t i = 0; i < n; i++)
      l->Integer(kIds[i], kIds[i], &values_[i], 0, 1000, 1);
  }

 private:
  int32_t values_[kMost] = {};
  bool too_many_ = false;
};

// APPLICATION_TEST config. Version 2 adds an offset (1->2 sets it to twice the
// count); version 3 adds an extra field but has no 1->2 step, so version 1
// data is a missing-migration Fatal Error.
struct AppConfigV1 {
  int32_t count = 10;
  float gain = 1.5f;
  bool enabled = true;
  char name[17] = "GTE";
  uint8_t mode = 1;
  char password[17] = "hunter2";
  int32_t channels = 4;
  uint8_t address[4] = {192, 168, 1, 10};
  lv_color_t colour = gte::ChannelColour(2);
};
struct AppConfigV2 : AppConfigV1 {
  int32_t offset = 7;
};
struct AppConfigV3 : AppConfigV2 {
  int32_t extra = 3;
};
#if TEST_CONFIG_VERSION >= 3
using AppConfig = AppConfigV3;
#elif TEST_CONFIG_VERSION == 2
using AppConfig = AppConfigV2;
#else
using AppConfig = AppConfigV1;
#endif

class TestApp : public ApplicationService {
 public:
  TestApp()
      : ApplicationService(ServiceId::kApplicationTest,
                           TaskSettings{100, 2048, 2}) {}

  const char *DisplayName() const override { return "Test Application"; }

  bool ValidateInstrumentBoard() override {
    LogInfo("validate_instrument_board called");
    return true;
  }

  void DeclarePages(gte::PageList *pages) override {
    if (g_scenario == kNoPages) return;
    pages->Add(&g_page_a);
    pages->Add(&g_page_b);
  }

  const char *instrument_name() const override { return GTE_INSTRUMENT; }
  const char *instrument_version() const override { return "1.0-test"; }

  void RegisterScpiCommands(gte::ScpiRegistry *r) override;
  // TEST:PASSword? and TEST:NAME:RAW (issue #51): the secret as stored, and a
  // name stored as is, as one saved before the editable character list was
  // enforced would be.
  static void PasswordQuery(gte::ScpiCall *c);
  static void NameRaw(gte::ScpiCall *c);

  gte::WebFileList WebFiles() override { return gte::AppWebFiles(); }
  void RegisterWebEndpoints(gte::WebRegistry *r) override;

 protected:
  void OnRemoteReset() override { LogInfo("Reset hook called (*RST)"); }
  void OnApplicationLoggingVolumeLost(const char *volume,
                                      bool running) override;
  void Initialise() override {
    *kRestartBlockAddr = 0;  // DTCM survives a reset
    gte::SetRestartCheck(kTestFatalBlockable.code, RestartAllowed);
    g_scenario = TakeScenario();
    LogInfof("Test scenario %u", g_scenario);
    if (*kHangAddr == kHang && gte::flash_bank::Swapped()) {
      *kHangAddr = 0;
      LogInfo("Hanging in Initialise on purpose");
      for (;;) {
      }
    }
    if (g_scenario == kNoMedia) {
      gte::storage_service().sd_card().SetSlotEmpty(true);
      gte::usb_host().SetVbus(false);
    }
    if (g_scenario == kSlowStart) delay(6000);  // hold the startup screen
  }

  void DeclareConfig(ConfigList *l) override {
    static const char *const modes[] = {"OFF", "SLOW", "FAST"};
    l->Integer("count", "Count", &c_.count, 0, 100, 5);
    l->Number("gain", "Gain", &c_.gain, 0.0f, 10.0f, 0.5f, 1, "dB");
    l->Boolean("enabled", "Enabled", &c_.enabled);
    l->Text("name", "Name", c_.name, sizeof(c_.name));
    l->Enumeration("mode", "Mode", &c_.mode, modes, 3);
    Secret(l->Text("password", "Password", c_.password, sizeof(c_.password)));
    ResetMode(l->Integer("channels", "Channels", &c_.channels, 1, 8, 1));
    l->Ip("address", "Address", c_.address);
    l->Colour("colour", "Colour", &c_.colour);
#if TEST_CONFIG_VERSION >= 2
    l->Integer("offset", "Offset", &c_.offset, 0, 1000, 1);
#endif
#if TEST_CONFIG_VERSION >= 3
    l->Integer("extra", "Extra", &c_.extra, 0, 1000, 1);
#endif
  }

  gte::ConfigBlock GetConfigBlock() override {
    return {&c_, sizeof(c_), TEST_CONFIG_VERSION};
  }

  int MigrateConfig(uint8_t from_version, const uint8_t *in, size_t in_size,
                    uint8_t *out, size_t out_capacity) override {
#if TEST_CONFIG_VERSION == 2
    if (from_version == 1 && in_size == sizeof(AppConfigV1) &&
        out_capacity >= sizeof(AppConfigV2)) {
      AppConfigV2 v2;
      memcpy(static_cast<AppConfigV1 *>(&v2), in, sizeof(AppConfigV1));
      v2.offset = v2.count * 2;
      memcpy(out, &v2, sizeof(v2));
      return sizeof(v2);
    }
#elif TEST_CONFIG_VERSION >= 3
    if (from_version == 2 && in_size == sizeof(AppConfigV2) &&
        out_capacity >= sizeof(AppConfigV3)) {
      AppConfigV3 v3;
      memcpy(static_cast<AppConfigV2 *>(&v3), in, sizeof(AppConfigV2));
      memcpy(out, &v3, sizeof(v3));
      return sizeof(v3);
    }
#endif
    (void)from_version;
    (void)in;
    (void)in_size;
    (void)out;
    (void)out_capacity;
    return -1;  // no such step
  }

  bool ValidateConfigField(const char *id, const ConfigValue &v, char *reason,
                           size_t size) override {
    if (!strcmp(id, "gain") && v.number > 8.0f && c_.enabled) {
      snprintf(reason, size, "Gain above 8 dB needs Enabled OFF");
      return false;
    }
    return true;
  }

  void OnConfigChanged(const char *id) override {
    LogInfof("Side effect for %s", id);
  }

  void GetStatus(StatusList *s) override {
    s->Integer("dataUsed", "Data used", 1288490188LL, "B", DisplayHint::kBytes);
    s->Number("temperature", "Temperature", g_nan ? NAN : 23.5f, 1, "°C");
    s->Boolean("ready", "Ready", true);
    s->Text("label", "Label", "TEST");
    s->Integer("counter", "Counter", g_counter);
    s->Integer("stormA", "Storm A", g_storm[0]);
    s->Integer("stormB", "Storm B", g_storm[1]);
  }

  void Acknowledge(StatusList *list) override {
    list->StaticText("testLibrary", "GTE test library 1.0",
                     "MIT (https://spdx.org/licenses/MIT.html)");
  }

  void Tick() override {
    if (n_ == 0) ApplyFanMapping();
    n_++;
    if (g_sticky && !Active(kTestWarning4.code)) Warn(kTestWarning4, "sticky");
    LogInfof("tick %" PRIu32, n_);
    RunOperation();
    switch (g_app_pending) {
      case Pending::kFatal:
        FatalError(kTestFatal, "boom");
      case Pending::kFatalBlockable:
        FatalError(kTestFatalBlockable, "blockable");
      default:
        break;
    }
  }

 private:
  static bool Active(uint16_t code) {
    gte::Warning w[gte::kMaxWarnings];
    size_t n = log().Warnings(w, gte::kMaxWarnings);
    for (size_t i = 0; i < n; i++)
      if (w[i].code == code) return true;
    return false;
  }

  // As an Instrument would, in its first Tick() (issue #11): fan 1 follows the
  // LCD Board's TMP102, and the fans are optional.
  static void ApplyFanMapping() {
    const gte::FanMapping normal[] = {{0, "lcdTemperature"}};
    const gte::FanMapping missing[] = {{0, "noSuchSensor"}};
    gte::thermal().ApplyFanMapping(
        g_scenario == kMappedSensorMissing ? missing : normal, 1,
        g_scenario == kFansRequired);
  }

  // The test operation's work: done once its time is up, unless torn down.
  void RunOperation() {
    if (g_op_state != OpState::kRunning) return;
    if (millis() - g_op_start_ms < g_op_length_ms) return;
    vTaskSuspendAll();  // no teardown between the check and the end
    if (g_op_state == OpState::kRunning) {
      EndOperation(g_op);
      g_op_state = OpState::kOk;
    }
    xTaskResumeAll();
    LogInfo("Test operation done");
  }

  AppConfig c_;
  uint32_t n_ = 0;
};

// ---------------------------------------------------------- SCPI (TEST)

namespace {

int32_t g_value_a = 0, g_value_b = 0;  // two contexts for one handler
constexpr int kChannels = 4;
int32_t g_channel_value[kChannels] = {};

void ValueSet(gte::ScpiCall *c) {
  int32_t v;
  if (c->ExpectParams(1) && c->IntegerParam(0, -1000000, 1000000, &v))
    *static_cast<int32_t *>(c->context()) = v;
}

void ValueQuery(gte::ScpiCall *c) {
  if (c->ExpectParams(0))
    c->out()->print(*static_cast<int32_t *>(c->context()));
}

int32_t *Channel(gte::ScpiCall *c) {
  const int n = c->Suffix(1);
  if (n < 1 || n > kChannels) {
    c->Error(gte::scpi_errors::kHeaderSuffixOutOfRange, "Channels 1-4");
    return nullptr;
  }
  return &g_channel_value[n - 1];
}

void ChannelSet(gte::ScpiCall *c) {
  int32_t v;
  int32_t *slot = Channel(c);
  if (slot && c->ExpectParams(1) && c->IntegerParam(0, -1000000, 1000000, &v))
    *slot = v;
}

void ChannelQuery(gte::ScpiCall *c) {
  int32_t *slot = Channel(c);
  if (slot && c->ExpectParams(0)) c->out()->print(*slot);
}

void OperationBit(gte::ScpiCall *c) {
  int32_t on;
  if (c->ExpectParams(1) && c->IntegerParam(0, 0, 1, &on))
    gte::SetOperationCondition(1 << 9, on != 0);
}

void OperationStart(gte::ScpiCall *c) {
  int32_t seconds;
  if (!c->ExpectParams(1) || !c->IntegerParam(0, 1, 3600, &seconds)) return;
  if (g_op_state == OpState::kRunning) {
    c->Error(gte::scpi_errors::kSettingsConflict, "Already running");
    return;
  }
  g_op_length_ms = static_cast<uint32_t>(seconds) * 1000;
  g_op_start_ms = millis();
  // Running before it begins: a teardown from then on leaves it ABORTED.
  const OpState was = g_op_state;
  g_op_state = OpState::kRunning;
  // (The task can't end it meanwhile: its time has only just started.)
  g_op = gte::application()->BeginOperation("Test operation", OpTeardown,
                                            OpProgress);
  if (!g_op.valid()) g_op_state = was;  // -200 added
}

void OperationQuery(gte::ScpiCall *c) {
  if (!c->ExpectParams(0)) return;
  static const char *const names[] = {"IDLE", "RUNNING", "OK", "ABORTED"};
  const int percent = OpPercent();  // before the state: it may end meanwhile
  c->out()->print(names[static_cast<int>(g_op_state)]);
  c->out()->print(",");
  c->out()->print(percent);
}

void OperationNullTeardown(gte::ScpiCall *c) {
  if (c->ExpectParams(0))
    gte::application()->BeginOperation("No teardown", nullptr);
}

// A command that takes `ms` to run (issue #68: Local lets it finish), checking
// in with the watchdog for the SCPI task it runs in (ScpiCall::KeepAlive).
void WaitSet(gte::ScpiCall *c) {
  int32_t ms;
  if (!c->ExpectParams(1) || !c->IntegerParam(0, 0, 60000, &ms)) return;
  const uint32_t start = millis();
  while (millis() - start < static_cast<uint32_t>(ms)) {
    c->KeepAlive();
    vTaskDelay(10);
  }
}

void HoldSet(gte::ScpiCall *c) {
  int32_t on;
  if (c->ExpectParams(1) && c->IntegerParam(0, 0, 1, &on))
    gte::HoldClockCorrections(on != 0);
}

// TEST:GNSS (issue #88): a stand-in GNSS Receiver, setting the time as a GNSS
// Application does.
void GnssSet(gte::ScpiCall *c) {
  int32_t s, ms;
  if (!c->ExpectParams(2) || !c->IntegerParam(0, 0, INT32_MAX, &s) ||
      !c->IntegerParam(1, 0, 999, &ms))
    return;
  gte::time().SetTime(static_cast<uint64_t>(s) * 1000 + ms,
                      gte::TimeSource::kGnss);
}

void GnssLost(gte::ScpiCall *c) {
  if (c->ExpectParams(0)) gte::time().SourceLost(gte::TimeSource::kGnss);
}

// The test Warning numbered by parameter 0 (1-9), or nullptr (error added).
const ErrorCode *TestWarning(gte::ScpiCall *c) {
  int32_t n;
  return c->IntegerParam(0, 1, 9, &n) ? kWarnings[n - 1] : nullptr;
}

constexpr char kSource[] = "APPLICATION_TEST";

void WarningRaise(gte::ScpiCall *c) {
  const char *text;
  if (!c->ExpectParams(2)) return;
  const ErrorCode *w = TestWarning(c);
  if (w && c->StringParam(1, &text)) log().RaiseWarning(kSource, *w, text);
}

void WarningClear(gte::ScpiCall *c) {
  if (!c->ExpectParams(1)) return;
  const ErrorCode *w = TestWarning(c);
  if (w) log().ClearWarning(w->code);
}

void WarningSticky(gte::ScpiCall *c) {
  int32_t on;
  if (!c->ExpectParams(1) || !c->IntegerParam(0, 0, 1, &on)) return;
  g_sticky = on != 0;
  if (on)
    log().RaiseWarning(kSource, kTestWarning4, "sticky");
  else
    log().ClearWarning(kTestWarning4.code);
}

void CountSet(gte::ScpiCall *c) {
  int32_t v;
  if (c->ExpectParams(1) && c->IntegerParam(0, 0, 1000000, &v)) g_counter = v;
}

void NanSet(gte::ScpiCall *c) {
  int32_t on;
  if (c->ExpectParams(1) && c->IntegerParam(0, 0, 1, &on)) g_nan = on != 0;
}

bool StormRunning() { return g_storm_running[0] || g_storm_running[1]; }

void StressStart(gte::ScpiCall *c) {
  int32_t ms;
  if (!c->ExpectParams(1) || !c->IntegerParam(0, 1, 600000, &ms)) return;
  if (StormRunning()) {
    c->Error(gte::scpi_errors::kSettingsConflict, "Already running");
    return;
  }
  for (uint32_t i = 0; i < 2; i++) {
    g_storm[i] = 0;
    g_storm_running[i] = true;
    xTaskCreate(StormTask, "storm", 512,
                reinterpret_cast<void *>((ms << 1) | i), 2, nullptr);
  }
}

void Hog(gte::ScpiCall *c) {
  int32_t ms;
  if (!c->ExpectParams(1) || !c->IntegerParam(0, 1, 10000, &ms)) return;
  xTaskCreate(HogTask, "hog", 256, reinterpret_cast<void *>(ms), 2, nullptr);
}

void StressQuery(gte::ScpiCall *c) {
  if (c->ExpectParams(0)) c->out()->print(StormRunning() ? "1" : "0");
}

// The context holds which Service's task to act in, and what it does there.
struct PendingAction {
  volatile Pending *slot;
  Pending action;
};
PendingAction g_fatal = {&g_app_pending, Pending::kFatal};
PendingAction g_fatal_blockable = {&g_app_pending, Pending::kFatalBlockable};
PendingAction g_hang = {&g_aux_pending, Pending::kHang};
PendingAction g_stack = {&g_aux_pending, Pending::kStackOverflow};

void SetPending(gte::ScpiCall *c) {
  if (!c->ExpectParams(0)) return;
  auto *p = static_cast<PendingAction *>(c->context());
  *p->slot = p->action;
}

void FatalFlush(gte::ScpiCall *c) {
  if (c->ExpectParams(0)) gte::display().ArmFatalInFlush(FatalInFlush);
}

void KeysQuery(gte::ScpiCall *c) {
  if (!c->ExpectParams(0)) return;
  bool first = true;
  for (const TestPage *page : {&g_page_a, &g_page_b}) {
    for (int key = 2; key <= 4; key++) {
      if (!first) c->out()->print(",");
      first = false;
      c->out()->print(page->presses(key));
    }
  }
}

void UptimeQuery(gte::ScpiCall *c) {
  if (c->ExpectParams(0)) c->out()->print(millis());
}

void Nothing(gte::ScpiCall *c) { (void)c; }

// TEST:BUS: the I2C driver, on a device named by <bus>,<address>,<register
// address bytes>,<register>.
gte::I2CBus *Bus(gte::ScpiCall *c) {
  int32_t n;
  if (!c->IntegerParam(0, 1, 4, &n)) return nullptr;
  switch (n) {
    case 1:
      return &gte::i2c_cn7();
    case 2:
      return &gte::i2c_cn8();
    case 4:
      return &gte::i2c_internal();
    default:
      c->Error(gte::scpi_errors::kDataOutOfRange, "Buses 1, 2 and 4");
      return nullptr;
  }
}

struct BusTarget {
  gte::I2CBus *bus = nullptr;
  int32_t address = 0, reg_bytes = 0, reg = 0;
  gte::I2CDevice device() const {
    return gte::I2CDevice(bus, static_cast<uint8_t>(address),
                          static_cast<uint8_t>(reg_bytes));
  }
};

bool Target(gte::ScpiCall *c, size_t params, BusTarget *t) {
  return c->ExpectParams(params) && (t->bus = Bus(c)) != nullptr &&
         c->IntegerParam(1, 0, 127, &t->address) &&
         c->IntegerParam(2, 1, 2, &t->reg_bytes) &&
         c->IntegerParam(3, 0, 0xFFFF, &t->reg);
}

void BusProbe(gte::ScpiCall *c) {
  int32_t address;
  if (!c->ExpectParams(2)) return;
  gte::I2CBus *bus = Bus(c);
  if (bus && c->IntegerParam(1, 0, 127, &address))
    c->out()->print(bus->Probe(static_cast<uint8_t>(address)) ? "1" : "0");
}

void BusData(gte::ScpiCall *c) {
  BusTarget t;
  int32_t len;
  uint8_t data[32];
  if (!Target(c, 5, &t) || !c->IntegerParam(4, 1, sizeof(data), &len)) return;
  const int got = t.device().ReadBytes(static_cast<uint16_t>(t.reg), data,
                                       static_cast<size_t>(len));
  if (got < 0) {
    c->out()->print(got);
    return;
  }
  for (int i = 0; i < got; i++) {
    char hex[3];
    snprintf(hex, sizeof(hex), "%02X", data[i]);
    c->out()->print(hex);
  }
}

void BusByteQuery(gte::ScpiCall *c) {
  BusTarget t;
  if (Target(c, 4, &t))
    c->out()->print(t.device().Read8(static_cast<uint16_t>(t.reg)));
}

void BusByteSet(gte::ScpiCall *c) {
  BusTarget t;
  int32_t v;
  if (Target(c, 5, &t) && c->IntegerParam(4, 0, 0xFF, &v))
    t.device().Write8(static_cast<uint16_t>(t.reg), static_cast<uint8_t>(v));
}

bool OrderParam(gte::ScpiCall *c, size_t i, gte::ByteOrder *order) {
  int32_t v;
  if (!c->IntegerParam(i, 0, 1, &v)) return false;
  *order = v ? gte::ByteOrder::kLsbFirst : gte::ByteOrder::kMsbFirst;
  return true;
}

void BusWordQuery(gte::ScpiCall *c) {
  BusTarget t;
  gte::ByteOrder order;
  if (Target(c, 5, &t) && OrderParam(c, 4, &order))
    c->out()->print(t.device().Read16(static_cast<uint16_t>(t.reg), order));
}

void BusWordSet(gte::ScpiCall *c) {
  BusTarget t;
  gte::ByteOrder order;
  int32_t v;
  if (Target(c, 6, &t) && OrderParam(c, 4, &order) &&
      c->IntegerParam(5, 0, 0xFFFF, &v))
    t.device().Write16(static_cast<uint16_t>(t.reg), static_cast<uint16_t>(v),
                       order);
}

// Reads the TMP102's limits (power-on values 0x4B00, 0x5000) all the time.
volatile bool g_bus_stress = false;
volatile uint32_t g_bus_reads = 0, g_bus_wrong = 0;

void BusStressTask(void *arg) {
  const uint32_t ms = reinterpret_cast<uint32_t>(arg), start = millis();
  gte::I2CDevice tmp102(&gte::i2c_internal(), 0x48);
  while (millis() - start < ms) {
    for (uint8_t reg = 2; reg <= 3; reg++) {
      uint8_t d[2] = {};
      const bool ok = tmp102.ReadBytes(reg, d, 2) == 2 &&
                      d[0] == (reg == 2 ? 0x4B : 0x50) && d[1] == 0;
      g_bus_reads = g_bus_reads + 1;
      if (!ok) g_bus_wrong = g_bus_wrong + 1;
    }
    vTaskDelay(1);
  }
  g_bus_stress = false;
  vTaskDelete(nullptr);
}

void BusStressStart(gte::ScpiCall *c) {
  int32_t ms;
  if (!c->ExpectParams(1) || !c->IntegerParam(0, 1, 600000, &ms)) return;
  if (g_bus_stress) {
    c->Error(gte::scpi_errors::kSettingsConflict, "Already running");
    return;
  }
  g_bus_reads = g_bus_wrong = 0;
  g_bus_stress = true;
  xTaskCreate(BusStressTask, "bus", 512, reinterpret_cast<void *>(ms), 2,
              nullptr);
}

void BusStressQuery(gte::ScpiCall *c) {
  if (!c->ExpectParams(0)) return;
  c->out()->print(g_bus_stress ? "1," : "0,");
  c->out()->print(g_bus_reads);
  c->out()->print(",");
  c->out()->print(g_bus_wrong);
}

// ------------------------------------------------ Application Logging (#48)

const gte::DataColumn kFourColumns[] = {
    {"Index", "", gte::DataType::kInteger},
    {"Voltage", "V", gte::DataType::kNumber, 3},
    {"Locked", "", gte::DataType::kBoolean},
    {"Note", "", gte::DataType::kText}};
const gte::DataColumn kEightColumns[] = {{"Index", "", gte::DataType::kInteger},
                                         {"A", "V", gte::DataType::kNumber, 6},
                                         {"B", "V", gte::DataType::kNumber, 6},
                                         {"C", "V", gte::DataType::kNumber, 6},
                                         {"D", "mA", gte::DataType::kNumber, 6},
                                         {"E", "mA", gte::DataType::kNumber, 6},
                                         {"F", "mA", gte::DataType::kNumber, 6},
                                         {"G", "Hz", gte::DataType::kInteger}};
const gte::RunParameter kRunParameters[] = {{"Averaging", "16"},
                                            {"Title", "Say \"hi\", twice"}};

void DataStart(gte::ScpiCall *c) {
  int32_t n;
  if (!c->ExpectParams(1) || !c->IntegerParam(0, 4, 8, &n)) return;
  char reason[64];
  if (!gte::storage_service().StartApplicationLogging(
          n == 8 ? kEightColumns : kFourColumns, n == 8 ? 8 : 4, kRunParameters,
          2, reason, sizeof(reason)))
    c->Error(gte::scpi_errors::kSettingsConflict, reason);
}

void DataStop(gte::ScpiCall *c) {
  if (c->ExpectParams(0)) gte::storage_service().StopApplicationLogging();
}

// The columns' types come from how each value is written: "text", ON or OFF,
// with a point, or an integer.
void DataRow(gte::ScpiCall *c) {
  gte::DataValue row[gte::kScpiMaxParams];
  for (size_t i = 0; i < c->param_count(); i++) {
    const char *p = c->param(i);
    if (c->quoted(i))
      row[i] = gte::DataValue::Text(p);
    else if (!strcmp(p, "ON") || !strcmp(p, "OFF"))
      row[i] = gte::DataValue::Boolean(p[1] == 'N');
    else if (strchr(p, '.'))
      row[i] = gte::DataValue::Number(strtod(p, nullptr));
    else
      row[i] = gte::DataValue::Integer(strtoll(p, nullptr, 10));
  }
  if (!gte::storage_service().PushRow(row, c->param_count()))
    c->Error(gte::scpi_errors::kSettingsConflict, "Row refused");
}

volatile bool g_rate_running = false;
volatile uint32_t g_rate_pushed = 0, g_rate_refused = 0;
uint32_t g_rate = 0, g_rate_count = 0;

// Row i: i, then six numbers and an integer made from it, as Python expects.
void DataRateTask(void *) {
  const uint32_t start = millis();
  for (uint32_t i = 0; i < g_rate_count; i++) {
    gte::DataValue row[8];
    row[0] = gte::DataValue::Integer(i);
    for (uint32_t k = 1; k <= 6; k++)
      row[k] = gte::DataValue::Number((i % 1000) * 0.5 + k);
    row[7] = gte::DataValue::Integer(i * 7 % 1000);
    if (gte::storage_service().PushRow(row, 8))
      g_rate_pushed = g_rate_pushed + 1;
    else
      g_rate_refused = g_rate_refused + 1;
    const uint32_t due = static_cast<uint32_t>((i + 1) * 1000ull / g_rate);
    if (i % 20 == 19) vTaskDelay(1);  // never holds up the other tasks
    while (millis() - start < due) vTaskDelay(1);
  }
  g_rate_running = false;
  vTaskDelete(nullptr);
}

void DataRate(gte::ScpiCall *c) {
  int32_t rate, count;
  if (!c->ExpectParams(2) || !c->IntegerParam(0, 1, 100000, &rate) ||
      !c->IntegerParam(1, 1, 10000000, &count))
    return;
  if (g_rate_running) {
    c->Error(gte::scpi_errors::kSettingsConflict, "Already running");
    return;
  }
  g_rate = rate;
  g_rate_count = count;
  g_rate_pushed = g_rate_refused = 0;
  g_rate_running = true;
  xTaskCreate(DataRateTask, "rows", 1024, nullptr, 2, nullptr);
}

void DataRateQuery(gte::ScpiCall *c) {
  if (!c->ExpectParams(0)) return;
  c->out()->print(g_rate_running ? "1," : "0,");
  c->out()->print(g_rate_pushed);
  c->out()->print(",");
  c->out()->print(g_rate_refused);
}

// What OnApplicationLoggingVolumeLost() has been told, e.g. "SD card:1;USB
// stick:0;".
char g_volumes_lost[64] = "";

void DataLostQuery(gte::ScpiCall *c) {
  if (c->ExpectParams(0)) c->PrintQuoted(g_volumes_lost);
}

// Lines that test the Debug log's quoting; SCPI can't carry them all.
void LogSpecial(gte::ScpiCall *c) {
  static const char *const kLines[] = {
      "plain",      "a,b",   "say \"hi\"", "two\nlines",
      "cr\rlf\r\n", "#hash", "\"",         ""};
  if (!c->ExpectParams(0)) return;
  for (const char *line : kLines)
    log().Log("APPLICATION_TEST", gte::LogLevel::kInfo, 0, line);
  log().Log("APPLICATION_TEST", gte::LogLevel::kInfo, 0, "joined", "x, \"y\"");
}

// TEST:LOG:FLOod: two tasks logging as fast as they can.
volatile uint32_t g_log_flood_left = 0;
volatile uint32_t g_log_flood_count[2] = {0, 0};

void LogFloodTask(void *arg) {
  const uint32_t which = reinterpret_cast<uint32_t>(arg) & 1;
  const uint32_t ms = reinterpret_cast<uint32_t>(arg) >> 1;
  const uint32_t start = millis();
  while (millis() - start < ms) {
    char text[64];
    snprintf(text, sizeof(text), "flood %" PRIu32 " line %" PRIu32, which,
             g_log_flood_count[which]);
    log().Log("TEST_AUX", gte::LogLevel::kInfo, 0, text);
    g_log_flood_count[which] = g_log_flood_count[which] + 1;
    taskYIELD();
  }
  taskENTER_CRITICAL();
  g_log_flood_left = g_log_flood_left - 1;
  taskEXIT_CRITICAL();
  vTaskDelete(nullptr);
}

void LogFlood(gte::ScpiCall *c) {
  int32_t ms;
  if (!c->ExpectParams(1) || !c->IntegerParam(0, 1, 60000, &ms)) return;
  if (g_log_flood_left) {
    c->Error(gte::scpi_errors::kSettingsConflict, "Already running");
    return;
  }
  g_log_flood_left = 2;
  for (uint32_t i = 0; i < 2; i++) {
    g_log_flood_count[i] = 0;
    xTaskCreate(LogFloodTask, "flood", 512,
                reinterpret_cast<void *>(static_cast<uint32_t>(ms) << 1 | i), 1,
                nullptr);
  }
}

void LogFloodQuery(gte::ScpiCall *c) {
  if (!c->ExpectParams(0)) return;
  c->out()->print(g_log_flood_left);
  for (uint32_t n : {g_log_flood_count[0], g_log_flood_count[1]}) {
    c->out()->print(",");
    c->out()->print(n);
  }
}

// ------------------------------------------------ Storage's file API (#47)

// One job per Volume, in a task of its own, so both can run at once and SCPI
// stays free. The CRC is zlib's, so Python can check it on its own.
enum class FileJob : uint8_t { kCreate, kAppend, kRead };

struct StorageJob {
  volatile bool running = false;
  FileJob kind;
  char path[400];
  uint32_t bytes;
  uint32_t seed;
  gte::FileError error = gte::FileError::kOk;
  uint32_t done = 0;
  uint32_t crc = 0;
  uint32_t ms = 0;
};
StorageJob g_jobs[gte::kVolumeCount];
// Files TEST:STORage:OPEN holds open, to see what happens to them.
gte::File g_held[gte::kVolumeCount][16];
size_t g_held_count[gte::kVolumeCount] = {};

uint32_t Crc32(uint32_t crc, const uint8_t *data, size_t size) {
  crc = ~crc;
  while (size--) {
    crc ^= *data++;
    for (int i = 0; i < 8; i++) crc = crc >> 1 ^ (crc & 1 ? 0xEDB88320u : 0);
  }
  return ~crc;
}

void StorageJobTask(void *arg) {
  const size_t which = reinterpret_cast<uintptr_t>(arg);
  StorageJob &j = g_jobs[which];
  gte::Volume &v = gte::storage_service().volume(which);
  constexpr size_t kChunk = 8192;
  uint8_t *buffer = static_cast<uint8_t *>(malloc(kChunk));
  const uint32_t start = millis();
  gte::File f;
  const bool reading = j.kind == FileJob::kRead;
  j.error = v.Open(j.path,
                   reading                      ? gte::FileMode::kRead
                   : j.kind == FileJob::kCreate ? gte::FileMode::kCreate
                                                : gte::FileMode::kAppend,
                   &f);
  if (j.error == gte::FileError::kOk) {
    uint32_t x = j.seed;  // xorshift32, little-endian words
    while (reading || j.done < j.bytes) {
      size_t n = kChunk;
      if (reading) {
        j.error = v.Read(f, buffer, kChunk, &n);
        if (j.error != gte::FileError::kOk || !n) break;
      } else {
        if (n > j.bytes - j.done) n = j.bytes - j.done;
        for (size_t i = 0; i + 4 <= kChunk; i += 4) {
          x ^= x << 13;
          x ^= x >> 17;
          x ^= x << 5;
          memcpy(buffer + i, &x, 4);
        }
        j.error = v.Write(f, buffer, n);
        if (j.error != gte::FileError::kOk) break;
      }
      j.crc = Crc32(j.crc, buffer, n);
      j.done = j.done + n;
    }
    const gte::FileError closed = v.Close(f);
    if (j.error == gte::FileError::kOk) j.error = closed;
  }
  j.ms = millis() - start;
  free(buffer);
  j.running = false;
  vTaskDelete(nullptr);
}

// The Volume named by parameter 0 (SD or USB), or -1 (error added).
int VolumeIndex(gte::ScpiCall *c) {
  if (!strcasecmp(c->param(0), "SD")) return 0;
  if (!strcasecmp(c->param(0), "USB")) return 1;
  c->Error(gte::scpi_errors::kIllegalParameterValue, "SD or USB");
  return -1;
}

FileJob g_job_create = FileJob::kCreate, g_job_append = FileJob::kAppend,
        g_job_read = FileJob::kRead;

void StorageJobStart(gte::ScpiCall *c) {
  const FileJob kind = *static_cast<FileJob *>(c->context());
  const bool reading = kind == FileJob::kRead;
  if (!c->ExpectParams(reading ? 2 : 4)) return;
  const int i = VolumeIndex(c);
  const char *path;
  int32_t bytes = 0, seed = 0;
  if (i < 0 || !c->StringParam(1, &path)) return;
  if (!reading && (!c->IntegerParam(2, 0, 0x7FFFFFFF, &bytes) ||
                   !c->IntegerParam(3, 1, 0x7FFFFFFF, &seed)))
    return;
  StorageJob &j = g_jobs[i];
  if (j.running) {
    c->Error(gte::scpi_errors::kSettingsConflict, "Already running");
    return;
  }
  j.kind = kind;
  if (*path == '@') {  // "@300": a name longer than a SCPI line
    int n = atoi(path + 1);
    if (n > static_cast<int>(sizeof(j.path)) - 1) n = sizeof(j.path) - 1;
    memset(j.path, 'x', static_cast<size_t>(n));
    j.path[n] = 0;
  } else {
    snprintf(j.path, sizeof(j.path), "%s", path);
  }
  j.bytes = static_cast<uint32_t>(bytes);
  j.seed = static_cast<uint32_t>(seed);
  j.done = j.crc = j.ms = 0;
  j.error = gte::FileError::kOk;
  j.running = true;
  xTaskCreate(StorageJobTask, "storage job", 1536,
              reinterpret_cast<void *>(static_cast<uintptr_t>(i)), 2, nullptr);
}

void StorageJobQuery(gte::ScpiCall *c) {
  if (!c->ExpectParams(1)) return;
  const int i = VolumeIndex(c);
  if (i < 0) return;
  const StorageJob &j = g_jobs[i];
  char line[80];
  snprintf(line, sizeof(line), "\"%s\",%" PRIu32 ",%" PRIu32 ",%" PRIu32,
           j.running ? "Running" : gte::FileErrorText(j.error), j.done, j.crc,
           j.ms);
  c->out()->print(line);
}

bool ListEntry(void *context, const gte::DirectoryEntry &e) {
  gte::ScpiCall *c = static_cast<gte::ScpiCall *>(context);
  char size[16];
  snprintf(size, sizeof(size), ",%" PRIu32, static_cast<uint32_t>(e.size));
  c->out()->print(",");
  c->PrintQuoted(e.name);
  c->out()->print(e.directory ? ",-1" : size);
  return true;
}

void StorageList(gte::ScpiCall *c) {
  const char *path;
  if (!c->ExpectParams(2)) return;
  const int i = VolumeIndex(c);
  if (i < 0 || !c->StringParam(1, &path)) return;
  c->out()->print("\"\"");
  const gte::FileError e = gte::storage_service()
                               .volume(static_cast<size_t>(i))
                               .List(path, ListEntry, c);
  if (e != gte::FileError::kOk)
    c->Error(gte::scpi_errors::kSettingsConflict, gte::FileErrorText(e));
}

// The next calls of List() and FreeSpace() fail (Volume::FailNext).
void StorageFail(gte::ScpiCall *c) {
  if (!c->ExpectParams(3)) return;
  const int i = VolumeIndex(c);
  if (i < 0) return;
  gte::FileError e;
  if (!strcasecmp(c->param(1), "BUSY")) {
    e = gte::FileError::kBusy;
  } else if (!strcasecmp(c->param(1), "IO")) {
    e = gte::FileError::kIo;
  } else {
    c->Error(gte::scpi_errors::kIllegalParameterValue, "BUSY or IO");
    return;
  }
  int32_t count;
  if (!c->IntegerParam(2, 0, 100, &count)) return;
  gte::storage_service()
      .volume(static_cast<size_t>(i))
      .FailNext(e, static_cast<uint32_t>(count));
}

void StorageFailQuery(gte::ScpiCall *c) {
  if (!c->ExpectParams(1)) return;
  const int i = VolumeIndex(c);
  if (i < 0) return;
  c->out()->print(
      gte::storage_service().volume(static_cast<size_t>(i)).failing());
}

// Open and keep open, write to, or close held files: each reports its error.
void StorageOpen(gte::ScpiCall *c) {
  const char *path;
  if (!c->ExpectParams(2)) return;
  const int i = VolumeIndex(c);
  if (i < 0 || !c->StringParam(1, &path)) return;
  gte::File f;
  const gte::FileError e = gte::storage_service()
                               .volume(static_cast<size_t>(i))
                               .Open(path, gte::FileMode::kAppend, &f);
  if (e == gte::FileError::kOk && g_held_count[i] < 16)
    g_held[i][g_held_count[i]++] = f;
  c->PrintQuoted(gte::FileErrorText(e));
}

void StorageHeldWrite(gte::ScpiCall *c) {
  if (!c->ExpectParams(1)) return;
  const int i = VolumeIndex(c);
  if (i < 0) return;
  gte::Volume &v = gte::storage_service().volume(static_cast<size_t>(i));
  gte::FileError e = gte::FileError::kOk;
  for (size_t k = 0; k < g_held_count[i] && e == gte::FileError::kOk; k++) {
    e = v.Write(g_held[i][k], "held\n", 5);
    if (e == gte::FileError::kOk) e = v.Flush(g_held[i][k]);
  }
  c->PrintQuoted(gte::FileErrorText(e));
}

void StorageHeldClose(gte::ScpiCall *c) {
  if (!c->ExpectParams(1)) return;
  const int i = VolumeIndex(c);
  if (i < 0) return;
  gte::Volume &v = gte::storage_service().volume(static_cast<size_t>(i));
  gte::FileError e = gte::FileError::kOk;
  for (size_t k = 0; k < g_held_count[i]; k++) {
    const gte::FileError closed = v.Close(g_held[i][k]);
    if (e == gte::FileError::kOk) e = closed;
  }
  g_held_count[i] = 0;
  c->PrintQuoted(gte::FileErrorText(e));
}

struct PathCall {
  gte::FileError (gte::Volume::*call)(const char *path);
};
PathCall g_remove = {&gte::Volume::Remove};
PathCall g_make_directory = {&gte::Volume::MakeDirectory};

void StoragePath(gte::ScpiCall *c) {
  const char *path;
  if (!c->ExpectParams(2)) return;
  const int i = VolumeIndex(c);
  if (i < 0 || !c->StringParam(1, &path)) return;
  gte::Volume &v = gte::storage_service().volume(static_cast<size_t>(i));
  const gte::FileError e =
      (v.*static_cast<PathCall *>(c->context())->call)(path);
  c->PrintQuoted(gte::FileErrorText(e));
}

}  // namespace

void TestApp::OnApplicationLoggingVolumeLost(const char *volume, bool running) {
  const size_t n = strlen(g_volumes_lost);
  snprintf(g_volumes_lost + n, sizeof(g_volumes_lost) - n, "%s:%d;", volume,
           running ? 1 : 0);
}

void TestApp::PasswordQuery(gte::ScpiCall *c) {
  if (!c->ExpectParams(0)) return;
  TestApp *app = static_cast<TestApp *>(c->context());
  app->Lock();
  char password[sizeof(app->c_.password)];
  memcpy(password, app->c_.password, sizeof(password));
  app->Unlock();
  c->PrintQuoted(password);
}

void TestApp::NameRaw(gte::ScpiCall *c) {
  const char *text;
  if (!c->ExpectParams(1) || !c->StringParam(0, &text)) return;
  TestApp *app = static_cast<TestApp *>(c->context());
  app->Lock();
  snprintf(app->c_.name, sizeof(app->c_.name), "%s", text);
  app->Unlock();
}

void TestApp::RegisterScpiCommands(gte::ScpiRegistry *r) {
  /** @scpi
   * command: TEST:PASSword
   * form: query
   * brief: Read the Password Config Parameter as stored (a secret: never shown anywhere else).
   * response: String
   * group: Test Application
   */
  r->Register("TEST:PASSword?", PasswordQuery, this);

  /** @scpi
   * command: TEST:NAME:RAW
   * form: set
   * syntax: TEST:NAME:RAW "<text>"
   * brief: Store the Name Config Parameter as given, skipping every check (as a value saved before a check existed). Not saved to EEPROM.
   * param: text | string | The name
   * group: Test Application
   */
  r->Register("TEST:NAME:RAW", NameRaw, this);

  /** @scpi
   * command: TEST:A:VALue
   * form: set
   * syntax: TEST:A:VALue <n>
   * brief: Set test value A (one handler, context A).
   * param: n | integer | Value
   * group: Test Application
   */
  r->Register("TEST:A:VALue", ValueSet, &g_value_a);

  /** @scpi
   * command: TEST:A:VALue
   * form: query
   * brief: Read test value A.
   * response: Integer
   * group: Test Application
   */
  r->Register("TEST:A:VALue?", ValueQuery, &g_value_a);

  /** @scpi
   * command: TEST:B:VALue
   * form: set
   * syntax: TEST:B:VALue <n>
   * brief: Set test value B (the same handler as A, context B).
   * param: n | integer | Value
   * group: Test Application
   */
  r->Register("TEST:B:VALue", ValueSet, &g_value_b);

  /** @scpi
   * command: TEST:B:VALue
   * form: query
   * brief: Read test value B.
   * response: Integer
   * group: Test Application
   */
  r->Register("TEST:B:VALue?", ValueQuery, &g_value_b);

  /** @scpi
   * command: TEST:CHANnel#:VALue
   * form: set
   * syntax: TEST:CHANnel#:VALue <n>
   * brief: Set a channel's test value (channels 1-4, as a numeric suffix).
   * param: n | integer | Value
   * errors: -114
   * group: Test Application
   */
  r->Register("TEST:CHANnel#:VALue", ChannelSet);

  /** @scpi
   * command: TEST:CHANnel#:VALue
   * form: query
   * brief: Read a channel's test value.
   * response: Integer
   * errors: -114
   * group: Test Application
   */
  r->Register("TEST:CHANnel#:VALue?", ChannelQuery);

  /** @scpi
   * command: TEST:OPERation:STATus
   * form: set
   * syntax: TEST:OPERation:STATus <0|1>
   * brief: Set or clear the test Application's OPERation bit (bit 9).
   * param: state | integer 0-1 | 1 sets the bit
   * group: Test Application
   */
  r->Register("TEST:OPERation:STATus", OperationBit);

  /** @scpi
   * command: TEST:OPERation:STARt
   * form: set
   * syntax: TEST:OPERation:STARt <s>
   * brief: Start the test operation, a Pending Operation that runs this long.
   * details: Overlapped: returns at once. Its progress is the percentage of its time gone. Its teardown writes "Test operation torn down" on the debug UART. Refused (-221) while it runs.
   * param: s | integer 1-3600 | How long it runs, in seconds
   * group: Test Application
   */
  r->Register("TEST:OPERation:STARt", OperationStart);

  /** @scpi
   * command: TEST:OPERation
   * form: query
   * brief: The test operation's state and percentage done.
   * response: IDLE, RUNNING, OK or ABORTED, then the percentage
   * group: Test Application
   */
  r->Register("TEST:OPERation?", OperationQuery);

  /** @scpi
   * command: TEST:OPERation:NULL
   * form: event
   * brief: Begin a Pending Operation with no teardown, which is a Fatal Error.
   * group: Test Application
   */
  r->Register("TEST:OPERation:NULL", OperationNullTeardown);

  /** @scpi
   * command: TEST:HOLD
   * form: set
   * syntax: TEST:HOLD <0|1>
   * brief: Hold back clock corrections, as Application Logging does.
   * param: state | integer 0-1 | 1 holds them
   * group: Test Application
   */
  r->Register("TEST:HOLD", HoldSet);

  /** @scpi
   * command: TEST:GNSS
   * form: set
   * syntax: TEST:GNSS <s>,<ms>
   * brief: Set the time as a GNSS Application does.
   * param: s | integer 0-2147483647 | Seconds since 1970-01-01 UTC
   * param: ms | integer 0-999 | Milliseconds
   * group: Test Application
   */
  r->Register("TEST:GNSS", GnssSet);

  /** @scpi
   * command: TEST:GNSS:LOST
   * form: set
   * syntax: TEST:GNSS:LOST
   * brief: Report the GNSS time lost, as on losing the fix.
   * group: Test Application
   */
  r->Register("TEST:GNSS:LOST", GnssLost);

  /** @scpi
   * command: TEST:WAIT
   * form: set
   * syntax: TEST:WAIT <ms>
   * brief: Take this long to run, as a slow command does.
   * param: ms | integer 0-60000 | How long
   * group: Test Application
   */
  r->Register("TEST:WAIT", WaitSet);

  /** @scpi
   * command: TEST:WARNing
   * form: set
   * syntax: TEST:WARNing <n>,"<text>"
   * brief: Raise a test Warning.
   * param: n | integer 1-9 | Test Warning (Error Code 1400 + n)
   * param: text | string | Supplementary text
   * group: Test Application
   */
  r->Register("TEST:WARNing", WarningRaise);

  /** @scpi
   * command: TEST:WARNing:CLEar
   * form: set
   * syntax: TEST:WARNing:CLEar <n>
   * brief: Clear a test Warning.
   * param: n | integer 1-9 | Test Warning (Error Code 1400 + n)
   * group: Test Application
   */
  r->Register("TEST:WARNing:CLEar", WarningClear);

  /** @scpi
   * command: TEST:WARNing:STICky
   * form: set
   * syntax: TEST:WARNing:STICky <0|1>
   * brief: Raise test Warning 4 with its condition still present, so it is raised again if cleared (1), or end the condition and clear it (0).
   * param: state | integer 0-1 | 1 raises it
   * group: Test Application
   */
  r->Register("TEST:WARNing:STICky", WarningSticky);

  /** @scpi
   * command: TEST:COUNt
   * form: set
   * syntax: TEST:COUNt <n>
   * brief: Set the Counter Status Value.
   * param: n | integer | Value
   * group: Test Application
   */
  r->Register("TEST:COUNt", CountSet);

  /** @scpi
   * command: TEST:NAN
   * form: set
   * syntax: TEST:NAN <0|1>
   * brief: Make the Temperature Status Value not a number.
   * param: state | integer 0-1 | 1 for not a number
   * group: Test Application
   */
  r->Register("TEST:NAN", NanSet);

  /** @scpi
   * command: TEST:STRess
   * form: set
   * syntax: TEST:STRess <ms>
   * brief: Change the Storm A and Storm B Status Values at about 1 kHz, from two tasks.
   * param: ms | integer 1-600000 | How long
   * errors: -221
   * group: Test Application
   */
  r->Register("TEST:STRess", StressStart);

  /** @scpi
   * command: TEST:STRess
   * form: query
   * brief: Whether TEST:STRess is still running.
   * response: 1 or 0
   * group: Test Application
   */
  r->Register("TEST:STRess?", StressQuery);

  /** @scpi
   * command: TEST:HOG
   * form: set
   * syntax: TEST:HOG <ms>
   * brief: Keep the CPU from a priority-2 task that never yields, so the priority-1 tasks miss their watchdog check-ins.
   * param: ms | integer 1-10000 | How long
   * group: Test Application
   */
  r->Register("TEST:HOG", Hog);

  /** @scpi
   * command: TEST:FATal
   * form: event
   * brief: Fatal Error 1450, in the Application's task.
   * group: Test Application
   */
  r->Register("TEST:FATal", SetPending, &g_fatal);

  /** @scpi
   * command: TEST:FATal:BLOCkable
   * form: event
   * brief: Fatal Error 1451, whose restart the tests can block, in the Application's task.
   * group: Test Application
   */
  r->Register("TEST:FATal:BLOCkable", SetPending, &g_fatal_blockable);

  /** @scpi
   * command: TEST:FATal:FLUSh
   * form: event
   * brief: Fatal Error 1450 during the next display flush.
   * group: Test Application
   */
  r->Register("TEST:FATal:FLUSh", FatalFlush);

  /** @scpi
   * command: TEST:HANG
   * form: event
   * brief: Hang TEST_AUX's task, to test the watchdog.
   * group: Test Application
   */
  r->Register("TEST:HANG", SetPending, &g_hang);

  /** @scpi
   * command: TEST:STACk
   * form: event
   * brief: Overflow TEST_AUX's stack.
   * group: Test Application
   */
  r->Register("TEST:STACk", SetPending, &g_stack);

  /** @scpi
   * command: TEST:KEYS
   * form: query
   * brief: Soft Key presses that reached the Application pages.
   * response: Page A keys 2, 3, 4, then page B keys 2, 3, 4
   * group: Test Application
   */
  r->Register("TEST:KEYS?", KeysQuery);

  /** @scpi
   * command: TEST:UPTime
   * form: query
   * brief: Milliseconds since boot.
   * response: Integer
   * group: Test Application
   */
  r->Register("TEST:UPTime?", UptimeQuery);

  /** @scpi
   * command: TEST:BUS:PROBe
   * form: query
   * syntax: TEST:BUS:PROBe? <bus>,<address>
   * brief: Whether a device ACKs its address on an I2C bus.
   * param: bus | integer | 1 = CN7, 2 = CN8, 4 = internal
   * param: address | integer 0-127 | 7-bit address
   * response: 1 or 0
   * group: Test Application
   */
  r->Register("TEST:BUS:PROBe?", BusProbe);

  /** @scpi
   * command: TEST:BUS:DATA
   * form: query
   * syntax: TEST:BUS:DATA? <bus>,<address>,<reg bytes>,<reg>,<length>
   * brief: Read bytes from a device.
   * param: length | integer 1-32 | How many
   * response: Hex digits, or -1 if the read failed
   * group: Test Application
   */
  r->Register("TEST:BUS:DATA?", BusData);

  /** @scpi
   * command: TEST:BUS:BYTE
   * form: query
   * syntax: TEST:BUS:BYTE? <bus>,<address>,<reg bytes>,<reg>
   * brief: Read an 8-bit register (a failure is a Fatal Error).
   * response: Integer
   * group: Test Application
   */
  r->Register("TEST:BUS:BYTE?", BusByteQuery);

  /** @scpi
   * command: TEST:BUS:BYTE
   * form: set
   * syntax: TEST:BUS:BYTE <bus>,<address>,<reg bytes>,<reg>,<value>
   * brief: Write an 8-bit register (a failure is a Fatal Error).
   * group: Test Application
   */
  r->Register("TEST:BUS:BYTE", BusByteSet);

  /** @scpi
   * command: TEST:BUS:WORD
   * form: query
   * syntax: TEST:BUS:WORD? <bus>,<address>,<reg bytes>,<reg>,<order>
   * brief: Read a 16-bit register (a failure is a Fatal Error).
   * param: order | integer 0-1 | 0 = MSB first, 1 = LSB first
   * response: Integer
   * group: Test Application
   */
  r->Register("TEST:BUS:WORD?", BusWordQuery);

  /** @scpi
   * command: TEST:BUS:WORD
   * form: set
   * syntax: TEST:BUS:WORD <bus>,<address>,<reg bytes>,<reg>,<order>,<value>
   * brief: Write a 16-bit register (a failure is a Fatal Error).
   * param: order | integer 0-1 | 0 = MSB first, 1 = LSB first
   * group: Test Application
   */
  r->Register("TEST:BUS:WORD", BusWordSet);

  /** @scpi
   * command: TEST:BUS:STRess
   * form: set
   * syntax: TEST:BUS:STRess <ms>
   * brief: Read the TMP102's limits all the time, from a task of its own.
   * param: ms | integer 1-600000 | How long
   * errors: -221
   * group: Test Application
   */
  r->Register("TEST:BUS:STRess", BusStressStart);

  /** @scpi
   * command: TEST:BUS:STRess
   * form: query
   * brief: How TEST:BUS:STRess is going.
   * response: Running (1 or 0), reads, wrong or failed reads
   * group: Test Application
   */
  r->Register("TEST:BUS:STRess?", BusStressQuery);

  /** @scpi
   * command: TEST:STORage:CREate
   * form: set
   * syntax: TEST:STORage:CREate SD|USB,"<path>",<bytes>,<seed>
   * brief: Start writing a pseudo-random file through Storage's file API.
   * param: volume | SD or USB | Volume
   * param: path | string | A new file ("@<n>" for a name of n characters)
   * param: bytes | integer | Size
   * param: seed | integer 1-2147483647 | xorshift32 seed
   * errors: -221, -224
   * group: Test Application
   */
  r->Register("TEST:STORage:CREate", StorageJobStart, &g_job_create);

  /** @scpi
   * command: TEST:STORage:APPend
   * form: set
   * syntax: TEST:STORage:APPend SD|USB,"<path>",<bytes>,<seed>
   * brief: As TEST:STORage:CREate, at the end of a file.
   * param: volume | SD or USB | Volume
   * param: path | string | File
   * param: bytes | integer | How much
   * param: seed | integer 1-2147483647 | xorshift32 seed
   * errors: -221, -224
   * group: Test Application
   */
  r->Register("TEST:STORage:APPend", StorageJobStart, &g_job_append);

  /** @scpi
   * command: TEST:STORage:READ
   * form: set
   * syntax: TEST:STORage:READ SD|USB,"<path>"
   * brief: Start reading a whole file, for its CRC.
   * param: volume | SD or USB | Volume
   * param: path | string | File
   * errors: -221, -224
   * group: Test Application
   */
  r->Register("TEST:STORage:READ", StorageJobStart, &g_job_read);

  /** @scpi
   * command: TEST:STORage:JOB
   * form: query
   * syntax: TEST:STORage:JOB? SD|USB
   * brief: How the last file job on a Volume is going.
   * param: volume | SD or USB | Volume
   * response: "Running" or the error text, bytes, CRC-32, milliseconds
   * group: Test Application
   */
  r->Register("TEST:STORage:JOB?", StorageJobQuery);

  /** @scpi
   * command: TEST:STORage:LIST
   * form: query
   * syntax: TEST:STORage:LIST? SD|USB,"<path>"
   * brief: List a directory.
   * param: volume | SD or USB | Volume
   * param: path | string | Directory ("" for the root)
   * response: "" then each name and its size (-1 for a directory)
   * errors: -221, -224
   * group: Test Application
   */
  r->Register("TEST:STORage:LIST?", StorageList);

  /** @scpi
   * command: TEST:STORage:FAIL
   * form: set
   * syntax: TEST:STORage:FAIL SD|USB,BUSY|IO,<count>
   * brief: The next calls of the Volume's List() and FreeSpace() fail.
   * param: volume | SD or USB | Volume
   * param: error | BUSY or IO | What they return
   * param: count | integer 0-100 | How many calls fail (0: none)
   * errors: -221, -222, -224
   * group: Test Application
   */
  r->Register("TEST:STORage:FAIL", StorageFail);

  /** @scpi
   * command: TEST:STORage:FAIL
   * form: query
   * syntax: TEST:STORage:FAIL? SD|USB
   * brief: How many of the failing calls are still to come.
   * param: volume | SD or USB | Volume
   * response: integer
   * errors: -221, -224
   * group: Test Application
   */
  r->Register("TEST:STORage:FAIL?", StorageFailQuery);

  /** @scpi
   * command: TEST:STORage:HOLD
   * form: query
   * syntax: TEST:STORage:HOLD? SD|USB,"<path>"
   * brief: Open a file for appending and keep it open.
   * param: volume | SD or USB | Volume
   * param: path | string | File
   * response: The error text ("OK")
   * group: Test Application
   */
  r->Register("TEST:STORage:HOLD?", StorageOpen);

  /** @scpi
   * command: TEST:STORage:HOLD:WRITe
   * form: query
   * syntax: TEST:STORage:HOLD:WRITe? SD|USB
   * brief: Write a line to each file kept open, and flush it.
   * param: volume | SD or USB | Volume
   * response: The first error text ("OK")
   * group: Test Application
   */
  r->Register("TEST:STORage:HOLD:WRITe?", StorageHeldWrite);

  /** @scpi
   * command: TEST:STORage:HOLD:CLOSe
   * form: query
   * syntax: TEST:STORage:HOLD:CLOSe? SD|USB
   * brief: Close every file kept open.
   * param: volume | SD or USB | Volume
   * response: The first error text ("OK")
   * group: Test Application
   */
  r->Register("TEST:STORage:HOLD:CLOSe?", StorageHeldClose);

  /** @scpi
   * command: TEST:STORage:DELete
   * form: query
   * syntax: TEST:STORage:DELete? SD|USB,"<path>"
   * brief: Remove a file or an empty directory.
   * details: Not REMove: its short form would be SYSTem:REMote's (issue #68).
   * param: volume | SD or USB | Volume
   * param: path | string | File or directory
   * response: The error text ("OK")
   * group: Test Application
   */
  r->Register("TEST:STORage:DELete?", StoragePath, &g_remove);

  /** @scpi
   * command: TEST:STORage:MKDir
   * form: query
   * syntax: TEST:STORage:MKDir? SD|USB,"<path>"
   * brief: Make a directory.
   * param: volume | SD or USB | Volume
   * param: path | string | Directory
   * response: The error text ("OK")
   * group: Test Application
   */
  r->Register("TEST:STORage:MKDir?", StoragePath, &g_make_directory);

  /** @scpi
   * command: TEST:DATA:STARt
   * form: set
   * syntax: TEST:DATA:STARt <columns>
   * brief: Start Application Logging, with 4 mixed columns or 8 numeric ones.
   * param: columns | integer 4-8 | 4 or 8
   * errors: -221, -222
   * group: Test Application
   */
  r->Register("TEST:DATA:STARt", DataStart);

  /** @scpi
   * command: TEST:DATA:STOP
   * form: event
   * syntax: TEST:DATA:STOP
   * brief: Stop Application Logging.
   * group: Test Application
   */
  r->Register("TEST:DATA:STOP", DataStop);

  /** @scpi
   * command: TEST:DATA:ROW
   * form: set
   * syntax: TEST:DATA:ROW <value>,<value>
   * brief: Push a row.
   * param: value | any | A quoted text, ON or OFF, a number with a point, or an integer
   * errors: -221
   * group: Test Application
   */
  r->Register("TEST:DATA:ROW", DataRow);

  /** @scpi
   * command: TEST:DATA:RATE
   * form: set
   * syntax: TEST:DATA:RATE <rows per second>,<count>
   * brief: Push rows of 8 columns at a steady rate.
   * param: rows per second | integer 1-100000 | Rate
   * param: count | integer 1-10000000 | How many rows
   * errors: -221, -222
   * group: Test Application
   */
  r->Register("TEST:DATA:RATE", DataRate);

  /** @scpi
   * command: TEST:DATA:RATE
   * form: query
   * syntax: TEST:DATA:RATE?
   * brief: How TEST:DATA:RATE is going.
   * response: Running (0 or 1), rows accepted, rows refused
   * group: Test Application
   */
  r->Register("TEST:DATA:RATE?", DataRateQuery);

  /** @scpi
   * command: TEST:DATA:LOST
   * form: query
   * syntax: TEST:DATA:LOST?
   * brief: The Volumes the Application was told are lost.
   * response: Each Volume, and 1 if Application Logging carried on without it
   * group: Test Application
   */
  r->Register("TEST:DATA:LOST?", DataLostQuery);

  /** @scpi
   * command: TEST:LOG:SPECial
   * form: event
   * syntax: TEST:LOG:SPECial
   * brief: Log lines that need quoting in CSV.
   * group: Test Application
   */
  r->Register("TEST:LOG:SPECial", LogSpecial);

  /** @scpi
   * command: TEST:LOG:FLOod
   * form: set
   * syntax: TEST:LOG:FLOod <ms>
   * brief: Two tasks log as fast as they can.
   * param: ms | integer 1-60000 | For how long
   * errors: -221, -222
   * group: Test Application
   */
  r->Register("TEST:LOG:FLOod", LogFlood);

  /** @scpi
   * command: TEST:LOG:FLOod
   * form: query
   * syntax: TEST:LOG:FLOod?
   * brief: How TEST:LOG:FLOod is going.
   * response: Tasks still running, lines logged by each
   * group: Test Application
   */
  r->Register("TEST:LOG:FLOod?", LogFloodQuery);

  if (g_scenario == kScpiTableFull) {
    // Far more than the table holds: the first that doesn't fit is a Fatal
    // Error naming it. NAA, NAB, ...: each its own short form (N0, N1, ...
    // would all be N).
    for (int i = 0; i < 400; i++) {
      char header[32];
      snprintf(header, sizeof(header), "TFULl:N%c%c", 'A' + i / 26,
               'A' + i % 26);
      r->Register(header, Nothing);
    }
  }
  if (g_scenario == kScpiCollision) {
    // Vrekrer's hash is h = h * 37 + token index per keyword, with
    // h = h * 37 - 1 for a query. With A and B two new tokens (indices n and
    // n + 1), the query B? and the set A:<token 36> both hash to
    // 7 * 37^2 + 37n + 36.
    r->Register("TCOLAlpha", Nothing);
    r->Register("TCOLBeta?", Nothing);
    char header[64];
    snprintf(header, sizeof(header), "TCOLAlpha:%s",
             gte::scpi().parser().token(36));
    LogInfof("Registering %s", header);
    r->Register(header, Nothing);
  }
  if (g_scenario == kScpiShortForm) {
    // TSHO would be either: refused at the second.
    r->Register("TSHOrtA", Nothing);
    r->Register("TSHOrtB", Nothing);
  }
}

// --------------------------------------------------------------- web

namespace {

void WebCounter(gte::WebCall *call) {
  gte::JsonWriter *w = call->BeginJson();
  w->Open('{');
  w->Member("counter", static_cast<int64_t>(g_counter));
  w->Close('}');
  call->FinishJson();
}

// Sends back the query's "text", or the body's.
void WebEcho(gte::WebCall *call) {
  char text[100];
  const bool got = call->is_post() ? call->Field("text", text, sizeof(text))
                                   : call->Query("text", text, sizeof(text));
  if (!got) {
    call->Error(400, "text: something to echo");
    return;
  }
  gte::JsonWriter *w = call->BeginJson();
  w->Open('{');
  w->Member("text", text);
  w->Close('}');
  call->FinishJson();
}

constexpr int32_t kRows = 2000;

gte::WebPiece RowsPiece(gte::WebCall *call, gte::JsonWriter *w) {
  int32_t &row = call->cursor[0];
  if (row == 0) w->Open('[');
  for (; w->space() > 32; row++) {
    if (row == kRows) {
      w->Close(']');
      return gte::WebPiece::kDone;
    }
    w->Integer(row);
  }
  return gte::WebPiece::kMore;
}

void WebRows(gte::WebCall *call) { call->StreamJson(RowsPiece); }

}  // namespace

void TestApp::RegisterWebEndpoints(gte::WebRegistry *r) {
  r->Get("/api/app/counter", WebCounter);
  r->Get("/api/app/echo", WebEcho);
  r->Post("/api/app/echo", WebEcho);
  r->Get("/api/app/rows", WebRows);
  r->Get("/api/app/private", WebCounter, gte::kWebProtected);
  r->Post("/api/app/private", WebEcho, gte::kWebProtected);
}

static TestAux g_aux;
static TestApp g_app;
static TestBig g_big;
static TestParams g_params;
static BaseService *g_extra[] = {&g_aux, &g_big};
static BaseService *g_extra_params[] = {&g_aux, &g_params};

ApplicationService *GteApplication() {
  if (PeekScenario() == kNoApp) {
    TakeScenario();  // nothing else will consume it
    return nullptr;
  }
  return &g_app;
}

gte::ServiceList GteExtraServices() {
  switch (PeekScenario()) {
    case kNoApp:
      return {};
    case kEepromFull:
      return {g_extra, 2};
    case kTooManyParams:
      g_params.set_too_many(true);
      return {g_extra_params, 2};
    case kManyParams:
      return {g_extra_params, 2};
    default:
      return {g_extra, 1};
  }
}
