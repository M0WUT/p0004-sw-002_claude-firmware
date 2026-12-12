#include "gte/web_service.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>
#include <strings.h>

#include <cctype>
#include <cinttypes>
#include <cstdio>
#include <cstring>
#include <new>

#include "gte/application_service.h"
#include "gte/gte.h"
#include "gte/random_source.h"
#include "gte/scpi.h"

namespace gte {

namespace {

constexpr uint32_t kRequestTimeoutMs = 5000;  // to send a whole request
constexpr uint32_t kReplyTimeoutMs = 10000;   // without progress
constexpr uint32_t kCloseTimeoutMs = 1000;
// With every socket taken, a client that has sent nothing for this long gives
// way (browsers open connections they may never use).
constexpr uint32_t kMakeRoomMs = 200;
// Then a rest, so that even a web client that never pauses leaves time for
// tasks of every priority.
constexpr uint32_t kTickBudgetMs = 10;
constexpr uint32_t kRestMs = 2;
constexpr uint32_t kMaxWrongLogins = 5;
constexpr uint32_t kLoginWaitMs = 30000;
constexpr char kCookie[] = "gte";

const char *Reason(int status) {
  switch (status) {
    case 200:
      return "OK";
    case 302:
      return "Found";
    case 304:
      return "Not Modified";
    case 400:
      return "Bad Request";
    case 401:
      return "Unauthorized";
    case 403:
      return "Forbidden";
    case 404:
      return "Not Found";
    case 405:
      return "Method Not Allowed";
    case 409:
      return "Conflict";
    case 411:
      return "Length Required";
    case 413:
      return "Content Too Large";
    case 414:
      return "URI Too Long";
    case 415:
      return "Unsupported Media Type";
    case 429:
      return "Too Many Requests";
    case 431:
      return "Request Header Fields Too Large";
    case 501:
      return "Not Implemented";
    case 503:
      return "Service Unavailable";
    case 505:
      return "HTTP Version Not Supported";
    default:
      return "Error";
  }
}

// Takes as long whichever character differs.
bool SameText(const char *a, const char *b, size_t size) {
  uint8_t differ = 0;
  for (size_t i = 0; i < size; i++) differ |= static_cast<uint8_t>(a[i] ^ b[i]);
  return !differ;
}

// In UTF-8
size_t Characters(const char *s) {
  size_t n = 0;
  for (; *s; s++) n += (*s & 0xC0) != 0x80;
  return n;
}

}  // namespace

WebService &web() {
  static WebService service;
  return service;
}

// ---------------------------------------------------------------- WebCall

void WebCall::Reset() {
  request_.Clear();
  context_ = nullptr;
  header_[0] = 0;
  after_ = nullptr;
  next_ = nullptr;
  end_ = nullptr;
  chunked_ = false;
  json_last_ = 0;
  left_ = 0;
  send_size_ = 0;
  file_size_ = 0;
  replied_ = false;
  memset(cursor, 0, sizeof(cursor));
}

void WebCall::Head(int status, const char *type, const char *extra,
                   int64_t length) {
  char head[kHeadBytes];
  int n = snprintf(head, sizeof(head), "HTTP/1.1 %d %s\r\n", status,
                   Reason(status));
  auto add = [&head, &n](const char *name, const char *value) {
    if (value && *value)
      n += snprintf(head + n, sizeof(head) - n, "%s%s\r\n", name, value);
  };
  add("Content-Type: ", type);
  if (length >= 0) {
    char text[24];  // newlib-nano's printf has no 64-bit integers
    JsonWriter w(text, sizeof(text) - 1);
    w.Integer(length);
    *w.end() = 0;
    add("Content-Length: ", text);
  } else if (length == kChunked) {
    add("Transfer-Encoding: ", "chunked");
  }
  add("", extra);
  add("", header_);
  add("", "X-Content-Type-Options: nosniff\r\nConnection: close\r\n");
  memcpy(body() - n, head, n);
  send_ = body() - n;
  send_size_ = static_cast<size_t>(n);
  replied_ = true;
}

JsonWriter *WebCall::BeginJson(int status) {
  json_ = JsonWriter(body(), kPieceBytes);
  json_status_ = status;
  return &json_;
}

void WebCall::FinishJson() {
  const size_t size = json_.size();
  Head(json_status_, "application/json", "Cache-Control: no-store",
       static_cast<int64_t>(size));
  if (request_.method() != HttpRequest::Method::kHead) send_size_ += size;
}

void WebCall::Ok() {
  JsonWriter *w = BeginJson();
  w->Open('{');
  w->Member("ok", true);
  w->Close('}');
  FinishJson();
}

void WebCall::Error(int status, const char *why) {
  JsonWriter *w = BeginJson(status);
  w->Open('{');
  w->Member("ok", false);
  w->Member("error", why);
  w->Close('}');
  FinishJson();
}

void WebCall::Redirect(const char *path) {
  char line[80];
  snprintf(line, sizeof(line), "Cache-Control: no-store\r\nLocation: %s", path);
  Head(302, nullptr, line, 0);
}

void WebCall::SetHeader(const char *line) {
  snprintf(header_, sizeof(header_), "%s", line);
}

void WebCall::StreamText(WebGenerator next, const char *type) {
  Head(200, type, "Cache-Control: no-store", kChunked);
  if (request_.method() == HttpRequest::Method::kHead) return;
  next_ = next;
  chunked_ = true;
}

void WebCall::StreamFile(WebGenerator next, uint64_t size, const char *name,
                         WebHandler end) {
  // RFC 6266: the name in UTF-8, percent-encoded.
  char extra[900];  // the longest name, escaped
  int n = snprintf(extra, sizeof(extra),
                   "Cache-Control: no-store\r\n"
                   "Content-Disposition: attachment; filename*=UTF-8''");
  for (const char *p = name; *p && n + 4 < static_cast<int>(sizeof(extra));
       p++) {
    const char c = *p;
    if (isalnum(static_cast<unsigned char>(c)) || strchr("-._~", c)) {
      extra[n++] = c;
      extra[n] = 0;
    } else {
      n += snprintf(extra + n, sizeof(extra) - n, "%%%02X",
                    static_cast<unsigned char>(c));
    }
  }
  Head(200, "application/octet-stream", extra, static_cast<int64_t>(size));
  end_ = end;
  left_ = size;
  if (request_.method() != HttpRequest::Method::kHead && size) next_ = next;
}

void WebCall::SendFile(const WebFile &file, int status) {
  char line[80];
  snprintf(line, sizeof(line), "Cache-Control: no-cache\r\nETag: %s",
           file.etag);
  if (status == 304) {
    Head(304, nullptr, line, kNoLength);
    return;
  }
  char extra[112];
  snprintf(extra, sizeof(extra), "Content-Encoding: gzip\r\n%s", line);
  Head(200, file.type, extra, static_cast<int64_t>(file.size));
  if (request_.method() == HttpRequest::Method::kHead) return;
  file_ = file.gzip;
  file_size_ = file.size;
}

bool WebCall::NextPiece() {
  JsonWriter w(body(), kPieceBytes, json_last_);
  const WebPiece piece = next_(this, &w);
  json_last_ = w.last();
  if (piece == WebPiece::kFailed || w.overflowed()) return false;
  size_t size = w.size();
  send_ = body();
  if (!chunked_) {
    if (size > left_) return false;
    left_ -= size;
    if (!left_)
      next_ = nullptr;
    else if (piece == WebPiece::kDone)
      return false;  // shorter than it said
    send_size_ = size;
    return true;
  }
  if (size) {
    char line[8];
    const int n =
        snprintf(line, sizeof(line), "%x\r\n", static_cast<unsigned>(size));
    send_ = body() - n;
    memcpy(body() - n, line, n);
    memcpy(body() + size, "\r\n", 2);
    send_size_ = static_cast<size_t>(n) + size + 2;
  }
  if (piece == WebPiece::kDone) {
    memcpy(const_cast<char *>(send_) + send_size_, "0\r\n\r\n", 5);
    send_size_ += 5;
    next_ = nullptr;
  }
  return true;
}

// ------------------------------------------------------------- WebService

void WebService::Initialise() {
  ram::Enable(ram::kWebClients);
  for (size_t i = 0; i < kMaxClients; i++) {
    new (&clients()[i]) Client();
    clients()[i].socket = NetworkService::kWebSockets[i];
  }
  RegisterWebApi(this);
  RegisterWebStorageApi(this);
  LogInfof("HTTP on port %u, up to %u clients", kPort,
           static_cast<unsigned>(kMaxClients));
}

void WebService::AddApplication(ApplicationService *app) {
  if (!app) return;
  adding_application_ = true;
  app->RegisterWebEndpoints(this);
  app_files_ = app->WebFiles();
}

void WebService::Add(const char *path, WebHandler handler, uint8_t flags,
                     void *context, bool post) {
  if (endpoint_count_ >= kMaxEndpoints) FatalError(kWebTableFull, path);
  // So an Application can't replace Core's API, or open its pages.
  bool bad = adding_application_ && strncmp(path, "/api/app/", 9);
  for (size_t i = 0; i < endpoint_count_; i++)
    if (endpoints_[i].post == post && !strcmp(endpoints_[i].path, path))
      bad = true;
  if (bad) FatalError(kWebBadEndpoint, path);
  endpoints_[endpoint_count_++] = {path, handler, context, flags, post};
}

void WebService::Get(const char *path, WebHandler handler, uint8_t flags,
                     void *context) {
  Add(path, handler, flags, context, false);
}

void WebService::Post(const char *path, WebHandler handler, uint8_t flags,
                      void *context) {
  Add(path, handler, flags, context, true);
}

void WebService::Tick() {
  const uint32_t start = millis();
  for (;;) {
    const uint32_t now = millis();
    bool progress = false, busy = false;
    for (Client &c : clients()) {
      progress |= Poll(&c, now);
      busy |= c.phase != Client::Phase::kListening;
    }
    MakeRoom(now);
    if (!busy) break;
    if (now - start >= kTickBudgetMs) {
      vTaskDelay(pdMS_TO_TICKS(kRestMs));
      break;
    }
    if (!progress) vTaskDelay(1);
  }
  CheckPasswordChanged();
  session_count_ = CountSessions(millis());
}

bool WebService::Poll(Client *c, uint32_t now) {
  using TcpState = NetworkService::TcpState;
  NetworkService &net = network();
  const TcpState state = net.GetTcpState(c->socket);
  switch (c->phase) {
    case Client::Phase::kListening:
      if (state == TcpState::kOpen || state == TcpState::kPeerClosed) {
        c->call.Reset();
        net.TcpPeer(c->socket, c->call.peer_, sizeof(c->call.peer_));
        c->phase = Client::Phase::kReading;
        c->since_ms = now;
        return true;
      }
      if (state == TcpState::kListening) {
        c->since_ms = now;
      } else if (state == TcpState::kClosed) {
        net.TcpListen(c->socket, kPort);
        c->since_ms = now;
      } else if (now - c->since_ms > kCloseTimeoutMs) {
        net.TcpClose(c->socket);  // a connection that never opened
      }
      return false;
    case Client::Phase::kReading:
      return PollReading(c, now, state);
    case Client::Phase::kReplying:
      return PollReplying(c, now, state);
    case Client::Phase::kClosing: {
      // Read what the client still sends: closing over unread data could cost
      // it the reply.
      uint8_t scrap[256];
      net.TcpRead(c->socket, scrap, sizeof(scrap));
      if (state != TcpState::kClosed) {
        if (now - c->since_ms <= kCloseTimeoutMs) return false;
        net.TcpClose(c->socket);
      }
      c->phase = Client::Phase::kListening;
      c->since_ms = now;
      if (c->call.after_) c->call.after_();
      return true;
    }
  }
  return false;
}

bool WebService::PollReading(Client *c, uint32_t now,
                             NetworkService::TcpState state) {
  NetworkService &net = network();
  HttpRequest &request = c->call.request_;
  const size_t n =
      net.TcpRead(c->socket, reinterpret_cast<uint8_t *>(request.buffer()),
                  request.space());
  if (n && request.Received(n)) {
    requests_ = requests_ + 1;
    Answer(&c->call);
    c->phase = Client::Phase::kReplying;
    c->since_ms = now;
    return true;
  }
  if (n) return true;
  if (state == NetworkService::TcpState::kOpen &&
      now - c->since_ms <= kRequestTimeoutMs)
    return false;
  EndReply(c, now, false);
  return true;
}

bool WebService::PollReplying(Client *c, uint32_t now,
                              NetworkService::TcpState state) {
  WebCall &call = c->call;
  if (state == NetworkService::TcpState::kClosed ||
      now - c->since_ms > kReplyTimeoutMs) {
    EndReply(c, now, false);
    return true;
  }
  if (!call.send_size_ && !call.file_size_) {
    if (!call.next_) {
      // Not before the client has it all: closing gives up on what it hasn't.
      if (!network().TcpDrained(c->socket)) return false;
      EndReply(c, now, true);
      return true;
    }
    if (!call.NextPiece()) {
      EndReply(c, now, false);
      return true;
    }
  }
  NetworkService &net = network();
  size_t n;
  if (call.send_size_) {
    n = net.TcpWrite(c->socket, reinterpret_cast<const uint8_t *>(call.send_),
                     call.send_size_);
    call.send_ += n;
    call.send_size_ -= n;
  } else {
    n = net.TcpWrite(c->socket, call.file_, call.file_size_);
    call.file_ += n;
    call.file_size_ -= n;
  }
  if (!n) return false;
  c->since_ms = now;
  return true;
}

void WebService::EndReply(Client *c, uint32_t now, bool delivered) {
  if (c->call.end_) c->call.end_(&c->call);
  c->call.end_ = nullptr;
  // A reply cut short is shorter than its length, or has no last chunk, so the
  // client can tell. (The W5500's close at once would tell it nothing.)
  network().TcpDisconnect(c->socket);
  if (!delivered) c->call.after_ = nullptr;
  c->phase = Client::Phase::kClosing;
  c->since_ms = now;
}

void WebService::MakeRoom(uint32_t now) {
  Client *oldest = nullptr;
  for (Client &c : clients()) {
    if (c.phase == Client::Phase::kListening) return;
    if (c.phase == Client::Phase::kReading && c.call.request_.empty() &&
        now - c.since_ms > kMakeRoomMs &&
        (!oldest || now - c.since_ms > now - oldest->since_ms))
      oldest = &c;
  }
  if (oldest) EndReply(oldest, now, true);
}

// ---------------------------------------------------------------- answering

void WebService::Answer(WebCall *call) {
  const HttpRequest &r = call->request_;
  if (r.status()) {
    call->Error(r.status(), "Bad request");
  } else if (!HostIsOurs(*call)) {
    call->Error(403, "Not this Instrument's address or hostname");
  } else if (!AnswerEndpoint(call) && !AnswerFile(call)) {
    call->Error(404, "Not found");
  }
  if (!call->replied_) call->Error(503, "No reply");  // a handler's mistake
}

bool WebService::AnswerEndpoint(WebCall *call) {
  const HttpRequest &r = call->request_;
  const bool get = r.method() == HttpRequest::Method::kGet ||
                   r.method() == HttpRequest::Method::kHead;
  const bool post = r.method() == HttpRequest::Method::kPost;
  bool found = false;
  for (size_t i = 0; i < endpoint_count_; i++) {
    const Endpoint &e = endpoints_[i];
    if (strcmp(e.path, r.path())) continue;
    found = true;
    if (!(e.post ? post : get)) continue;
    const int refused = post ? PostRefused(*call) : 0;
    if (refused == 403) {
      call->Error(403, "From another web site");
    } else if (refused == 415) {
      call->Error(415, "Must be application/json");
    } else if (refused) {
      call->Error(refused, "Not a flat JSON object");
    } else if ((e.flags & kWebProtected) &&
               !(e.flags & kWebPolled ? LoggedIn(*call) : UseLogin(*call))) {
      call->Error(401, PasswordSet() ? "Log in first" : "Set a password first");
    } else {
      call->context_ = e.context;
      e.handler(call);
    }
    return true;
  }
  if (!found) return false;
  bool has_get = false, has_post = false;
  for (size_t i = 0; i < endpoint_count_; i++) {
    if (strcmp(endpoints_[i].path, r.path())) continue;
    (endpoints_[i].post ? has_post : has_get) = true;
  }
  call->SetHeader(
      has_get ? (has_post ? "Allow: GET, HEAD, POST" : "Allow: GET, HEAD")
              : "Allow: POST");
  call->Error(405, "Method not allowed");
  return true;
}

bool WebService::AnswerFile(WebCall *call) {
  const HttpRequest &r = call->request_;
  const WebFile *file = nullptr;
  // Core's own paths can't be replaced.
  const WebFileList lists[] = {CoreWebFiles(), app_files_};
  for (const WebFileList &list : lists)
    for (size_t i = 0; i < list.count && !file; i++)
      if (!strcmp(list.items[i].path, r.path())) file = &list.items[i];
  const bool root = !strcmp(r.path(), "/");
  if (!file && !root) return false;
  if (r.method() != HttpRequest::Method::kGet &&
      r.method() != HttpRequest::Method::kHead) {
    call->SetHeader("Allow: GET, HEAD");
    call->Error(405, "Method not allowed");
  } else if (!file) {
    call->Redirect("/config");
  } else if (!strcmp(r.path(), "/config") && !UseLogin(*call)) {
    call->Redirect("/login");
  } else {
    const char *match = r.Header("if-none-match");
    call->SendFile(*file, match && strstr(match, file->etag) ? 304 : 200);
  }
  return true;
}

bool WebService::HostIsOurs(const WebCall &call) {
  // Refusing other names stops a web site from pointing its own name at this
  // Instrument and so reading it from the visitor's browser.
  const char *host = call.request_.Header("host");
  char ip[16], hostname[48];
  network().Identity(ip, sizeof(ip), hostname, sizeof(hostname));
  const size_t size = strcspn(host, ":");
  if (host[size] && strcmp(host + size, ":80")) return false;
  if (size == strlen(ip) && !strncmp(host, ip, size)) return true;
  const size_t n = strlen(hostname);
  return size >= n && !strncasecmp(host, hostname, n) &&
         (size == n || host[n] == '.');
}

int WebService::PostRefused(const WebCall &call) {
  const HttpRequest &r = call.request_;
  // A browser sends Origin with every POST from a page, and asks first before
  // another site's page can send JSON: that request is refused (405).
  const char *origin = r.Header("origin");
  if (origin) {
    if (strncasecmp(origin, "http://", 7) ||
        strcasecmp(origin + 7, r.Header("host")))
      return 403;
  }
  const char *type = r.Header("content-type");
  constexpr char kJson[] = "application/json";
  if (!type || strncasecmp(type, kJson, sizeof(kJson) - 1) ||
      (type[sizeof(kJson) - 1] && !strchr("; ", type[sizeof(kJson) - 1])))
    return 415;
  return JsonIsFlatObject(r.body()) ? 0 : 400;
}

// ----------------------------------------------------------------- sessions

bool WebService::PasswordSet() {
  Lock();
  const bool set = config_.password[0] != 0;
  Unlock();
  return set;
}

void WebService::CheckPasswordChanged() {
  Lock();
  const bool changed = strcmp(config_.password, session_password_) != 0;
  if (changed)
    memcpy(session_password_, config_.password, sizeof(session_password_));
  Unlock();
  if (!changed) return;
  memset(sessions_, 0, sizeof(sessions_));
  wrong_logins_ = 0;
  LogInfo("Password changed: every web session ended");
}

WebService::Session *WebService::FindSession(const WebCall &call) {
  CheckPasswordChanged();
  char token[kTokenText];
  if (!call.request_.Cookie(kCookie, token, sizeof(token)) ||
      strlen(token) != kTokenText - 1)
    return nullptr;
  const uint32_t now = millis();
  for (Session &s : sessions_) {
    if (!s.token[0] || !SameText(s.token, token, kTokenText)) continue;
    if (now - s.used_ms > idle_limit_ms_) {
      s.token[0] = 0;
      return nullptr;
    }
    return &s;
  }
  return nullptr;
}

bool WebService::UseLogin(const WebCall &call) {
  Session *s = FindSession(call);
  if (s) s->used_ms = millis();
  return s && PasswordSet();
}

bool WebService::LoggedIn(const WebCall &call) {
  return FindSession(call) && PasswordSet();
}

size_t WebService::CountSessions(uint32_t now) {
  size_t n = 0;
  for (Session &s : sessions_) {
    if (s.token[0] && now - s.used_ms > idle_limit_ms_) s.token[0] = 0;
    if (s.token[0]) n++;
  }
  return n;
}

uint32_t WebService::LoginWaitSeconds() {
  if (wrong_logins_ < kMaxWrongLogins) return 0;
  const uint32_t waited = millis() - refused_since_ms_;
  if (waited < kLoginWaitMs) return (kLoginWaitMs - waited + 999) / 1000;
  wrong_logins_ = 0;
  return 0;
}

WebService::LoginResult WebService::Login(WebCall *call, const char *password) {
  CheckPasswordChanged();
  if (!session_password_[0]) return LoginResult::kNotSet;
  if (LoginWaitSeconds()) return LoginResult::kWait;
  char given[sizeof(session_password_)] = {};
  snprintf(given, sizeof(given), "%s", password);
  // Padded with NULs, like the stored one.
  char wanted[sizeof(session_password_)] = {};
  snprintf(wanted, sizeof(wanted), "%s", session_password_);
  if (strlen(password) >= sizeof(given) ||
      !SameText(given, wanted, sizeof(given))) {
    refused_since_ms_ = millis();
    wrong_logins_++;
    LogInfof("Wrong password from %s", call->peer());
    return LoginResult::kWrong;
  }
  wrong_logins_ = 0;
  uint8_t random[(kTokenText - 1) / 2];
  if (!RandomBytes(random, sizeof(random))) return LoginResult::kNoRandom;
  const uint32_t now = millis();
  Session *slot = &sessions_[0];
  for (Session &s : sessions_) {
    if (!s.token[0]) {
      slot = &s;
      break;
    }
    if (now - s.used_ms > now - slot->used_ms) slot = &s;
  }
  for (size_t i = 0; i < sizeof(random); i++) {
    static const char kHex[] = "0123456789abcdef";
    slot->token[2 * i] = kHex[random[i] >> 4];
    slot->token[2 * i + 1] = kHex[random[i] & 0xF];
  }
  slot->token[kTokenText - 1] = 0;
  slot->used_ms = now;
  char line[96];
  snprintf(line, sizeof(line),
           "Set-Cookie: %s=%s; Path=/; HttpOnly; SameSite=Strict", kCookie,
           slot->token);
  call->SetHeader(line);
  LogInfof("Logged in from %s", call->peer());
  return LoginResult::kOk;
}

void WebService::Logout(WebCall *call) {
  if (Session *s = FindSession(*call)) s->token[0] = 0;
  char line[96];
  snprintf(line, sizeof(line),
           "Set-Cookie: %s=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0",
           kCookie);
  call->SetHeader(line);
}

// --------------------------------------------------------- Config and Status

void WebService::DeclareConfig(ConfigList *list) {
  Secret(list->Text("password", "Web password", config_.password,
                    sizeof(config_.password)));
}

bool WebService::ValidateConfigField(const char *id, const ConfigValue &v,
                                     char *reason, size_t reason_size) {
  if (strcmp(id, "password") || !v.text[0] ||
      Characters(v.text) >= kMinPassword)
    return true;
  snprintf(reason, reason_size, "At least %u characters (or none, to clear it)",
           static_cast<unsigned>(kMinPassword));
  return false;
}

void WebService::GetStatus(StatusList *list) {
  list->Boolean("passwordSet", "Password set", config_.password[0] != 0);
  list->Integer("sessions", "Logged in", session_count_);
  list->Integer("requests", "Requests", requests_);
}

// -------------------------------------------------------------------- SCPI

namespace {

void DiagIdle(ScpiCall *c) {
  int32_t s;
  if (c->ExpectParams(1) && c->IntegerParam(0, 1, 86400, &s))
    static_cast<WebService *>(c->context())->SetIdleLimit(s);
}

}  // namespace

void WebService::RegisterScpiCommands(ScpiRegistry *r) {
  /** @scpi
   * command: DIAGnostic:WEB:IDLE
   * form: set
   * syntax: DIAGnostic:WEB:IDLE <seconds>
   * brief: Set how long a web login lasts without being used, until the next restart.
   * param: seconds | integer 1-86400 | Idle time. The default is 28800 (8 h).
   * errors: -104, -109, -203, -222
   * group: Engineering
   * example: DIAG:WEB:IDLE 28800 | A web login ends after 8 hours without a request.
   */
  r->Register("DIAGnostic:WEB:IDLE", DiagIdle, this, kScpiProtected);
}

}  // namespace gte
