// A Volume: the SD card or the USB stick, with its filesystem, who owns it, and
// the file API that everything in the firmware writes through (issues #14, #26,
// #47).
//
// GTE owns a Volume unless PC Access is on. While the Connected PC has it, only
// the PC reads and writes its blocks, and every file call is refused. Turning
// PC Access off leaves the drive with the PC until it has written nothing for
// 2 s (30 s at most), then GTE mounts it.
//
// Each Volume has a task of its own for anything slow: starting a medium up,
// mounting, counting free space and formatting. File calls run in the caller's
// task, under the Volume's lock, and may block for as long as the medium takes;
// they keep the calling Service's watchdog check-in going.
#pragma once
#include <Arduino.h>  // before ff.h, whose configuration includes it
#include <ff.h>

#include <cstddef>
#include <cstdint>

#include "gte/block_device.h"
#include "gte/error_code.h"
#include "gte/pending_operations.h"

namespace gte {

class StorageService;

enum class VolumeState : uint8_t {
  kAbsent,
  kMounting,
  kGte,        // mounted
  kPc,         // PC Access is on
  kReleasing,  // PC Access is off, but the PC may still be writing
  kFormatting,
  kUnusable  // present and GTE's, but not mountable (see reason())
};
const char *VolumeStateText(VolumeState s);

enum class FileError : uint8_t {
  kOk,
  kAbsent,
  kPcAccess,
  kFormatting,
  kUnusable,
  kBusy,
  kBadName,
  kNameTooLong,
  kNotFound,
  kExists,
  kRefused,  // e.g. a directory, or a read-only file
  kFull,
  kTooManyOpen,
  kClosed,  // closed, or its Volume went away since it was opened
  kIo
};
const char *FileErrorText(FileError e);

enum class FileMode : uint8_t {
  kRead,
  kCreate,  // a new file: kExists if there is one
  kAppend   // created if there isn't one
};

// An open file. Copyable; goes stale (kClosed) when the Volume is removed,
// handed to the PC or formatted.
struct File {
  uint8_t slot = 0;
  uint32_t generation = 0;  // 0: never opened
};

struct DirectoryEntry {
  char name[256];
  uint64_t size;
  bool directory;
};

enum class FormatResult : uint8_t { kNone, kRunning, kOk, kFailed };

class Volume {
 public:
  struct Errors {
    const ErrorCode &unusable;
    const ErrorCode &io;
    const ErrorCode &format;
  };

  Volume(const char *label, BlockDevice *device, Errors errors)
      : label_(label), device_(device), errors_(errors) {}

  // ---- Files. Paths are relative to the Volume's root, with "/".
  FileError Open(const char *path, FileMode mode, File *file);
  FileError Read(const File &file, void *data, size_t size, size_t *got);
  FileError Write(const File &file, const void *data, size_t size);
  FileError Flush(const File &file);
  FileError Close(const File &file);  // the file is closed whatever it returns
  // A file or an empty directory; refused if it stays open for 0.5 s.
  FileError Remove(const char *path);
  FileError MakeDirectory(const char *path);
  FileError Size(const File &file, uint64_t *bytes);
  // A directory and everything in it: the space it takes up, or removing it.
  FileError TreeSize(const char *path, uint64_t *bytes);
  // Removing may take long, so it stops after `budget_ms` (kBusy): call again.
  FileError RemoveTree(const char *path, uint32_t budget_ms);
  FileError FreeSpace(uint64_t *bytes);  // exact, unlike bytes_used()
  // Calls `entry` for each entry until it returns false.
  FileError List(const char *path,
                 bool (*entry)(void *context, const DirectoryEntry &e),
                 void *context);
#ifdef GTE_TEST_HOOKS
  // The next `count` calls of List() and FreeSpace(), counted together, return
  // `e` and do nothing, to see what their callers do then (issue #69).
  void FailNext(FileError e, uint32_t count);
  uint32_t failing() const { return fail_count_; }
#endif

  // ---- State (any task, never blocks).
  const char *label() const { return label_; }
  VolumeState state() const { return state_; }
  const char *reason() const { return reason_; }  // why kUnusable
  // The filesystem's serial number, to tell one medium from another. Set by
  // whatever formatted it.
  uint32_t medium_id() const { return medium_id_; }
  uint64_t bytes_total() const;
  uint64_t bytes_used() const;

  // ---- PC Access and Format.
  void SetPcAccess(bool on) { pc_access_ = on; }
  bool pc_access() const { return pc_access_; }
  bool CanFormat() const {
    return open_ && !pc_access_ &&
           (state_ == VolumeState::kGte || state_ == VolumeState::kUnusable);
  }
  // False if it can't now (`no_slot`: 8 Pending Operations already); erases
  // everything. The Format is a Pending Operation that can't be cancelled.
  bool StartFormat(bool *no_slot = nullptr);
  FormatResult format_result() const { return format_result_; }
  int format_percent() const { return format_percent_; }

  // ---- The Connected PC's drive (USB_DEVICE and MSC tasks).
  bool PcReady() const;
  uint32_t PcBlocks() const { return PcReady() ? blocks_ : 0; }
  bool pc_medium_changed() const { return pc_medium_changed_; }
  bool PcTakeMediumChanged();  // once after the medium appears
  void PcEject() { pc_ejected_ = true; }
  bool PcRead(uint32_t block, uint32_t count, uint8_t *data);
  bool PcWrite(uint32_t block, uint32_t count, const uint8_t *data);

  // ---- For the Storage Service.
  void Begin(uint8_t index, StorageService *service);
  void StartTask();
  void Shutdown();  // before a restart: close every file

  // ---- For FatFs (ff_gen_drv), with the lock held.
  bool ReadBlocks(uint32_t block, uint32_t count, uint8_t *data);
  bool WriteBlocks(uint32_t block, uint32_t count, const uint8_t *data);
  uint32_t blocks() const { return blocks_; }

 private:
  static constexpr size_t kSlots = 11;  // 3 of them for LogFiles
  static constexpr size_t kMaxPath = 320;
  struct Slot {
    FIL fil;
    uint32_t generation = 0;  // 0 = free
    bool writing = false;
    char path[kMaxPath];
  };
  class Guard;

  static void Task(void *self);
  void Step();
  void OpenMedium();
  void CloseMedium(const char *why);
  void IoFailed();
  void DropMedium();
  void KeepWarning(const ErrorCode &code, const char *text);
  bool PcQuiet(uint32_t limit_ms) const;
  FileError Enter(Guard *guard);
  bool IsOpen(const char *full) const;  // the lock held
  void Mount();
  void Unmount();
  void GiveToPc();
  void RefreshSpace(bool with_mount);
  void DoFormat();
  uint32_t FormatBlocks() const;
  void SetState(VolumeState s);
  void SetUnusable(const char *why);
  void SetSpace(uint64_t total, uint64_t used);

  // Recursive, and fair: unlocking hands it to the task that has waited
  // longest, whatever the priorities (issue #78).
  bool Lock(uint32_t timeout_ms);
  void Unlock();
  FileError Usable() const;
  FileError MakePath(const char *path, char *out) const;
  Slot *Find(const File &file);
  FileError Result(FRESULT r);
  static constexpr int kMaxDepth = 8;
  // Removes if `deadline` isn't 0; FR_TIMEOUT once it has passed.
  FRESULT Tree(char *path, uint32_t deadline, uint64_t *bytes, int depth);
  void ReadMediumId();
#ifdef GTE_TEST_HOOKS
  bool TakeFailure(FileError *e);
  FileError fail_error_ = FileError::kOk;
  volatile uint32_t fail_count_ = 0;
#endif

  const char *label_;
  BlockDevice *device_;
  Errors errors_;
  StorageService *service_ = nullptr;
  uint8_t index_ = 0;
  // The lock: who holds it, how many times over, and the tasks waiting for it
  // in the order they asked.
  struct Waiter;
  void *owner_ = nullptr;  // TaskHandle_t
  uint32_t depth_ = 0;
  Waiter *first_ = nullptr;
  Waiter *last_ = nullptr;
  char root_[4] = "0:/";
  FATFS fs_;
  Slot slots_[kSlots];
  uint32_t next_generation_ = 1;

  volatile VolumeState state_ = VolumeState::kAbsent;
  char reason_[32] = "";
  volatile bool pc_access_ = false;
  volatile bool format_wanted_ = false;
  volatile FormatResult format_result_ = FormatResult::kNone;
  volatile int format_percent_ = 0;
  PendingOperations::Handle format_operation_;
  void EndFormat(FormatResult result);
  static int FormatProgress(void *self);
  uint32_t format_written_ = 0;

  // The medium
  volatile bool open_ = false;
  bool mounted_ = false;
  bool read_only_ = false;  // the free-space check while the PC has it
  volatile bool io_failed_ = false;
  uint32_t blocks_ = 0;
  volatile uint32_t medium_id_ = 0;
  uint32_t present_since_ = 0;
  bool was_present_ = false;
  int io_failures_ = 0;  // in a row, without a mount between them
  uint32_t warn_ms_ = 0;
  uint32_t retry_ms_ = 0;
  bool retry_wait_ = false;
  volatile bool space_dirty_ = false;
  uint32_t space_ms_ = 0;
  uint64_t total_ = 0, used_ = 0;

  // The PC
  volatile bool pc_ejected_ = false;
  volatile bool pc_medium_changed_ = false;
  volatile uint32_t pc_write_ms_ = 0;
  uint32_t release_ms_ = 0;
};

}  // namespace gte
