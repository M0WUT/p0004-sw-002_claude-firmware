#include "gte/i2c_bus.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>
#include <Wire.h>
#include <semphr.h>

#include <cstdio>

#include "gte/core_errors.h"
#include "gte/fatal.h"

namespace gte {

void I2CBus::Begin() {
  wire_ = new TwoWire(sda_, scl_);
  wire_->begin();
  wire_->setClock(hz_);
  mutex_ = xSemaphoreCreateRecursiveMutex();
}

void I2CBus::Recover() {
  Lock();
  wire_->end();
  wire_->begin();
  wire_->setClock(hz_);
  Unlock();
}

void I2CBus::Lock() {
  if (mutex_ && xTaskGetSchedulerState() == taskSCHEDULER_RUNNING)
    xSemaphoreTakeRecursive(static_cast<SemaphoreHandle_t>(mutex_),
                            portMAX_DELAY);
}

void I2CBus::Unlock() {
  if (mutex_ && xTaskGetSchedulerState() == taskSCHEDULER_RUNNING)
    xSemaphoreGiveRecursive(static_cast<SemaphoreHandle_t>(mutex_));
}

bool I2CBus::Probe(uint8_t address) {
  Lock();
  wire_->beginTransmission(address);
  bool ok = wire_->endTransmission() == 0;
  Unlock();
  return ok;
}

bool I2CBus::Idle() {
  const uint32_t start = micros();
  do {
    if (digitalRead(sda_) == HIGH && digitalRead(scl_) == HIGH) return true;
  } while (micros() - start < 1000);
  return false;
}

void I2CBus::SetPull(uint32_t pull) {
  for (uint32_t pin : {sda_, scl_}) {
    const PinName p = digitalPinToPinName(pin);
    LL_GPIO_SetPinPull(get_GPIO_Port(STM_PORT(p)), STM_LL_GPIO_PIN(p), pull);
  }
}

int I2CBus::Scan(uint8_t found[kMaxFound]) {
  int n = 0;
  Lock();
  // The internal pulls (about 40 k) lose to real pull-ups and to a short, but
  // not to a floating line.
  SetPull(LL_GPIO_PULL_DOWN);
  delayMicroseconds(200);
  if (!Idle()) {
    SetPull(LL_GPIO_PULL_UP);
    n = Idle() ? kNoPullUps : kStuck;
  }
  SetPull(LL_GPIO_PULL_NO);
  for (uint8_t a = kFirstAddress; a <= kLastAddress && n >= 0; a++) {
    if (!Idle())
      n = kStuck;
    else if (Probe(a))
      found[n++] = a;
  }
  Unlock();
  return n;
}

void I2CDevice::PutReg(uint16_t reg) {
  TwoWire *w = bus_->wire();
  if (reg_bytes_ == 2) w->write(static_cast<uint8_t>(reg >> 8));
  w->write(static_cast<uint8_t>(reg));
}

int I2CDevice::ReadBytes(uint16_t reg, uint8_t *data, size_t len) {
  bus_->Lock();
  TwoWire *w = bus_->wire();
  w->beginTransmission(address_);
  PutReg(reg);
  bool ok = w->endTransmission(false) == 0;
  if (ok) {
    size_t got = w->requestFrom(static_cast<uint16_t>(address_),
                                static_cast<size_t>(len), true);
    ok = got == len && w->readBytes(data, len) == len;
  }
  if (!ok) bus_->Recover();
  bus_->Unlock();
  return ok ? static_cast<int>(len) : -1;
}

bool I2CDevice::WriteBytes(uint16_t reg, const uint8_t *data, size_t len) {
  bus_->Lock();
  TwoWire *w = bus_->wire();
  w->beginTransmission(address_);
  PutReg(reg);
  size_t n = w->write(data, len);
  bool ok = w->endTransmission() == 0 && n == len;
  if (!ok) bus_->Recover();
  bus_->Unlock();
  return ok;
}

// Wait for any of `flags` in ISR; false on a NACK or after about 10 ms.
static bool WaitFlags(I2C_TypeDef *i2c, uint32_t flags) {
  for (uint32_t guard = 0; guard < 2000000; guard++) {
    const uint32_t isr = i2c->ISR;
    if (isr & I2C_ISR_NACKF) return false;
    if (isr & flags) return true;
  }
  return false;
}

int I2CDevice::ReadBytesPolled(uint16_t reg, uint8_t *data, size_t len) {
  I2C_TypeDef *i2c = bus_->wire()->getHandle()->Instance;
  if (len == 0 || len > 255) return -1;
  bool ok = true;
  for (uint32_t guard = 0; i2c->ISR & I2C_ISR_BUSY; guard++)
    if (guard > 2000000) ok = false;
  const uint32_t address = static_cast<uint32_t>(address_) << 1;
  if (ok) {
    i2c->ICR = I2C_ICR_STOPCF | I2C_ICR_NACKCF;
    // The register address, then a repeated START for the read.
    i2c->CR2 = address |
               (static_cast<uint32_t>(reg_bytes_) << I2C_CR2_NBYTES_Pos) |
               I2C_CR2_START;
    for (uint8_t i = 0; i < reg_bytes_ && ok; i++) {
      ok = WaitFlags(i2c, I2C_ISR_TXIS);
      if (ok)
        i2c->TXDR = static_cast<uint8_t>(reg >> (8 * (reg_bytes_ - 1 - i)));
    }
    ok = ok && WaitFlags(i2c, I2C_ISR_TC);
  }
  if (ok) {
    i2c->CR2 = address | I2C_CR2_RD_WRN |
               (static_cast<uint32_t>(len) << I2C_CR2_NBYTES_Pos) |
               I2C_CR2_AUTOEND | I2C_CR2_START;
    for (size_t i = 0; i < len && ok; i++) {
      ok = WaitFlags(i2c, I2C_ISR_RXNE);
      if (ok) data[i] = static_cast<uint8_t>(i2c->RXDR);
    }
    ok = ok && WaitFlags(i2c, I2C_ISR_STOPF);
  }
  if (!ok) {
    // PE low for at least 3 APB cycles resets the controller's state machine
    // (RM0433 47.4.6), dropping whatever transfer was stuck.
    i2c->CR1 &= ~I2C_CR1_PE;
    for (volatile int i = 0; i < 16; i++) {
    }
    i2c->CR1 |= I2C_CR1_PE;
  }
  i2c->ICR = I2C_ICR_STOPCF | I2C_ICR_NACKCF;
  return ok ? static_cast<int>(len) : -1;
}

void I2CDevice::Failed(bool read, uint16_t reg) {
  char where[40];
  snprintf(where, sizeof(where), "%s 0x%02X reg 0x%02X", bus_->name(), address_,
           reg);
  Fatal("I2CBus", read ? errors::kI2cReadFailed : errors::kI2cWriteFailed,
        where);
}

uint8_t I2CDevice::Read8(uint16_t reg) {
  uint8_t v = 0;
  if (ReadBytes(reg, &v, 1) < 0) Failed(true, reg);
  return v;
}

uint16_t I2CDevice::Read16(uint16_t reg, ByteOrder order) {
  uint8_t d[2] = {};
  if (ReadBytes(reg, d, 2) < 0) Failed(true, reg);
  const bool msb = order == ByteOrder::kMsbFirst;
  return static_cast<uint16_t>(d[msb ? 0 : 1] << 8 | d[msb ? 1 : 0]);
}

void I2CDevice::Write8(uint16_t reg, uint8_t value) {
  if (!WriteBytes(reg, &value, 1)) Failed(false, reg);
}

void I2CDevice::Write16(uint16_t reg, uint16_t value, ByteOrder order) {
  const uint8_t hi = static_cast<uint8_t>(value >> 8);
  const uint8_t lo = static_cast<uint8_t>(value);
  const bool msb = order == ByteOrder::kMsbFirst;
  const uint8_t d[2] = {msb ? hi : lo, msb ? lo : hi};
  if (!WriteBytes(reg, d, 2)) Failed(false, reg);
}

}  // namespace gte
