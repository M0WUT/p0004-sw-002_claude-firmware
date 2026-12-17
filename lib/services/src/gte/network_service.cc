#include "gte/network_service.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>
#include <semphr.h>

#include <cctype>
#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "gte/core_errors.h"
#include "gte/dns.h"
#include "gte/gte.h"
#include "gte/ipv4.h"
#include "gte/logging_helper.h"
#include "gte/sntp.h"
#include "gte/time_helper.h"

namespace gte {

namespace {

constexpr uint32_t kLinkPollMs = 100;
constexpr uint32_t kNoLeaseMs = 15000;      // link up this long without a lease
constexpr uint32_t kReplyTimeoutMs = 2000;  // for a DNS or NTP reply
constexpr uint32_t kNtpRetryMs = 60000;
constexpr uint32_t kMsPerMinute = 60000;
constexpr uint16_t kDnsPort = 53, kNtpPort = 123;
constexpr uint8_t kNoAddress[4] = {};

void FormatIp(char *buf, size_t size, const uint8_t ip[4]) {
  snprintf(buf, size, "%u.%u.%u.%u", ip[0], ip[1], ip[2], ip[3]);
}

bool IsZero(const uint8_t ip[4]) { return !memcmp(ip, kNoAddress, 4); }

// An address a host could have.
bool IsUnicast(const uint8_t ip[4]) {
  return ip[0] >= 1 && ip[0] <= 223 && ip[0] != 127;
}

// Ones then zeros, with room for at least two hosts.
bool IsMask(const uint8_t m[4]) {
  const uint32_t v = static_cast<uint32_t>(m[0]) << 24 |
                     static_cast<uint32_t>(m[1]) << 16 |
                     static_cast<uint32_t>(m[2]) << 8 | m[3];
  return v && (~v & (~v + 1)) == 0 && ~v >= 3;
}

// Neither the subnet's own address nor its broadcast address.
bool IsHostIn(const uint8_t ip[4], const uint8_t mask[4]) {
  bool zeros = true, ones = true;
  for (int i = 0; i < 4; i++) {
    const uint8_t host = static_cast<uint8_t>(~mask[i]);
    zeros = zeros && (ip[i] & host) == 0;
    ones = ones && (ip[i] & host) == host;
  }
  return !zeros && !ones;
}

// 1-31 letters, digits and hyphens, with no hyphen at either end.
bool IsHostname(const char *s) {
  const size_t n = strlen(s);
  if (!n || s[0] == '-' || s[n - 1] == '-') return false;
  for (; *s; s++)
    if (!isalnum(static_cast<unsigned char>(*s)) && *s != '-') return false;
  return true;
}

// "<host>[:<port>]"
bool ParseServer(const char *text, char *host, size_t size, uint16_t *port) {
  const char *colon = strchr(text, ':');
  const size_t len = colon ? static_cast<size_t>(colon - text) : strlen(text);
  if (!len || len >= size) return false;
  for (size_t i = 0; i < len; i++)
    if (!isalnum(static_cast<unsigned char>(text[i])) && text[i] != '-' &&
        text[i] != '.')
      return false;
  memcpy(host, text, len);
  host[len] = 0;
  *port = kNtpPort;
  if (!colon) return true;
  char *end;
  const unsigned long v = strtoul(colon + 1, &end, 10);  // NOLINT(runtime/int)
  if (!isdigit(static_cast<unsigned char>(colon[1])) || *end || v < 1 ||
      v > 65535)
    return false;
  *port = static_cast<uint16_t>(v);
  return true;
}

}  // namespace

NetworkService &network() {
  static NetworkService service;
  return service;
}

class NetworkService::Mutex {
 public:
  explicit Mutex(NetworkService *s, TickType_t timeout = portMAX_DELAY)
      : handle_(nullptr) {
    if (xTaskGetSchedulerState() != taskSCHEDULER_RUNNING) return;
    const SemaphoreHandle_t h = static_cast<SemaphoreHandle_t>(s->w5500_mutex_);
    if (xSemaphoreTakeRecursive(h, timeout) == pdTRUE)
      handle_ = h;
    else
      timed_out_ = true;
  }
  ~Mutex() {
    if (handle_) xSemaphoreGiveRecursive(handle_);
  }
  Mutex(const Mutex &) = delete;
  Mutex &operator=(const Mutex &) = delete;
  bool timed_out() const { return timed_out_; }

 private:
  SemaphoreHandle_t handle_;
  bool timed_out_ = false;
};

void NetworkService::SetMac(const uint8_t mac[6]) {
  memcpy(mac_, mac, 6);
  snprintf(config_.hostname, sizeof(config_.hostname), "gte-%02x%02x%02x",
           mac[3], mac[4], mac[5]);
}

uint32_t NetworkService::Random() {
  // xorshift32, stirred with the cycle counter.
  random_ ^= DWT->CYCCNT;
  random_ ^= random_ << 13;
  random_ ^= random_ >> 17;
  random_ ^= random_ << 5;
  if (!random_) random_ = 0x9E3779B9;
  return random_;
}

void NetworkService::Initialise() {
  w5500_mutex_ = xSemaphoreCreateRecursiveMutex();
  active_ = config_;
  const uint8_t *uid = reinterpret_cast<const uint8_t *>(UID_BASE);
  for (int i = 0; i < 12; i++) random_ = random_ * 31 + uid[i];
  random_ ^= micros();
  const uint8_t version = w5500_.Begin();
  if (version != W5500::kVersion)
    FatalErrorf(kW5500NotDetected, "version register reads %u, not %u", version,
                W5500::kVersion);
  LogInfof("W5500 version %u, SPI2 at %" PRIu32 " kHz", version,
           w5500_.spi_hz() / 1000);
  w5500_.SetMac(mac_);
  w5500_.SetAddress(kNoAddress, kNoAddress, kNoAddress);
  ready_ = true;
}

void NetworkService::Tick() {
  Mutex mutex(this);
  const uint32_t now = millis();
  PollLink(now);
  PollDhcp(now);
  PollNtp(now);
}

// ------------------------------------------------------------ link, address

void NetworkService::PollLink(uint32_t now) {
  if (now - link_polled_ms_ < kLinkPollMs) return;
  link_polled_ms_ = now;
  const bool up = w5500_.LinkUp();
  if (up == link_) return;
  Lock();
  link_ = up;
  Unlock();
  if (!up) {
    LogInfo("Link down");
    dhcp_.Stop();
    ClearAddress();
    ClearWarning(kNoDhcpLease);
    ClearWarning(kNtpFailed);
    return;
  }
  LogInfo("Link up");
  if (active_.use_dhcp) {
    dhcp_.Start(mac_, active_.hostname, Random());
    no_lease_since_ms_ = now;
  } else {
    CloseTcp();
    SetAddress(active_.static_ip, active_.subnet_mask, active_.gateway,
               active_.dns, "static");
  }
}

void NetworkService::PollDhcp(uint32_t now) {
  if (!dhcp_.running()) return;
  const DhcpLease &l = dhcp_.lease();
  switch (dhcp_.Poll(now)) {
    case DhcpClient::Event::kBound:
      CloseTcp();  // any connection was to another address
      SetAddress(l.ip, l.mask, l.gateway, l.dns, "DHCP");
      LogInfof("DHCP lease of %" PRIu32 " s", l.lease_s);
      ClearWarning(kNoDhcpLease);
      break;
    case DhcpClient::Event::kRenewed:
      if (memcmp(l.mask, mask_, 4) || memcmp(l.gateway, gateway_, 4) ||
          memcmp(l.dns, dns_, 4))
        SetAddress(l.ip, l.mask, l.gateway, l.dns, "DHCP");
      LogInfof("Lease renewed for %" PRIu32 " s", l.lease_s);
      break;
    case DhcpClient::Event::kLost:
      LogInfo("DHCP lease lost");
      ClearAddress();
      ClearWarning(kNtpFailed);
      no_lease_since_ms_ = now;
      break;
    case DhcpClient::Event::kNone:
      break;
  }
  if (!up_ && now - no_lease_since_ms_ >= kNoLeaseMs) {
    no_lease_since_ms_ = now;  // checked again after as long
    WarnOnce(kNoDhcpLease, "still trying; carrying on without a network");
  }
}

void NetworkService::SetAddress(const uint8_t ip[4], const uint8_t mask[4],
                                const uint8_t gateway[4], const uint8_t dns[4],
                                const char *how) {
  w5500_.SetAddress(ip, mask, gateway);
  Lock();
  memcpy(ip_, ip, 4);
  memcpy(mask_, mask, 4);
  memcpy(gateway_, gateway, 4);
  memcpy(dns_, dns, 4);
  up_ = true;
  Unlock();
  char a[16], m[16], g[16], d[16];
  FormatIp(a, sizeof(a), ip);
  FormatIp(m, sizeof(m), mask);
  FormatIp(g, sizeof(g), gateway);
  FormatIp(d, sizeof(d), dns);
  LogInfof("Address %s mask %s gateway %s DNS %s (%s)", a, m, g, d, how);
}

void NetworkService::ClearAddress() {
  CloseTcp();
  w5500_.Close(kNtpSocket);
  ntp_state_ = NtpState::kIdle;
  if (!ntp_ok_) ntp_due_ = true;  // don't wait out the retry on a new address
  w5500_.SetAddress(kNoAddress, kNoAddress, kNoAddress);
  Lock();
  up_ = false;
  memset(ip_, 0, 4);
  memset(mask_, 0, 4);
  memset(gateway_, 0, 4);
  memset(dns_, 0, 4);
  Unlock();
}

void NetworkService::CloseTcp() {
  for (uint8_t s = kFirstTcpSocket; s < W5500::kSockets; s++) w5500_.Close(s);
}

// --------------------------------------------------------------- NTP

bool NetworkService::BorrowNtpSocket() {
  Mutex mutex(this);
  if (ntp_state_ != NtpState::kIdle || ntp_socket_lent_) return false;
  ntp_socket_lent_ = true;
  return true;
}

void NetworkService::ReturnNtpSocket() {
  Mutex mutex(this);
  if (!ntp_socket_lent_) return;  // NTP may be using it
  w5500_.Close(kNtpSocket);
  ntp_socket_lent_ = false;
}

void NetworkService::PollNtp(uint32_t now) {
  if (ntp_socket_lent_) return;
  Lock();
  const bool use = config_.use_ntp;
  const bool server_changed = strcmp(config_.ntp_server, active_.ntp_server);
  memcpy(active_.ntp_server, config_.ntp_server, sizeof(active_.ntp_server));
  active_.ntp_interval_min = config_.ntp_interval_min;
  Unlock();
  if (use != active_.use_ntp || server_changed) {
    active_.use_ntp = use;
    w5500_.Close(kNtpSocket);
    ntp_state_ = NtpState::kIdle;
    ntp_due_ = true;
    if (!use) ClearWarning(kNtpFailed);
  }
  // When GNSS stops being in charge, NTP takes over at once (issue #88).
  const bool gnss = time().InCharge() == TimeSource::kGnss;
  if (gnss_in_charge_ && !gnss) ntp_due_ = true;
  gnss_in_charge_ = gnss;
  if (!use || !up_) return;

  if (ntp_state_ == NtpState::kIdle) {
    const uint32_t interval_ms =
        static_cast<uint32_t>(active_.ntp_interval_min) * kMsPerMinute;
    if (now - ntp_done_ms_ >= (ntp_ok_ ? interval_ms : ntp_retry_ms_))
      ntp_due_ = true;
    if (ntp_due_) StartNtp(now);
    return;
  }

  if (ntp_state_ == NtpState::kResolving) {
    NtpLookedUp(now, PollLookup(kNtpSocket, &ntp_lookup_, ntp_ip_));
    return;
  }

  uint8_t buf[512], from[4];
  uint16_t port;
  size_t n;
  while ((n = w5500_.ReceiveFrom(kNtpSocket, buf, sizeof(buf), from, &port)) >
         0) {
    if (port != ntp_port_ || memcmp(from, ntp_ip_, 4)) continue;
    uint64_t epoch_ms;
    switch (
        ParseSntpReply(buf, n, ntp_cookie_, now - ntp_sent_ms_, &epoch_ms)) {
      case SntpResult::kIgnore:
        continue;
      case SntpResult::kRefused:
        // Kiss-o'-death: don't ask again until the next interval.
        NtpFailed(
            now, "refused by the server",
            static_cast<uint32_t>(active_.ntp_interval_min) * kMsPerMinute);
        return;
      case SntpResult::kOk:
        NtpSynced(now, epoch_ms);
        return;
    }
  }
  if (now - ntp_sent_ms_ >= kReplyTimeoutMs)
    NtpFailed(now, "no valid reply", kNtpRetryMs);
}

void NetworkService::StartNtp(uint32_t now) {
  ntp_due_ = false;
  if (!ParseServer(active_.ntp_server, ntp_host_, sizeof(ntp_host_),
                   &ntp_port_)) {
    NtpFailed(now, "bad server name", kNtpRetryMs);
    return;
  }
  NtpLookedUp(now, StartLookup(kNtpSocket, ntp_host_, &ntp_lookup_, ntp_ip_));
}

void NetworkService::NtpLookedUp(uint32_t now, LookupResult result) {
  switch (result) {
    case LookupResult::kPending:
      ntp_state_ = NtpState::kResolving;
      break;
    case LookupResult::kFound:
      SendNtpRequest(now);
      break;
    case LookupResult::kFailed:
      NtpFailed(now, ntp_lookup_.why, kNtpRetryMs);
      break;
  }
}

void NetworkService::SendNtpRequest(uint32_t now) {
  uint8_t buf[kSntpSize];
  ntp_cookie_ = static_cast<uint64_t>(Random()) << 32 | Random();
  BuildSntpRequest(buf, ntp_cookie_);
  w5500_.OpenUdp(kNtpSocket, static_cast<uint16_t>(0xC000 | Random()));
  w5500_.SendTo(kNtpSocket, ntp_ip_, ntp_port_, buf, sizeof(buf));
  ntp_state_ = NtpState::kWaiting;
  ntp_sent_ms_ = now;
}

void NetworkService::NtpFailed(uint32_t now, const char *why,
                               uint32_t retry_ms) {
  w5500_.Close(kNtpSocket);
  ntp_state_ = NtpState::kIdle;
  ntp_done_ms_ = now;
  ntp_ok_ = false;
  ntp_retry_ms_ = retry_ms;
  char text[96];
  snprintf(text, sizeof(text), "%s: %s", active_.ntp_server, why);
  LogDebugf("NTP sync failed: %s", text);
  WarnOnce(kNtpFailed, text);
}

void NetworkService::NtpSynced(uint32_t now, uint64_t epoch_ms) {
  w5500_.Close(kNtpSocket);
  ntp_state_ = NtpState::kIdle;
  ntp_done_ms_ = now;
  ntp_ok_ = true;
  const int64_t step =
      static_cast<int64_t>(epoch_ms) - static_cast<int64_t>(time().NowMs());
  const SetTimeResult result = time().SetTime(epoch_ms, TimeSource::kNtp);
  Lock();
  ntp_synced_ = true;
  ntp_synced_ms_ = now;
  last_sync_ms_ = epoch_ms;
  Unlock();
  char by[24];
  // newlib-nano's printf has no 64-bit integers; a step over 24 days reads as
  // days.
  if (step > INT32_MAX || step < INT32_MIN)
    snprintf(by, sizeof(by), "%" PRId32 " days",
             static_cast<int32_t>(step / 86'400'000));
  else
    snprintf(by, sizeof(by), "%" PRId32 " ms", static_cast<int32_t>(step));
  if (result == SetTimeResult::kOutranked)
    LogInfof("NTP sync with %s: not applied, %s is in charge",
             active_.ntp_server, TimeSourceName(time().InCharge()));
  else
    LogInfof("NTP sync with %s: %s %s", active_.ntp_server,
             result == SetTimeResult::kApplied ? "clock corrected by"
                                               : "correction held back:",
             by);
  ClearWarning(kNtpFailed);
}

// --------------------------------------------------------- TCP sockets

NetworkService::TcpState NetworkService::GetTcpState(uint8_t socket) {
  Mutex mutex(this);
  // With the PHY down the W5500 may never act on a close: go by the address.
  if (!up_) return TcpState::kClosed;
  switch (w5500_.State(socket)) {
    case W5500::kListen:
      return TcpState::kListening;
    case W5500::kEstablished:
      return TcpState::kOpen;
    case W5500::kCloseWait:
      return TcpState::kPeerClosed;
    case W5500::kClosed:
    case W5500::kInit:
      return TcpState::kClosed;
    default:
      return TcpState::kBusy;
  }
}

bool NetworkService::TcpListen(uint8_t socket, uint16_t port) {
  Mutex mutex(this);
  return up_ && w5500_.Listen(socket, port);
}

bool NetworkService::TcpConnect(uint8_t socket, const uint8_t ip[4],
                                uint16_t port) {
  Mutex mutex(this);
  // A new random port each time (49152-65535), so the peer never takes it for
  // the last connection.
  return up_ && w5500_.Connect(socket, static_cast<uint16_t>(0xC000 | Random()),
                               ip, port);
}

NetworkService::LookupResult NetworkService::StartLookup(uint8_t socket,
                                                         const char *name,
                                                         Lookup *lookup,
                                                         uint8_t ip[4]) {
  Mutex mutex(this);
  if (ParseIpv4(name, ip)) return LookupResult::kFound;
  lookup->why = "";
  if (!up_) {
    lookup->why = "no network";
  } else if (IsZero(dns_)) {
    lookup->why = "no DNS server";
  } else {
    uint8_t buf[80];
    lookup->id = static_cast<uint16_t>(Random());
    const size_t n = BuildDnsQuery(buf, sizeof(buf), lookup->id, name);
    if (!n) {
      lookup->why = "bad name";
    } else {
      // A new random port each time (49152-65535).
      w5500_.OpenUdp(socket, static_cast<uint16_t>(0xC000 | Random()));
      w5500_.SendTo(socket, dns_, kDnsPort, buf, n);
      lookup->sent_ms = millis();
      return LookupResult::kPending;
    }
  }
  return LookupResult::kFailed;
}

NetworkService::LookupResult NetworkService::PollLookup(uint8_t socket,
                                                        Lookup *lookup,
                                                        uint8_t ip[4]) {
  Mutex mutex(this);
  uint8_t buf[512], from[4];
  uint16_t port;
  size_t n;
  while ((n = w5500_.ReceiveFrom(socket, buf, sizeof(buf), from, &port)) > 0) {
    if (port != kDnsPort || memcmp(from, dns_, 4)) continue;
    switch (ParseDnsReply(buf, n, lookup->id, ip)) {
      case DnsResult::kNotOurs:
        continue;
      case DnsResult::kNotFound:
        w5500_.Close(socket);
        lookup->why = "name not found";
        return LookupResult::kFailed;
      case DnsResult::kFound:
        w5500_.Close(socket);
        return LookupResult::kFound;
    }
  }
  if (millis() - lookup->sent_ms < kReplyTimeoutMs)
    return LookupResult::kPending;
  w5500_.Close(socket);
  lookup->why = "no reply from the DNS server";
  return LookupResult::kFailed;
}

bool NetworkService::Online() {
  Lock();
  const bool up = up_;
  Unlock();
  return up;
}

bool NetworkService::NtpCurrent() {
  Lock();
  const bool synced = ntp_synced_ && config_.use_ntp;
  const uint32_t at = ntp_synced_ms_;
  const uint32_t limit_ms =
      2 * static_cast<uint32_t>(config_.ntp_interval_min) * kMsPerMinute;
  Unlock();
  return synced && millis() - at <= limit_ms;
}

size_t NetworkService::TcpRead(uint8_t socket, uint8_t *buf, size_t size) {
  Mutex mutex(this);
  return w5500_.Read(socket, buf, size);
}

size_t NetworkService::TcpWrite(uint8_t socket, const uint8_t *buf,
                                size_t size) {
  Mutex mutex(this);
  return w5500_.Write(socket, buf, size);
}

bool NetworkService::TcpDrained(uint8_t socket) {
  Mutex mutex(this);
  return w5500_.Drained(socket);
}

void NetworkService::TcpDisconnect(uint8_t socket) {
  Mutex mutex(this);
  w5500_.Disconnect(socket);
}

void NetworkService::TcpClose(uint8_t socket) {
  Mutex mutex(this);
  w5500_.Close(socket);
}

void NetworkService::TcpPeer(uint8_t socket, char *buf, size_t size) {
  Mutex mutex(this);
  uint8_t ip[4];
  w5500_.Peer(socket, ip);
  FormatIp(buf, size, ip);
}

void NetworkService::Identity(char *ip, size_t ip_size, char *hostname,
                              size_t hostname_size) {
  Lock();
  FormatIp(ip, ip_size, ip_);
  snprintf(hostname, hostname_size, "%s", active_.hostname);
  Unlock();
}

void NetworkService::Shutdown() {
  if (!ready_) return;
  // Closing the connections is a courtesy: a restart doesn't wait long for it,
  // as whoever has the W5500 may be a task that isn't getting the CPU.
  Mutex mutex(this, pdMS_TO_TICKS(500));
  if (mutex.timed_out()) return;
  bool any = false;
  for (uint8_t s = kFirstTcpSocket; s < W5500::kSockets; s++) {
    const W5500::SocketState state = w5500_.State(s);
    if (state != W5500::kEstablished && state != W5500::kCloseWait) continue;
    w5500_.Disconnect(s);
    any = true;
  }
  if (any) delay(50);  // for the FINs to go out
}

void NetworkService::SetPhyPower(bool on) {
  Mutex mutex(this);
  w5500_.SetPhyPower(on);
}

bool NetworkService::RenewLease() {
  Mutex mutex(this);
  return dhcp_.RenewNow();
}

// ---------------------------------------------------- Config and Status

void NetworkService::DeclareConfig(ConfigList *list) {
  Config &c = config_;
  ResetMode(list->Boolean("useDhcp", "Use DHCP", &c.use_dhcp));
  ResetMode(list->Text("hostname", "Hostname", c.hostname, sizeof(c.hostname)));
  ResetMode(list->Ip("staticIp", "Static IP address", c.static_ip));
  ResetMode(
      list->Ip("staticSubnetMask", "Subnet mask (static)", c.subnet_mask));
  ResetMode(list->Ip("staticGateway", "Gateway (static)", c.gateway));
  ResetMode(list->Ip("staticDnsAddress", "DNS server (static)", c.dns));
  list->Boolean("useNtp", "Sync with NTP", &c.use_ntp);
  list->Text("ntpServer", "NTP server", c.ntp_server, sizeof(c.ntp_server));
  list->Integer("ntpUpdateInterval", "NTP update interval", &c.ntp_interval_min,
                1, 10000, 1, "min");
}

bool NetworkService::ValidateConfigField(const char *id, const ConfigValue &v,
                                         char *reason, size_t reason_size) {
  const char *why = nullptr;
  if (!strcmp(id, "hostname")) {
    if (!IsHostname(v.text))
      why = "Letters, digits and hyphens, not starting or ending in one";
  } else if (!strcmp(id, "staticIp")) {
    if (!IsUnicast(v.ip))
      why = "Not an address an Instrument can have";
    else if (!IsHostIn(v.ip, config_.subnet_mask))
      why = "Network or broadcast address with the subnet mask set";
  } else if (!strcmp(id, "staticSubnetMask")) {
    if (!IsMask(v.ip))
      why = "Not a subnet mask";
    else if (!IsHostIn(config_.static_ip, v.ip))
      why = "Makes the static IP a network or broadcast address";
  } else if (!strcmp(id, "staticGateway") || !strcmp(id, "staticDnsAddress")) {
    if (!IsZero(v.ip) && !IsUnicast(v.ip))
      why = "Not an address an Instrument can have (0.0.0.0 for none)";
  } else if (!strcmp(id, "ntpServer")) {
    char host[sizeof(ntp_host_)];
    uint16_t port;
    if (!ParseServer(v.text, host, sizeof(host), &port))
      why = "Not a name or address, with an optional :port";
  }
  if (!why) return true;
  snprintf(reason, reason_size, "%s", why);
  return false;
}

void NetworkService::GetStatus(StatusList *list) {
  char text[32];
  snprintf(text, sizeof(text), "%02X:%02X:%02X:%02X:%02X:%02X", mac_[0],
           mac_[1], mac_[2], mac_[3], mac_[4], mac_[5]);
  list->Text("mac", "MAC address", text);
  list->Boolean("link", "Ethernet link", link_);
  auto ip = [list, &text](const char *id, const char *label,
                          const uint8_t a[4]) {
    FormatIp(text, sizeof(text), a);
    list->Text(id, label, text);
  };
  ip("ipAddress", "IP address", ip_);
  ip("subnetMask", "Subnet mask", mask_);
  ip("gateway", "Gateway", gateway_);
  ip("dnsAddress", "DNS server", dns_);
  list->Boolean("ntpSynced", "NTP synced", ntp_synced_);
  text[0] = 0;
  if (ntp_synced_) time().FormatMs(last_sync_ms_, text, sizeof(text));
  list->Text("lastNtpSync", "Last NTP sync", ntp_synced_ ? text : "Never");
}

}  // namespace gte
