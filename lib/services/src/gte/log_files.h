// The files the firmware writes by itself (issues #30, #48): the Debug log
// (log.csv and application_log.csv) and Application Logging's data_NNN.csv, in
// a numbered folder for each boot on each Volume, e.g. GTE/0042.
//
// Whoever logs or pushes a row only adds it to a ring in RAM. A task per Volume
// takes from the rings and writes, so neither a slow card nor a slow stick
// holds up the other, or anything else.
//
// Every file starts with "#key,value" lines. One that reaches FileLimit()
// continues as <name>_2.csv; and before a file is created the oldest boot
// folders are deleted until a whole file fits (a step at a time, between
// writes, if there's some room already).
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/application_logging.h"
#include "gte/log_level.h"
#include "gte/record_ring.h"
#include "gte/volume.h"

namespace gte {

class StorageService;

class LogFiles {
 public:
  static constexpr size_t kVolumes = 2;

  // The Debug log collects lines from here on.
  void Begin(StorageService *service);
  void StartTasks();

  // The largest a file gets: 100 MB, or 1/32 of a small Volume.
  static uint64_t FileLimit(uint64_t bytes_total);

  // ---- Application Logging (any task)
  // `volumes`: a bit per Volume. The caller has checked they can be used.
  bool Start(uint8_t volumes, const DataColumn *columns, size_t column_count,
             const RunParameter *parameters, size_t parameter_count,
             char *reason, size_t reason_size);
  bool PushRow(const DataValue *values, size_t count);
  // Returns once every row is written and the files are closed, or after 10 s.
  void Stop();
  // On until the last row is written, as STAT:OPER bit 8.
  bool on() const { return active_ != 0; }
  bool IsDestination(size_t volume) const {
    return (active_ & (1u << volume)) != 0;
  }
  uint32_t rows_lost() const { return rows_lost_; }
  // Volumes dropped from the destinations since the last call (a bit each).
  uint8_t TakeDropped();

  // ---- Measuring the rings (DIAG, issue #77). Readers: the Debug log's
  // log.csv and application_log.csv on each Volume, then each Volume's data.
  static constexpr size_t kRingReaders = 6;
  struct RingReader {
    const char *name;    // "logSd"
    uint32_t most_held;  // bytes, since the last reset
    uint32_t size;       // of its ring
  };
  RingReader MeasureRing(size_t reader);
  // The longest a Volume's writer has gone between steps (ms) since the last
  // reset: as long as the ring has to hold what comes in.
  uint32_t LongestGapMs(size_t volume) const {
    return writers_[volume].longest_gap_ms;
  }
  void ResetMeasurements();

  // ---- Before a Volume is handed over: write what there is and close.
  void Release(size_t volume) { writers_[volume].release = true; }
  bool Released(size_t volume) const { return writers_[volume].released; }
  void Unrelease(size_t volume);
  // Before a restart.
  void Shutdown();

  // "GTE/0042", or "" if nothing has been written to this Volume.
  void Folder(size_t volume, char *buf, size_t size) const;

 private:
  enum Kind : uint8_t { kLog, kAppLog, kData, kKinds };

  struct OpenFile {
    File file;
    bool open = false;
    bool dirty = false;
    uint32_t dirty_ms = 0;
    uint32_t part = 1;
    uint64_t size = 0;
    uint32_t lost = 0;  // records read but not written
    bool failed = false;
    uint32_t failed_ms = 0;
  };
  struct Writer {
    size_t index = 0;
    void *task = nullptr;
    Volume *volume = nullptr;
    OpenFile files[kKinds];
    char *chunk = nullptr;
    uint32_t folder = 0;  // 0: none yet
    uint32_t medium = 0;  // the Volume it's on
    uint32_t data_number = 0;
    uint32_t delete_to = 0;  // making room: up to this folder (0: not)
    uint32_t deleting = 0;   // a folder half gone, to finish (0: none)
    uint8_t busy_steps = 0;  // making room found the Volume busy, in a row
    bool seen = false;       // the Volume has been usable since the boot
    bool debug_was_on = true;
    bool data_open = false;  // has started on the current run
    volatile bool release = false;
    volatile bool released = false;
    volatile bool quiet = false;  // nothing left to write (Shutdown())
    uint32_t step_ms = 0;         // when the last step started
    volatile uint32_t longest_gap_ms = 0;
  };

  static void Sink(void *self, const char *timestamp, const char *source,
                   LogLevel level, uint16_t code, const char *message,
                   const char *supplementary);
  static void Task(void *writer);
  void Step(Writer *w);
  void StepDebug(Writer *w, bool finish);
  void StepData(Writer *w);
  // Writes what there is for a file now.
  FileError Drain(Writer *w, Kind kind);
  FileError Open(Writer *w, Kind kind);
  FileError EnsureFolder(Writer *w);
  void MakeRoom(Writer *w);
  // False if the Volume was busy: the next step tries again (issue #69).
  bool MakeRoomStep(Writer *w);
  void StopMakingRoom(Writer *w, FileError why);
  FileError WriteHeader(Writer *w, Kind kind);
  FileError WriteLost(Writer *w, Kind kind, uint32_t lost);
  FileError Append(Writer *w, Kind kind, const char *text, size_t size);
  void Close(Writer *w, Kind kind);
  void Forget(Writer *w);
  void Flush(Writer *w, bool now);
  void FileName(const Writer &w, Kind kind, char *buf, size_t size) const;
  size_t Reader(const Writer &w, Kind kind) const;
  RecordRing &Ring(Kind kind) { return kind == kData ? data_ : debug_; }
  bool AddRow(const DataValue *values, size_t count);
  void Drop(Writer *w, FileError why);
  void Done(Writer *w, bool dropped);
  void Lock();
  void Unlock();

  StorageService *service_ = nullptr;
  RecordRing debug_, data_;
  Writer writers_[kVolumes];
  void *mutex_ = nullptr;
  volatile bool shutdown_ = false;

  // Application Logging
  volatile bool running_ = false;  // rows are accepted
  volatile uint8_t active_ = 0;    // Volumes still writing this run
  volatile uint8_t dropped_ = 0;   // for TakeDropped()
  volatile uint32_t rows_lost_ = 0;
  bool lost_warned_ = false;
  DataColumn columns_[kMaxDataColumns];
  size_t column_count_ = 0;
  char run_header_[1536];  // run parameters, as "#key,value" lines
  char column_row_[1024];
  char start_time_[32] = "";
};

}  // namespace gte
