// A DHCP client (RFC 2131) on one W5500 UDP socket (issue #46). A state
// machine: Poll() never waits. The caller owns the W5500 and its address.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/w5500.h"

namespace gte {

struct DhcpLease {
  uint8_t ip[4] = {};
  uint8_t mask[4] = {};
  uint8_t gateway[4] = {};  // 0.0.0.0: none offered
  uint8_t dns[4] = {};      // 0.0.0.0: none offered
  uint8_t server[4] = {};
  uint32_t lease_s = 0;
  uint32_t t1_s = 0;  // renew, with the same server
  uint32_t t2_s = 0;  // rebind, with any server
};

class DhcpClient {
 public:
  enum class Event : uint8_t { kNone, kBound, kRenewed, kLost };

  DhcpClient(W5500 *w5500, uint8_t socket) : w5500_(w5500), socket_(socket) {}

  // Begin (again) from DISCOVER. `seed` makes the transaction ids differ.
  void Start(const uint8_t mac[6], const char *hostname, uint32_t seed);
  void Stop();
  bool running() const { return state_ != State::kStopped; }
  bool bound() const { return state_ >= State::kBound; }
  bool RenewNow();  // false if there is no lease to renew
  Event Poll(uint32_t now_ms);
  const DhcpLease &lease() const { return lease_; }

 private:
  enum class State : uint8_t {
    kStopped,
    kSelecting,
    kRequesting,
    kBound,
    kRenewing,
    kRebinding
  };
  void Enter(State s, uint32_t now_ms);
  void Send(uint8_t type);
  // The message type if the datagram is for us (0 if not), its lease in *out.
  uint8_t Parse(size_t size, DhcpLease *out);

  W5500 *w5500_;
  uint8_t socket_;
  State state_ = State::kStopped;
  uint8_t mac_[6] = {};
  char hostname_[32] = {};
  uint32_t xid_ = 0;
  uint32_t sent_ms_ = 0;
  uint32_t retry_ms_ = 0;    // until the next retransmission
  uint32_t bound_ms_ = 0;    // when the lease was (last) granted
  uint32_t started_ms_ = 0;  // of this state
  bool start_pending_ = false;
  bool renew_now_ = false;
  DhcpLease lease_, offer_;
  uint8_t packet_[576] = {};
};

}  // namespace gte
