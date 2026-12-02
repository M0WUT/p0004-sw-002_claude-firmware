// I2C buses, each with a mutex (issue #10: one mutex per shared resource,
// inside the code that owns it), and the devices on them.
#pragma once
#include <cstddef>
#include <cstdint>

class TwoWire;

namespace gte {

class I2CBus {
 public:
  static constexpr uint8_t kFirstAddress =
      0x08;  // 7-bit; the rest are reserved
  static constexpr uint8_t kLastAddress = 0x77;
  static constexpr size_t kMaxFound = kLastAddress - kFirstAddress + 1;

  // `name` is the controller's, e.g. "I2C4": Fatal Errors use it.
  I2CBus(const char *name, uint32_t sda, uint32_t scl, uint32_t hz = 400000)
      : name_(name), sda_(sda), scl_(scl), hz_(hz) {}
  void Begin();
  // Restart the controller after a failed transfer. A NACK on a transfer that
  // ends without a STOP leaves the HAL busy, and every later transfer failing.
  void Recover();
  void Lock();
  void Unlock();

  // Does the device ACK its address right now? A bus fault reads as false too
  // (the HAL doesn't tell them apart): see Idle().
  bool Probe(uint8_t address);
  bool Idle();  // do both lines go high within 1 ms?
  // What Scan() returns instead of a count. On such a bus it doesn't probe:
  // each transfer could wait 100 ms, or see an ACK that isn't there.
  static constexpr int kNoPullUps = -1;  // a line is floating
  static constexpr int kStuck = -2;      // a line is held low
  // Fill `found` with the addresses that ACK, lowest first. Returns how many,
  // or one of the above.
  int Scan(uint8_t found[kMaxFound]);

  const char *name() const { return name_; }
  TwoWire *wire() { return wire_; }

 private:
  void SetPull(
      uint32_t pull);  // the internal pull-ups or -downs (LL_GPIO_PULL_x)
  const char *name_;
  uint32_t sda_, scl_, hz_;
  TwoWire *wire_ = nullptr;
  void *mutex_ = nullptr;
};

enum class ByteOrder : uint8_t { kMsbFirst, kLsbFirst };

class I2CDevice {
 public:
  // `reg_bytes`: size of a register address, 1 or 2 (MSB first on the wire).
  I2CDevice(I2CBus *bus, uint8_t address, uint8_t reg_bytes = 1)
      : bus_(bus), address_(address), reg_bytes_(reg_bytes) {}
  uint8_t address() const { return address_; }
  bool Probe() { return bus_->Probe(address_); }

  // For callers that handle failure themselves: `len`, or -1 on a NACK or short
  // transfer / false on any failure.
  int ReadBytes(uint16_t reg, uint8_t *data, size_t len);
  bool WriteBytes(uint16_t reg, const uint8_t *data, size_t len);
  // ReadBytes for the Fatal Error loop, where interrupts are masked and the
  // scheduler is stopped: it drives the controller's registers directly, with
  // loop-count timeouts, and takes no lock. On a failure it resets the
  // controller, so the next try starts clean.
  int ReadBytesPolled(uint16_t reg, uint8_t *data, size_t len);

  // A failure is a Fatal Error (issue #13).
  uint8_t Read8(uint16_t reg);
  uint16_t Read16(uint16_t reg, ByteOrder order);
  void Write8(uint16_t reg, uint8_t value);
  void Write16(uint16_t reg, uint16_t value, ByteOrder order);

 protected:
  I2CBus *bus_;
  uint8_t address_;
  uint8_t reg_bytes_;

 private:
  void PutReg(uint16_t reg);
  void Failed(bool read, uint16_t reg);
};

}  // namespace gte
