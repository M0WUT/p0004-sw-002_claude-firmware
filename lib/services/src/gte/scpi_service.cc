#include "gte/scpi_service.h"

#include <STM32FreeRTOS.h>
#include <semphr.h>

#include <cstdio>
#include <cstring>

#include "gte/fatal.h"
#include "gte/gte.h"
#include "gte/logging_helper.h"
#include "gte/network_service.h"
#include "gte/pending_operations.h"
#include "gte/service_helper.h"
#include "gte/ui_service.h"
#include "gte/usb_device_service.h"
#include "gte/watchdog.h"

namespace gte {

// --------------------------------------------------------------- ScpiStatus

void ScpiStatus::Begin() {
  if (!mutex_) mutex_ = xSemaphoreCreateRecursiveMutex();
}

void ScpiStatus::Lock() {
  if (mutex_ && xTaskGetSchedulerState() == taskSCHEDULER_RUNNING) {
    xSemaphoreTakeRecursive(static_cast<SemaphoreHandle_t>(mutex_),
                            portMAX_DELAY);
  }
}

void ScpiStatus::Unlock() {
  if (mutex_ && xTaskGetSchedulerState() == taskSCHEDULER_RUNNING)
    xSemaphoreGiveRecursive(static_cast<SemaphoreHandle_t>(mutex_));
}

static uint8_t EsrBitFor(int16_t code) {
  if (code <= -100 && code > -200) return ScpiStatus::kCme;
  if (code <= -200 && code > -300) return ScpiStatus::kExe;
  if (code <= -300 && code > -400) return ScpiStatus::kDde;
  if (code <= -400 && code > -500) return ScpiStatus::kQye;
  return 0;  // positive codes (Warnings) use QUEStionable bit 9 instead
}

void ScpiStatus::Push(int16_t code, const char *text) {
  Lock();
  if (count_ >= kQueueSize) {
    // SCPI-99 21.8.1: the newest entry becomes -350; the oldest are kept.
    Entry &last = queue_[(head_ + kQueueSize - 1) % kQueueSize];
    last.code = scpi_errors::kQueueOverflow;
    snprintf(last.text, sizeof(last.text), "%s",
             ScpiErrorText(scpi_errors::kQueueOverflow));
    esr_ |= kDde;
  } else {
    Entry &e = queue_[(head_ + count_) % kQueueSize];
    e.code = code;
    snprintf(e.text, sizeof(e.text), "%s", text);
    count_++;
    esr_ |= EsrBitFor(code);
  }
  Unlock();
}

bool ScpiStatus::Pop(int16_t *code, char *text, size_t size) {
  Lock();
  bool any = count_ > 0;
  if (any) {
    *code = queue_[head_].code;
    snprintf(text, size, "%s", queue_[head_].text);
    head_ = (head_ + 1) % kQueueSize;
    count_--;
  }
  Unlock();
  return any;
}

size_t ScpiStatus::Count() {
  Lock();
  size_t n = count_;
  Unlock();
  return n;
}

void ScpiStatus::SetEsr(uint8_t bits) {
  Lock();
  esr_ |= bits;
  Unlock();
}

uint8_t ScpiStatus::TakeEsr() {
  Lock();
  uint8_t v = esr_;
  esr_ = 0;
  Unlock();
  return v;
}

uint8_t ScpiStatus::Stb() {
  Lock();
  uint8_t stb = 0;
  if (count_) stb |= 1 << 2;
  const uint16_t *e = enables_;
  if (ques_event_ & e[static_cast<int>(Enable::kQues)]) stb |= 1 << 3;
  if (esr_ & e[static_cast<int>(Enable::kEse)]) stb |= 1 << 5;
  if (oper_event_ & e[static_cast<int>(Enable::kOper)]) stb |= 1 << 7;
  if (stb & e[static_cast<int>(Enable::kSre)] & ~(1 << 6)) stb |= 1 << 6;
  Unlock();
  return stb;
}

uint16_t ScpiStatus::Get(Enable which) {
  Lock();
  uint16_t v = enables_[static_cast<int>(which)];
  Unlock();
  return v;
}

void ScpiStatus::Set(Enable which, uint16_t value) {
  Lock();
  enables_[static_cast<int>(which)] = value;
  Unlock();
}

uint16_t ScpiStatus::OperCondition() {
  Lock();
  uint16_t v = oper_cond_;
  Unlock();
  return v;
}

uint16_t ScpiStatus::TakeOperEvent() {
  Lock();
  uint16_t v = oper_event_;
  oper_event_ = 0;
  Unlock();
  return v;
}

void ScpiStatus::SetOperCondition(uint16_t mask, bool on) {
  Lock();
  uint16_t was = oper_cond_;
  oper_cond_ = on ? (oper_cond_ | mask) : (oper_cond_ & ~mask);
  oper_event_ |= oper_cond_ & ~was;
  Unlock();
}

uint16_t ScpiStatus::QuesCondition() {
  return log().WarningCount() ? kQuesWarning : 0;
}

uint16_t ScpiStatus::TakeQuesEvent() {
  Lock();
  uint16_t v = ques_event_;
  ques_event_ = 0;
  Unlock();
  return v;
}

void ScpiStatus::LatchQues(uint16_t bits) {
  Lock();
  ques_event_ |= bits;
  Unlock();
}

void ScpiStatus::Clear() {
  Lock();
  count_ = 0;
  head_ = 0;
  esr_ = 0;
  oper_event_ = 0;
  ques_event_ = 0;
  Unlock();
}

void ScpiStatus::Preset() {
  Lock();
  enables_[static_cast<int>(Enable::kOper)] = 0;
  enables_[static_cast<int>(Enable::kQues)] = 0;
  Unlock();
}

// -------------------------------------------------------------- ScpiService

void ScpiService::Initialise() {
  status_.Begin();
  // Warnings raised before SCPI existed (e.g. "Recovered from a watchdog
  // reset") are queued first; every later raise arrives through the listener.
  Warning active[kMaxWarnings];
  size_t n = log().Warnings(active, kMaxWarnings);
  for (size_t i = 0; i < n; i++) OnWarning(this, active[i], true);
  log().AddWarningListener(OnWarning, this);
  static_assert(sizeof(NetworkService::kScpiSockets) == kTcpSockets);
}

void ScpiService::GetStatus(StatusList *list) {
  list->Boolean("remote", "Remote operation", remote_);
}

void ScpiService::OnWarning(void *self, const Warning &w, bool is_new) {
  (void)is_new;  // every raise is queued
  ScpiService *s = static_cast<ScpiService *>(self);
  char text[ScpiStatus::kTextSize];
  snprintf(text, sizeof(text), "%s%s%s", w.message,
           w.supplementary[0] ? ": " : "", w.supplementary);
  s->status_.Push(static_cast<int16_t>(w.code), text);
  s->status_.LatchQues(ScpiStatus::kQuesWarning);
}

void ScpiService::Register(const char *header, ScpiHandler handler,
                           void *context, uint8_t flags) {
  switch (parser_.Add(header, handler, context, flags)) {
    case ScpiParser::AddResult::kOk:
      return;
    case ScpiParser::AddResult::kFull:
      FatalError(kScpiTableFull, header);
    case ScpiParser::AddResult::kCollision:
      FatalError(kScpiHashCollision, header);
    case ScpiParser::AddResult::kTooLong:
      FatalError(kScpiHeaderTooLong, header);
    case ScpiParser::AddResult::kShortForm:
      FatalError(kScpiShortForm, header);
  }
}

void ScpiService::RegisterScpiCommands(ScpiRegistry *registry) {
  RegisterCoreScpiCommands(registry, this);
}

void ScpiService::RegisterServiceCommands() {
  ServiceHelper &all = services();
  for (size_t i = 0; i < all.count(); i++)
    all.At(i)->RegisterScpiCommands(this);
  for (size_t i = 0; i < all.count(); i++)
    RegisterServiceLabelCommands(this, all.At(i));
  LogInfof("%u SCPI commands, %u keywords",
           static_cast<unsigned>(parser_.count()),
           static_cast<unsigned>(parser_.token_count()));
}

void ScpiService::PushError(int16_t code, const char *info) {
  char text[ScpiStatus::kTextSize];
  snprintf(text, sizeof(text), "%s%s%s", ScpiErrorText(code),
           info && *info ? "; " : "", info ? info : "");
  status_.Push(code, text);
}

void ScpiService::Error(int16_t code, const char *info) {
  PushError(code, info);
}

bool ScpiService::Allowed(uint8_t flags) {
  return !(flags & kScpiProtected) || diag_unlocked_;
}

namespace {

// Responses go straight to the CDC port. A PC that doesn't read holds the SCPI
// task here, checking in with the watchdog, for as long as it keeps the port
// open: nothing is lost, and the input waits behind it. Closing the port, or
// the Local key, ends the wait and drops the rest of the reply.
class CdcOutput : public Print {
 public:
  CdcOutput(int watchdog_id, const volatile bool *local_requested)
      : watchdog_id_(watchdog_id), local_requested_(local_requested) {}
  size_t write(uint8_t c) override { return write(&c, 1); }
  size_t write(const uint8_t *buf, size_t n) override {
    size_t done = 0;
    while (done < n && !dead_) {
      done += usb_device().CdcWrite(buf + done, n - done);
      if (done == n) break;
      if (!usb_device().CdcSessionOpen() || *local_requested_) {
        dead_ = true;
        break;
      }
      watchdog().Checkin(watchdog_id_);
      vTaskDelay(1);
    }
    return n;
  }

 private:
  int watchdog_id_;
  const volatile bool *local_requested_;
  bool dead_ = false;
};

// Responses gathered into whole segments. A client that takes nothing for
// kStallMs loses the connection; until then the SCPI task waits for it,
// checking in with the watchdog.
class TcpOutput : public Print {
 public:
  TcpOutput(uint8_t socket, int watchdog_id)
      : socket_(socket), watchdog_id_(watchdog_id) {}
  size_t write(uint8_t c) override { return write(&c, 1); }
  size_t write(const uint8_t *buf, size_t n) override {
    for (size_t i = 0; i < n; i++) {
      if (used_ == sizeof(buf_)) Send();
      buf_[used_++] = buf[i];
    }
    return n;
  }
  void Send() {
    size_t done = 0;
    uint32_t moved = millis();
    while (done < used_ && !dead_) {
      const size_t n = network().TcpWrite(socket_, buf_ + done, used_ - done);
      if (n) {
        done += n;
        moved = millis();
        continue;
      }
      const auto state = network().GetTcpState(socket_);
      if (state != NetworkService::TcpState::kOpen &&
          state != NetworkService::TcpState::kPeerClosed) {
        dead_ = true;
      } else if (millis() - moved > kStallMs) {
        network().TcpClose(socket_);
        dead_ = true;
      }
      watchdog().Checkin(watchdog_id_);
      vTaskDelay(1);
    }
    used_ = 0;
  }

 private:
  static constexpr uint32_t kStallMs = 5000;
  uint8_t socket_;
  int watchdog_id_;
  bool dead_ = false;
  size_t used_ = 0;
  uint8_t buf_[512];
};

}  // namespace

// Run the line just received, or the rest of a held one.
void ScpiService::RunLine(bool resume) {
  const char *reply = wait_reply_;
  waiting_ = false;
  wait_reply_ = nullptr;
  if (owner_ == Owner::kTcp) {
    TcpOutput out(NetworkService::kScpiSockets[tcp_index_], watchdog_id);
    if (resume)
      parser_.Resume(reply, &out, this);
    else
      parser_.Execute(line_, &out, this);
    out.Send();
  } else {
    CdcOutput out(watchdog_id, &local_requested_);
    if (resume)
      parser_.Resume(reply, &out, this);
    else
      parser_.Execute(line_, &out, this);
    usb_device().CdcFlush();
  }
}

void ScpiService::WaitForOperations(const char *reply) {
  waiting_ = true;
  wait_reply_ = reply;
}

void ScpiService::ArmOpc() { opc_armed_ = true; }

// A held line runs on, and an armed *OPC fires, once nothing is pending.
void ScpiService::PollOperations() {
  if (!waiting_ && !opc_armed_) return;
  if (!operations().Empty()) return;
  if (opc_armed_) {
    opc_armed_ = false;
    status_.SetEsr(ScpiStatus::kOpc);
  }
  if (waiting_ && owner_ != Owner::kNone) RunLine(true);
}

void ScpiService::Feed(uint8_t c) {
  if (c == '\n') {
    if (line_len_ && line_[line_len_ - 1] == '\r') line_len_--;
    if (overrun_ || line_len_ > kMaxLine) {
      PushError(scpi_errors::kInputBufferOverrun);
    } else {
      line_[line_len_] = 0;
      if (owner_ == Owner::kNone) Claim(Owner::kUsb, "");
      // Local is waiting: the rest of the input is dropped with the session.
      if (line_len_ && !LocalWaiting()) RunLine(false);
    }
    line_len_ = 0;
    overrun_ = false;
    return;
  }
  if (overrun_) return;        // discard up to the end of the line
  if (line_len_ > kMaxLine) {  // room for kMaxLine characters and a CR
    overrun_ = true;
    return;
  }
  line_[line_len_++] = static_cast<char>(c);
}

void ScpiService::FeedInput() {
  while (InputLeft() && !waiting_ && !LocalWaiting()) {
    const uint8_t c = input_[input_pos_++];
    if (owner_ != Owner::kTcp && usb_skip_) {  // the rest of a dropped line
      if (c == '\n') usb_skip_ = false;
      continue;
    }
    Feed(c);
  }
}

// ------------------------------------------------------------- the session

void ScpiService::OwnerText(char *buf, size_t size) const {
  if (owner_ == Owner::kTcp)
    snprintf(buf, size, "TCP %s", peer_);
  else
    snprintf(buf, size, "USB");
}

void ScpiService::Claim(Owner owner, const char *peer) {
  if (owner == Owner::kTcp) DropLine();  // USB's, if it had begun one
  owner_ = owner;
  local_ = false;
  snprintf(peer_, sizeof(peer_), "%s", peer);
  char who[24];
  OwnerText(who, sizeof(who));
  LogInfof("Session opened: %s", who);
  UpdateRemote();
}

void ScpiService::Release(const char *why) {
  LogInfof("Session released: %s%s", owner_ == Owner::kTcp ? "TCP" : "USB",
           why);
  DropLine();
  // A wait, an armed *OPC and unread input go with the session; pending work
  // carries on (issue #72).
  parser_.Abandon();
  waiting_ = false;
  wait_reply_ = nullptr;
  opc_armed_ = false;
  input_pos_ = input_len_ = 0;
  owner_ = Owner::kNone;
  local_ = false;
  UpdateRemote();
}

// The Local key: close the session, and ignore a CDC port open now (holding
// the session or waiting behind TCP's) until DTR goes low.
void ScpiService::ReleaseForLocal() {
  // Only for the remote operation the key was held in: not a session that has
  // ended or sent SYSTem:LOCal meanwhile, or one that has started since.
  const bool valid = LocalWaiting();
  local_requested_ = false;
  if (!valid) return;
  if (usb_open_) usb_ignored_ = true;
  if (owner_ == Owner::kTcp) HangUp(tcp_index_, millis());
  Release(" (Local)");
}

void ScpiService::SetLocal(bool local) {
  if (owner_ == Owner::kNone) return;
  local_ = local;
  UpdateRemote();
}

void ScpiService::UpdateRemote() {
  const bool remote = owner_ != Owner::kNone && !local_;
  if (remote == remote_) return;
  if (remote) remote_starts_ = remote_starts_ + 1;
  remote_ = remote;
  ui().RemoteOperationSound(remote);
}

// Forget a half-received line. If it was USB's, the rest of it is still to
// come, and must not run as a command of its own.
void ScpiService::DropLine() {
  if (owner_ != Owner::kTcp && (line_len_ || overrun_)) usb_skip_ = true;
  line_len_ = 0;
  overrun_ = false;
}

void ScpiService::Refuse(const char *who) {
  char holder[24];
  OwnerText(holder, sizeof(holder));
  Warnf(kScpiSessionRefused, "%s, while %s holds it", who, holder);
}

void ScpiService::HangUp(size_t i, uint32_t now) {
  network().TcpDisconnect(NetworkService::kScpiSockets[i]);
  tcp_[i].hanging_up = true;
  tcp_[i].since_ms = now;
}

void ScpiService::PollUsb() {
  UsbDeviceService &usb = usb_device();
  const bool open = usb.CdcSessionOpen();
  if (open != usb_open_) {
    usb_open_ = open;
    if (open && owner_ == Owner::kNone) {
      Claim(Owner::kUsb, "");
    } else if (open) {
      Refuse("USB");
    } else {
      if (owner_ != Owner::kTcp) DropLine();
      if (owner_ == Owner::kUsb) Release();
      usb_skip_ = false;
      usb_ignored_ = false;
    }
  }
  if (!open || usb_ignored_) {
    usb.CdcDiscardInput();
    return;
  }
  if (owner_ == Owner::kTcp) {
    uint8_t buf[64];
    size_t n;
    while ((n = usb.CdcRead(buf, sizeof(buf))) > 0)
      usb_skip_ = buf[n - 1] != '\n';
    return;
  }
  // While a line is held, or Local waits, the rest stays in the CDC buffer.
  for (;;) {
    FeedInput();
    if (InputLeft() || waiting_ || LocalWaiting()) return;
    const size_t n = usb.CdcRead(input_, sizeof(input_));
    if (!n) return;
    input_pos_ = 0;
    input_len_ = n;
  }
}

void ScpiService::Listen(size_t i) {
  tcp_[i].hanging_up = false;
  network().TcpListen(NetworkService::kScpiSockets[i], kTcpPort);
}

void ScpiService::PollTcp(size_t i, uint32_t now) {
  using State = NetworkService::TcpState;
  constexpr uint32_t kHangUpMs = 1000;  // for the peer to answer our FIN
  constexpr int kMaxChunks = 16;        // per Tick, so USB gets its turn
  const uint8_t socket = NetworkService::kScpiSockets[i];
  const bool mine = owner_ == Owner::kTcp && tcp_index_ == i;
  State state = network().GetTcpState(socket);

  if (state == State::kClosed) {
    if (mine) Release();
    Listen(i);
    return;
  }
  if (state == State::kListening) return;
  if (tcp_[i].hanging_up) {
    if (now - tcp_[i].since_ms >= kHangUpMs) network().TcpClose(socket);
    return;
  }
  if (state == State::kBusy) return;
  if (!mine) {
    // The session's client may have closed since its socket was looked at this
    // Tick and connected again here at once (issue #85): end that session
    // first. One whose client has gone isn't a reason to refuse: if it can't
    // end yet (Local waits, or more input is left than one poll reads), this
    // connection waits for a later Tick.
    if (owner_ == Owner::kTcp) {
      PollTcp(tcp_index_, now);
      if (owner_ == Owner::kTcp &&
          network().GetTcpState(NetworkService::kScpiSockets[tcp_index_]) ==
              State::kPeerClosed)
        return;
    }
    char peer[16];
    network().TcpPeer(socket, peer, sizeof(peer));
    if (owner_ != Owner::kNone) {
      HangUp(i, now);
      char who[24];
      snprintf(who, sizeof(who), "TCP %s", peer);
      Refuse(who);
      return;
    }
    tcp_index_ = i;
    Claim(Owner::kTcp, peer);
  }
  for (int chunk = 0; chunk < kMaxChunks && !LocalWaiting(); chunk++) {
    // Looked at before reading: once the client has closed, what is there to
    // read is all there will be.
    state = network().GetTcpState(socket);
    if (state != State::kOpen && state != State::kPeerClosed) return;
    FeedInput();
    // While a line is held, the rest stays in the socket's buffer; a client
    // that closes meanwhile ends the session.
    if ((waiting_ || InputLeft()) && state != State::kPeerClosed) return;
    const size_t n =
        waiting_ ? 0 : network().TcpRead(socket, input_, sizeof(input_));
    if (n) {
      input_pos_ = 0;
      input_len_ = n;
      FeedInput();
      watchdog().Checkin(watchdog_id);
      continue;
    }
    if (state == State::kPeerClosed) {
      HangUp(i, now);
      Release();
      // Listen again before serving the other socket (issue #86): the W5500
      // has no backlog, so until then only the other socket takes a
      // connection, and a client that closes it and connects again at once is
      // refused. The close finishes when the client answers our FIN, one round
      // trip; one that doesn't answer in time is left to a later Tick.
      constexpr uint32_t kCloseWaitMs = 3;
      for (uint32_t waited = 0;; waited++) {
        if (network().GetTcpState(socket) == State::kClosed) {
          Listen(i);
          break;
        }
        if (waited == kCloseWaitMs) break;
        vTaskDelay(1);
      }
    }
    return;
  }
}

void ScpiService::Tick() {
  const uint32_t now = millis();
  // Before any input: none is run while Local waits.
  if (local_requested_) ReleaseForLocal();
  PollOperations();
  PollUsb();
  // The session's own socket first: a client that closes and reconnects at once
  // must find the session free.
  const size_t first = tcp_index_;
  PollTcp(first, now);
  PollTcp(1 - first, now);
}

}  // namespace gte
