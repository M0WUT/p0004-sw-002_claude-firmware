#include "gte/log_files.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>
#include <semphr.h>

#include <cinttypes>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "generated/version.h"
#include "gte/board_helper.h"
#include "gte/csv.h"
#include "gte/gte.h"
#include "gte/logging_helper.h"
#include "gte/ram_layout.h"
#include "gte/storage_service.h"
#include "gte/time_helper.h"
#include "gte/watchdog.h"

namespace gte {

namespace {

constexpr uint8_t kTagLine = 1, kTagAppLine = 2, kTagRow = 1;
// The rings hold what comes in while a writer can't write (issue #77; sizes
// are powers of two). Measured on the bench, 2026-12: the Debug log's lines
// from boot until the USB stick mounts reached 9.6 KiB, and nothing else 2 KiB:
// 16 KiB is 1.7 times that. 100 rows/s of 8 columns is about 10 KB/s, and the
// longest a writer went between steps was 825 ms (deleting old folders on the
// USB stick): 32 KiB rides out about 3.3 s, 4 times that (user's choice).
constexpr uint32_t kDebugRing = 16384;
constexpr uint32_t kDataRing = 32768;
// What a writer reads from a ring and writes at once. Measured (issue #77,
// 100 rows/s x 8 columns pushed 20x too fast): 4 KiB writes about 1,900 rows/s
// to either Volume; 2 KiB writes 1,100 to the USB stick, 1 KiB 600.
constexpr size_t kChunk = 4096;
// A record longer than a chunk would start a new file.
static_assert(kChunk >= RecordRing::kMaxRecord, "a record fits in a chunk");
constexpr size_t kMaxChunks = 24;
constexpr uint32_t kStepMs = 100;
// Lines from the boot are kept this long for a Volume that hasn't appeared yet.
constexpr uint32_t kBootHoldMs = 10000;
constexpr uint32_t kRetryMs = 10000;  // after the Debug log couldn't be written
constexpr uint32_t kStopMs = 10000;
constexpr uint32_t kTaskDeadlineMs = 10000;  // a card can be slow
constexpr uint32_t kRemoveMs = 300;          // deleting, between writes
// Making room gives up after this many steps in a row find the Volume busy:
// each may have waited 20 s for its lock (issue #69).
constexpr uint8_t kMaxBusySteps = 3;
constexpr uint32_t kMaxFile = 100000000;
constexpr uint32_t kMinFile = 65536;
constexpr char kRoot[] = "GTE";

// The buffers, outside AXI SRAM (ram_layout.h). Only the CPU uses them.
struct Buffers {
  char debug[kDebugRing];
  char data[kDataRing];
  char chunks[LogFiles::kVolumes][kChunk];
};
Buffers &buffers() { return ram::At<Buffers, ram::kLogBuffers>(); }

// The number of a boot folder's name, or 0 if it isn't one.
uint32_t FolderNumber(const DirectoryEntry &e) {
  if (!e.directory) return 0;
  const size_t n = strlen(e.name);
  if (n < 4 || n > 8) return 0;
  for (const char *p = e.name; *p; p++)
    if (*p < '0' || *p > '9') return 0;
  return strtoul(e.name, nullptr, 10);
}

size_t HeaderLine(char *buf, size_t size, const char *key, const char *value) {
  if (size < 8) return 0;
  buf[0] = '#';
  CsvLine line(buf + 1, size - 1);
  line.Field(key);
  line.Field(value);
  const size_t n = 1 + line.End();
  return line.truncated() ? 0 : n;
}

void IntegerText(int64_t v, char *buf, size_t size) {
  // newlib-nano's printf has no 64-bit integers
  char digits[24];
  size_t n = sizeof(digits);
  digits[--n] = 0;
  uint64_t u = v < 0 ? 0 - static_cast<uint64_t>(v) : static_cast<uint64_t>(v);
  do {
    digits[--n] = static_cast<char>('0' + u % 10);
    u /= 10;
  } while (u);
  snprintf(buf, size, "%s%s", v < 0 ? "-" : "", digits + n);
}

}  // namespace

// ------------------------------------------------------------ collecting

void LogFiles::Begin(StorageService *service) {
  service_ = service;
  mutex_ = xSemaphoreCreateMutex();
  const uint8_t debug_tags[] = {kTagLine, kTagAppLine, kTagLine, kTagAppLine};
  const uint8_t data_tags[] = {kTagRow, kTagRow};
  ram::Enable(ram::kLogBuffers);
  debug_.Begin(buffers().debug, kDebugRing, debug_tags, 4);
  data_.Begin(buffers().data, kDataRing, data_tags, 2);
  for (size_t i = 0; i < kVolumes; i++) {
    writers_[i].index = i;
    writers_[i].chunk = buffers().chunks[i];
    writers_[i].volume = &service->volume(i);
  }
  log().SetSink(Sink, this);
}

void LogFiles::Sink(void *self, const char *timestamp, const char *source,
                    LogLevel level, uint16_t code, const char *message,
                    const char *supplementary) {
  static char buf[RecordRing::kMaxRecord];  // under the log's lock
  char code_text[8] = "";
  if (code) snprintf(code_text, sizeof(code_text), "%u", code);
  CsvLine line(buf, sizeof(buf));
  line.Field(timestamp);
  line.Field(source);
  line.Field(LogLevelName(level));
  line.Field(code_text);
  line.Field(message, supplementary);
  const size_t n = line.End();
  ApplicationService *app = application();
  const bool is_app = app && !strcmp(source, app->name());
  static_cast<LogFiles *>(self)->debug_.Append(
      buf, n, kTagLine | (is_app ? kTagAppLine : 0));
}

void LogFiles::Lock() {
  xSemaphoreTake(static_cast<SemaphoreHandle_t>(mutex_), portMAX_DELAY);
}

void LogFiles::Unlock() {
  xSemaphoreGive(static_cast<SemaphoreHandle_t>(mutex_));
}

// ---------------------------------------------------- Application Logging

bool LogFiles::Start(uint8_t volumes, const DataColumn *columns,
                     size_t column_count, const RunParameter *parameters,
                     size_t parameter_count, char *reason, size_t reason_size) {
  if (!column_count || column_count > kMaxDataColumns) {
    snprintf(reason, reason_size, "Too many columns, or none");
    return false;
  }
  Lock();
  const bool busy = running_ || active_ || shutdown_;
  if (busy) {
    Unlock();
    snprintf(reason, reason_size, "Application Logging is already on");
    return false;
  }
  CsvLine row(column_row_, sizeof(column_row_));
  row.Field("Timestamp");
  for (size_t i = 0; i < column_count; i++) {
    columns_[i] = columns[i];
    char name[96];
    const bool unit = columns[i].unit && *columns[i].unit;
    snprintf(name, sizeof(name), unit ? "%s (%s)" : "%s", columns[i].name,
             columns[i].unit);
    row.Field(name);
  }
  column_row_[row.End()] = 0;
  bool fits = !row.truncated();
  column_count_ = column_count;
  size_t n = 0;
  run_header_[0] = 0;
  for (size_t i = 0; i < parameter_count && fits; i++) {
    char text[256];
    const size_t length =
        HeaderLine(text, sizeof(text), parameters[i].key, parameters[i].value);
    fits = length && n + length < sizeof(run_header_);
    if (!fits) break;
    memcpy(run_header_ + n, text, length);
    n += length;
    run_header_[n] = 0;
  }
  if (!fits) {
    Unlock();
    snprintf(reason, reason_size, "Too many columns or run parameters");
    return false;
  }
  for (size_t i = 0; i < kVolumes; i++) {
    data_.Skip(i);
    writers_[i].data_open = false;
  }
  rows_lost_ = 0;
  lost_warned_ = false;
  dropped_ = 0;
  time().Format(start_time_, sizeof(start_time_));
  HoldClockCorrections(true);
  active_ = volumes;
  running_ = true;
  SetOperationCondition(1 << 8, true);
  Unlock();
  return true;
}

bool LogFiles::PushRow(const DataValue *values, size_t count) {
  Lock();  // never held while waiting for anything
  const bool ok = AddRow(values, count);
  Unlock();
  return ok;
}

bool LogFiles::AddRow(const DataValue *values, size_t count) {
  if (!running_ || count != column_count_) return false;
  char buf[RecordRing::kMaxRecord];
  CsvLine line(buf, sizeof(buf));
  char text[64];
  time().Format(text, sizeof(text));
  line.Field(text);
  for (size_t i = 0; i < count; i++) {
    const DataValue &v = values[i];
    if (v.type != columns_[i].type) return false;
    switch (v.type) {
      case DataType::kInteger:
        IntegerText(v.integer, text, sizeof(text));
        line.Field(text);
        break;
      case DataType::kNumber:
        if (snprintf(text, sizeof(text), "%.*f", columns_[i].decimals,
                     v.number) >= static_cast<int>(sizeof(text)))
          return false;
        line.Field(text);
        break;
      case DataType::kBoolean:
        line.Field(v.boolean ? "1" : "0");
        break;
      case DataType::kText:
        line.Field(v.text);
        break;
    }
  }
  const size_t n = line.End();
  if (line.truncated()) return false;
  data_.Append(buf, n, kTagRow);
  return true;
}

void LogFiles::Stop() {
  Lock();
  running_ = false;  // the writers finish the rows there are
  Unlock();
  const uint32_t start = millis();
  while (active_ && millis() - start < kStopMs) {
    watchdog().CheckinCurrent();
    vTaskDelay(pdMS_TO_TICKS(10));
  }
}

// A Volume has nothing more to do with this run.
void LogFiles::Done(Writer *w, bool dropped) {
  const uint8_t bit = static_cast<uint8_t>(1u << w->index);
  Lock();
  const bool last = active_ == bit;
  if (last) running_ = false;
  if (!last) {
    active_ = active_ & ~bit;
    if (dropped) dropped_ = dropped_ | bit;
  }
  Unlock();
  if (!last) return;
  // Still "on", so a new run can't start in the middle of this.
  HoldClockCorrections(false);
  SetOperationCondition(1 << 8, false);
  Lock();
  active_ = 0;
  if (dropped) dropped_ = dropped_ | bit;
  Unlock();
}

void LogFiles::Drop(Writer *w, FileError why) {
  Close(w, kData);
  const ErrorCode &code =
      w->index ? kUsbStickApplicationLoggingLost : kSdApplicationLoggingLost;
  log().RaiseWarning(service_->name(), code, FileErrorText(why));
  Done(w, true);
}

uint8_t LogFiles::TakeDropped() {
  Lock();
  const uint8_t d = dropped_;
  dropped_ = 0;
  Unlock();
  return d;
}

// ------------------------------------------------------------ the writers

void LogFiles::StartTasks() {
  for (Writer &w : writers_) {
    const char *name = w.index ? "logUsb" : "logSd";
    TaskHandle_t task = nullptr;
    xTaskCreate(Task, name, 2048, &w, 1, &task);
    w.task = task;
    watchdog().RegisterTask(name, kTaskDeadlineMs, task);
  }
}

void LogFiles::Task(void *arg) {
  Writer *w = static_cast<Writer *>(arg);
  for (;;) {
    watchdog().CheckinCurrent();
    const uint32_t now = millis();
    if (w->step_ms && now - w->step_ms > w->longest_gap_ms)
      w->longest_gap_ms = now - w->step_ms;
    w->step_ms = now;
    storage_service().log_files().Step(w);
    vTaskDelay(pdMS_TO_TICKS(kStepMs));
  }
}

void LogFiles::Step(Writer *w) {
  if (shutdown_ && w->quiet) return;
  const VolumeState state = w->volume->state();
  if (state == VolumeState::kGte && !w->volume->pc_access()) {
    w->seen = true;
    if (w->released) return;
    const bool finish = w->release || shutdown_;
    StepData(w);
    StepDebug(w, finish);
    Flush(w, finish);
    if (!finish) {
      MakeRoomStep(w);
      return;
    }
    for (size_t k = 0; k < kKinds; k++) Close(w, static_cast<Kind>(k));
    Lock();
    if (w->release) w->released = true;  // unless it's been taken back
    Unlock();
    if (shutdown_) w->quiet = true;
    return;
  }
  if (shutdown_) w->quiet = true;
  // Not ours to write. The files are gone with the Volume.
  Forget(w);
  if (IsDestination(w->index))
    Drop(w,
         state == VolumeState::kAbsent ? FileError::kAbsent : FileError::kIo);
  // Lines are dropped, except that a Volume still on its way in gets them.
  const bool arriving =
      state == VolumeState::kMounting ||
      (state == VolumeState::kAbsent && !w->seen && millis() < kBootHoldMs);
  if (!arriving) {
    debug_.Skip(Reader(*w, kLog));
    debug_.Skip(Reader(*w, kAppLog));
  }
}

LogFiles::RingReader LogFiles::MeasureRing(size_t reader) {
  static const char *const kNames[kRingReaders] = {
      "logSd", "appLogSd", "logUsb", "appLogUsb", "dataSd", "dataUsb"};
  constexpr size_t kDebugReaders = 2 * kVolumes;  // as Reader() numbers them
  RecordRing &ring = reader < kDebugReaders ? debug_ : data_;
  const size_t i = reader < kDebugReaders ? reader : reader - kDebugReaders;
  return {kNames[reader], ring.MostHeld(i), ring.size()};
}

void LogFiles::ResetMeasurements() {
  for (size_t i = 0; i < 2 * kVolumes; i++) debug_.ResetMostHeld(i);
  for (size_t i = 0; i < kVolumes; i++) data_.ResetMostHeld(i);
  for (Writer &w : writers_) w.longest_gap_ms = 0;
}

size_t LogFiles::Reader(const Writer &w, Kind kind) const {
  if (kind == kData) return w.index;
  return w.index * 2 + (kind == kAppLog ? 1 : 0);
}

void LogFiles::StepDebug(Writer *w, bool finish) {
  const bool on = service_->DebugLogOn(w->index);
  // log.csv last, so it's never behind application_log.csv when both stop.
  for (Kind kind : {kAppLog, kLog}) {
    OpenFile &f = w->files[kind];
    if (!on && !w->debug_was_on) {
      debug_.Skip(Reader(*w, kind));
      continue;
    }
    // Lines wait in the ring for the next try; it counts any it loses.
    if (f.failed && !finish && millis() - f.failed_ms < kRetryMs) continue;
    f.failed = false;
    if (Drain(w, kind) != FileError::kOk) {
      Close(w, kind);
      f.failed = true;
      f.failed_ms = millis();
    }
    if (!on) Close(w, kind);
  }
  w->debug_was_on = on;
}

void LogFiles::StepData(Writer *w) {
  if (!IsDestination(w->index)) {
    w->data_open = false;
    // Start() skips what's in the ring. Rows for the other Volume aren't this
    // reader's to hold, so they don't count towards its most held.
    data_.ResetMostHeld(w->index);
    return;
  }
  if (!w->data_open) {
    w->data_open = true;
    Close(w, kData);
    w->files[kData].part = 1;
    w->data_number++;
    const FileError e = Open(w, kData);
    if (e != FileError::kOk) {
      Drop(w, e);
      return;
    }
  }
  const bool stopping = !running_;  // before draining: no rows after this
  const FileError e = Drain(w, kData);
  if (const uint32_t lost = data_.TakeLost(w->index)) {
    Lock();
    rows_lost_ = rows_lost_ + lost;
    const bool first = !lost_warned_;
    lost_warned_ = true;
    Unlock();
    if (first) {
      log().RaiseWarning(service_->name(), kRowsLost, w->volume->label());
    }
  }
  if (e != FileError::kOk) {
    Drop(w, e);
  } else if (stopping && !data_.Pending(w->index)) {
    Close(w, kData);
    Done(w, false);
  }
}

FileError LogFiles::Drain(Writer *w, Kind kind) {
  RecordRing &ring = Ring(kind);
  const size_t reader = Reader(*w, kind);
  OpenFile &f = w->files[kind];
  if (kind != kData) {
    f.lost += ring.TakeLost(reader);
    if (f.lost) {
      const FileError e = WriteLost(w, kind, f.lost);
      if (e != FileError::kOk) return e;
      f.lost = 0;
    }
  }
  // Enough for a whole ring, so a flood can't keep everything else waiting.
  for (size_t i = 0; i < kMaxChunks && ring.Pending(reader); i++) {
    watchdog().CheckinCurrent();
    if (!f.open) {
      const FileError e = Open(w, kind);
      if (e != FileError::kOk) return e;
    }
    const uint64_t limit = FileLimit(w->volume->bytes_total());
    const uint64_t left = f.size < limit ? limit - f.size : 0;
    uint32_t records;
    const size_t n =
        ring.Read(reader, w->chunk,
                  left < kChunk ? static_cast<size_t>(left) : kChunk, &records);
    if (!n) {  // the next record doesn't fit: on to another file
      Close(w, kind);
      f.part++;
      continue;
    }
    const FileError e = Append(w, kind, w->chunk, n);
    if (e != FileError::kOk) {
      f.lost += records;
      return e;
    }
  }
  return FileError::kOk;
}

FileError LogFiles::WriteLost(Writer *w, Kind kind, uint32_t lost) {
  OpenFile &f = w->files[kind];
  if (!f.open) {
    const FileError e = Open(w, kind);
    if (e != FileError::kOk) return e;
  }
  char now[32], text[160], message[48];
  time().Format(now, sizeof(now));
  snprintf(message, sizeof(message), "%" PRIu32 " lines lost", lost);
  CsvLine line(text, sizeof(text));
  line.Field(now);
  line.Field(service_->name());
  line.Field(LogLevelName(LogLevel::kWarning));
  line.Field("");
  line.Field(message);
  return Append(w, kind, text, line.End());
}

FileError LogFiles::Append(Writer *w, Kind kind, const char *text,
                           size_t size) {
  OpenFile &f = w->files[kind];
  const FileError e = w->volume->Write(f.file, text, size);
  if (e != FileError::kOk) return e;
  f.size += size;
  if (!f.dirty) {
    f.dirty = true;
    f.dirty_ms = millis();
  }
  return FileError::kOk;
}

void LogFiles::Flush(Writer *w, bool now) {
  const uint32_t interval = service_->flush_ms();
  for (OpenFile &f : w->files) {
    if (!f.open || !f.dirty) continue;
    if (!now && millis() - f.dirty_ms < interval) continue;
    w->volume->Flush(f.file);
    f.dirty = false;
  }
}

void LogFiles::Close(Writer *w, Kind kind) {
  OpenFile &f = w->files[kind];
  if (f.open) w->volume->Close(f.file);
  f.open = false;
  f.dirty = false;
}

void LogFiles::Forget(Writer *w) {
  for (OpenFile &f : w->files) {
    f.open = false;
    f.dirty = false;
    f.failed = false;
    f.lost = 0;
  }
  w->delete_to = 0;
  w->deleting = 0;
  w->busy_steps = 0;
}

// --------------------------------------------------------- folders and files

uint64_t LogFiles::FileLimit(uint64_t bytes_total) {
  const uint64_t share = bytes_total / 32;
  if (share >= kMaxFile) return kMaxFile;
  return share > kMinFile ? share : kMinFile;
}

void LogFiles::Folder(size_t volume, char *buf, size_t size) const {
  const Writer &w = writers_[volume];
  const uint32_t n = w.folder;
  buf[0] = 0;
  // Not another medium's, from before this one was fitted
  if (n && w.medium == w.volume->medium_id())
    snprintf(buf, size, "%s/%04" PRIu32, kRoot, n);
}

void LogFiles::FileName(const Writer &w, Kind kind, char *buf,
                        size_t size) const {
  char base[32], part[16] = "";
  if (kind == kLog)
    snprintf(base, sizeof(base), "log");
  else if (kind == kAppLog)
    snprintf(base, sizeof(base), "application_log");
  else
    snprintf(base, sizeof(base), "data_%03" PRIu32, w.data_number);
  const uint32_t n = w.files[kind].part;
  if (n > 1) snprintf(part, sizeof(part), "_%" PRIu32, n);
  snprintf(buf, size, "%s/%04" PRIu32 "/%s%s.csv", kRoot, w.folder, base, part);
}

namespace {

struct FolderSearch {
  uint32_t above;   // ignore this and lower numbers
  uint32_t except;  // and this one
  uint32_t lowest;
  uint32_t highest;
  bool found;  // `except` is there
};

bool SearchFolder(void *context, const DirectoryEntry &e) {
  FolderSearch *s = static_cast<FolderSearch *>(context);
  const uint32_t n = FolderNumber(e);
  if (!n) return true;
  if (n == s->except) s->found = true;
  if (n > s->highest) s->highest = n;
  if (n != s->except && n > s->above && (!s->lowest || n < s->lowest))
    s->lowest = n;
  return true;
}

}  // namespace

FileError LogFiles::EnsureFolder(Writer *w) {
  Volume &v = *w->volume;
  FileError e = v.MakeDirectory(kRoot);
  if (e != FileError::kOk && e != FileError::kExists) return e;
  FolderSearch s = {0, w->folder, 0, 0, false};
  e = v.List(kRoot, SearchFolder, &s);
  if (e != FileError::kOk) return e;
  if (w->folder && s.found && w->medium == v.medium_id()) return FileError::kOk;
  uint32_t n = s.highest;
  for (int tries = 0; tries < 100; tries++) {
    char path[24];
    snprintf(path, sizeof(path), "%s/%04" PRIu32, kRoot, ++n);
    e = v.MakeDirectory(path);
    if (e == FileError::kExists) continue;  // a file with that name
    if (e != FileError::kOk) return e;
    w->folder = n;
    w->medium = v.medium_id();
    w->data_number = w->data_open ? 1 : 0;
    for (OpenFile &f : w->files) f.part = 1;
    return FileError::kOk;
  }
  return FileError::kExists;
}

void LogFiles::MakeRoom(Writer *w) {
  Volume &v = *w->volume;
  const ErrorCode &code = w->index ? kUsbStickNoRoom : kSdNoRoom;
  const uint64_t limit = FileLimit(v.bytes_total());
  uint64_t free = 0;
  if (v.FreeSpace(&free) != FileError::kOk) return;
  // First see that deleting would be enough: if not, delete nothing.
  uint32_t last = 0;
  uint64_t total = free;
  while (total < limit) {
    FolderSearch s = {last, w->folder, 0, 0, false};
    if (v.List(kRoot, SearchFolder, &s) != FileError::kOk || !s.lowest) {
      log().RaiseWarning(service_->name(), code, nullptr);
      return;
    }
    last = s.lowest;
    char path[24];
    uint64_t bytes = 0;
    snprintf(path, sizeof(path), "%s/%04" PRIu32, kRoot, last);
    if (v.TreeSize(path, &bytes) == FileError::kOk) total += bytes;
  }
  log().ClearWarning(code.code);
  if (last > w->delete_to) w->delete_to = last;  // or it's still at it
  // A folder left half gone goes too, though there may be room without it.
  if (w->deleting > w->delete_to) w->delete_to = w->deleting;
  // The rest is done between writes, so rows don't pile up meanwhile.
  while (w->delete_to && free < limit / 4) {
    if (!MakeRoomStep(w)) return;  // busy: the steps between writes go on
    if (v.FreeSpace(&free) != FileError::kOk) return;
  }
}

bool LogFiles::MakeRoomStep(Writer *w) {
  if (!w->delete_to) return true;
  Volume &v = *w->volume;
  uint64_t free = 0;
  FolderSearch s = {0, w->folder, 0, 0, false};
  FileError e = v.FreeSpace(&free);
  if (e == FileError::kOk && free >= FileLimit(v.bytes_total()) &&
      !w->deleting) {
    w->delete_to = 0;  // enough room now
    w->busy_steps = 0;
    return true;
  }
  if (e == FileError::kOk) e = v.List(kRoot, SearchFolder, &s);
  if (e == FileError::kBusy && ++w->busy_steps < kMaxBusySteps) return false;
  w->busy_steps = 0;
  if (e != FileError::kOk) {
    service_->VolumeLog("%s: making room stopped: %s", v.label(),
                        FileErrorText(e));
    StopMakingRoom(w, e);
    return true;
  }
  if (!s.lowest || s.lowest > w->delete_to) {
    w->delete_to = 0;  // nothing left to delete
    w->deleting = 0;   // whatever was half gone, is
    return true;
  }
  char path[24];
  snprintf(path, sizeof(path), "%s/%04" PRIu32, kRoot, s.lowest);
  e = v.RemoveTree(path, kRemoveMs);
  w->deleting = e == FileError::kBusy ? s.lowest : 0;
  if (w->deleting) return true;
  service_->VolumeLog("%s: %s deleted to make room: %s", v.label(), path,
                      FileErrorText(e));
  if (e != FileError::kOk) StopMakingRoom(w, e);
  return true;
}

// Give up: the next file tries again.
void LogFiles::StopMakingRoom(Writer *w, FileError why) {
  w->delete_to = 0;
  log().RaiseWarning(service_->name(), w->index ? kUsbStickNoRoom : kSdNoRoom,
                     FileErrorText(why));
}

FileError LogFiles::Open(Writer *w, Kind kind) {
  Volume &v = *w->volume;
  OpenFile &f = w->files[kind];
  FileError e = EnsureFolder(w);
  if (e != FileError::kOk) return e;
  const uint64_t limit = FileLimit(v.bytes_total());
  bool made_room = false;
  for (int tries = 0; tries < 1000; tries++) {
    char path[48];
    FileName(*w, kind, path, sizeof(path));
    // A data file is only ever new. The Debug log goes on where it was.
    File existing;
    e = v.Open(path, FileMode::kRead, &existing);
    uint64_t size = 0;
    const bool exists = e == FileError::kOk;
    if (exists) {
      e = v.Size(existing, &size);
      v.Close(existing);
    }
    if (e != FileError::kOk && e != FileError::kNotFound) return e;
    if (exists && kind == kData) {
      if (f.part > 1)
        f.part++;
      else
        w->data_number++;
      continue;
    }
    if (exists && size >= limit) {
      f.part++;
      continue;
    }
    if (!exists && !made_room) {
      made_room = true;
      MakeRoom(w);
    }
    e = v.Open(path, FileMode::kAppend, &f.file);
    if (e != FileError::kOk) return e;
    f.open = true;
    f.dirty = false;
    f.size = size;
    if (size) return FileError::kOk;
    e = WriteHeader(w, kind);
    if (e != FileError::kOk) {
      Close(w, kind);
      return e;
    }
    // The header and the file's name are on the Volume at once.
    f.dirty = false;
    return v.Flush(f.file);
  }
  return FileError::kExists;
}

// In one write, so a file has a whole header or none.
FileError LogFiles::WriteHeader(Writer *w, Kind kind) {
  char *text = w->chunk;
  size_t n = 0;
  auto add = [&](const char *key, const char *value) {
    n += HeaderLine(text + n, kChunk - n, key, value);
  };
  auto append = [&](const char *more) {
    const size_t length = strlen(more);
    if (n + length > kChunk) return;
    memcpy(text + n, more, length);
    n += length;
  };
  char value[32], uid[32];
  add("GTE Core version", VERSION_STRING);
  add("Instrument", InstrumentName());
  add("Instrument version", InstrumentVersion());
  UniqueIdString(uid, sizeof(uid));
  add("Serial number", uid);
  // The LCD Board's revision is part of its name, and its serial is the UID.
  add("LCD Board", GTE_LCD_BOARD);
  add("LCD Board serial", uid);
  auto board = [&](const char *name, const char *what, const BoardIdentity &b) {
    char key[32];
    add(name, what);
    snprintf(key, sizeof(key), "%s revision", name);
    snprintf(value, sizeof(value), "%u", b.revision);
    add(key, b.fitted ? value : kNotFitted);
    snprintf(key, sizeof(key), "%s serial", name);
    snprintf(value, sizeof(value), "%" PRIu32, b.serial);
    add(key, b.fitted ? value : kNotFitted);
  };
  board("IO Board", boards().io_board_name(), boards().io_board());
  board("Instrument Board", boards().instrument_board_name(),
        boards().instrument_board());
  if (kind == kData) {
    add("Start time", start_time_);
    append(run_header_);
    append(column_row_);
  } else {
    time().Format(value, sizeof(value));
    add("Start time", value);
    append("Timestamp,Service,Severity,Error Code,Message\r\n");
  }
  return Append(w, kind, text, n);
}

// ---------------------------------------------------------------- handovers

void LogFiles::Unrelease(size_t volume) {
  Lock();
  writers_[volume].release = false;
  writers_[volume].released = false;
  Unlock();
}

void LogFiles::Shutdown() {
  if (xTaskGetSchedulerState() != taskSCHEDULER_RUNNING) return;
  // The restart waits for the writers, so they run at its priority: something
  // else keeping the CPU from theirs would hold it up until the watchdog reset.
  const UBaseType_t priority = uxTaskPriorityGet(nullptr);
  for (const Writer &w : writers_) {
    const TaskHandle_t task = static_cast<TaskHandle_t>(w.task);
    if (task && uxTaskPriorityGet(task) < priority)
      vTaskPrioritySet(task, priority);
  }
  Stop();
  shutdown_ = true;
  const uint32_t start = millis();
  for (const Writer &w : writers_) {
    while (!w.quiet && millis() - start < 3000) {
      watchdog().CheckinCurrent();
      vTaskDelay(pdMS_TO_TICKS(10));
    }
  }
}

}  // namespace gte
