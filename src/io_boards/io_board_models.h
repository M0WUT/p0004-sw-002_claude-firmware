// The IO Board models this Core knows (issue #13): each one's model number in
// its Board Identity, and the version of its IO Expander register map. A model
// number is fixed forever. Its fans and Sensors are used by the Thermal and
// Power Services (issue #52).
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/sensors.h"
#include "io_boards/p0004_pcb_002/io_expander_regs.h"

namespace gte {

enum class IoBoardModel : uint16_t { kP0004Pcb002 = 2 };

struct IoBoardDefinition {
  IoBoardModel model;
  const char *name;
  uint8_t protocol_version;  // its IO Expander's PROTOCOL_VERSION
  uint8_t fan_count;         // FAN_DUTY[0..fan_count-1] are fitted
  TemperatureSensorList temperature_sensors;
  PowerChannelList power_channels;
};

constexpr IoBoardDefinition kIoBoards[] = {
    // Its fans and Sensors aren't defined yet (issue #52): none for now.
    {IoBoardModel::kP0004Pcb002,
     "P0004-PCB-002",
     io_expander::p0004_pcb_002::PROTOCOL_VERSION,
     0,
     {},
     {}},
};

// The definition of a model, or nullptr if this Core doesn't know it.
inline const IoBoardDefinition *FindIoBoard(uint16_t model) {
  for (const IoBoardDefinition &d : kIoBoards)
    if (static_cast<uint16_t>(d.model) == model) return &d;
  return nullptr;
}

}  // namespace gte
