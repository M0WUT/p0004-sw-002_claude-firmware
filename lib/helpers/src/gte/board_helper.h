// The Board Helper (issues #13, #36): reads the Board Identities once, before
// any Service initialises, and tells Services which IO Board and Instrument
// Board are fitted. Anything wrong with a fitted Board is a Fatal Error; a
// missing one is "not fitted", unless the Application needs it.
//
// A Board Identity is 12 bytes at the start of a write-protected EEPROM with
// 8-bit addressing (docs/board-identity.md): "GIO", format version, model
// (uint16), hardware revision, serial number (uint32), CRC-8. Multi-byte values
// are little-endian. The EEPROM must be a 24AA025 type, whose address pins
// work: a plain 24AA02 would answer at every address from 0x50 to 0x57.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/i2c_bus.h"
#include "io_boards/io_board_models.h"

namespace gte {

constexpr char kNotFitted[] = "not fitted";
constexpr uint8_t kIoBoardIdentityAddress = 0x51;
constexpr uint8_t kInstrumentBoardIdentityAddress = 0x52;

struct BoardIdentity {
  bool fitted = false;
  uint16_t model = 0;
  uint8_t revision = 0;
  uint32_t serial = 0;
};

// An IO Expander firmware version.
struct FirmwareVersion {
  uint8_t major = 0;
  uint8_t minor = 0;
};

// One kind of Board an Application accepts. It needs a Board that matches at
// least one of its entries; an empty list means it doesn't need one.
struct AcceptedIoBoard {
  IoBoardModel model;
  uint8_t min_revision;
  FirmwareVersion min_firmware;
};
struct AcceptedInstrumentBoard {
  uint16_t model;
  const char *name;
};
struct IoBoardList {
  const AcceptedIoBoard *items = nullptr;
  size_t count = 0;
};
struct InstrumentBoardList {
  const AcceptedInstrumentBoard *items = nullptr;
  size_t count = 0;
};

class BoardHelper {
 public:
  // Read both Boards. Fatal Error if a fitted one can't be read, has an invalid
  // identity, or is an IO Board this Core doesn't know or can't talk to.
  void Begin(I2CBus *bus);
  // Fatal Error unless the Boards fitted are ones the Application accepts.
  void CheckAccepted(const char *application, IoBoardList io,
                     InstrumentBoardList instrument);

  const BoardIdentity &io_board() const { return io_; }
  const BoardIdentity &instrument_board() const { return instrument_; }
  FirmwareVersion io_board_firmware() const { return io_firmware_; }
  // Core's definition of the fitted IO Board, or nullptr if none is fitted.
  const IoBoardDefinition *io_board_definition() const { return io_def_; }
  // The fitted IO Board's IO Expander (only meaningful when one is fitted).
  I2CDevice io_expander() const {
    return I2CDevice(bus_, io_expander::IO_EXPANDER_ADDR);
  }
  // What is fitted, as text: a name ("P0004-PCB-002") or "Model n".
  const char *io_board_name() const { return io_name_; }
  const char *instrument_board_name() const { return instrument_name_; }

 private:
  void CheckIoExpander(I2CBus *bus);
  BoardIdentity io_;
  BoardIdentity instrument_;
  FirmwareVersion io_firmware_;
  const IoBoardDefinition *io_def_ = nullptr;
  I2CBus *bus_ = nullptr;
  const char *io_name_ = kNotFitted;
  char instrument_name_[32] = "not fitted";
};

}  // namespace gte
