// The POWER Service (issues #11, #28, #52): the IO Board's power sources and
// Source LEDs through its IO Expander, and the voltage, current and power
// Sensors of the INA3221 channels in the Board definitions.
//
// The IO Expander drives the Source LEDs by itself; DIAG:POWer:LED overrides
// one (Core uses the override for nothing else yet). Everything is read once a
// second.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/base_service.h"
#include "gte/sensors.h"

namespace gte {

class PowerService : public BaseService {
 public:
  static constexpr size_t kMaxChannels = 6;

  PowerService()
      : BaseService(ServiceId::kPower, TaskSettings{1000, 1024, 2}) {}
  const char *DisplayName() const override { return "Power"; }
  void RegisterScpiCommands(ScpiRegistry *registry) override;

  // DIAG: drive Source LED `source` (0-3) with `value` (LED register format),
  // or hand it back to the IO Expander. False if no IO Board is fitted.
  bool OverrideSourceLed(uint8_t source, uint8_t value);
  bool ReleaseSourceLed(uint8_t source);

 protected:
  void Initialise() override;
  void Tick() override;
  void GetStatus(StatusList *list) override;

 private:
  struct Channel {
    const PowerChannelDefinition *def = nullptr;
    float volts = 0, amps = 0;
    char ids[3][24] = {};
    char labels[3][32] = {};
  };
  // The IO Expander's power registers, SOURCE_VALID to POE_CLASS.
  struct Sources {
    uint8_t valid = 0;
    uint8_t selected = 0xFF;
    uint8_t usbpd_state = 0;
    uint16_t usbpd_mv = 0;
    uint16_t usbpd_ma = 0;
    uint8_t poe_state = 0;
    uint8_t poe_class = 0;
  };

  bool HasSources() const;
  void ReadSources();
  void ReadChannels();

  Channel channels_[kMaxChannels];
  size_t channel_count_ = 0;
  Sources sources_;
};

PowerService &power();

}  // namespace gte
