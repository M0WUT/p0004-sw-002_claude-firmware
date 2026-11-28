// The CORE Service. Its Log level also applies to the Helpers. Its LCD page
// holds what an About page would (issue #50): the firmware version, build time
// and environment. Board reporting (issue #45) is added later.
#pragma once
#include "generated/version.h"
#include "gte/base_service.h"

namespace gte {

class CoreService : public BaseService {
 public:
  CoreService() : BaseService(ServiceId::kCore, TaskSettings{1000, 1024, 2}) {}
  const char *DisplayName() const override { return "Core"; }

 protected:
  void Initialise() override {}
  void Tick() override;  // a debug heartbeat (free heap, active Warnings)
  void GetStatus(StatusList *list) override {
    list->Text("version", "Version", VERSION_STRING);
    list->Text("built", "Built", BUILD_TIMESTAMP);
    list->Text("environment", "Environment", GTE_ENV_NAME);
  }
};

}  // namespace gte
