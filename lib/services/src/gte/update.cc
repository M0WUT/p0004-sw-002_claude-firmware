#include "gte/update.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>
#include <semphr.h>
#include <strings.h>

#include <cinttypes>
#include <cstdio>
#include <cstring>

#include "gte/config_storage.h"
#include "gte/core_errors.h"
#include "gte/crc8.h"
#include "gte/fatal.h"
#include "gte/flash_bank.h"
#include "gte/gte.h"
#include "gte/logging_helper.h"
#include "gte/pending_operations.h"
#include "gte/scpi_service.h"
#include "gte/service_helper.h"
#include "gte/storage_service.h"
#include "gte/watchdog.h"

namespace gte {

namespace {

Update g_update;

// The Volumes' names in a path, as SCPI calls them.
constexpr const char *kVolumeName[kVolumeCount] = {"SD", "USB"};

enum : uint8_t { kNone = 0, kTrialState = 1 };
enum : uint8_t {
  kWhyNone = 0,
  kWhyFatal = 1,
  kWhyWatchdog = 2,
  kWhyStarts = 3
};

// The IWDG from the start of a Trial's boot, until Watchdog::Start() makes it
// 4 s: LSI ~32 kHz / 256 = 125 Hz, 4000 counts = 32 s.
void StartBootWatchdog() {
  DBGMCU->APB4FZ1 |= DBGMCU_APB4FZ1_DBG_IWDG1;
  IWDG1->KR = 0xCCCC;
  IWDG1->KR = 0x5555;
  IWDG1->PR = 6;  // /256
  IWDG1->RLR = 4000;
  while (IWDG1->SR) {
  }
  IWDG1->KR = 0xAAAA;
}

bool IsBin(const char *name) {
  const size_t n = strlen(name);
  return n > 4 && strcasecmp(name + n - 4, ".bin") == 0;
}

}  // namespace

Update &update() { return g_update; }

struct Update::Record {
  uint8_t state = kNone;
  uint8_t starts = 0;
  uint8_t swap = 0;  // the Trial's SWAP_BANK value
  uint8_t why = kWhyNone;
  uint16_t code = 0;
  char version[28] = "";
  char rolled_back[28] = "";
};

bool Update::ReadRecord(Record *r) {
  uint8_t p[ConfigStorage::kUpdateRecordSize];
  if (!storage().ReadUpdateRecord(p) || p[0] != 'U' || p[1] != 'R' ||
      Crc8(p, 63) != p[63])
    return false;
  r->state = p[2];
  r->starts = p[3];
  r->swap = p[4];
  r->why = p[5];
  r->code = static_cast<uint16_t>(p[6] | p[7] << 8);
  memcpy(r->version, p + 8, 28);
  r->version[27] = 0;
  memcpy(r->rolled_back, p + 36, 27);
  r->rolled_back[27] = 0;
  return true;
}

static void BuildRecord(uint8_t *p, uint8_t state, uint8_t starts, uint8_t swap,
                        uint8_t why, uint16_t code, const char *version,
                        const char *rolled_back) {
  memset(p, 0, ConfigStorage::kUpdateRecordSize);
  p[0] = 'U';
  p[1] = 'R';
  p[2] = state;
  p[3] = starts;
  p[4] = swap;
  p[5] = why;
  p[6] = static_cast<uint8_t>(code);
  p[7] = static_cast<uint8_t>(code >> 8);
  strncpy(reinterpret_cast<char *>(p) + 8, version, 27);
  strncpy(reinterpret_cast<char *>(p) + 36, rolled_back, 27);
  p[63] = Crc8(p, 63);
}

void Update::WriteRecord(Record *r) {
  uint8_t p[ConfigStorage::kUpdateRecordSize];
  BuildRecord(p, r->state, r->starts, r->swap, r->why, r->code, r->version,
              r->rolled_back);
  storage().WriteUpdateRecord(p);
}

void Update::Lock() {
  if (!mutex_) mutex_ = xSemaphoreCreateRecursiveMutex();
  if (xTaskGetSchedulerState() == taskSCHEDULER_RUNNING)
    xSemaphoreTakeRecursive(static_cast<SemaphoreHandle_t>(mutex_),
                            portMAX_DELAY);
}

void Update::Unlock() {
  if (mutex_ && xTaskGetSchedulerState() == taskSCHEDULER_RUNNING)
    xSemaphoreGiveRecursive(static_cast<SemaphoreHandle_t>(mutex_));
}

// ------------------------------------------------------------ boot, Trial

void Update::Boot() {
  Lock();  // creates the mutex, before any task can use it
  Unlock();
  Record r;
  if (!ReadRecord(&r)) return;
  snprintf(rolled_back_, sizeof(rolled_back_), "%s", r.rolled_back);
  if (r.state != kTrialState) return;
  const char *own = OwnImageInfo().version;
  const bool trial_bank = flash_bank::Swapped() == (r.swap != 0);
  // An image flashed over the STLINK has no CRC stamped (only the .bin has).
  const bool updated = OwnImageInfo().crc != 0;
  if (trial_bank && updated && strncmp(r.version, own, 27) == 0) {
    if (strcmp(ResetReason(), "watchdog") == 0) RollBack(&r, kWhyWatchdog, 0);
    if (++r.starts > kMaxStarts) RollBack(&r, kWhyStarts, 0);
    WriteRecord(&r);
    StartBootWatchdog();
    storage().HoldWrites();
    snprintf(trial_version_, sizeof(trial_version_), "%s", r.version);
    state_ = State::kTrial;
    SetFatalRollback(FatalRollback, kFatalRollbackMs);
    char msg[96];
    snprintf(msg, sizeof(msg), "Trial of %s: start %u of %u; config held",
             r.version, r.starts, static_cast<unsigned>(kMaxStarts));
    log().Log("CORE", LogLevel::kInfo, 0, msg);
    return;
  }
  if (!trial_bank && r.starts == 0 && r.why == kWhyNone) {
    // Power lost after the record was written but before the swap: the Update
    // never started, so nothing failed.
    r.state = kNone;
    WriteRecord(&r);
    log().Log("CORE", LogLevel::kInfo, 0,
              "The Update didn't start: the restart came before the swap");
    return;
  }
  if (!trial_bank) {
    // Back on the old firmware: the Trial failed.
    static const char *const kWhy[] = {"rolled back", "Fatal Error",
                                       "watchdog reset", "restarted 3 times"};
    char supp[64];
    if (r.why == kWhyFatal)
      snprintf(supp, sizeof(supp), "%s: Fatal Error %u", r.version, r.code);
    else
      snprintf(supp, sizeof(supp), "%s: %s", r.version,
               kWhy[r.why < 4 ? r.why : 0]);
    snprintf(r.rolled_back, sizeof(r.rolled_back), "%s", r.version);
    snprintf(rolled_back_, sizeof(rolled_back_), "%s", r.version);
    r.state = kNone;
    WriteRecord(&r);
    log().RaiseWarning("CORE", errors::kUpdateRolledBack, supp);
    return;
  }
  // The Trial's bank, with another image on it: flashed, not an Update.
  r.state = kNone;
  WriteRecord(&r);
  log().Log("CORE", LogLevel::kInfo, 0,
            "Another image was flashed during a Trial: no Trial");
}

void Update::RollBack(Record *r, uint8_t why, uint16_t code) {
  r->why = why;
  r->code = code;
  WriteRecord(r);
  log().Log("CORE", LogLevel::kError, 0,
            why == kWhyWatchdog
                ? "Watchdog reset during the Trial: rolling back"
                : "Restarted 3 times during the Trial: rolling "
                  "back");
  Serial.flush(100);
  flash_bank::Swap();
  NVIC_SystemReset();
  for (;;) {
  }
}

// From the Fatal Error loop, interrupts masked, 10 s after it was raised.
void Update::FatalRollback(uint16_t code) {
  Update &u = g_update;
  uint8_t p[ConfigStorage::kUpdateRecordSize];
  BuildRecord(p, kTrialState, 0, flash_bank::Swapped() ? 1 : 0, kWhyFatal, code,
              u.trial_version_, u.rolled_back_);
  storage().WriteUpdateRecordPolled(p);
  // The page's write cycle (5 ms at most) before the swap and reset.
  for (volatile uint32_t i = 0; i < 4000000; i++) {
  }
  flash_bank::Swap();
  NVIC_SystemReset();
}

void Update::PassTrial() {
  storage().SaveHeld();
  SetFatalRollback(nullptr, 0);
  Record r;
  if (!ReadRecord(&r)) r = Record();
  r.state = kNone;
  r.starts = 0;
  WriteRecord(&r);
  Lock();
  state_ = State::kIdle;
  Unlock();
  char msg[80];
  snprintf(msg, sizeof(msg), "Trial passed: %s kept, and its config saved",
           trial_version_);
  log().Log("CORE", LogLevel::kInfo, 0, msg);
  rescan_ = true;
}

// ------------------------------------------------------------- the offer

bool Update::ParsePath(const char *path, int *volume, const char **name) const {
  for (int v = 0; v < static_cast<int>(kVolumeCount); v++) {
    const size_t n = strlen(kVolumeName[v]);
    if (strncasecmp(path, kVolumeName[v], n) == 0 && path[n] == ':' &&
        path[n + 1] == '/' && path[n + 2]) {
      *volume = v;
      *name = path + n + 2;
      return true;
    }
  }
  return false;
}

bool Update::ReadDetails(int volume, const char *name, ImageInfo *info,
                         uint32_t *size) {
  Volume &v = storage_service().volume(volume);
  File f;
  if (v.Open(name, FileMode::kRead, &f) != FileError::kOk) return false;
  uint64_t bytes = 0;
  bool ok = v.Size(f, &bytes) == FileError::kOk &&
            bytes >= kImageInfoOffset + sizeof(ImageInfo);
  // Read up to the details in small pieces: this runs in other tasks too.
  uint8_t scrap[128];
  for (uint32_t at = 0; ok && at < kImageInfoOffset; at += sizeof(scrap)) {
    size_t got = 0;
    ok = v.Read(f, scrap, sizeof(scrap), &got) == FileError::kOk &&
         got == sizeof(scrap);
  }
  size_t got = 0;
  ok = ok && v.Read(f, info, sizeof(*info), &got) == FileError::kOk &&
       got == sizeof(*info);
  v.Close(f);
  *size = bytes > UINT32_MAX ? UINT32_MAX : static_cast<uint32_t>(bytes);
  return ok;
}

bool Update::Suits(const ImageInfo &info, uint32_t size, char *why,
                   size_t why_size) const {
  const ImageInfo &own = OwnImageInfo();
  if (!ImageInfoValid(info) || info.length != size) {
    snprintf(why, why_size, "Not a GTE image");
  } else if (size > kMaxImageSize) {
    snprintf(why, why_size, "Too big for a flash bank");
  } else if (strcmp(info.lcd_board, own.lcd_board)) {
    snprintf(why, why_size, "For another LCD Board: %s", info.lcd_board);
  } else if (strcmp(info.instrument, own.instrument)) {
    snprintf(why, why_size, "For another Instrument: %s", info.instrument);
  } else {
    return true;
  }
  return false;
}

namespace {
constexpr size_t kMaxBinFiles = 32;  // read per Volume; the rest aren't offered
struct Names {
  char name[kMaxBinFiles][64];
  size_t count = 0;
};
bool AddName(void *context, const DirectoryEntry &e) {
  Names *n = static_cast<Names *>(context);
  if (!e.directory && IsBin(e.name) && strlen(e.name) < sizeof(n->name[0]) &&
      n->count < kMaxBinFiles)
    snprintf(n->name[n->count++], sizeof(n->name[0]), "%s", e.name);
  return n->count < kMaxBinFiles;
}
}  // namespace

void Update::Scan() {
  Offer best;
  for (int v = 0; v < static_cast<int>(kVolumeCount); v++) {
    Volume &vol = storage_service().volume(v);
    if (vol.state() != VolumeState::kGte) continue;
    static Names names;  // the CORE task only
    names.count = 0;
    if (vol.List("", AddName, &names) != FileError::kOk) continue;
    for (size_t i = 0; i < names.count; i++) {
      ImageInfo info;
      uint32_t size = 0;
      char why[64];
      if (!ReadDetails(v, names.name[i], &info, &size) ||
          !Suits(info, size, why, sizeof(why)) ||
          (rolled_back_[0] && strcmp(info.version, rolled_back_) == 0))
        continue;
      if (best.volume >= 0 && CompareVersions(info.version, best.version) <= 0)
        continue;
      snprintf(best.path, sizeof(best.path), "%s:/%s", kVolumeName[v],
               names.name[i]);
      snprintf(best.version, sizeof(best.version), "%s", info.version);
      best.size = size;
      best.volume = v;
    }
  }
  Lock();
  const bool same = best.volume == offer_.volume &&
                    !strcmp(best.path, offer_.path) &&
                    !strcmp(best.version, offer_.version);
  offer_ = best;
  offer_needs_confirmation_ =
      best.volume >= 0 &&
      CompareVersions(best.version, OwnImageInfo().version) <= 0;
  if (!same) popped_ = false;
  if (best.volume < 0 && prompt_.id && !strcmp(prompt_.id, kActionInstall))
    Withdraw();  // nothing to install any more
  if (best.volume >= 0 && !popped_ && !offer_needs_confirmation_ &&
      state_ == State::kIdle) {
    popped_ = true;
    char text[96];
    OfferText(text, sizeof(text));
    Ask(kActionInstall, "Update found", text);
  }
  Unlock();
  if (best.volume >= 0 && !same) {
    char msg[128];
    snprintf(msg, sizeof(msg), "Update offered: %s, %s", best.path,
             best.version);
    log().Log("CORE", LogLevel::kInfo, 0, msg);
  }
}

void Update::OfferText(char *buf, size_t size) const {
  snprintf(buf, size, "Install %s from the %s? GTE restarts.", offer_.version,
           storage_service().volume(offer_.volume).label());
}

void Update::ReadyText(char *buf, size_t size) const {
  snprintf(buf, size, "Install %s now? GTE restarts.", copying_.version);
}

bool Update::IsUpdateAction(const char *id) {
  return id && (!strcmp(id, kActionInstall) || !strcmp(id, kActionInstallNow) ||
                !strcmp(id, kActionInstallConfirmed));
}

void Update::Ask(const char *id, const char *title, const char *text) {
  snprintf(prompt_title_, sizeof(prompt_title_), "%s", title);
  snprintf(prompt_text_, sizeof(prompt_text_), "%s", text);
  prompt_.id = id;
  prompt_.label = prompt_title_;
  prompt_.key = "Install";
  prompt_.warning = prompt_text_;
  prompt_valid_ = true;
  prompt_seq_ = prompt_seq_ + 1;
}

// The pop-up is no longer asked: not yet shown, it never is; shown, it closes.
void Update::Withdraw() {
  prompt_valid_ = false;
  prompt_seq_ = prompt_seq_ + 1;
}

bool Update::Prompt(ServiceAction *out) {
  Lock();
  const bool valid = prompt_valid_;
  if (valid) {
    *out = prompt_;
    prompt_valid_ = false;  // asked once
  }
  Unlock();
  return valid;
}

void Update::Offered(char *path, size_t path_size, char *version,
                     size_t version_size, bool *needs_confirmation) {
  Lock();
  snprintf(path, path_size, "%s", offer_.path);
  snprintf(version, version_size, "%s", offer_.version);
  *needs_confirmation = offer_.volume >= 0 && offer_needs_confirmation_;
  Unlock();
}

// ------------------------------------------------------------ installing

const char *Update::Busy() const {
  if (storage_service().application_logging())
    return "Application Logging is on";
  if (!operations().Empty()) return "a Pending Operation is running";
  return nullptr;
}

bool Update::Install(const char *path, bool confirmed, char *why,
                     size_t why_size) {
  Lock();
  bool ok = false;
  const char *busy = Busy();
  if (state_ == State::kTrial) {
    snprintf(why, why_size, "Wait for the Trial to end");
  } else if (state_ == State::kCopying || state_ == State::kRestarting) {
    snprintf(why, why_size, "An Update is already being installed");
  } else if (state_ == State::kHeld) {
    snprintf(why, why_size, "Waiting: %s", held_);
  } else if (busy) {
    snprintf(why, why_size, "Refused: %s", busy);
  } else if (state_ == State::kReady && (!path || !*path)) {
    state_ = State::kRestarting;
    ok = true;
  } else {
    Offer chosen;
    int volume = -1;
    const char *name = nullptr;
    if (!path || !*path) {
      chosen = offer_;
      volume = chosen.volume;
      if (volume >= 0) ParsePath(chosen.path, &volume, &name);
    } else if (ParsePath(path, &volume, &name)) {
      snprintf(chosen.path, sizeof(chosen.path), "%s", path);
    }
    ImageInfo info;
    uint32_t size = 0;
    if (!path || !*path ? volume < 0 : !name) {
      snprintf(why, why_size,
               !path || !*path ? "No Update found on a USB stick or SD card"
                               : "Not a file on SD: or USB:");
    } else if (storage_service().volume(volume).pc_access()) {
      snprintf(why, why_size, "PC Access is on for the %s",
               storage_service().volume(volume).label());
    } else if (!ReadDetails(volume, name, &info, &size)) {
      snprintf(why, why_size, "Can't read %s", chosen.path);
    } else if (!Suits(info, size, why, why_size)) {
      // why says it
    } else if (!confirmed &&
               CompareVersions(info.version, OwnImageInfo().version) <= 0) {
      snprintf(why, why_size,
               "%s isn't newer: confirm, as a Factory Reset may be needed",
               info.version);
    } else {
      chosen.volume = volume;
      chosen.size = size;
      snprintf(chosen.version, sizeof(chosen.version), "%s", info.version);
      copying_ = chosen;
      percent_ = 0;
      refused_[0] = 0;
      Withdraw();  // "Update found" is answered
      state_ = State::kCopying;
      ok = true;
    }
  }
  Unlock();
  char msg[160];
  snprintf(msg, sizeof(msg), "Update from %s: %s",
           path && *path ? path : "the file offered", ok ? "started" : why);
  log().Log("CORE", LogLevel::kInfo, 0, msg);
  return ok;
}

void Update::Copy() {
  Volume &v = storage_service().volume(copying_.volume);
  const char *name = nullptr;
  int volume = -1;
  ParsePath(copying_.path, &volume, &name);
  char why[64] = "";
  File f;
  FileError e = v.Open(name, FileMode::kRead, &f);
  if (e == FileError::kOk) {
    static flash_bank::SpareWriter writer;  // the CORE task only
    static uint8_t buf[2048];
    writer.Begin();
    uint32_t done = 0;
    while (e == FileError::kOk && done < copying_.size) {
      size_t got = 0;
      e = v.Read(f, buf, sizeof(buf), &got);
      if (e != FileError::kOk) break;
      if (!got) {
        snprintf(why, sizeof(why), "The file is shorter than it says");
        break;
      }
      if (!writer.Write(buf, got)) {
        snprintf(why, sizeof(why), "Writing the spare flash bank failed");
        break;
      }
      done += got;
      percent_ =
          static_cast<int>(static_cast<uint64_t>(done) * 100 / copying_.size);
      watchdog().CheckinCurrent();
    }
    v.Close(f);
    if (e == FileError::kOk && !why[0] && !writer.Finish())
      snprintf(why, sizeof(why), "Writing the spare flash bank failed");
  }
  if (e != FileError::kOk)
    snprintf(why, sizeof(why), "Reading %s: %s", copying_.path,
             FileErrorText(e));
  if (!why[0]) {
    watchdog().CheckinCurrent();
    const uint32_t crc = flash_bank::SpareCrc(copying_.size, kImageCrcOffset);
    const ImageInfo *copied = reinterpret_cast<const ImageInfo *>(
        flash_bank::kSpare + kImageInfoOffset);
    if (crc != copied->crc)
      snprintf(why, sizeof(why), "Bad checksum");
    else
      Suits(*copied, copying_.size, why, sizeof(why));  // the file changed?
  }
  Lock();
  if (why[0]) {
    snprintf(refused_, sizeof(refused_), "%s", why);
    state_ = State::kIdle;
  } else if (const char *busy = Busy()) {
    held_ = busy;
    state_ = State::kHeld;
  } else {
    state_ = State::kRestarting;
  }
  const State now = state_;
  Unlock();
  char msg[160];
  if (why[0]) {
    snprintf(msg, sizeof(msg), "Update from %s refused: %s", copying_.path,
             why);
    log().Log("CORE", LogLevel::kError, 0, msg);
    char info[96];
    snprintf(info, sizeof(info), "Update refused: %s", why);
    scpi().PushError(scpi_errors::kExecutionError, info);
  } else if (now == State::kHeld) {
    snprintf(msg, sizeof(msg), "Update %s copied; restart held: %s",
             copying_.version, held_);
    log().Log("CORE", LogLevel::kInfo, 0, msg);
  }
}

void Update::InstallNow() {
  Record r;
  if (!ReadRecord(&r)) r = Record();
  r.state = kTrialState;
  r.starts = 0;
  r.swap = flash_bank::Swapped() ? 0 : 1;
  r.why = kWhyNone;
  r.code = 0;
  snprintf(r.version, sizeof(r.version), "%s", copying_.version);
  WriteRecord(&r);
  if (!flash_bank::Swap()) {
    r.state = kNone;
    WriteRecord(&r);
    Lock();
    snprintf(refused_, sizeof(refused_), "Swapping the flash banks failed");
    state_ = State::kIdle;
    Unlock();
    log().Log("CORE", LogLevel::kError, 0,
              "Update refused: swapping the flash banks failed");
    return;
  }
  char msg[96];
  snprintf(msg, sizeof(msg), "Update: restarting into %s", copying_.version);
  Restart("CORE", msg);
}

void Update::Tick() {
  if (state_ == State::kTrial) {
    if (!services().AllStarted()) return;
    const uint32_t now = millis();
    if (!trial_started_ms_) trial_started_ms_ = now ? now : 1;
    if (now - trial_started_ms_ >= kTrialMs) PassTrial();
    return;
  }
  // The Volumes: scan again whenever one is mounted, changes or goes.
  for (int v = 0; v < static_cast<int>(kVolumeCount); v++) {
    Volume &vol = storage_service().volume(v);
    const bool mounted = vol.state() == VolumeState::kGte;
    if (mounted != mounted_[v] || (mounted && vol.medium_id() != media_[v]))
      rescan_ = true;
    mounted_[v] = mounted;
    media_[v] = vol.medium_id();
  }
  if (state_ == State::kCopying) Copy();
  if (state_ == State::kHeld && !Busy()) {
    Lock();
    state_ = State::kReady;
    char text[96];
    ReadyText(text, sizeof(text));
    Ask(kActionInstallNow, "Update ready", text);
    Unlock();
    log().Log("CORE", LogLevel::kInfo, 0,
              "Update ready: nothing holds the restart now");
  }
  if (state_ == State::kReady) {
    if (const char *busy = Busy()) {
      Lock();
      held_ = busy;
      state_ = State::kHeld;
      Withdraw();
      Unlock();
      char msg[96];
      snprintf(msg, sizeof(msg), "Update restart held again: %s", busy);
      log().Log("CORE", LogLevel::kInfo, 0, msg);
    }
  }
  if (state_ == State::kRestarting) InstallNow();
  if (rescan_) {
    rescan_ = false;
    Scan();
  }
}

// ------------------------------------------------------ Status, LCD, SCPI

void Update::StateText(char *buf, size_t size) {
  Lock();
  switch (state_) {
    case State::kIdle:
      if (refused_[0])
        snprintf(buf, size, "Refused: %s", refused_);
      else
        snprintf(buf, size, "None");
      break;
    case State::kCopying:
      snprintf(buf, size, "Copying %d %%", percent_);
      break;
    case State::kHeld:
      snprintf(buf, size, "Held: %s", held_);
      break;
    case State::kReady:
      snprintf(buf, size, "Ready: %s", copying_.version);
      break;
    case State::kRestarting:
      snprintf(buf, size, "Restarting");
      break;
    case State::kTrial: {
      const uint32_t passed =
          trial_started_ms_ ? millis() - trial_started_ms_ : 0;
      snprintf(
          buf, size, "Trial: %" PRIu32 " s left",
          (kTrialMs - (passed < kTrialMs ? passed : kTrialMs) + 999) / 1000);
      break;
    }
  }
  Unlock();
}

size_t Update::Actions(ServiceAction *out, size_t max) {
  if (!max) return 0;
  Lock();
  size_t n = 0;
  if (state_ == State::kReady) {
    ReadyText(action_text_, sizeof(action_text_));
    out[n++] = {kActionInstallNow, "Install update", "Install", action_text_};
  } else if (state_ == State::kIdle && offer_.volume >= 0) {
    snprintf(action_label_, sizeof(action_label_), "Install %s",
             offer_.version);
    OfferText(action_text_, sizeof(action_text_));
    out[n++] = {kActionInstall, action_label_, "Install", action_text_};
  }
  Unlock();
  return n;
}

bool Update::RunAction(const char *id) {
  char why[96];
  if (!strcmp(id, kActionInstallNow)) return Install(nullptr, true, why, 96);
  const bool confirmed = !strcmp(id, kActionInstallConfirmed);
  if (!confirmed && strcmp(id, kActionInstall)) return false;
  Lock();
  const bool second = !confirmed && offer_.volume >= 0 &&
                      offer_needs_confirmation_ && state_ == State::kIdle;
  if (second) {
    char text[96];
    snprintf(text, sizeof(text),
             "%s isn't newer than %s: a Factory Reset may be needed.",
             offer_.version, OwnImageInfo().version);
    Ask(kActionInstallConfirmed, "Older version", text);
  }
  Unlock();
  if (second) return true;  // asked again: the second confirmation
  return Install(nullptr, confirmed, why, sizeof(why));
}

}  // namespace gte
