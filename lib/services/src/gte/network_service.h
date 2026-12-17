// The NETWORK Service (issue #46): the W5500, its link, a DHCP or static
// address, NTP, and the TCP sockets other Services use.
//
// Nothing here waits for the network. No link is normal and raises nothing; a
// link with no DHCP lease, or an NTP server that doesn't answer, is a Warning,
// and everything else carries on.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/base_service.h"
#include "gte/dhcp_client.h"
#include "gte/error_code.h"
#include "gte/w5500.h"

namespace gte {

GTE_ERROR_CODE(kW5500NotDetected, 201, kFatal, "Ethernet chip not detected");
GTE_ERROR_CODE(kNoDhcpLease, 202, kWarning, "No DHCP lease");
GTE_ERROR_CODE(kNtpFailed, 203, kWarning, "NTP sync failed");
static_assert(CodeBelongsTo(kW5500NotDetected.code, ServiceId::kNetwork),
              "NETWORK codes are 201-299");

class NetworkService : public BaseService {
 public:
  // W5500 sockets: 0 DHCP, 1 DNS and NTP, 2-3 SCPI, 4-6 WEB, 7 HOME_ASSISTANT
  // (MQTT, and DNS for the broker's name).
  static constexpr uint8_t kFirstTcpSocket = 2;
  static constexpr uint8_t kScpiSockets[2] = {2, 3};
  static constexpr uint8_t kWebSockets[3] = {4, 5, 6};
  static constexpr uint8_t kMqttSocket = 7;

  NetworkService()
      : BaseService(ServiceId::kNetwork, TaskSettings{10, 2048, 2}) {}
  const char *DisplayName() const override { return "Network"; }

  // Core startup, before registration: the default hostname comes from the
  // MAC.
  void SetMac(const uint8_t mac[6]);
  const uint8_t *mac() const { return mac_; }

  // TCP sockets. Each call takes the W5500's mutex and never waits
  // for the network.
  // kBusy: opening or closing.
  enum class TcpState : uint8_t {
    kClosed,
    kListening,
    kOpen,
    kPeerClosed,
    kBusy
  };
  TcpState GetTcpState(uint8_t socket);
  bool TcpListen(uint8_t socket, uint16_t port);  // false with no address
  // Start connecting to ip:port from a random local port; false with no
  // address. GetTcpState() then gives kBusy, and kOpen or kClosed.
  bool TcpConnect(uint8_t socket, const uint8_t ip[4], uint16_t port);
  size_t TcpRead(uint8_t socket, uint8_t *buf, size_t size);
  size_t TcpWrite(uint8_t socket, const uint8_t *buf, size_t size);
  bool TcpDrained(uint8_t socket);     // all acknowledged
  void TcpDisconnect(uint8_t socket);  // FIN, after what was sent
  void TcpClose(uint8_t socket);       // at once
  void TcpPeer(uint8_t socket, char *buf, size_t size);  // "10.0.0.2"

  // Looking up a name's IPv4 address with the DNS server in use, on a socket
  // of the caller's (as UDP). An IPv4 address in dotted form is found at once,
  // with no DNS. kFailed has a reason in `why`.
  enum class LookupResult : uint8_t { kPending, kFound, kFailed };
  struct Lookup {
    uint16_t id = 0;
    uint32_t sent_ms = 0;
    const char *why = "";
  };
  LookupResult StartLookup(uint8_t socket, const char *name, Lookup *lookup,
                           uint8_t ip[4]);
  LookupResult PollLookup(uint8_t socket, Lookup *lookup, uint8_t ip[4]);

  // PROTOTYPE (issue #93): borrow NTP's socket for a download. False while NTP
  // is using it; NTP waits until it is returned.
  static constexpr uint8_t kNtpSocket = 1;
  bool BorrowNtpSocket();
  void ReturnNtpSocket();

  // A link and an address: also the LCD's Ethernet icon (issue #71).
  bool Online();
  // The time is current (the LCD's NTP icon, issue #71): synced since boot,
  // useNtp still on, and the last good sync no older than 2 x the interval.
  bool NtpCurrent();

  // The address and hostname in use; "0.0.0.0" without an address.
  void Identity(char *ip, size_t ip_size, char *hostname, size_t hostname_size);

  // Before a restart: tell every TCP peer.
  void Shutdown();

  // DIAG commands
  void SetPhyPower(bool on);
  bool RenewLease();

 protected:
  void Initialise() override;
  void Tick() override;
  void DeclareConfig(ConfigList *list) override;
  bool ValidateConfigField(const char *id, const ConfigValue &v, char *reason,
                           size_t reason_size) override;
  void GetStatus(StatusList *list) override;
  ConfigBlock GetConfigBlock() override {
    return {&config_, sizeof(config_), 1};
  }

 private:
  struct Config {
    bool use_dhcp = true;
    uint8_t static_ip[4] = {192, 168, 1, 2};
    uint8_t subnet_mask[4] = {255, 255, 255, 0};
    uint8_t gateway[4] = {0, 0, 0, 0};
    uint8_t dns[4] = {192, 168, 1, 1};
    char hostname[32] = "gte";
#ifdef GTE_TEST_HOOKS
    bool use_ntp = false;  // the bench has no internet (issue #46)
#else
    bool use_ntp = true;
#endif
    char ntp_server[48] = "europe.pool.ntp.org";
    int32_t ntp_interval_min = 60;
  };
  enum class NtpState : uint8_t { kIdle, kResolving, kWaiting };
  class Mutex;  // holds the W5500's mutex for a scope

  void PollLink(uint32_t now);
  void PollDhcp(uint32_t now);
  void PollNtp(uint32_t now);
  void StartNtp(uint32_t now);
  void NtpLookedUp(uint32_t now, LookupResult result);
  void SendNtpRequest(uint32_t now);
  void NtpFailed(uint32_t now, const char *why, uint32_t retry_ms);
  void NtpSynced(uint32_t now, uint64_t epoch_ms);
  void SetAddress(const uint8_t ip[4], const uint8_t mask[4],
                  const uint8_t gateway[4], const uint8_t dns[4],
                  const char *how);
  void ClearAddress();
  void CloseTcp();
  uint32_t Random();

  Config config_;  // as set
  Config active_;  // as running: Reset-mode values from boot, NTP's are live
  W5500 w5500_;
  DhcpClient dhcp_{&w5500_, 0};
  void *w5500_mutex_ = nullptr;
  bool ready_ = false;
  uint8_t mac_[6] = {};
  uint32_t random_ = 0;

  // Written by the NETWORK task with the Service's lock held.
  bool link_ = false;
  bool up_ = false;  // link and address
  uint8_t ip_[4] = {}, mask_[4] = {}, gateway_[4] = {}, dns_[4] = {};
  bool ntp_synced_ = false;
  uint32_t ntp_synced_ms_ = 0;  // millis() at the last good sync
  uint64_t last_sync_ms_ = 0;

  uint32_t link_polled_ms_ = 0;
  uint32_t no_lease_since_ms_ = 0;

  NtpState ntp_state_ = NtpState::kIdle;
  bool ntp_socket_lent_ = false;
  bool ntp_due_ = true;          // sync as soon as there is an address
  bool gnss_in_charge_ = false;  // at the last poll
  bool ntp_ok_ = false;          // the last sync
  uint32_t ntp_done_ms_ = 0;
  uint32_t ntp_retry_ms_ = 0;
  uint32_t ntp_sent_ms_ = 0;
  char ntp_host_[48] = {};
  uint16_t ntp_port_ = 123;
  uint8_t ntp_ip_[4] = {};
  Lookup ntp_lookup_;
  uint64_t ntp_cookie_ = 0;
};

NetworkService &network();

}  // namespace gte
