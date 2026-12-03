// The W5500 Ethernet controller on SPI2 (issue #46): registers, PHY, and its
// eight hardware sockets. Polled, and nothing here waits for the network, so
// every call returns in well under a millisecond (Begin() excepted).
//
// Not safe to call from two tasks: the NETWORK Service owns it and its mutex.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

class W5500 {
 public:
  static constexpr uint8_t kSockets = 8;
  static constexpr uint8_t kVersion = 4;             // VERSIONR of every W5500
  static constexpr uint32_t kMaxSpiHz = 14'000'000;  // sw-001's setting

  // Sn_SR
  enum SocketState : uint8_t {
    kClosed = 0x00,
    kInit = 0x13,
    kListen = 0x14,
    kSynSent = 0x15,
    kEstablished = 0x17,
    kCloseWait = 0x1C,
    kUdp = 0x22,
  };

  // Pins, SPI2 and a hardware reset. Returns the version register.
  uint8_t Begin();
  uint32_t spi_hz() const { return spi_hz_; }

  void SetMac(const uint8_t mac[6]);
  void SetAddress(const uint8_t ip[4], const uint8_t mask[4],
                  const uint8_t gateway[4]);
  bool LinkUp();
  void SetPhyPower(bool on);  // off: the link really drops

  SocketState State(uint8_t s);
  bool OpenUdp(uint8_t s, uint16_t port);
  bool Listen(uint8_t s, uint16_t port);  // TCP, with keep-alive
  // TCP: start connecting from `local_port` to ip:port, with keep-alive. False
  // if the socket wouldn't open; then State() says how it goes (kSynSent, then
  // kEstablished, or kClosed if refused or timed out).
  bool Connect(uint8_t s, uint16_t local_port, const uint8_t ip[4],
               uint16_t port);
  void Disconnect(uint8_t s);  // TCP: FIN
  void Close(uint8_t s);       // at once, without telling the peer
  void Peer(uint8_t s, uint8_t ip[4]);

  size_t Available(uint8_t s);
  // TCP: up to `size` bytes; 0 if none.
  size_t Read(uint8_t s, uint8_t *buf, size_t size);
  // TCP: queue up to `size` bytes; 0 while the last send is still going out.
  size_t Write(uint8_t s, const uint8_t *buf, size_t size);
  // TCP: the peer has acknowledged everything written.
  bool Drained(uint8_t s);

  // UDP: one datagram; its length (cut to `size`), or 0 if there is none.
  size_t ReceiveFrom(uint8_t s, uint8_t *buf, size_t size, uint8_t ip[4],
                     uint16_t *port);
  void SendTo(uint8_t s, const uint8_t ip[4], uint16_t port, const uint8_t *buf,
              size_t size);

 private:
  void Transfer(uint16_t addr, uint8_t control, uint8_t *data, size_t size,
                bool write);
  void Read(uint16_t addr, uint8_t block, uint8_t *data, size_t size);
  void Write(uint16_t addr, uint8_t block, const uint8_t *data, size_t size);
  uint8_t Read8(uint16_t addr, uint8_t block);
  uint16_t Read16(uint16_t addr, uint8_t block);
  uint16_t ReadStable16(uint16_t addr, uint8_t block);
  void Write8(uint16_t addr, uint8_t block, uint8_t v);
  void Write16(uint16_t addr, uint8_t block, uint16_t v);
  void Command(uint8_t s, uint8_t cmd);
  void Queue(uint8_t s, const uint8_t *buf, size_t size);

  uint32_t spi_hz_ = 0;
  bool sending_[kSockets] = {};
};

}  // namespace gte
