#include "gte/w5500.h"

#include <Arduino.h>
#include <pinmap.h>

#include <cstring>

namespace gte {

namespace {

// Block select bits (BSB) of the control byte.
constexpr uint8_t kCommon = 0;
constexpr uint8_t SocketRegs(uint8_t s) { return 1 + 4 * s; }
constexpr uint8_t SocketTx(uint8_t s) { return 2 + 4 * s; }
constexpr uint8_t SocketRx(uint8_t s) { return 3 + 4 * s; }

// Common registers
constexpr uint16_t kGar = 0x0001, kSubr = 0x0005, kShar = 0x0009,
                   kSipr = 0x000F, kPhyCfg = 0x002E, kVersionReg = 0x0039;
// Socket registers
constexpr uint16_t kMr = 0x00, kCr = 0x01, kIr = 0x02, kSr = 0x03, kPort = 0x04,
                   kDipr = 0x0C, kDport = 0x10, kTxFsr = 0x20, kTxWr = 0x24,
                   kRxRsr = 0x26, kRxRd = 0x28, kKpalvtr = 0x2F;

// Each socket's send buffer, as after a reset
constexpr uint16_t kTxBytes = 2048;

constexpr uint8_t kModeTcp = 0x21;  // TCP, no delayed ACK
constexpr uint8_t kModeUdp = 0x02;
constexpr uint8_t kCmdOpen = 0x01, kCmdListen = 0x02, kCmdConnect = 0x04,
                  kCmdDiscon = 0x08, kCmdClose = 0x10, kCmdSend = 0x20,
                  kCmdRecv = 0x40;
constexpr uint8_t kIrSendOk = 0x10, kIrTimeout = 0x08;
constexpr uint8_t kKeepAlive5s = 2;  // x 5 s
constexpr size_t kSpiInFlight = 8;   // in flight; SPI2's FIFO holds 16 bytes

}  // namespace

uint8_t W5500::Begin() {
  pinMode(GTE_PIN_W5500_CS, OUTPUT);
  digitalWrite(GTE_PIN_W5500_CS, HIGH);
  pinmap_pinout(digitalPinToPinName(GTE_PIN_W5500_MISO), PinMap_SPI_MISO);
  pinmap_pinout(digitalPinToPinName(GTE_PIN_W5500_MOSI), PinMap_SPI_MOSI);
  pinmap_pinout(digitalPinToPinName(GTE_PIN_W5500_SCLK), PinMap_SPI_SCLK);

  // SPI2, mode 0, MSB first, 8-bit full duplex; CS is a GPIO. AFCNTR keeps the
  // pins driven between transfers.
  __HAL_RCC_SPI2_CLK_ENABLE();
  __HAL_RCC_SPI2_FORCE_RESET();
  __HAL_RCC_SPI2_RELEASE_RESET();
  spi_hz_ = HAL_RCCEx_GetPeriphCLKFreq(RCC_PERIPHCLK_SPI2) / 2;
  uint32_t mbr = 0;
  while (spi_hz_ > kMaxSpiHz && mbr < 7) {
    spi_hz_ /= 2;
    mbr++;
  }
  SPI2->CR1 = SPI_CR1_SSI;
  SPI2->CFG1 = (mbr << SPI_CFG1_MBR_Pos) | (7u << SPI_CFG1_DSIZE_Pos);
  SPI2->CFG2 = SPI_CFG2_MASTER | SPI_CFG2_SSM | SPI_CFG2_AFCNTR;

  pinMode(GTE_PIN_W5500_RST, OUTPUT);
  digitalWrite(GTE_PIN_W5500_RST, LOW);
  delay(2);
  digitalWrite(GTE_PIN_W5500_RST, HIGH);
  delay(10);
  return Read8(kVersionReg, kCommon);
}

void W5500::Transfer(uint16_t addr, uint8_t control, uint8_t *data, size_t size,
                     bool write) {
  const uint8_t header[3] = {static_cast<uint8_t>(addr >> 8),
                             static_cast<uint8_t>(addr), control};
  const size_t total = sizeof(header) + size;
  digitalWrite(GTE_PIN_W5500_CS, LOW);
  SPI2->CR2 = total;
  SPI2->CR1 |= SPI_CR1_SPE;
  SPI2->CR1 |= SPI_CR1_CSTART;
  size_t sent = 0, got = 0;
  while (got < total) {
    // A few bytes in flight at most, so being preempted can't overrun the FIFO.
    if (sent < total && sent - got < kSpiInFlight && (SPI2->SR & SPI_SR_TXP)) {
      uint8_t v = 0;
      if (sent < sizeof(header))
        v = header[sent];
      else if (write)
        v = data[sent - sizeof(header)];
      *reinterpret_cast<volatile uint8_t *>(&SPI2->TXDR) = v;
      sent++;
    }
    if (SPI2->SR & SPI_SR_RXP) {
      const uint8_t v = *reinterpret_cast<volatile uint8_t *>(&SPI2->RXDR);
      if (!write && got >= sizeof(header)) data[got - sizeof(header)] = v;
      got++;
    }
  }
  while (!(SPI2->SR & SPI_SR_EOT)) {
  }
  SPI2->IFCR = 0xFF8;  // every clearable flag
  SPI2->CR1 &= ~SPI_CR1_SPE;
  digitalWrite(GTE_PIN_W5500_CS, HIGH);
}

void W5500::Read(uint16_t addr, uint8_t block, uint8_t *data, size_t size) {
  Transfer(addr, static_cast<uint8_t>(block << 3), data, size, false);
}

void W5500::Write(uint16_t addr, uint8_t block, const uint8_t *data,
                  size_t size) {
  Transfer(addr, static_cast<uint8_t>((block << 3) | 4),
           const_cast<uint8_t *>(data), size, true);
}

uint8_t W5500::Read8(uint16_t addr, uint8_t block) {
  uint8_t v;
  Read(addr, block, &v, 1);
  return v;
}

uint16_t W5500::Read16(uint16_t addr, uint8_t block) {
  uint8_t v[2];
  Read(addr, block, v, 2);
  return static_cast<uint16_t>((v[0] << 8) | v[1]);
}

// A register the W5500 may be changing: read until two reads agree.
uint16_t W5500::ReadStable16(uint16_t addr, uint8_t block) {
  uint16_t a = Read16(addr, block);
  for (;;) {
    const uint16_t b = Read16(addr, block);
    if (a == b) return a;
    a = b;
  }
}

void W5500::Write8(uint16_t addr, uint8_t block, uint8_t v) {
  Write(addr, block, &v, 1);
}

void W5500::Write16(uint16_t addr, uint8_t block, uint16_t v) {
  const uint8_t b[2] = {static_cast<uint8_t>(v >> 8), static_cast<uint8_t>(v)};
  Write(addr, block, b, 2);
}

void W5500::SetMac(const uint8_t mac[6]) { Write(kShar, kCommon, mac, 6); }

void W5500::SetAddress(const uint8_t ip[4], const uint8_t mask[4],
                       const uint8_t gateway[4]) {
  Write(kGar, kCommon, gateway, 4);
  Write(kSubr, kCommon, mask, 4);
  Write(kSipr, kCommon, ip, 4);
}

bool W5500::LinkUp() { return Read8(kPhyCfg, kCommon) & 1; }

void W5500::SetPhyPower(bool on) {
  // OPMD (configure from OPMDC), OPMDC = all capable / power down; the mode is
  // taken on a PHY reset (bit 7 low, then high).
  const uint8_t mode = 0x40 | ((on ? 7 : 6) << 3);
  Write8(kPhyCfg, kCommon, mode);
  Write8(kPhyCfg, kCommon, 0x80 | mode);
}

void W5500::Command(uint8_t s, uint8_t cmd) {
  Write8(kCr, SocketRegs(s), cmd);
  // The W5500 clears it as it accepts the command, within microseconds.
  for (int i = 0; i < 1000 && Read8(kCr, SocketRegs(s)); i++) {
  }
}

W5500::SocketState W5500::State(uint8_t s) {
  return static_cast<SocketState>(Read8(kSr, SocketRegs(s)));
}

void W5500::Close(uint8_t s) {
  Command(s, kCmdClose);
  Write8(kIr, SocketRegs(s), 0xFF);
  sending_[s] = false;
}

void W5500::Disconnect(uint8_t s) { Command(s, kCmdDiscon); }

bool W5500::OpenUdp(uint8_t s, uint16_t port) {
  Close(s);
  Write8(kMr, SocketRegs(s), kModeUdp);
  Write16(kPort, SocketRegs(s), port);
  Command(s, kCmdOpen);
  return State(s) == kUdp;
}

bool W5500::Listen(uint8_t s, uint16_t port) {
  Close(s);
  Write8(kMr, SocketRegs(s), kModeTcp);
  Write16(kPort, SocketRegs(s), port);
  Write8(kKpalvtr, SocketRegs(s), kKeepAlive5s);
  Command(s, kCmdOpen);
  if (State(s) != kInit) return false;
  Command(s, kCmdListen);
  return State(s) == kListen;
}

bool W5500::Connect(uint8_t s, uint16_t local_port, const uint8_t ip[4],
                    uint16_t port) {
  Close(s);
  Write8(kMr, SocketRegs(s), kModeTcp);
  Write16(kPort, SocketRegs(s), local_port);
  Write8(kKpalvtr, SocketRegs(s), kKeepAlive5s);
  Command(s, kCmdOpen);
  if (State(s) != kInit) return false;
  Write(kDipr, SocketRegs(s), ip, 4);
  Write16(kDport, SocketRegs(s), port);
  Command(s, kCmdConnect);
  return true;
}

void W5500::Peer(uint8_t s, uint8_t ip[4]) {
  Read(kDipr, SocketRegs(s), ip, 4);
}

size_t W5500::Available(uint8_t s) {
  return ReadStable16(kRxRsr, SocketRegs(s));
}

size_t W5500::Read(uint8_t s, uint8_t *buf, size_t size) {
  size_t n = Available(s);
  if (n > size) n = size;
  if (!n) return 0;
  const uint16_t at = Read16(kRxRd, SocketRegs(s));
  Read(at, SocketRx(s), buf, n);
  Write16(kRxRd, SocketRegs(s), static_cast<uint16_t>(at + n));
  Command(s, kCmdRecv);
  return n;
}

void W5500::Queue(uint8_t s, const uint8_t *buf, size_t size) {
  const uint16_t at = Read16(kTxWr, SocketRegs(s));
  Write(at, SocketTx(s), buf, size);
  Write16(kTxWr, SocketRegs(s), static_cast<uint16_t>(at + size));
  Write8(kIr, SocketRegs(s), kIrSendOk | kIrTimeout);
  Command(s, kCmdSend);
}

size_t W5500::Write(uint8_t s, const uint8_t *buf, size_t size) {
  if (sending_[s] && !(Read8(kIr, SocketRegs(s)) & kIrSendOk)) return 0;
  sending_[s] = false;
  const size_t room = ReadStable16(kTxFsr, SocketRegs(s));
  const size_t n = size < room ? size : room;
  if (!n) return 0;
  Queue(s, buf, n);
  sending_[s] = true;
  return n;
}

bool W5500::Drained(uint8_t s) {
  return ReadStable16(kTxFsr, SocketRegs(s)) == kTxBytes;
}

size_t W5500::ReceiveFrom(uint8_t s, uint8_t *buf, size_t size, uint8_t ip[4],
                          uint16_t *port) {
  const size_t waiting = Available(s);
  if (waiting < 8) return 0;
  const uint16_t at = Read16(kRxRd, SocketRegs(s));
  uint8_t h[8];  // the W5500's own header: source address, port, length
  Read(at, SocketRx(s), h, sizeof(h));
  memcpy(ip, h, 4);
  *port = static_cast<uint16_t>((h[4] << 8) | h[5]);
  const size_t len = static_cast<size_t>((h[6] << 8) | h[7]);
  const size_t n = len < size ? len : size;
  if (n) Read(static_cast<uint16_t>(at + 8), SocketRx(s), buf, n);
  Write16(kRxRd, SocketRegs(s), static_cast<uint16_t>(at + 8 + len));
  Command(s, kCmdRecv);
  return n;
}

void W5500::SendTo(uint8_t s, const uint8_t ip[4], uint16_t port,
                   const uint8_t *buf, size_t size) {
  Write(kDipr, SocketRegs(s), ip, 4);
  Write16(kDport, SocketRegs(s), port);
  Queue(s, buf, size);
}

}  // namespace gte
