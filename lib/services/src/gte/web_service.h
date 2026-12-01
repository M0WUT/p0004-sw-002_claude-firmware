// The WEB Service (issue #49): HTTP on port 80, Core's pages and JSON API, and
// the Application's own page and endpoints.
//
// The config pages and every write need a login. The password is mandatory:
// until one is set, only the page that sets it works. Viewing an Application's
// page, and Core's read-only API, never need a login.
//
// One task serves kMaxClients connections, one request each. Nothing waits for
// the network, and everything is statically allocated.
#pragma once
#include <Arduino.h>

#include <cstddef>
#include <cstdint>

#include "gte/base_service.h"
#include "gte/error_code.h"
#include "gte/network_service.h"
#include "gte/web.h"

namespace gte {

class ApplicationService;

GTE_ERROR_CODE(kWebTableFull, 301, kFatal, "Web endpoint table full");
GTE_ERROR_CODE(kWebBadEndpoint, 302, kFatal,
               "Web endpoint outside /api/app/ or registered twice");
static_assert(CodeBelongsTo(kWebTableFull.code, ServiceId::kWeb),
              "WEB codes are 301-399");

class WebService : public BaseService, public WebRegistry {
 public:
  static constexpr size_t kMaxClients = 3;  // a W5500 socket each
  static constexpr size_t kMaxSessions = 4;
  static constexpr size_t kMaxEndpoints = 40;
  static constexpr uint16_t kPort = 80;
  static constexpr size_t kMinPassword = 8;
  static_assert(kMaxClients <= sizeof(NetworkService::kWebSockets),
                "one socket each");

  // Priority 1, level with the tasks that write the logs, so that they get
  // their turn however busy the web is.
  WebService() : BaseService(ServiceId::kWeb, TaskSettings{10, 3072, 1}) {}
  const char *DisplayName() const override { return "Web"; }

  void Get(const char *path, WebHandler handler, uint8_t flags = 0,
           void *context = nullptr) override;
  void Post(const char *path, WebHandler handler, uint8_t flags = 0,
            void *context = nullptr) override;

  // Core startup, once every Service is initialised.
  void AddApplication(ApplicationService *app);
  void RegisterScpiCommands(ScpiRegistry *registry) override;
  void SetIdleLimit(uint32_t s) { idle_limit_ms_ = s * 1000; }

  // For the API's handlers, in the WEB task.
  bool PasswordSet();
  bool LoggedIn(const WebCall &call);
  // What a login attempt gives.
  enum class LoginResult : uint8_t { kOk, kWrong, kWait, kNotSet, kNoRandom };
  // Logs in, and puts the session's cookie in the reply.
  LoginResult Login(WebCall *call, const char *password);
  void Logout(WebCall *call);
  // How long logins are still refused for, s.
  uint32_t LoginWaitSeconds();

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
    char password[32] = "";
  };
  struct Endpoint {
    const char *path;
    WebHandler handler;
    void *context;
    uint8_t flags;
    bool post;
  };
  static constexpr size_t kTokenText = 33;  // 32 hex digits and a NUL
  struct Session {
    char token[kTokenText];
    uint32_t used_ms;
  };
  struct Client {
    enum class Phase : uint8_t { kListening, kReading, kReplying, kClosing };
    Phase phase = Phase::kListening;
    uint8_t socket = 0;
    uint32_t since_ms = 0;  // in this phase, or of its last progress
    WebCall call;
  };

  // True if it did something.
  bool Poll(Client *c, uint32_t now);
  bool PollReading(Client *c, uint32_t now, NetworkService::TcpState state);
  bool PollReplying(Client *c, uint32_t now, NetworkService::TcpState state);
  void EndReply(Client *c, uint32_t now, bool delivered);
  void MakeRoom(uint32_t now);
  void Add(const char *path, WebHandler handler, uint8_t flags, void *context,
           bool post);
  void Answer(WebCall *call);
  bool AnswerEndpoint(WebCall *call);
  bool AnswerFile(WebCall *call);
  // Whether the Host header names this Instrument.
  bool HostIsOurs(const WebCall &call);
  // Why a POST is refused: 0 or an HTTP status.
  static int PostRefused(const WebCall &call);
  Session *FindSession(const WebCall &call);
  // As LoggedIn(), and counts as using the login.
  bool UseLogin(const WebCall &call);
  void CheckPasswordChanged();
  size_t CountSessions(uint32_t now);

  Config config_;
  // In D2 SRAM2: the heap needs the main RAM (FatFs takes 32 KB in one piece to
  // make a folder), and nothing else uses SRAM2. Only the CPU uses them.
  using Clients = Client[kMaxClients];
  Clients &clients_ = *reinterpret_cast<Clients *>(D2_AHBSRAM_BASE + 0x20000);
  static_assert(sizeof(Clients) <= 128 * 1024, "SRAM2 is 128 KB");
  Endpoint endpoints_[kMaxEndpoints] = {};
  size_t endpoint_count_ = 0;
  bool adding_application_ = false;
  WebFileList app_files_;
  // Sessions belong to the WEB task.
  Session sessions_[kMaxSessions] = {};
  char session_password_[sizeof(Config::password)] = "";
  uint32_t wrong_logins_ = 0;
  uint32_t refused_since_ms_ = 0;
  volatile uint32_t idle_limit_ms_ = 8 * 3600 * 1000;
  volatile uint32_t session_count_ = 0;
  volatile uint32_t requests_ = 0;
};

WebService &web();

// Core's JSON API (web_api.cc).
void RegisterWebApi(WebRegistry *registry);
void RegisterWebStorageApi(WebRegistry *registry);  // web_storage_api.cc
// Core's pages (web_files.cc).
WebFileList CoreWebFiles();

}  // namespace gte
