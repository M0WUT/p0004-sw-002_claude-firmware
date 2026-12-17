// PROTOTYPE (issue #93), throwaway. An Application that downloads a file over
// HTTPS into the spare flash bank, on socket 1, and swaps the flash banks.
//
//   PROTotype:TIME <epoch s>              set the clock (no NTP on the bench)
//   PROTotype:DOWNload "<https url>"      into the spare bank
//   PROTotype:VIA "<ip>",<port>           connect there, whatever the URL's
//   host PROTotype:STATus?                     how the last job went, as JSON
//   PROTotype:BANK?                       label, SWAP_BANK, spare bank's
//   vectors PROTotype:BANK:SWAP                   swap and restart
#include <Arduino.h>
#include <STM32FreeRTOS.h>

#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>

#include "gte/application_service.h"
#include "gte/gte.h"
#include "gte/heap.h"
#include "gte/ipv4.h"
#include "gte/network_service.h"
#include "gte/random_source.h"
#include "gte/scpi.h"
#include "gte/time_helper.h"
#include "gte/ui_service.h"

#ifdef PROTO_TLS
#include <mbedtls/platform.h>
#include <mbedtls/platform_time.h>
#include <mbedtls/platform_util.h>
#include <mbedtls/ssl.h>
#include <mbedtls/x509_crt.h>
#include <psa/crypto.h>

#include "roots.h"
#ifdef PROTO_TEST_CA
#include "test_ca.h"
#endif
#endif

#if defined(PROTO_IMAGE_R)
#define PROTO_LABEL "R"
#elif defined(PROTO_IMAGE_B)
#define PROTO_LABEL "B"
#else
#define PROTO_LABEL "A"
#endif

namespace {

using gte::HeapFree;
using gte::HeapLowest;
using gte::network;
using gte::NetworkService;

constexpr uint32_t kSpare = 0x08100000;  // whichever bank isn't running
constexpr uint32_t kBankSize = 1024 * 1024;
constexpr uint32_t kSector = 128 * 1024;
constexpr uint8_t kSocket = NetworkService::kNtpSocket;

struct Result {
  volatile bool running = false;
  char state[24] = "idle";
  char error[96] = "";
  int status = 0;  // HTTP
  uint32_t length = 0, got = 0;
  uint32_t dns_ms[2] = {}, connect_ms[2] = {}, handshake_ms[2] = {},
           reply_ms[2] = {};
  char tls[2][64] = {};
  uint32_t body_ms = 0, erase_ms = 0, erase_max_ms = 0, program_ms = 0,
           total_ms = 0;
  size_t heap_before = 0, heap_low = 0, heap_after = 0;
  uint32_t stack_free = 0;  // bytes never used
  char sha256[65] = "";
};
Result g_r;

#ifdef PROTO_TLS
char g_url[200];
uint8_t g_via[4];  // relay.py
uint16_t g_via_port = 0;
constexpr size_t kStackWords = 3072;
#endif

bool Swapped() { return FLASH->OPTCR & FLASH_OPTCR_SWAP_BANK; }

// ------------------------------------------------------------- spare bank

// Programs the spare bank in order, erasing each sector as it's reached.
class SpareWriter {
 public:
  bool Write(const uint8_t *data, size_t size) {
    while (size) {
      const size_t n = min(size, sizeof(word_) - fill_);
      memcpy(reinterpret_cast<uint8_t *>(word_) + fill_, data, n);
      fill_ += n;
      data += n;
      size -= n;
      if (fill_ == sizeof(word_) && !Flush()) return false;
    }
    return true;
  }
  bool Finish() {
    if (!fill_) return true;
    memset(reinterpret_cast<uint8_t *>(word_) + fill_, 0xFF,
           sizeof(word_) - fill_);
    return Flush();
  }

 private:
  bool Flush() {
    if (at_ >= kBankSize) return false;
    HAL_FLASH_Unlock();
    bool ok = true;
    if (at_ % kSector == 0) {
      FLASH_EraseInitTypeDef e = {};
      e.TypeErase = FLASH_TYPEERASE_SECTORS;
      e.Banks = FLASH_BANK_2;  // the logical bank: at kSpare, swapped or not
      e.Sector = at_ / kSector;
      e.NbSectors = 1;
      e.VoltageRange = FLASH_VOLTAGE_RANGE_4;
      uint32_t bad;
      const uint32_t t = millis();
      ok = HAL_FLASHEx_Erase(&e, &bad) == HAL_OK;
      const uint32_t took = millis() - t;
      g_r.erase_ms += took;
      if (took > g_r.erase_max_ms) g_r.erase_max_ms = took;
    }
    const uint32_t t = micros();
    ok = ok && HAL_FLASH_Program(FLASH_TYPEPROGRAM_FLASHWORD, kSpare + at_,
                                 reinterpret_cast<uint32_t>(word_)) == HAL_OK;
    program_us_ += micros() - t;
    g_r.program_ms = program_us_ / 1000;
    HAL_FLASH_Lock();
    at_ += sizeof(word_);
    fill_ = 0;
    return ok;
  }
  uint32_t word_[8];  // a flash word: 256 bits
  size_t fill_ = 0;
  uint32_t at_ = 0;
  uint32_t program_us_ = 0;
};

bool SpareLooksBootable() {
  SCB_InvalidateDCache_by_Addr(reinterpret_cast<uint32_t *>(kSpare), 32);
  const volatile uint32_t *v = reinterpret_cast<volatile uint32_t *>(kSpare);
  return v[0] > 0x24000000 && v[0] <= 0x24080000 && v[1] >= 0x08000000 &&
         v[1] < 0x08100000;
}

void SwapTask(void *) {
  vTaskDelay(pdMS_TO_TICKS(200));  // let the SCPI reply go
  FLASH_OBProgramInitTypeDef ob = {};
  ob.OptionType = OPTIONBYTE_USER;
  ob.USERType = OB_USER_SWAP_BANK;
  ob.USERConfig = Swapped() ? OB_SWAP_BANK_DISABLE : OB_SWAP_BANK_ENABLE;
  HAL_FLASH_Unlock();
  HAL_FLASH_OB_Unlock();
  const uint32_t t = micros();
  const bool ok =
      HAL_FLASHEx_OBProgram(&ob) == HAL_OK && HAL_FLASH_OB_Launch() == HAL_OK;
  const uint32_t us = micros() - t;
  HAL_FLASH_OB_Lock();
  HAL_FLASH_Lock();
  char text[80];
  snprintf(text, sizeof(text), "Bank swap %s in %" PRIu32 " us",
           ok ? "programmed" : "FAILED", us);
  if (ok) gte::Restart("PROTO", text);
  gte::HelperLog("PROTO", gte::LogLevel::kError, text);
  vTaskDelete(nullptr);
}

// --------------------------------------------------------------- download

#ifdef PROTO_TLS
bool Fail(const char *what, int code = 0) {
  if (!g_r.error[0])
    snprintf(g_r.error, sizeof(g_r.error), "%s%s%04x", what,
             code ? " -0x" : " ", static_cast<unsigned>(-code));
  return false;
}

int Send(void *, const unsigned char *buf, size_t size) {
  const auto state = network().GetTcpState(kSocket);
  if (state != NetworkService::TcpState::kOpen) return MBEDTLS_ERR_SSL_CONN_EOF;
  const size_t n = network().TcpWrite(kSocket, buf, size);
  return n ? static_cast<int>(n) : MBEDTLS_ERR_SSL_WANT_WRITE;
}

int Receive(void *, unsigned char *buf, size_t size) {
  const auto state = network().GetTcpState(kSocket);  // before the read
  const size_t n = network().TcpRead(kSocket, buf, size);
  if (n) return static_cast<int>(n);
  return state == NetworkService::TcpState::kOpen ? MBEDTLS_ERR_SSL_WANT_READ
                                                  : MBEDTLS_ERR_SSL_CONN_EOF;
}

constexpr uint32_t kQuietMs = 15000;  // nothing for this long: give up

// One HTTPS connection: look up, connect, handshake, ask. Everything mbedTLS
// allocates goes when it's destroyed, before the next one.
class Https {
 public:
  Https() {
    mbedtls_ssl_init(&ssl_);
    mbedtls_ssl_config_init(&conf_);
    mbedtls_x509_crt_init(&ca_);
  }
  ~Https() {
    mbedtls_ssl_close_notify(&ssl_);
    mbedtls_ssl_free(&ssl_);
    mbedtls_ssl_config_free(&conf_);
    mbedtls_x509_crt_free(&ca_);
    network().TcpDisconnect(kSocket);
    vTaskDelay(pdMS_TO_TICKS(20));
    network().TcpClose(kSocket);
  }

  bool Open(int hop, const char *host, uint16_t port) {
    uint32_t t = millis();
    uint8_t ip[4];
    snprintf(g_r.state, sizeof(g_r.state), "look up %d", hop);
    if (g_via_port) {
      memcpy(ip, g_via, 4);
      port = g_via_port;
    } else if (!LookUp(host, ip)) {
      return false;
    }
    g_r.dns_ms[hop] = millis() - t;

    t = millis();
    snprintf(g_r.state, sizeof(g_r.state), "connect %d", hop);
    if (!network().TcpConnect(kSocket, ip, port)) return Fail("no network");
    NetworkService::TcpState s;
    // It reads as closed until the W5500 has started to connect.
    while ((s = network().GetTcpState(kSocket)) ==
               NetworkService::TcpState::kBusy ||
           (s == NetworkService::TcpState::kClosed && millis() - t < 50)) {
      if (millis() - t > kQuietMs) return Fail("connect timed out");
      vTaskDelay(1);
    }
    if (s != NetworkService::TcpState::kOpen) return Fail("refused");
    g_r.connect_ms[hop] = millis() - t;

    t = millis();
    snprintf(g_r.state, sizeof(g_r.state), "handshake %d", hop);
    for (const Root &r : kRoots) {
      const int e = mbedtls_x509_crt_parse_der_nocopy(&ca_, r.der, r.size);
      if (e) return Fail("root", e);
    }
#ifdef PROTO_TEST_CA
    mbedtls_x509_crt_parse_der_nocopy(&ca_, kTestCa, sizeof(kTestCa));
#endif
    int e = mbedtls_ssl_config_defaults(&conf_, MBEDTLS_SSL_IS_CLIENT,
                                        MBEDTLS_SSL_TRANSPORT_STREAM,
                                        MBEDTLS_SSL_PRESET_DEFAULT);
    if (e) return Fail("config", e);
    mbedtls_ssl_conf_authmode(&conf_, MBEDTLS_SSL_VERIFY_REQUIRED);
    mbedtls_ssl_conf_ca_chain(&conf_, &ca_, nullptr);
    if ((e = mbedtls_ssl_setup(&ssl_, &conf_))) return Fail("setup", e);
    if ((e = mbedtls_ssl_set_hostname(&ssl_, host))) return Fail("name", e);
    mbedtls_ssl_set_bio(&ssl_, nullptr, Send, Receive, nullptr);
    while ((e = mbedtls_ssl_handshake(&ssl_))) {
      if (!Again(e) || millis() - t > kQuietMs) {
        const uint32_t flags = mbedtls_ssl_get_verify_result(&ssl_);
        if (flags && flags != 0xFFFFFFFF) {
          char why[48];
          snprintf(why, sizeof(why), "certificate refused, flags %06" PRIx32,
                   flags);
          return Fail(why, e);
        }
        return Fail("handshake", e);
      }
      vTaskDelay(1);
    }
    g_r.handshake_ms[hop] = millis() - t;
    snprintf(g_r.tls[hop], sizeof(g_r.tls[hop]), "%s %s",
             mbedtls_ssl_get_version(&ssl_),
             mbedtls_ssl_get_ciphersuite(&ssl_));
    return true;
  }

  bool Ask(const char *path, const char *host, uint16_t port) {
    char colon[8] = "";
    if (port != 443) snprintf(colon, sizeof(colon), ":%u", port);
    return Put("GET ") && Put(path) && Put(" HTTP/1.1\r\nHost: ") &&
           Put(host) && Put(colon) &&
           Put("\r\nUser-Agent: GTE\r\nAccept: */*\r\nConnection: "
               "close\r\n\r\n");
  }

  // Up to `size` bytes; 0 at the end, -1 on an error.
  int Read(uint8_t *buf, size_t size) {
    const uint32_t t = millis();
    for (;;) {
      const int n = mbedtls_ssl_read(&ssl_, buf, size);
      if (n > 0) return n;
      if (n == 0 || n == MBEDTLS_ERR_SSL_PEER_CLOSE_NOTIFY ||
          n == MBEDTLS_ERR_SSL_CONN_EOF)
        return 0;
      if (!Again(n)) {
        Fail("read", n);
        return -1;
      }
      if (millis() - t > kQuietMs) {
        Fail("read timed out");
        return -1;
      }
      vTaskDelay(1);
    }
  }

 private:
  static bool Again(int e) {
    return e == MBEDTLS_ERR_SSL_WANT_READ || e == MBEDTLS_ERR_SSL_WANT_WRITE ||
           e == MBEDTLS_ERR_SSL_RECEIVED_NEW_SESSION_TICKET;
  }

  static bool LookUp(const char *host, uint8_t ip[4]) {
    NetworkService::Lookup lookup;
    for (int attempt = 0; attempt < 3; attempt++) {
      auto r = network().StartLookup(kSocket, host, &lookup, ip);
      while (r == NetworkService::LookupResult::kPending) {
        vTaskDelay(2);
        r = network().PollLookup(kSocket, &lookup, ip);
      }
      if (r == NetworkService::LookupResult::kFound) return true;
    }
    return Fail(lookup.why);
  }

  bool Put(const char *text) {
    size_t left = strlen(text);
    const uint32_t t = millis();
    while (left) {
      const int n = mbedtls_ssl_write(
          &ssl_, reinterpret_cast<const uint8_t *>(text), left);
      if (n > 0) {
        text += n;
        left -= n;
      } else if (!Again(n) || millis() - t > kQuietMs) {
        return Fail("write", n);
      } else {
        vTaskDelay(1);
      }
    }
    return true;
  }

  mbedtls_ssl_context ssl_;
  mbedtls_ssl_config conf_;
  mbedtls_x509_crt ca_;
};

// "https://host[:port]/path", split in place; path keeps its '/' by moving the
// host down over the scheme.
bool SplitUrl(char *url, char *host, size_t host_size, uint16_t *port,
              const char **path) {
  if (strncmp(url, "https://", 8)) return Fail("not https");
  const char *h = url + 8;
  const char *slash = strchr(h, '/');
  if (!slash) return Fail("bad url");
  const char *colon = static_cast<const char *>(memchr(h, ':', slash - h));
  const size_t n = (colon ? colon : slash) - h;
  if (!n || n >= host_size) return Fail("bad host");
  memcpy(host, h, n);
  host[n] = 0;
  *port = colon ? static_cast<uint16_t>(atoi(colon + 1)) : 443;
  *path = slash;
  return true;
}

constexpr size_t kUrlSize = 2048;  // GitHub's signed links are about 1 KB
constexpr size_t kChunk = 2048;
struct Buffers {
  char url[kUrlSize];
  char line[kUrlSize + 16];
  uint8_t data[kChunk];
};

// One request. True with g_r.status 200 and the body in the spare bank, or
// with a redirect and its target in b->url.
bool Hop(int hop, Buffers *b) {
  char host[80];
  uint16_t port;
  const char *path;
  if (!SplitUrl(b->url, host, sizeof(host), &port, &path)) return false;
  Https *c = new Https;
  bool ok = false;
  do {
    if (!c->Open(hop, host, port)) break;
    const uint32_t asked = millis();
    if (!c->Ask(path, host, port)) break;
    snprintf(g_r.state, sizeof(g_r.state), "reply %d", hop);
    size_t line_len = 0;
    bool in_headers = true, first_line = true, bad = false;
    g_r.status = 0;
    g_r.length = 0;
    b->url[0] = 0;  // the request has gone
    SpareWriter *w = nullptr;
    psa_hash_operation_t hash = PSA_HASH_OPERATION_INIT;
    uint32_t body_from = 0;
    while (!bad) {
      const int n = c->Read(b->data, sizeof(b->data));
      if (n < 0) bad = true;
      if (n <= 0) break;
      int i = 0;
      if (!g_r.reply_ms[hop]) g_r.reply_ms[hop] = millis() - asked;
      for (; in_headers && i < n; i++) {
        const char ch = static_cast<char>(b->data[i]);
        if (ch != '\n') {  // the rest of a line that's too long is dropped
          if (ch != '\r' && line_len < sizeof(b->line) - 1)
            b->line[line_len++] = ch;
          continue;
        }
        b->line[line_len] = 0;
        if (first_line) {
          const char *sp = strchr(b->line, ' ');
          g_r.status = sp ? atoi(sp) : 0;
          first_line = false;
        } else if (!line_len) {
          in_headers = false;
        } else if (!strncasecmp(b->line, "Location: ", 10)) {
          snprintf(b->url, sizeof(b->url), "%s", b->line + 10);
        } else if (!strncasecmp(b->line, "Content-Length: ", 16)) {
          g_r.length = strtoul(b->line + 16, nullptr, 10);
        }
        line_len = 0;
      }
      if (in_headers) continue;
      if (g_r.status != 200) break;
      if (!w) {
        if (!g_r.length || g_r.length > kBankSize) {
          bad = !Fail("bad length");
          break;
        }
        snprintf(g_r.state, sizeof(g_r.state), "download");
        w = new SpareWriter;
        psa_hash_setup(&hash, PSA_ALG_SHA_256);
        body_from = millis();
      }
      size_t m = n - i;
      if (m > g_r.length - g_r.got) m = g_r.length - g_r.got;
      psa_hash_update(&hash, b->data + i, m);
      if (!w->Write(b->data + i, m)) bad = !Fail("flash write");
      g_r.got += m;
      if (g_r.got == g_r.length) break;
    }
    if (w) {
      if (!w->Finish()) Fail("flash write");
      g_r.body_ms = millis() - body_from;
      delete w;
      uint8_t sum[32];
      size_t n = 0;
      psa_hash_finish(&hash, sum, sizeof(sum), &n);
      // What's in flash is what counts: hash it again from there.
      SCB_InvalidateDCache_by_Addr(reinterpret_cast<uint32_t *>(kSpare),
                                   static_cast<int32_t>(g_r.got + 31) & ~31);
      uint8_t back[32];
      psa_hash_compute(PSA_ALG_SHA_256,
                       reinterpret_cast<const uint8_t *>(kSpare), g_r.got, back,
                       sizeof(back), &n);
      for (int i = 0; i < 32; i++)
        snprintf(g_r.sha256 + 2 * i, 3, "%02x", back[i]);
      if (memcmp(sum, back, 32)) Fail("flash differs from the download");
      if (g_r.got != g_r.length) Fail("cut short");
      ok = !g_r.error[0];
    } else if (!bad) {
      ok = g_r.status / 100 == 3 && b->url[0];
      if (!ok) Fail("HTTP status");
    }
  } while (false);
  delete c;
  return ok;
}

void DownloadTask(void *) {
  const uint32_t t = millis();
  Buffers *b = new Buffers;
  snprintf(b->url, sizeof(b->url), "%s", g_url);
  while (!network().BorrowNtpSocket()) vTaskDelay(10);
  mbedtls_platform_set_time([](mbedtls_time_t *out) {
    const mbedtls_time_t now =
        static_cast<mbedtls_time_t>(gte::time().NowMs() / 1000);
    if (out) *out = now;
    return now;
  });
  if (!gte::time().LastSetMs()) {
    Fail("the clock isn't set");
  } else if (psa_crypto_init() != PSA_SUCCESS) {
    Fail("psa_crypto_init");
  } else {
    for (int hop = 0; hop < 2; hop++) {
      if (!Hop(hop, b)) break;
      if (g_r.status == 200) break;
      if (hop == 1) Fail("redirected twice");
    }
  }
  mbedtls_psa_crypto_free();
  network().ReturnNtpSocket();
  delete b;
  g_r.heap_low = HeapLowest();
  g_r.heap_after = HeapFree();
  g_r.total_ms = millis() - t;
  g_r.stack_free = uxTaskGetStackHighWaterMark(nullptr) * sizeof(StackType_t);
  snprintf(g_r.state, sizeof(g_r.state), g_r.error[0] ? "failed" : "done");
  g_r.running = false;
  vTaskDelete(nullptr);
}

void Via(gte::ScpiCall *c) {
  const char *ip;
  int32_t port;
  if (!c->ExpectParams(2) || !c->StringParam(0, &ip) ||
      !c->IntegerParam(1, 0, 65535, &port))
    return;
  if (!gte::ParseIpv4(ip, g_via)) {
    c->Error(gte::scpi_errors::kExecutionError, "Not an address");
    return;
  }
  g_via_port = static_cast<uint16_t>(port);
}

void Download(gte::ScpiCall *c) {
  const char *url;
  if (!c->ExpectParams(1) || !c->StringParam(0, &url)) return;
  if (g_r.running) {
    c->Error(gte::scpi_errors::kExecutionError, "Busy");
    return;
  }
  g_r = Result();
  g_r.running = true;
  snprintf(g_url, sizeof(g_url), "%s", url);
  g_r.heap_before = HeapFree();
  gte::HeapResetLowest();
  if (xTaskCreate(DownloadTask, "proto", kStackWords, nullptr, 1, nullptr) !=
      pdPASS)
    g_r.running = false;
}
#endif

void StatusQuery(gte::ScpiCall *c) {
  const Result &r = g_r;
  Print *o = c->out();
  o->printf("{\"running\":%s,\"state\":\"%s\",\"error\":\"%s\",\"http\":%d,",
            r.running ? "true" : "false", r.state, r.error, r.status);
  o->printf("\"length\":%lu,\"got\":%lu,", r.length, r.got);
  for (int i = 0; i < 2; i++)
    o->printf(
        "\"hop%d\":{\"dns_ms\":%lu,\"connect_ms\":%lu,\"handshake_ms\":%lu,"
        "\"reply_ms\":%lu,\"tls\":\"%s\"},",
        i, r.dns_ms[i], r.connect_ms[i], r.handshake_ms[i], r.reply_ms[i],
        r.tls[i]);
  o->printf("\"body_ms\":%lu,\"erase_ms\":%lu,\"erase_max_ms\":%lu,", r.body_ms,
            r.erase_ms, r.erase_max_ms);
  o->printf("\"program_ms\":%lu,\"total_ms\":%lu,", r.program_ms, r.total_ms);
  o->printf("\"heap_before\":%u,\"heap_low\":%u,\"heap_after\":%u,",
            r.heap_before, r.heap_low, r.heap_after);
  o->printf("\"heap_now\":%u,\"stack_free\":%lu,\"sha256\":\"%s\"}", HeapFree(),
            r.stack_free, r.sha256);
}

void BankQuery(gte::ScpiCall *c) {
  const bool ready = SpareLooksBootable();
  const volatile uint32_t *v = reinterpret_cast<volatile uint32_t *>(kSpare);
  c->out()->printf(
      "{\"label\":\"%s\",\"swapped\":%s,\"vtor\":\"%08lx\","
      "\"spare\":[\"%08lx\",\"%08lx\"],\"spare_bootable\":%s}",
      PROTO_LABEL, Swapped() ? "true" : "false", SCB->VTOR, v[0], v[1],
      ready ? "true" : "false");
}

void BankSwap(gte::ScpiCall *c) {
  if (!SpareLooksBootable()) {
    c->Error(gte::scpi_errors::kExecutionError, "No image in the spare bank");
    return;
  }
  xTaskCreate(SwapTask, "swap", 1024, nullptr, 1, nullptr);
}

void TimeSet(gte::ScpiCall *c) {
  int32_t s;
  if (c->ExpectParams(1) && c->IntegerParam(0, 1, INT32_MAX, &s))
    gte::time().SetTime(static_cast<uint64_t>(s) * 1000, gte::TimeSource::kNtp);
}

class ProtoApp : public gte::ApplicationService {
 public:
  ProtoApp()
      : ApplicationService(gte::ServiceId::kApplicationExample,
                           gte::TaskSettings{1000, 512, 1}) {}
  const char *DisplayName() const override { return "Prototype " PROTO_LABEL; }
  const char *instrument_name() const override { return "GTE Proto"; }
  const char *instrument_version() const override { return PROTO_LABEL; }
  void RegisterScpiCommands(gte::ScpiRegistry *r) override {
#ifdef PROTO_TLS
    r->Register("PROTotype:DOWNload", Download);
    r->Register("PROTotype:VIA", Via);
#endif
    r->Register("PROTotype:STATus?", StatusQuery);
    r->Register("PROTotype:TIME", TimeSet);
    r->Register("PROTotype:BANK?", BankQuery);
    r->Register("PROTotype:BANK:SWAP", BankSwap);
  }

 protected:
  void Initialise() override { LogInfo("Prototype image " PROTO_LABEL); }
};

ProtoApp g_app;

}  // namespace

gte::ApplicationService *GteApplication() { return &g_app; }

// Always silent on the bench, as the test Application is under pytest.
void GteTestConfigLoaded(gte::BaseService *service) {
  if (service != &gte::ui()) return;
  for (const char *id :
       {"startupBeep", "keyBeep", "warningBeep", "errorBeep", "remoteBeep"}) {
    char now[8] = "";
    service->CurrentText(id, now, sizeof(now));
    if (strcmp(now, "OFF") != 0) service->SetConfig(id, "OFF");
  }
}

#ifdef PROTO_TLS
extern "C" int mbedtls_platform_get_entropy(
    psa_driver_get_entropy_flags_t flags, size_t *estimate_bits,
    unsigned char *output, size_t output_size) {
  if (flags) return PSA_ERROR_NOT_SUPPORTED;
  if (!gte::RandomBytes(output, output_size))
    return PSA_ERROR_INSUFFICIENT_ENTROPY;
  *estimate_bits = 8 * output_size;
  return 0;
}

extern "C" mbedtls_ms_time_t mbedtls_ms_time(void) {
  return static_cast<mbedtls_ms_time_t>(gte::time().UptimeMs());
}

extern "C" struct tm *mbedtls_platform_gmtime_r(const mbedtls_time_t *t,
                                                struct tm *out) {
  return gmtime_r(t, out);
}
#endif
