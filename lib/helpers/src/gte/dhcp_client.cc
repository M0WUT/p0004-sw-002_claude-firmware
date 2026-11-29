#include "gte/dhcp_client.h"

#include <cstdio>
#include <cstring>

namespace gte {

namespace {

constexpr uint16_t kClientPort = 68, kServerPort = 67;
constexpr uint8_t kDiscover = 1, kOffer = 2, kRequest = 3, kAck = 5, kNak = 6;
constexpr uint32_t kFirstRetryMs = 2000, kMaxRetryMs = 8000;
constexpr uint32_t kRequestTimeoutMs = 8000;
constexpr uint32_t kMaxLeaseS = 2'000'000;  // keeps ms arithmetic in 32 bits
constexpr size_t kOptionsAt = 240;
constexpr uint8_t kMagic[4] = {99, 130, 83, 99};
constexpr uint8_t kBroadcast[4] = {255, 255, 255, 255};
constexpr uint8_t kNoAddress[4] = {};

uint32_t Read32(const uint8_t *p) {
  return static_cast<uint32_t>(p[0]) << 24 | static_cast<uint32_t>(p[1]) << 16 |
         static_cast<uint32_t>(p[2]) << 8 | p[3];
}

}  // namespace

void DhcpClient::Start(const uint8_t mac[6], const char *hostname,
                       uint32_t seed) {
  memcpy(mac_, mac, 6);
  snprintf(hostname_, sizeof(hostname_), "%s", hostname);
  xid_ = seed;
  lease_ = DhcpLease{};
  renew_now_ = false;
  w5500_->OpenUdp(socket_, kClientPort);
  state_ = State::kSelecting;
  start_pending_ = true;
}

void DhcpClient::Stop() {
  if (state_ != State::kStopped) w5500_->Close(socket_);
  state_ = State::kStopped;
}

bool DhcpClient::RenewNow() {
  if (!bound()) return false;
  if (state_ == State::kBound) renew_now_ = true;
  return true;
}

void DhcpClient::Enter(State s, uint32_t now_ms) {
  state_ = s;
  started_ms_ = now_ms;
  sent_ms_ = now_ms;
  retry_ms_ = kFirstRetryMs;
  switch (s) {
    case State::kSelecting:
      xid_ += 0x9E3779B9;  // a new transaction
      Send(kDiscover);
      break;
    case State::kRenewing:
    case State::kRebinding:
      xid_ += 0x9E3779B9;
      Send(kRequest);
      break;
    case State::kRequesting:
      Send(kRequest);
      break;
    case State::kStopped:
    case State::kBound:
      break;
  }
}

void DhcpClient::Send(uint8_t type) {
  const bool have_address =
      state_ == State::kRenewing || state_ == State::kRebinding;
  memset(packet_, 0, sizeof(packet_));
  packet_[0] = 1;  // BOOTREQUEST
  packet_[1] = 1;  // Ethernet
  packet_[2] = 6;
  for (int i = 0; i < 4; i++)
    packet_[4 + i] = static_cast<uint8_t>(xid_ >> (24 - 8 * i));
  if (have_address)
    memcpy(packet_ + 12, lease_.ip, 4);
  else
    packet_[10] = 0x80;  // broadcast the reply: we have no address yet
  memcpy(packet_ + 28, mac_, 6);
  memcpy(packet_ + 236, kMagic, 4);
  uint8_t *p = packet_ + kOptionsAt;
  auto option = [&p](uint8_t code, const void *data, size_t size) {
    *p++ = code;
    *p++ = static_cast<uint8_t>(size);
    memcpy(p, data, size);
    p += size;
  };
  option(53, &type, 1);
  uint8_t client_id[7] = {1};
  memcpy(client_id + 1, mac_, 6);
  option(61, client_id, sizeof(client_id));
  if (hostname_[0]) option(12, hostname_, strlen(hostname_));
  if (state_ == State::kRequesting) {
    option(50, offer_.ip, 4);
    option(54, offer_.server, 4);
  }
  const uint8_t max_size[2] = {sizeof(packet_) >> 8, sizeof(packet_) & 0xFF};
  option(57, max_size, 2);
  const uint8_t wanted[] = {1, 3, 6, 51, 54, 58, 59};
  option(55, wanted, sizeof(wanted));
  *p++ = 255;
  size_t size = static_cast<size_t>(p - packet_);
  if (size < 300) size = 300;  // the BOOTP minimum some servers insist on
  w5500_->SendTo(socket_,
                 state_ == State::kRenewing ? lease_.server : kBroadcast,
                 kServerPort, packet_, size);
}

uint8_t DhcpClient::Parse(size_t size, DhcpLease *out) {
  if (size < kOptionsAt || packet_[0] != 2 || Read32(packet_ + 4) != xid_ ||
      memcmp(packet_ + 28, mac_, 6) || memcmp(packet_ + 236, kMagic, 4))
    return 0;
  *out = DhcpLease{};
  memcpy(out->ip, packet_ + 16, 4);
  uint8_t type = 0;
  for (size_t i = kOptionsAt; i < size && packet_[i] != 255;) {
    if (packet_[i] == 0) {
      i++;
      continue;
    }
    if (i + 2 > size || i + 2 + packet_[i + 1] > size) break;
    const uint8_t code = packet_[i], len = packet_[i + 1];
    const uint8_t *v = packet_ + i + 2;
    if (code == 53 && len >= 1) type = v[0];
    if (len >= 4) {
      if (code == 1) memcpy(out->mask, v, 4);
      if (code == 3) memcpy(out->gateway, v, 4);
      if (code == 6) memcpy(out->dns, v, 4);
      if (code == 51) out->lease_s = Read32(v);
      if (code == 54) memcpy(out->server, v, 4);
      if (code == 58) out->t1_s = Read32(v);
      if (code == 59) out->t2_s = Read32(v);
    }
    i += 2 + len;
  }
  if (type == kOffer || type == kAck) {
    if (!memcmp(out->ip, kNoAddress, 4) || !out->lease_s) return 0;
    if (!memcmp(out->mask, kNoAddress, 4)) memset(out->mask, 255, 3);
    if (out->lease_s > kMaxLeaseS) out->lease_s = kMaxLeaseS;
    if (!out->t1_s || out->t1_s >= out->lease_s) out->t1_s = out->lease_s / 2;
    if (out->t2_s <= out->t1_s || out->t2_s >= out->lease_s)
      out->t2_s = out->lease_s - out->lease_s / 8;
  }
  return type;
}

DhcpClient::Event DhcpClient::Poll(uint32_t now_ms) {
  if (state_ == State::kStopped) return Event::kNone;
  if (start_pending_) {
    start_pending_ = false;
    Enter(State::kSelecting, now_ms);
  }
  uint8_t from[4];
  uint16_t port;
  size_t n;
  while ((n = w5500_->ReceiveFrom(socket_, packet_, sizeof(packet_), from,
                                  &port)) > 0) {
    DhcpLease got;
    const uint8_t type = port == kServerPort ? Parse(n, &got) : 0;
    if (!memcmp(got.server, kNoAddress, 4)) memcpy(got.server, from, 4);
    if (type == kOffer && state_ == State::kSelecting) {
      offer_ = got;
      Enter(State::kRequesting, now_ms);
    } else if (type == kAck && state_ != State::kSelecting &&
               state_ != State::kBound) {
      const bool same = bound() && !memcmp(got.ip, lease_.ip, 4);
      lease_ = got;
      bound_ms_ = now_ms;
      Enter(State::kBound, now_ms);
      return same ? Event::kRenewed : Event::kBound;
    } else if (type == kNak && state_ != State::kSelecting &&
               state_ != State::kBound) {
      const bool had = bound();
      Enter(State::kSelecting, now_ms);
      if (had) return Event::kLost;
    }
  }

  if (bound()) {
    const uint32_t held_s = (now_ms - bound_ms_) / 1000;
    if (held_s >= lease_.lease_s) {
      Enter(State::kSelecting, now_ms);
      return Event::kLost;
    }
    if (state_ == State::kBound && (renew_now_ || held_s >= lease_.t1_s)) {
      Enter(State::kRenewing, now_ms);
      renew_now_ = false;
      return Event::kNone;
    }
    if (state_ == State::kRenewing && held_s >= lease_.t2_s) {
      Enter(State::kRebinding, now_ms);
      return Event::kNone;
    }
  }
  if (state_ == State::kBound) return Event::kNone;
  if (state_ == State::kRequesting &&
      now_ms - started_ms_ >= kRequestTimeoutMs) {
    Enter(State::kSelecting, now_ms);
  } else if (now_ms - sent_ms_ >= retry_ms_) {
    sent_ms_ = now_ms;
    if (retry_ms_ < kMaxRetryMs) retry_ms_ *= 2;
    Send(state_ == State::kSelecting ? kDiscover : kRequest);
  }
  return Event::kNone;
}

}  // namespace gte
