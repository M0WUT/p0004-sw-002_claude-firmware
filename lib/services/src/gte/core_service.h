// The CORE Service. Its Log level also applies to the Helpers. Its LCD page
// holds what an About page would (issue #50): the firmware version, build time
// and environment. It reports the LCD Board, the Boards the Board Helper found,
// the devices found on each I2C bus and the free heap (issue #77), and counts
// power-ons (issue #45). It holds the Primary clock's Config Parameters, the
// time zone of everything GTE shows or records, and reports the time source
// (issue #88). It runs Updates from a USB stick or SD card (issue #94,
// update.h): their state, the file offered and the version last rolled back
// are Status Values, and installing is an action on its page.
#pragma once
#include "generated/version.h"
#include "gte/base_service.h"
#include "gte/i2c_bus.h"

namespace gte {

class CoreService : public BaseService {
 public:
  CoreService() : BaseService(ServiceId::kCore, TaskSettings{1000, 1024, 2}) {}
  const char *DisplayName() const override { return "Core"; }

 protected:
  void Initialise() override;
  // A debug heartbeat (free heap, active Warnings), and the Primary clock.
  void Tick() override;
  void DeclareConfig(ConfigList *list) override;
  bool ValidateConfigField(const char *id, const ConfigValue &v, char *reason,
                           size_t reason_size) override;
  void OnConfigChanged(const char *id) override;
  void GetStatus(StatusList *list) override;
  size_t GetActions(ServiceAction *out, size_t max) override;
  bool DoAction(const char *id) override;
  ConfigBlock GetConfigBlock() override {
    return {&config_, sizeof(config_), 1};
  }

 private:
  struct Config {
    int32_t power_on_count = 0;  // boots, whatever caused them
    float primary_utc_offset_h = 0;
    bool primary_auto_bst = false;
  };
  void ApplyPrimaryClock();  // config_ to the TimeHelper
  void NoteClockChange();    // log a change between GMT and BST
  static constexpr size_t kBuses = 3;
  void ScanBuses();
  Config config_;
  // Each bus's devices ("0x48,0x50"), scanned once at boot.
  char devices_[kBuses][5 * I2CBus::kMaxFound + 1] = {};
  // The Primary clock's settings as last applied; the clock and its offset at
  // the last Tick (0: none to compare with).
  int32_t applied_offset_min_ = 0;
  bool applied_auto_bst_ = false;
  uint64_t ticked_ms_ = 0;
  int32_t ticked_offset_min_ = 0;
};

}  // namespace gte
