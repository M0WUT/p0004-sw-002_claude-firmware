#include "gte/volume.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>
#include <ff_gen_drv.h>

#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "gte/gte.h"
#include "gte/logging_helper.h"
#include "gte/storage_service.h"
#include "gte/time_helper.h"
#include "gte/watchdog.h"

namespace gte {

namespace {

constexpr uint32_t kStepMs = 20;
constexpr uint32_t kInsertMs = 200;       // a medium must stay in this long
constexpr uint32_t kRetryMs = 5000;       // between tries to start a medium up
constexpr uint32_t kSpaceMs = 1000;       // free space, after firmware writes
constexpr uint32_t kPcSpaceMs = 60000;    // free space, while the PC has it
constexpr uint32_t kPcQuietMs = 2000;     // the PC has stopped writing
constexpr uint32_t kPcReleaseMs = 30000;  // however long it goes on
constexpr uint32_t kRemovalMs = 400;  // an I/O error may be a removal starting
constexpr uint32_t kLockMs = 20000;
constexpr uint32_t kRemoveWaitMs = 500;      // for a file open only briefly
constexpr uint32_t kLockCheckinMs = 100;     // to the watchdog, while waiting
constexpr uint32_t kTaskDeadlineMs = 10000;  // starting a card up can be slow
constexpr int kMaxIoFailures = 3;
constexpr uint32_t kWarnMs = 1000;
constexpr uint32_t kFormatWork = 16384;
constexpr uint32_t kMaxFat32Blocks = 32u * 1024 * 2048;  // 32 GiB
constexpr uint32_t kEraseBlocks = 8192;  // 4 MiB: data area alignment

Volume *g_volumes[FF_VOLUMES] = {};

// Interrupts off, for a few instructions (works before the scheduler too).
class IrqOff {
 public:
  IrqOff() : primask_(__get_PRIMASK()) { __disable_irq(); }
  ~IrqOff() { __set_PRIMASK(primask_); }

 private:
  uint32_t primask_;
};

// ------------------------------------------------ FatFs's disk interface

DSTATUS DriverStatus(BYTE lun) {
  return g_volumes[lun]->blocks() ? 0 : STA_NOINIT;
}

DRESULT DriverRead(BYTE lun, BYTE *data, LBA_t block, UINT count) {
  return g_volumes[lun]->ReadBlocks(block, count, data) ? RES_OK : RES_ERROR;
}

DRESULT DriverWrite(BYTE lun, const BYTE *data, LBA_t block, UINT count) {
  return g_volumes[lun]->WriteBlocks(block, count, data) ? RES_OK : RES_ERROR;
}

DRESULT DriverControl(BYTE lun, BYTE command, void *data) {
  switch (command) {
    case CTRL_SYNC:
      return RES_OK;
    case GET_SECTOR_COUNT:
      *static_cast<LBA_t *>(data) = g_volumes[lun]->blocks();
      return RES_OK;
    case GET_SECTOR_SIZE:
      *static_cast<WORD *>(data) = BlockDevice::kBlockSize;
      return RES_OK;
    case GET_BLOCK_SIZE:
      *static_cast<DWORD *>(data) = kEraseBlocks;
      return RES_OK;
    default:
      return RES_PARERR;
  }
}

const Diskio_drvTypeDef kDriver = {DriverStatus, DriverStatus, DriverRead,
                                   DriverWrite, DriverControl};

}  // namespace

const char *VolumeStateText(VolumeState s) {
  switch (s) {
    case VolumeState::kAbsent:
      return "Absent";
    case VolumeState::kMounting:
      return "Mounting";
    case VolumeState::kGte:
      return "GTE";
    case VolumeState::kPc:
      return "PC";
    case VolumeState::kReleasing:
      return "Releasing";
    case VolumeState::kFormatting:
      return "Formatting";
    case VolumeState::kUnusable:
      return "Unusable";
  }
  return "?";
}

const char *FileErrorText(FileError e) {
  switch (e) {
    case FileError::kOk:
      return "OK";
    case FileError::kAbsent:
      return "Absent";
    case FileError::kPcAccess:
      return "PC Access is on";
    case FileError::kFormatting:
      return "Being formatted";
    case FileError::kUnusable:
      return "Unusable";
    case FileError::kBusy:
      return "Busy";
    case FileError::kBadName:
      return "Bad name";
    case FileError::kNameTooLong:
      return "Name too long";
    case FileError::kNotFound:
      return "Not found";
    case FileError::kExists:
      return "Exists";
    case FileError::kRefused:
      return "Refused";
    case FileError::kFull:
      return "Volume full";
    case FileError::kTooManyOpen:
      return "Too many open files";
    case FileError::kClosed:
      return "Closed";
    case FileError::kIo:
      return "I/O error";
  }
  return "?";
}

// ------------------------------------------------------------------ lock

class Volume::Guard {
 public:
  Guard() = default;
  explicit Guard(Volume *v, uint32_t timeout_ms = portMAX_DELAY) {
    Take(v, timeout_ms);
  }
  bool Take(Volume *v, uint32_t timeout_ms) {
    v_ = v;
    held_ = v->Lock(timeout_ms);
    return held_;
  }
  ~Guard() {
    if (held_) v_->Unlock();
  }
  Guard(const Guard &) = delete;
  Guard &operator=(const Guard &) = delete;
  bool held() const { return held_; }

 private:
  Volume *v_ = nullptr;
  bool held_ = false;
};

// A task waiting for the lock, on its own stack.
struct Volume::Waiter {
  TaskHandle_t task;
  Waiter *next;
};

// Fair, unlike a FreeRTOS mutex, which goes to the highest-priority task that
// asks once it is free: a storage job writing a big file took it back after
// every write, and the lower-priority log writer waited for the whole file.
// Here Unlock() hands the lock straight to the first task in the queue, which
// sees it within a tick. There is no priority inheritance: a task waits for
// the holder at the holder's priority.
bool Volume::Lock(uint32_t timeout_ms) {
  if (xTaskGetSchedulerState() != taskSCHEDULER_RUNNING) return false;
  TaskHandle_t me = xTaskGetCurrentTaskHandle();
  Waiter waiter{me, nullptr};
  taskENTER_CRITICAL();
  if (!owner_ || owner_ == me) {  // free (so nobody is waiting), or mine
    owner_ = me;
    depth_++;
    taskEXIT_CRITICAL();
    return true;
  }
  if (last_)
    last_->next = &waiter;
  else
    first_ = &waiter;
  last_ = &waiter;
  taskEXIT_CRITICAL();
  const uint32_t start = millis();
  uint32_t checkin = start;
  for (;;) {
    vTaskDelay(1);
    const uint32_t now = millis();
    const bool late = now - start >= timeout_ms;
    taskENTER_CRITICAL();
    const bool mine = owner_ == me;  // handed over, and taken off the queue
    if (!mine && late) {
      Waiter **link = &first_;
      Waiter *before = nullptr;
      while (*link != &waiter) {
        before = *link;
        link = &(*link)->next;
      }
      *link = waiter.next;
      if (last_ == &waiter) last_ = before;
    }
    taskEXIT_CRITICAL();
    if (mine || late) return mine;
    if (now - checkin >= kLockCheckinMs) {
      checkin = now;
      watchdog().CheckinCurrent();
    }
  }
}

void Volume::Unlock() {
  taskENTER_CRITICAL();
  if (--depth_ == 0) {
    Waiter *next = first_;
    owner_ = nullptr;
    if (next) {
      first_ = next->next;
      if (!first_) last_ = nullptr;
      owner_ = next->task;
      depth_ = 1;
    }
  }
  taskEXIT_CRITICAL();
}

// ----------------------------------------------------------------- state

void Volume::Begin(uint8_t index, StorageService *service) {
  index_ = index;
  service_ = service;
  g_volumes[index] = this;
  char path[4];
  FATFS_LinkDriverEx(&kDriver, path, index);
  root_[0] = static_cast<char>('0' + index);
}

void Volume::StartTask() {
  // Below every Service but OSS_LICENCES: polled card transfers use the CPU.
  TaskHandle_t task = nullptr;
  xTaskCreate(Task, label_, 1536, this, 1, &task);
  watchdog().RegisterTask(label_, kTaskDeadlineMs, task);
}

void Volume::Task(void *self) {
  for (;;) {
    static_cast<Volume *>(self)->Step();
    watchdog().CheckinCurrent();
    vTaskDelay(pdMS_TO_TICKS(kStepMs));
  }
}

void Volume::SetState(VolumeState s) {
  if (s == state_) return;
  state_ = s;
  service_->VolumeLog("%s: %s", label_, VolumeStateText(s));
}

void Volume::SetUnusable(const char *why) {
  snprintf(reason_, sizeof(reason_), "%s", why);
  SetSpace(0, 0);
  log().RaiseWarning(service_->name(), errors_.unusable, why);
  warn_ms_ = millis();
  SetState(VolumeState::kUnusable);
}

// Raise a Warning again if the user cleared it while its cause is still there
// (issue #19).
void Volume::KeepWarning(const ErrorCode &code, const char *text) {
  if (millis() - warn_ms_ < kWarnMs) return;
  warn_ms_ = millis();
  if (!log().WarningActive(code.code))
    log().RaiseWarning(service_->name(), code, text);
}

void Volume::SetSpace(uint64_t total, uint64_t used) {
  IrqOff off;
  total_ = total;
  used_ = used;
}

uint64_t Volume::bytes_total() const {
  IrqOff off;
  return total_;
}

uint64_t Volume::bytes_used() const {
  IrqOff off;
  return used_;
}

void Volume::Step() {
  const uint32_t now = millis();
  const bool present = device_->Present();
  if (present != was_present_) {
    was_present_ = present;
    present_since_ = now;
    retry_wait_ = false;
  }
  if (!present) {
    if (state_ != VolumeState::kAbsent) {
      Guard guard(this);
      CloseMedium("removed");
    }
    return;
  }
  if (io_failed_) {
    IoFailed();
    return;
  }
  if (state_ == VolumeState::kUnusable) KeepWarning(errors_.unusable, reason_);
  if (!open_) {
    if (now - present_since_ < kInsertMs) return;
    if (retry_wait_ && now - retry_ms_ < kRetryMs) return;
    OpenMedium();
    return;
  }
  switch (state_) {
    case VolumeState::kPc:
      if (!pc_access_) {
        release_ms_ = now;
        SetState(VolumeState::kReleasing);
      } else if (now - space_ms_ >= kPcSpaceMs) {
        RefreshSpace(true);
      }
      break;
    case VolumeState::kReleasing: {
      if (pc_access_) {
        SetState(VolumeState::kPc);
        break;
      }
      const bool over = now - release_ms_ >= kPcReleaseMs;
      if (pc_ejected_ || over || PcQuiet(kPcQuietMs)) {
        // Holding the lock, no transfer of the PC's is in progress (it may
        // have had one while this waited), and none can start once the state
        // has changed.
        Guard guard(this);
        if (pc_ejected_ || over || PcQuiet(kPcQuietMs)) Mount();
      }
      break;
    }
    case VolumeState::kGte:
    case VolumeState::kUnusable:
      if (format_wanted_)
        DoFormat();
      else if (pc_access_)
        GiveToPc();
      else if (mounted_ && space_dirty_ && now - space_ms_ >= kSpaceMs)
        RefreshSpace(false);
      break;
    default:
      break;
  }
}

// The PC has written nothing for this long, since PC Access went off.
bool Volume::PcQuiet(uint32_t limit_ms) const {
  const uint32_t write = pc_write_ms_, release = release_ms_;
  const uint32_t now = millis();  // after reading them, so neither is ahead
  return now - write >= limit_ms && now - release >= limit_ms;
}

void Volume::OpenMedium() {
  Guard guard(this);
  char why[32] = "";
  if (!device_->Open(why, sizeof(why))) {
    if (!device_->Present()) return;
    retry_wait_ = true;
    retry_ms_ = millis();
    if (state_ != VolumeState::kUnusable) SetUnusable(why);
    return;
  }
  open_ = true;
  blocks_ = device_->blocks();
  char what[80];
  device_->Describe(what, sizeof(what));
  service_->VolumeLog("%s: %s", label_, what);
  if (pc_access_)
    GiveToPc();
  else if (io_failures_ >= kMaxIoFailures)
    SetUnusable("read or write errors");  // leave it to a Format or the PC
  else
    Mount();
}

void Volume::CloseMedium(const char *why) {
  // Nothing can be written any more: forget the files without trying.
  DropMedium();
  io_failures_ = 0;
  pc_ejected_ = false;
  SetSpace(0, 0);
  log().ClearWarning(errors_.unusable.code);
  log().ClearWarning(errors_.io.code);
  service_->VolumeLog("%s: %s", label_, why);
  SetState(VolumeState::kAbsent);
}

void Volume::DropMedium() {
  for (Slot &s : slots_) s.generation = 0;
  f_mount(nullptr, root_, 0);
  mounted_ = false;
  if (open_) device_->Close();
  open_ = false;
  io_failed_ = false;
  blocks_ = 0;
  if (format_wanted_) {  // it never started
    format_wanted_ = false;
    EndFormat(FormatResult::kFailed);
    log().RaiseWarning(service_->name(), errors_.format, "not started");
  }
}

// A transfer failed. If the medium is on its way out, that's all it was;
// otherwise say so, and start it up again.
void Volume::IoFailed() {
  const uint32_t start = millis();
  while (millis() - start < kRemovalMs) {
    if (!device_->Present()) return;  // Step() does the rest
    vTaskDelay(pdMS_TO_TICKS(kStepMs));
  }
  Guard guard(this);
  state_ = VolumeState::kMounting;
  log().RaiseWarning(service_->name(), errors_.io, "starting it up again");
  io_failures_++;
  DropMedium();
  retry_wait_ = false;
}

void Volume::Mount() {
  // Off the PC's drive first, so it can't read or write from here on.
  state_ = VolumeState::kMounting;
  const FRESULT r = f_mount(&fs_, root_, 1);
  if (r != FR_OK) {
    f_mount(nullptr, root_, 0);
    if (r == FR_DISK_ERR) return;  // Step() deals with it
    SetUnusable(r == FR_NO_FILESYSTEM ? "no filesystem" : "mount failed");
    return;
  }
  mounted_ = true;
  io_failures_ = 0;
  log().ClearWarning(errors_.unusable.code);
  log().ClearWarning(errors_.io.code);
  ReadMediumId();
  RefreshSpace(false);
  SetState(VolumeState::kGte);
}

void Volume::ReadMediumId() {
  static uint8_t sectors[FF_VOLUMES][BlockDevice::kBlockSize];
  uint8_t *boot = sectors[index_];
  medium_id_ = 0;
  if (DriverRead(index_, boot, fs_.volbase, 1) != RES_OK) return;
  size_t at = 39;  // FAT12 and FAT16
  if (fs_.fs_type == FS_FAT32) at = 67;
  if (fs_.fs_type == FS_EXFAT) at = 100;
  uint32_t id;
  memcpy(&id, boot + at, sizeof(id));
  medium_id_ = id;
}

void Volume::Unmount() {
  for (Slot &s : slots_) {
    if (s.generation) f_close(&s.fil);
    s.generation = 0;
  }
  f_mount(nullptr, root_, 0);
  mounted_ = false;
}

void Volume::GiveToPc() {
  Guard guard(this);
  Unmount();
  log().ClearWarning(errors_.unusable.code);
  pc_ejected_ = false;
  pc_medium_changed_ = true;
  pc_write_ms_ = millis();
  space_ms_ = millis();
  SetState(VolumeState::kPc);
}

void Volume::RefreshSpace(bool with_mount) {
  Guard guard(this);
  space_ms_ = millis();
  space_dirty_ = false;
  if (with_mount) {
    read_only_ = true;
    if (f_mount(&fs_, root_, 1) != FR_OK) {
      f_mount(nullptr, root_, 0);
      read_only_ = false;
      return;
    }
  }
  DWORD free_clusters;
  FATFS *fs;
  if (f_getfree(root_, &free_clusters, &fs) == FR_OK) {
    const uint64_t cluster =
        static_cast<uint64_t>(fs->csize) * BlockDevice::kBlockSize;
    const uint64_t clusters = fs->n_fatent - 2;
    SetSpace(clusters * cluster, (clusters - free_clusters) * cluster);
  }
  if (with_mount) {
    f_mount(nullptr, root_, 0);
    read_only_ = false;
  }
}

void Volume::Shutdown() {
  if (!mounted_) return;
  Guard guard(this, 2000);
  if (guard.held() && mounted_) Unmount();
}

// ---------------------------------------------------------------- Format

bool Volume::StartFormat(bool *no_slot) {
  if (no_slot) *no_slot = false;
  if (!CanFormat() || format_result_ == FormatResult::kRunning) return false;
  // Begun before it is running, so a *OPC? that follows the command sees it.
  char name[PendingOperations::kNameSize];
  snprintf(name, sizeof(name), "Formatting %s", label_);
  const PendingOperations::Handle h =
      operations().BeginUncancellable(name, FormatProgress, this);
  if (no_slot) *no_slot = !h.valid();
  if (!h.valid()) return false;
  {
    IrqOff off;  // SCPI, the web page and the LCD may all ask
    if (CanFormat() && format_result_ != FormatResult::kRunning) {
      format_percent_ = 0;
      format_operation_ = h;
      format_result_ = FormatResult::kRunning;
      format_wanted_ = true;
      return true;
    }
  }
  operations().End(h);
  return false;
}

int Volume::FormatProgress(void *self) {
  return static_cast<Volume *>(self)->format_percent_;
}

void Volume::EndFormat(FormatResult result) {
  format_result_ = result;
  operations().End(format_operation_);
}

// How many blocks f_mkfs will write, near enough for a progress bar: nearly
// all of them are the FATs (or exFAT's FAT and bitmap).
uint32_t Volume::FormatBlocks() const {
  uint32_t cluster = 1;
  if (blocks_ > kMaxFat32Blocks) {
    cluster = blocks_ >= 0x4000000 ? 256 : 64;  // f_mkfs's exFAT choice
    const uint32_t clusters = blocks_ / cluster;
    return clusters / 128 + clusters / 4096 + 2 * cluster + 64;
  }
  // f_mkfs's FAT32 choice, from the size in units of 128 Ki blocks
  const uint32_t units = blocks_ / 0x20000;
  for (uint32_t step : {1, 2, 4, 8, 16, 32}) {
    if (step > units) break;
    cluster <<= 1;
  }
  return 2 * (blocks_ / cluster / 128) + cluster + 16;
}

void Volume::DoFormat() {
  Guard guard(this);
  Unmount();
  SetState(VolumeState::kFormatting);
  format_wanted_ = false;
  format_written_ = 0;
  SetSpace(0, 0);
  MKFS_PARM options = {};
  options.fmt = blocks_ > kMaxFat32Blocks ? FM_EXFAT : FM_FAT32;
  options.n_fat = 2;
  void *work = malloc(kFormatWork);
  FRESULT r =
      work ? f_mkfs(root_, &options, work, kFormatWork) : FR_NOT_ENOUGH_CORE;
  if (r == FR_MKFS_ABORTED) {  // too small for FAT32
    options.fmt = FM_FAT;
    r = f_mkfs(root_, &options, work, kFormatWork);
  }
  free(work);
  if (r != FR_OK) {
    char why[40];
    snprintf(why, sizeof(why), "%s (%d)",
             device_->Present() ? "failed" : "removed", r);
    log().RaiseWarning(service_->name(), errors_.format, why);
    if (!io_failed_) Mount();
    EndFormat(FormatResult::kFailed);
    return;
  }
  log().ClearWarning(errors_.format.code);
  log().ClearWarning(errors_.io.code);
  Mount();
  format_percent_ = 100;
  service_->VolumeLog("%s: formatted", label_);
  EndFormat(state_ == VolumeState::kGte ? FormatResult::kOk
                                        : FormatResult::kFailed);
}

// ------------------------------------------------------------ the blocks

bool Volume::ReadBlocks(uint32_t block, uint32_t count, uint8_t *data) {
  if (!open_ || io_failed_) return false;
  if (device_->Read(block, count, data)) return true;
  io_failed_ = true;
  return false;
}

bool Volume::WriteBlocks(uint32_t block, uint32_t count, const uint8_t *data) {
  if (!open_ || io_failed_ || read_only_) return false;
  if (!device_->Write(block, count, data)) {
    io_failed_ = true;
    return false;
  }
  if (state_ == VolumeState::kFormatting) {
    format_written_ += count;
    const uint32_t percent = format_written_ * 100ull / FormatBlocks();
    format_percent_ = percent > 99 ? 99 : static_cast<int>(percent);
  }
  return true;
}

bool Volume::PcReady() const {
  return (state_ == VolumeState::kPc || state_ == VolumeState::kReleasing) &&
         open_ && !pc_ejected_ && !io_failed_;
}

bool Volume::PcTakeMediumChanged() {
  if (!pc_medium_changed_) return false;
  pc_medium_changed_ = false;
  return true;
}

bool Volume::PcRead(uint32_t block, uint32_t count, uint8_t *data) {
  Guard guard;
  return guard.Take(this, kLockMs) && PcReady() &&
         ReadBlocks(block, count, data);
}

bool Volume::PcWrite(uint32_t block, uint32_t count, const uint8_t *data) {
  Guard guard;
  if (!guard.Take(this, kLockMs) || !PcReady()) return false;
  pc_write_ms_ = millis();
  const bool ok = WriteBlocks(block, count, data);
  pc_write_ms_ = millis();
  return ok;
}

// ----------------------------------------------------------------- files

FileError Volume::Usable() const {
  switch (state_) {
    case VolumeState::kAbsent:
      return FileError::kAbsent;
    case VolumeState::kPc:
    case VolumeState::kReleasing:
      return FileError::kPcAccess;
    case VolumeState::kFormatting:
      return FileError::kFormatting;
    case VolumeState::kUnusable:
      return FileError::kUnusable;
    case VolumeState::kMounting:
      return FileError::kBusy;
    case VolumeState::kGte:
      break;
  }
  if (format_wanted_) return FileError::kFormatting;
  if (io_failed_) return FileError::kIo;
  return pc_access_ ? FileError::kPcAccess : FileError::kOk;
}

// The path FatFs gets: the Volume's root, then the parts with one "/" between
// them, so an open file has one spelling to compare.
FileError Volume::MakePath(const char *path, char *out) const {
  size_t n = strlen(root_);
  size_t part = 0;  // characters in this part of the path
  memcpy(out, root_, n);
  for (const char *p = path; *p; p++) {
    if (*p == ':' || *p == '\\') return FileError::kBadName;
    if (*p == '/' && out[n - 1] == '/') continue;
    if (*p == '/')
      part = 0;
    else if ((*p & 0xC0) != 0x80)  // not inside a UTF-8 character
      part++;
    if (part > FF_MAX_LFN || n + 1 >= kMaxPath) return FileError::kNameTooLong;
    out[n++] = *p;
  }
  while (n > strlen(root_) && out[n - 1] == '/') n--;
  out[n] = 0;
  return FileError::kOk;
}

FileError Volume::Result(FRESULT r) {
  switch (r) {
    case FR_OK:
      return FileError::kOk;
    case FR_NO_FILE:
    case FR_NO_PATH:
      return FileError::kNotFound;
    case FR_INVALID_NAME:
      return FileError::kBadName;
    case FR_EXIST:
      return FileError::kExists;
    case FR_DENIED:  // also how FatFs says there's no room
      return fs_.free_clst == 0 ? FileError::kFull : FileError::kRefused;
    case FR_DISK_ERR:
    case FR_INT_ERR:
      return device_->Present() ? FileError::kIo : FileError::kAbsent;
    default:
      return FileError::kIo;
  }
}

Volume::Slot *Volume::Find(const File &file) {
  if (!file.generation || file.slot >= kSlots ||
      slots_[file.slot].generation != file.generation)
    return nullptr;
  return &slots_[file.slot];
}

// What every file call starts with: the Volume is usable, and stays so while
// the lock is held.
FileError Volume::Enter(Guard *guard) {
  const FileError e = Usable();
  if (e != FileError::kOk) return e;
  if (!guard->Take(this, kLockMs)) return FileError::kBusy;
  return Usable();
}

FileError Volume::Open(const char *path, FileMode mode, File *file) {
  *file = File();
  char full[kMaxPath];
  Guard guard;
  FileError e = MakePath(path, full);
  if (e == FileError::kOk) e = Enter(&guard);
  if (e != FileError::kOk) return e;
  Slot *slot = nullptr;
  for (Slot &s : slots_) {
    if (!s.generation) {
      slot = &s;
    } else if (mode != FileMode::kRead && s.writing &&
               !strcasecmp(s.path, full)) {
      return FileError::kRefused;  // one writer per file
    }
  }
  if (!slot) return FileError::kTooManyOpen;
  BYTE flags = FA_READ;
  if (mode == FileMode::kCreate) flags = FA_WRITE | FA_CREATE_NEW;
  if (mode == FileMode::kAppend) flags = FA_WRITE | FA_OPEN_APPEND;
  const FRESULT r = f_open(&slot->fil, full, flags);
  if (r != FR_OK) return Result(r);
  if (mode != FileMode::kRead) space_dirty_ = true;
  slot->writing = mode != FileMode::kRead;
  snprintf(slot->path, sizeof(slot->path), "%s", full);
  slot->generation = next_generation_++;
  if (!next_generation_) next_generation_ = 1;
  file->slot = static_cast<uint8_t>(slot - slots_);
  file->generation = slot->generation;
  return FileError::kOk;
}

FileError Volume::Read(const File &file, void *data, size_t size, size_t *got) {
  *got = 0;
  Guard guard;
  const FileError e = Enter(&guard);
  if (e != FileError::kOk) return e;
  Slot *s = Find(file);
  if (!s) return FileError::kClosed;
  UINT n = 0;
  const FRESULT r = f_read(&s->fil, data, size, &n);
  *got = n;
  return Result(r);
}

FileError Volume::Write(const File &file, const void *data, size_t size) {
  Guard guard;
  const FileError e = Enter(&guard);
  if (e != FileError::kOk) return e;
  Slot *s = Find(file);
  if (!s) return FileError::kClosed;
  UINT n = 0;
  const FSIZE_t start = f_tell(&s->fil);
  const FRESULT r = f_write(&s->fil, data, size, &n);
  space_dirty_ = true;
  if (r == FR_OK && n < size) {
    // All or nothing, so a full Volume never leaves half a line behind.
    if (f_lseek(&s->fil, start) == FR_OK) f_truncate(&s->fil);
    return FileError::kFull;
  }
  return Result(r);
}

FileError Volume::Size(const File &file, uint64_t *bytes) {
  *bytes = 0;
  Guard guard;
  const FileError e = Enter(&guard);
  if (e != FileError::kOk) return e;
  Slot *s = Find(file);
  if (!s) return FileError::kClosed;
  *bytes = f_size(&s->fil);
  return FileError::kOk;
}

// `path` (kMaxPath long) is added to for each level, and put back.
FRESULT Volume::Tree(char *path, uint32_t deadline, uint64_t *bytes,
                     int depth) {
  if (depth >= kMaxDepth) return FR_DENIED;
  static FILINFO infos[FF_VOLUMES];  // big; each under its Volume's lock
  FILINFO &info = infos[index_];
  const uint64_t cluster =
      static_cast<uint64_t>(fs_.csize) * BlockDevice::kBlockSize;
  const size_t length = strlen(path);
  DIR dir;
  FRESULT r = f_opendir(&dir, path);
  if (r != FR_OK) return r;
  for (;;) {
    watchdog().CheckinCurrent();
    r = f_readdir(&dir, &info);
    if (r != FR_OK || !info.fname[0]) break;
    if (snprintf(path + length, kMaxPath - length, "/%s", info.fname) >=
        static_cast<int>(kMaxPath - length)) {
      r = FR_INVALID_NAME;
    } else if (info.fattrib & AM_DIR) {
      r = Tree(path, deadline, bytes, depth + 1);
    } else {
      *bytes += (info.fsize + cluster - 1) / cluster * cluster;
      if (deadline) r = f_unlink(path);
    }
    path[length] = 0;
    if (r == FR_OK && deadline &&
        static_cast<int32_t>(millis() - deadline) >= 0)
      r = FR_TIMEOUT;
    if (r != FR_OK) break;
  }
  f_closedir(&dir);
  *bytes += cluster;
  return r == FR_OK && deadline ? f_unlink(path) : r;
}

FileError Volume::TreeSize(const char *path, uint64_t *bytes) {
  *bytes = 0;
  char full[kMaxPath];
  Guard guard;
  FileError e = MakePath(path, full);
  if (e == FileError::kOk) e = Enter(&guard);
  if (e != FileError::kOk) return e;
  return Result(Tree(full, 0, bytes, 0));
}

FileError Volume::RemoveTree(const char *path, uint32_t budget_ms) {
  char full[kMaxPath];
  Guard guard;
  FileError e = MakePath(path, full);
  if (e == FileError::kOk) e = Enter(&guard);
  if (e != FileError::kOk) return e;
  const size_t n = strlen(full);
  for (Slot &s : slots_)
    if (s.generation && !strncasecmp(s.path, full, n) && s.path[n] == '/')
      return FileError::kRefused;
  space_dirty_ = true;
  uint64_t bytes = 0;
  const uint32_t deadline = millis() + budget_ms;
  const FRESULT r = Tree(full, deadline ? deadline : 1, &bytes, 0);
  return r == FR_TIMEOUT ? FileError::kBusy : Result(r);
}

#ifdef GTE_TEST_HOOKS
void Volume::FailNext(FileError e, uint32_t count) {
  taskENTER_CRITICAL();
  fail_error_ = e;
  fail_count_ = count;
  taskEXIT_CRITICAL();
}

bool Volume::TakeFailure(FileError *e) {
  taskENTER_CRITICAL();
  const bool fail = fail_count_ != 0;
  if (fail) {
    fail_count_ = fail_count_ - 1;
    *e = fail_error_;
  }
  taskEXIT_CRITICAL();
  return fail;
}
#endif

FileError Volume::FreeSpace(uint64_t *bytes) {
  *bytes = 0;
#ifdef GTE_TEST_HOOKS
  FileError failed;
  if (TakeFailure(&failed)) return failed;
#endif
  Guard guard;
  const FileError e = Enter(&guard);
  if (e != FileError::kOk) return e;
  DWORD clusters;
  FATFS *fs;
  const FRESULT r = f_getfree(root_, &clusters, &fs);
  if (r == FR_OK)
    *bytes =
        static_cast<uint64_t>(clusters) * fs->csize * BlockDevice::kBlockSize;
  return Result(r);
}

FileError Volume::Flush(const File &file) {
  Guard guard;
  const FileError e = Enter(&guard);
  if (e != FileError::kOk) return e;
  Slot *s = Find(file);
  return s ? Result(f_sync(&s->fil)) : FileError::kClosed;
}

FileError Volume::Close(const File &file) {
  // Whatever state the Volume is in, so wait for the lock however long it is
  // held (always bounded), and forget the file.
  Guard guard(this);
  Slot *s = Find(file);
  if (!s) return Usable() == FileError::kOk ? FileError::kClosed : Usable();
  s->generation = 0;
  return mounted_ ? Result(f_close(&s->fil)) : FileError::kClosed;
}

bool Volume::IsOpen(const char *full) const {
  for (const Slot &s : slots_)
    if (s.generation && !strcasecmp(s.path, full)) return true;
  return false;
}

FileError Volume::Remove(const char *path) {
  char full[kMaxPath];
  FileError e = MakePath(path, full);
  if (e != FileError::kOk) return e;
  // A file open only briefly (CORE reading an Update's image details, issue
  // #94) is waited for; one still open after kRemoveWaitMs is refused.
  const uint32_t start = millis();
  for (;;) {
    {
      Guard guard;
      e = Enter(&guard);
      if (e != FileError::kOk) return e;
      if (!IsOpen(full)) {
        space_dirty_ = true;
        return Result(f_unlink(full));
      }
      if (millis() - start >= kRemoveWaitMs) return FileError::kRefused;
    }  // the lock let go, so the file's reader can finish
    vTaskDelay(pdMS_TO_TICKS(10));
  }
}

FileError Volume::MakeDirectory(const char *path) {
  char full[kMaxPath];
  Guard guard;
  FileError e = MakePath(path, full);
  if (e == FileError::kOk) e = Enter(&guard);
  if (e != FileError::kOk) return e;
  space_dirty_ = true;
  return Result(f_mkdir(full));
}

FileError Volume::List(const char *path,
                       bool (*entry)(void *context, const DirectoryEntry &e),
                       void *context) {
#ifdef GTE_TEST_HOOKS
  FileError failed;
  if (TakeFailure(&failed)) return failed;
#endif
  char full[kMaxPath];
  Guard guard;
  FileError e = MakePath(path, full);
  if (e == FileError::kOk) e = Enter(&guard);
  if (e != FileError::kOk) return e;
  DIR dir;
  FRESULT r = f_opendir(&dir, full);
  if (r != FR_OK) return Result(r);
  static FILINFO infos[FF_VOLUMES];  // big; each under its Volume's lock
  static DirectoryEntry entries[FF_VOLUMES];
  FILINFO &info = infos[index_];
  DirectoryEntry &out = entries[index_];
  for (;;) {
    watchdog().CheckinCurrent();
    r = f_readdir(&dir, &info);
    if (r != FR_OK || !info.fname[0]) break;
    snprintf(out.name, sizeof(out.name), "%s", info.fname);
    out.size = info.fsize;
    out.directory = info.fattrib & AM_DIR;
    if (!entry(context, out)) break;
  }
  f_closedir(&dir);
  return Result(r);
}

}  // namespace gte

// FatFs asks for 32 KB to clear a new folder, and for half as much each time it
// is refused. A heap with no such piece left would be a Fatal Error instead
// (see vApplicationMallocFailedHook), so anything big is refused here.
extern "C" void *__real_ff_memalloc(UINT size);
extern "C" void *__wrap_ff_memalloc(UINT size) {
  constexpr UINT kMost = 4096;
  return size > kMost ? nullptr : __real_ff_memalloc(size);
}

// FatFs's file times: FAT counts from 1980, 2 s at a time.
extern "C" DWORD get_fattime(void) {
  // In the Primary clock's time, as Windows expects (issue #88).
  const gte::CivilTime t = gte::time().PrimaryTime(gte::time().NowMs());
  if (t.year < 1980) return (1u << 21) | (1u << 16);  // not set yet: 1980-01-01
  return static_cast<uint32_t>(t.year - 1980) << 25 | t.month << 21 |
         t.day << 16 | t.hour << 11 | t.minute << 5 | t.second / 2;
}
