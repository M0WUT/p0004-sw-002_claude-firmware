#include "gte/board_helper.h"

#include <cinttypes>
#include <cstdarg>
#include <cstdio>
#include <cstring>

#include "gte/core_errors.h"
#include "gte/crc8.h"
#include "gte/fatal.h"
#include "gte/gte.h"

namespace gte {

namespace {

constexpr char kSource[] = "BoardHelper";
constexpr uint8_t kFormat = 1;

[[noreturn]] void Fail(const ErrorCode &code, const char *fmt, ...)
    __attribute__((format(printf, 2, 3)));
void Fail(const ErrorCode &code, const char *fmt, ...) {
  char text[120];
  va_list a;
  va_start(a, fmt);
  vsnprintf(text, sizeof(text), fmt, a);
  va_end(a);
  Fatal(kSource, code, text);
}

// Append to `buf`, keeping it terminated.
void Append(char *buf, size_t size, const char *fmt, ...)
    __attribute__((format(printf, 3, 4)));
void Append(char *buf, size_t size, const char *fmt, ...) {
  const size_t n = strlen(buf);
  va_list a;
  va_start(a, fmt);
  vsnprintf(buf + n, size - n, fmt, a);
  va_end(a);
}

BoardIdentity ReadIdentity(I2CBus *bus, uint8_t address, const char *board) {
  BoardIdentity id;
  I2CDevice eeprom(bus, address);
  uint8_t d[12];
  const bool acked = eeprom.Probe();
  if (!acked && bus->Idle()) return id;  // nothing there, on a working bus
  if (!acked || eeprom.ReadBytes(0, d, sizeof(d)) < 0)
    Fail(errors::kI2cReadFailed, "%s identity (%s 0x%02X reg 0x00)", board,
         bus->name(), address);
  if (memcmp(d, "GIO", 3) != 0)
    Fail(errors::kBoardIdentityInvalid, "%s: no \"GIO\" header", board);
  if (d[3] != kFormat)
    Fail(errors::kBoardIdentityInvalid, "%s: unknown format %u", board, d[3]);
  if (Crc8(d, 11) != d[11])
    Fail(errors::kBoardIdentityInvalid, "%s: CRC failed", board);
  id.fitted = true;
  id.model = static_cast<uint16_t>(d[4] | d[5] << 8);
  id.revision = d[6];
  id.serial = static_cast<uint32_t>(d[7]) | static_cast<uint32_t>(d[8]) << 8 |
              static_cast<uint32_t>(d[9]) << 16 |
              static_cast<uint32_t>(d[10]) << 24;
  return id;
}

void Report(const char *board, const char *name, const BoardIdentity &id,
            const char *extra) {
  char line[96];
  if (id.fitted)
    snprintf(line, sizeof(line), "%s: %s revision %u serial %" PRIu32 "%s",
             board, name, id.revision, id.serial, extra);
  else
    snprintf(line, sizeof(line), "%s: %s", board, kNotFitted);
  HelperLog(kSource, LogLevel::kInfo, line);
}

bool AtLeast(FirmwareVersion have, FirmwareVersion want) {
  return have.major > want.major ||
         (have.major == want.major && have.minor >= want.minor);
}

}  // namespace

void BoardHelper::Begin(I2CBus *bus) {
  bus_ = bus;
  io_ = ReadIdentity(bus, kIoBoardIdentityAddress, "IO Board");
  char firmware[24] = "";
  if (io_.fitted) {
    CheckIoExpander(bus);
    snprintf(firmware, sizeof(firmware), " firmware %u.%u", io_firmware_.major,
             io_firmware_.minor);
  }
  Report("IO Board", io_name_, io_, firmware);
  instrument_ =
      ReadIdentity(bus, kInstrumentBoardIdentityAddress, "Instrument Board");
  if (instrument_.fitted)
    snprintf(instrument_name_, sizeof(instrument_name_), "Model %u",
             instrument_.model);
  Report("Instrument Board", instrument_name_, instrument_, "");
}

void BoardHelper::CheckIoExpander(I2CBus *bus) {
  const IoBoardDefinition *def = FindIoBoard(io_.model);
  if (!def) Fail(errors::kIoBoardUnknown, "model %u", io_.model);
  io_def_ = def;
  io_name_ = def->name;
  I2CDevice expander(bus, io_expander::IO_EXPANDER_ADDR);
  const uint8_t id = expander.Read8(io_expander::REG_ID);
  if (id != io_expander::ID_VALUE)
    Fail(errors::kIoExpanderWrongId, "ID 0x%02X, not 0x%02X", id,
         io_expander::ID_VALUE);
  const uint8_t protocol = expander.Read8(io_expander::REG_PROTOCOL_VERSION);
  if (protocol != def->protocol_version)
    Fail(errors::kIoExpanderProtocol, "%s has %u, this firmware needs %u",
         def->name, protocol, def->protocol_version);
  io_firmware_.major = expander.Read8(io_expander::REG_FW_VERSION_MAJOR);
  io_firmware_.minor = expander.Read8(io_expander::REG_FW_VERSION_MINOR);
}

void BoardHelper::CheckAccepted(const char *application, IoBoardList io,
                                InstrumentBoardList instrument) {
  bool ok = io.count == 0;
  for (size_t i = 0; i < io.count && !ok; i++) {
    const AcceptedIoBoard &a = io.items[i];
    ok = io_.fitted && io_.model == static_cast<uint16_t>(a.model) &&
         io_.revision >= a.min_revision &&
         AtLeast(io_firmware_, a.min_firmware);
  }
  if (!ok) {
    char text[200] = "found ";
    if (io_.fitted)
      Append(text, sizeof(text), "%s rev %u fw %u.%u", io_name_, io_.revision,
             io_firmware_.major, io_firmware_.minor);
    else
      Append(text, sizeof(text), "none");
    Append(text, sizeof(text), "; %s needs ", application);
    for (size_t i = 0; i < io.count; i++) {
      const AcceptedIoBoard &a = io.items[i];
      const IoBoardDefinition *def =
          FindIoBoard(static_cast<uint16_t>(a.model));
      Append(text, sizeof(text), "%s%s rev %u fw %u.%u", i ? " or " : "",
             def ? def->name : "?", a.min_revision, a.min_firmware.major,
             a.min_firmware.minor);
    }
    Fatal(kSource, errors::kIoBoardNotAccepted, text);
  }

  ok = instrument.count == 0;
  for (size_t i = 0; i < instrument.count && !ok; i++) {
    ok = instrument_.fitted && instrument_.model == instrument.items[i].model;
    if (ok)
      snprintf(instrument_name_, sizeof(instrument_name_), "%s",
               instrument.items[i].name);
  }
  if (!ok) {
    char text[200];
    snprintf(text, sizeof(text), "found %s; %s needs ",
             instrument_.fitted ? instrument_name_ : "none", application);
    for (size_t i = 0; i < instrument.count; i++)
      Append(text, sizeof(text), "%s%s", i ? " or " : "",
             instrument.items[i].name);
    Fatal(kSource, errors::kInstrumentBoardNotAccepted, text);
  }
}

}  // namespace gte
