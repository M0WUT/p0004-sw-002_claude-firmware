#include "gte/power_service.h"

#include <cstdio>

#include "gte/board_helper.h"
#include "gte/core_errors.h"
#include "gte/gte.h"
#include "gte/ina3221.h"
#include "gte/scpi.h"
#include GTE_LCD_BOARD_DEFINITION

namespace gte {

static PowerService g_power;
PowerService &power() { return g_power; }

namespace regs = io_expander::p0004_pcb_002;

namespace {

const char *const kSourceNames[regs::SOURCE_COUNT] = {"barrel", "Powerpole",
                                                      "USB-PD", "PoE"};
const char *const kUsbPdStates[] = {"no VBUS", "negotiating", "failed",
                                    "contract"};
const char *const kPoeStates[] = {"not present", "detecting", "failed",
                                  "powered"};

const char *Name(const char *const *names, size_t count, uint8_t i) {
  return i < count ? names[i] : "unknown";
}

}  // namespace

void PowerService::Initialise() {
  const IoBoardDefinition *io = boards().io_board_definition();
  const PowerChannelList lists[] = {
      lcd_board::PowerChannels(), io ? io->power_channels : PowerChannelList{}};
  static const char *const kQuantity[3][2] = {
      {"Voltage", "voltage"}, {"Current", "current"}, {"Power", "power"}};
  for (const PowerChannelList &list : lists)
    for (size_t i = 0; i < list.count && channel_count_ < kMaxChannels; i++) {
      Channel &c = channels_[channel_count_++];
      c.def = &list.items[i];
      for (size_t q = 0; q < 3; q++) {
        snprintf(c.ids[q], sizeof(c.ids[q]), "%s%s", c.def->id,
                 kQuantity[q][0]);
        snprintf(c.labels[q], sizeof(c.labels[q]), "%s %s", c.def->label,
                 kQuantity[q][1]);
      }
    }
  Tick();
}

// The only IO Board model so far has this power register map.
bool PowerService::HasSources() const {
  const IoBoardDefinition *io = boards().io_board_definition();
  return io && io->model == IoBoardModel::kP0004Pcb002;
}

void PowerService::ReadSources() {
  if (!HasSources()) return;
  uint8_t d[regs::REG_POE_CLASS - regs::REG_SOURCE_VALID + 1];
  I2CDevice expander = boards().io_expander();
  if (expander.ReadBytes(regs::REG_SOURCE_VALID, d, sizeof(d)) < 0)
    FatalErrorf(errors::kI2cReadFailed, "I2C4 0x%02X reg 0x%02X",
                io_expander::IO_EXPANDER_ADDR, regs::REG_SOURCE_VALID);
  const auto at = [&d](uint8_t reg) { return d[reg - regs::REG_SOURCE_VALID]; };
  Sources s;
  s.valid = at(regs::REG_SOURCE_VALID);
  s.selected = at(regs::REG_SOURCE_SELECTED);
  s.usbpd_state = at(regs::REG_USBPD_STATE);
  s.usbpd_mv = static_cast<uint16_t>(at(regs::REG_USBPD_VOLTAGE_MV) |
                                     at(regs::REG_USBPD_VOLTAGE_MV + 1) << 8);
  s.usbpd_ma = static_cast<uint16_t>(at(regs::REG_USBPD_CURRENT_MA) |
                                     at(regs::REG_USBPD_CURRENT_MA + 1) << 8);
  s.poe_state = at(regs::REG_POE_STATE);
  s.poe_class = at(regs::REG_POE_CLASS);
  sources_ = s;
}

void PowerService::ReadChannels() {
  for (size_t i = 0; i < channel_count_; i++) {
    Channel &c = channels_[i];
    Ina3221 chip(&i2c_internal(), c.def->address);
    c.volts = chip.ReadBusVolts(c.def->channel);
    c.amps = chip.ReadShuntVolts(c.def->channel) / c.def->shunt_ohms;
  }
}

void PowerService::Tick() {
  Lock();
  ReadSources();
  ReadChannels();
  Unlock();
}

void PowerService::GetStatus(StatusList *list) {
  if (!HasSources()) {
    list->Text("validSources", "Valid sources", kNotFitted);
    list->Text("selectedSource", "Selected source", kNotFitted);
    list->Text("usbPdState", "USB-PD state", kNotFitted);
    list->Text("usbPdContract", "USB-PD contract", kNotFitted);
    list->Text("poeState", "PoE state", kNotFitted);
    list->Text("poeClass", "PoE class", kNotFitted);
  } else {
    const Sources &s = sources_;
    char valid[48] = "";
    size_t n = 0;
    for (uint8_t b = 0; b < regs::SOURCE_COUNT; b++)
      if (s.valid & (1u << b))
        n += snprintf(valid + n, sizeof(valid) - n, "%s%s", n ? ", " : "",
                      kSourceNames[b]);
    list->Text("validSources", "Valid sources", n ? valid : "none");
    list->Text(
        "selectedSource", "Selected source",
        s.selected < regs::SOURCE_COUNT ? kSourceNames[s.selected] : "none");
    list->Text("usbPdState", "USB-PD state",
               Name(kUsbPdStates, 4, s.usbpd_state));
    char contract[32] = "none";
    if (s.usbpd_state == static_cast<uint8_t>(regs::UsbPdState::CONTRACT))
      snprintf(contract, sizeof(contract), "%.2f V %.2f A", s.usbpd_mv / 1000.0,
               s.usbpd_ma / 1000.0);
    list->Text("usbPdContract", "USB-PD contract", contract);
    list->Text("poeState", "PoE state", Name(kPoeStates, 4, s.poe_state));
    char poe_class[4];
    snprintf(poe_class, sizeof(poe_class), "%u", s.poe_class);
    list->Text("poeClass", "PoE class", poe_class);
  }
  for (size_t i = 0; i < channel_count_; i++) {
    const Channel &c = channels_[i];
    list->Number(c.ids[0], c.labels[0], c.volts, 3, "V");
    list->Number(c.ids[1], c.labels[1], c.amps, 3, "A");
    list->Number(c.ids[2], c.labels[2], c.volts * c.amps, 3, "W");
  }
}

bool PowerService::OverrideSourceLed(uint8_t source, uint8_t value) {
  if (!HasSources()) return false;
  Lock();
  I2CDevice expander = boards().io_expander();
  expander.Write8(regs::REG_SOURCE_LED + source, value);
  const uint8_t mask = expander.Read8(regs::REG_SOURCE_LED_OVERRIDE);
  expander.Write8(regs::REG_SOURCE_LED_OVERRIDE,
                  static_cast<uint8_t>(mask | 1u << source));
  Unlock();
  return true;
}

bool PowerService::ReleaseSourceLed(uint8_t source) {
  if (!HasSources()) return false;
  Lock();
  I2CDevice expander = boards().io_expander();
  const uint8_t mask = expander.Read8(regs::REG_SOURCE_LED_OVERRIDE);
  expander.Write8(regs::REG_SOURCE_LED_OVERRIDE,
                  static_cast<uint8_t>(mask & ~(1u << source)));
  Unlock();
  return true;
}

// ------------------------------------------------------------------ SCPI

namespace {

void DiagLed(ScpiCall *c) {
  int32_t source, value;
  if (c->ExpectParams(2) &&
      c->IntegerParam(0, 0, regs::SOURCE_COUNT - 1, &source) &&
      c->IntegerParam(1, 0, 255, &value) &&
      !power().OverrideSourceLed(static_cast<uint8_t>(source),
                                 static_cast<uint8_t>(value)))
    c->Error(scpi_errors::kSettingsConflict, "No IO Board");
}

void DiagLedClear(ScpiCall *c) {
  int32_t source;
  if (c->ExpectParams(1) &&
      c->IntegerParam(0, 0, regs::SOURCE_COUNT - 1, &source) &&
      !power().ReleaseSourceLed(static_cast<uint8_t>(source)))
    c->Error(scpi_errors::kSettingsConflict, "No IO Board");
}

}  // namespace

void PowerService::RegisterScpiCommands(ScpiRegistry *r) {
  /** @scpi
   * command: DIAGnostic:POWer:LED
   * form: set
   * syntax: DIAGnostic:POWer:LED <source>,<value>
   * brief: Drive one of the IO Board's Source LEDs, in place of the IO Expander.
   * details: The value is the IO Expander's LED format: bits 0-2 red, green and blue; bits 4-5 the mode (0 steady, 1 1 Hz, 2 4 Hz, 3 0.5 Hz). Lasts until DIAGnostic:POWer:LED:CLEar, an IO Expander reset or its watchdog expiring. -221 if no IO Board is fitted.
   * param: source | integer 0-3 | 0 barrel, 1 Powerpole, 2 USB-PD, 3 PoE
   * param: value | integer 0-255 | the LED register value
   * errors: -203, -221, -222
   * group: Engineering
   * example: DIAG:POW:LED 3,20 | The PoE LED blinks blue at 1 Hz.
   */
  r->Register("DIAGnostic:POWer:LED", DiagLed, nullptr, kScpiProtected);

  /** @scpi
   * command: DIAGnostic:POWer:LED:CLEar
   * form: set
   * syntax: DIAGnostic:POWer:LED:CLEar <source>
   * brief: Hand a Source LED back to the IO Expander.
   * details: -221 if no IO Board is fitted.
   * param: source | integer 0-3 | 0 barrel, 1 Powerpole, 2 USB-PD, 3 PoE
   * errors: -203, -221, -222
   * group: Engineering
   * example: DIAG:POW:LED:CLE 3 | The PoE LED shows the PoE source's state again.
   */
  r->Register("DIAGnostic:POWer:LED:CLEar", DiagLedClear, nullptr,
              kScpiProtected);
}

}  // namespace gte
