// The IO Board models this Core knows (issue #13): each one's model number in
// its Board Identity, and the version of its IO Expander register map. A model
// number is fixed forever. Sources, LEDs, fans and Sensors are added with the
// Thermal and Power Services (issue #52).
#pragma once
#include <cstddef>
#include <cstdint>

#include "io_boards/p0004_pcb_002/io_expander_regs.h"

namespace gte {

enum class IoBoardModel : uint16_t { kP0004Pcb002 = 2 };

struct IoBoardDefinition {
  IoBoardModel model;
  const char *name;
  uint8_t protocol_version;  // its IO Expander's PROTOCOL_VERSION
};

constexpr IoBoardDefinition kIoBoards[] = {
    {IoBoardModel::kP0004Pcb002, "P0004-PCB-002",
     io_expander::p0004_pcb_002::PROTOCOL_VERSION},
};

// The definition of a model, or nullptr if this Core doesn't know it.
inline const IoBoardDefinition *FindIoBoard(uint16_t model) {
  for (const IoBoardDefinition &d : kIoBoards)
    if (static_cast<uint16_t>(d.model) == model) return &d;
  return nullptr;
}

}  // namespace gte
