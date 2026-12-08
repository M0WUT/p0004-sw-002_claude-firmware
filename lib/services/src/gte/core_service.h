// The CORE Service. Its Log level also applies to the Helpers. Its LCD page
// holds what an About page would (issue #50): the firmware version, build time
// and environment. It reports the LCD Board, the Boards the Board Helper found,
// the devices found on each I2C bus and the free heap (issue #77), and counts
// power-ons (issue #45).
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
  void Tick() override;  // a debug heartbeat (free heap, active Warnings)
  void DeclareConfig(ConfigList *list) override;
  void GetStatus(StatusList *list) override;
  ConfigBlock GetConfigBlock() override {
    return {&config_, sizeof(config_), 1};
  }

 private:
  struct Config {
    int32_t power_on_count = 0;  // boots, whatever caused them
  };
  static constexpr size_t kBuses = 3;
  void ScanBuses();
  Config config_;
  // Each bus's devices ("0x48,0x50"), scanned once at boot.
  char devices_[kBuses][5 * I2CBus::kMaxFound + 1] = {};
};

}  // namespace gte
