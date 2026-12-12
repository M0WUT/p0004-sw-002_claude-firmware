#include "gte/storage_service.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>
#include <queue.h>

#include <cstdarg>
#include <cstdio>
#include <cstring>

#include "gte/gte.h"
#include "gte/scpi.h"
#include "gte/usb_host_service.h"
#include "gte/watchdog.h"
#include "tusb.h"  // NOLINT(build/include_subdir): TinyUSB names it so

namespace gte {

static StorageService g_storage_service;
StorageService &storage_service() { return g_storage_service; }

namespace {

// "SD" and "USB" in SCPI; the id prefixes of Config Parameters, Status Values
// and actions.
constexpr const char *kScpiName[kVolumeCount] = {"SD", "USB"};
constexpr const char *kPcAccessId[kVolumeCount] = {"sdPcAccess", "usbPcAccess"};
constexpr const char *kFormatId[kVolumeCount] = {"sdFormat", "usbFormat"};

constexpr const char *kDebugLogId[kVolumeCount] = {"debugLogToSd",
                                                   "debugLogToUsb"};
constexpr const char *kAppLoggingId[kVolumeCount] = {"applicationLoggingToSd",
                                                     "applicationLoggingToUsb"};
constexpr uint32_t kHandoverMs = 2000;

// ------------------------------------------------- the Connected PC's drives

struct Transfer {
  bool write;
  uint8_t drive;
  uint32_t block;
  uint32_t count;
  void *data;  // TinyUSB's buffer (reads)
};

alignas(32) uint8_t g_buffer[CFG_TUD_MSC_EP_BUFSIZE];
QueueHandle_t g_transfers = nullptr;
constexpr UBaseType_t kMscPriority = 1;
constexpr uint32_t kMscDeadlineMs = 30000;  // a Volume may be busy
volatile bool g_busy = false;  // the MSC task has a transfer and g_buffer

// TinyUSB handles one command at a time, so one buffer and one task are enough.
// g_buffer is ours alone: after a bus reset TinyUSB's own buffer is refilled
// while a transfer is still running.
void MscTask(void *) {
  Transfer t;
  for (;;) {
    watchdog().CheckinCurrent();
    if (xQueueReceive(g_transfers, &t, pdMS_TO_TICKS(500)) != pdTRUE) continue;
    Volume &v = storage_service().volume(static_cast<size_t>(t.drive));
    const uint32_t bytes = t.count * BlockDevice::kBlockSize;
    bool ok;
    if (t.write) {
      ok = v.PcWrite(t.block, t.count, g_buffer);
    } else {
      ok = v.PcRead(t.block, t.count, g_buffer);
      if (ok) memcpy(t.data, g_buffer, bytes);
    }
    // Both at once as the USB_DEVICE task sees it. Not busy before done, and a
    // new command after a bus reset would be completed by this one; done
    // before not busy, and the next part of this command would find it busy.
    vTaskPrioritySet(nullptr, configMAX_PRIORITIES - 1);
    tud_msc_async_io_done(ok ? static_cast<int32_t>(bytes) : TUD_MSC_RET_ERROR,
                          false);
    g_busy = false;
    vTaskPrioritySet(nullptr, kMscPriority);
  }
}

bool NoMedium(uint8_t drive) {
  tud_msc_set_sense(drive, SCSI_SENSE_NOT_READY, 0x3A, 0x00);
  return false;
}

int32_t StartTransfer(bool write, uint8_t drive, uint32_t block,
                      uint32_t offset, void *data, uint32_t size) {
  if (drive >= kVolumeCount || offset || !size ||
      size % BlockDevice::kBlockSize)
    return TUD_MSC_RET_ERROR;
  Volume &v = storage_service().volume(static_cast<size_t>(drive));
  const uint32_t count = size / BlockDevice::kBlockSize;
  // Until the PC has been told it's a new medium (by TEST UNIT READY), it may
  // still be writing to the last one.
  if (!v.PcReady() || v.pc_medium_changed() || block >= v.PcBlocks() ||
      count > v.PcBlocks() - block)
    return TUD_MSC_RET_ERROR;
  if (g_busy) return TUD_MSC_RET_BUSY;  // left over from before a bus reset
  g_busy = true;
  if (write) memcpy(g_buffer, data, size);
  const Transfer t = {write, drive, block, count, data};
  xQueueSend(g_transfers, &t, 0);
  return TUD_MSC_RET_ASYNC;
}

}  // namespace

// --------------------------------------------------------------- Service

StorageService::StorageService()
    : BaseService(ServiceId::kStorage, TaskSettings{100, 1024, 2}),
      volumes_{
          Volume("SD card", &sd_, {kSdUnusable, kSdIoError, kSdFormatFailed}),
          Volume(
              "USB stick", &usb_host(),
              {kUsbStickUnusable, kUsbStickIoError, kUsbStickFormatFailed})} {}

void StorageService::Initialise() {
  // PC Access is off at every start
  for (bool &on : config_.pc_access) on = false;
  sd_.Begin();
  for (size_t i = 0; i < kVolumeCount; i++)
    volumes_[i].Begin(static_cast<uint8_t>(i), this);
  g_transfers = xQueueCreate(1, sizeof(Transfer));
  // Nothing runs until the scheduler starts.
  TaskHandle_t msc = nullptr;
  xTaskCreate(MscTask, "msc", 1024, nullptr, kMscPriority, &msc);
  watchdog().RegisterTask("msc", kMscDeadlineMs, msc);
  for (Volume &v : volumes_) v.StartTask();
  logs_.StartTasks();
}

void StorageService::Tick() {
  const uint8_t dropped = logs_.TakeDropped();
  for (size_t i = 0; i < kVolumeCount; i++)
    if ((dropped & (1u << i)) && application())
      application()->ApplicationLoggingVolumeLost(volumes_[i].label(),
                                                  logs_.on());
  Lock();
  ApplyPcAccess();  // also after a reset to defaults
  Unlock();
}

void StorageService::ApplyPcAccess() {
  for (size_t i = 0; i < kVolumeCount; i++) {
    Volume &v = volumes_[i];
    const bool on = config_.pc_access[i];
    if (on && !v.pc_access() && v.state() == VolumeState::kGte) {
      // Let the Debug log finish first.
      if (!handover_[i]) {
        handover_[i] = true;
        handover_ms_[i] = millis();
        logs_.Release(i);
      }
      if (!logs_.Released(i) && millis() - handover_ms_[i] < kHandoverMs)
        continue;
    }
    v.SetPcAccess(on);
    if (!on && handover_[i]) {
      handover_[i] = false;
      logs_.Unrelease(i);
    }
  }
}

void StorageService::Shutdown() {
  logs_.Shutdown();
  for (Volume &v : volumes_) v.Shutdown();
}

void StorageService::VolumeLog(const char *fmt, ...) {
  char buf[160];
  va_list a;
  va_start(a, fmt);
  vsnprintf(buf, sizeof(buf), fmt, a);
  va_end(a);
  LogInfo(buf);
}

void StorageService::DeclareConfig(ConfigList *list) {
  list->Boolean(kPcAccessId[0], "SD card PC Access", &config_.pc_access[0]);
  list->Boolean(kPcAccessId[1], "USB stick PC Access", &config_.pc_access[1]);
  list->Boolean(kDebugLogId[0], "Debug log to SD card", &config_.debug_log[0]);
  list->Boolean(kDebugLogId[1], "Debug log to USB stick",
                &config_.debug_log[1]);
  list->Boolean(kAppLoggingId[0], "Application Logging to SD card",
                &config_.application_logging[0]);
  list->Boolean(kAppLoggingId[1], "Application Logging to USB stick",
                &config_.application_logging[1]);
  list->Integer("logFlushInterval", "Log flush interval", &config_.flush_s, 1,
                60, 1, "s");
}

bool StorageService::StartApplicationLogging(const DataColumn *columns,
                                             size_t column_count,
                                             const RunParameter *parameters,
                                             size_t parameter_count,
                                             char *reason, size_t reason_size) {
  Lock();
  uint8_t enabled = 0;
  bool ok = true;
  for (size_t i = 0; i < kVolumeCount && ok; i++) {
    if (!config_.application_logging[i]) continue;
    enabled |= 1u << i;
    const Volume &v = volumes_[i];
    const bool pc = config_.pc_access[i] || v.pc_access();
    const char *why = nullptr;
    if (pc || v.state() == VolumeState::kReleasing)
      why = "has PC Access on";
    else if (v.state() == VolumeState::kAbsent)
      why = "is missing";
    else if (v.format_result() == FormatResult::kRunning)
      why = "is being formatted";
    else if (v.state() != VolumeState::kGte)
      why = "can't be used";
    if (!why) continue;
    ok = false;
    snprintf(reason, reason_size, "The %s %s", v.label(), why);
  }
  if (ok && !enabled) {
    ok = false;
    snprintf(reason, reason_size, "No Volume is enabled for it");
    Warn(kNoApplicationLoggingVolume);
  }
  if (ok && logs_.on()) {
    ok = false;
    snprintf(reason, reason_size, "Application Logging is already on");
  }
  if (ok) {
    for (const ErrorCode *code :
         {&kNoApplicationLoggingVolume, &kSdApplicationLoggingLost,
          &kUsbStickApplicationLoggingLost, &kRowsLost})
      ClearWarning(*code);
    ok = logs_.Start(enabled, columns, column_count, parameters,
                     parameter_count, reason, reason_size);
  }
  Unlock();
  if (!ok) {
    LogInfof("Application Logging refused: %s", reason);
    return false;
  }
  LogInfo("Application Logging started");
  return true;
}

bool StorageService::StartFormat(size_t i, char *reason, size_t reason_size) {
  Lock();
  Volume &v = volumes_[i];
  bool ok = false, no_slot = false;
  if (logs_.IsDestination(i))
    snprintf(reason, reason_size, "Application Logging to the %s is on",
             v.label());
  else if (v.StartFormat(&no_slot))
    ok = true;
  else if (no_slot)
    snprintf(reason, reason_size, "Too many pending operations");
  else if (v.format_result() == FormatResult::kRunning)
    snprintf(reason, reason_size, "Already being formatted");
  else
    snprintf(reason, reason_size, "The %s can't be formatted: %s", v.label(),
             v.pc_access() ? "PC Access is on" : VolumeStateText(v.state()));
  Unlock();
  return ok;
}

bool StorageService::ValidateConfigField(const char *id, const ConfigValue &v,
                                         char *reason, size_t reason_size) {
  for (size_t i = 0; i < kVolumeCount; i++) {
    if (strcmp(id, kPcAccessId[i]) || !v.boolean) continue;
    if (logs_.IsDestination(i)) {
      snprintf(reason, reason_size, "Application Logging to the %s is on",
               volumes_[i].label());
      return false;
    }
    if (volumes_[i].format_result() == FormatResult::kRunning) {
      snprintf(reason, reason_size, "The %s is being formatted",
               volumes_[i].label());
      return false;
    }
  }
  return true;
}

void StorageService::OnConfigChanged(const char *id) {
  (void)id;
  ApplyPcAccess();
}

bool StorageService::PcConnected() { return tud_mounted() && !tud_suspended(); }

void StorageService::GetStatus(StatusList *list) {
  list->Boolean("pcConnected", "PC connected", PcConnected());
  list->Boolean("usbStickConnected", "USB stick connected",
                usb_host().stick_connected());
  static const char *const ids[kVolumeCount][4] = {
      {"sdState", "sdPcAccessActive", "sdBytesUsed", "sdBytesTotal"},
      {"usbState", "usbPcAccessActive", "usbBytesUsed", "usbBytesTotal"}};
  static const char *const labels[kVolumeCount][4] = {
      {"SD card", "SD card PC Access active", "SD card used", "SD card size"},
      {"USB stick", "USB stick PC Access active", "USB stick used",
       "USB stick size"}};
  for (size_t i = 0; i < kVolumeCount; i++) {
    const Volume &v = volumes_[i];
    char state[48];
    const VolumeState s = v.state();
    snprintf(state, sizeof(state), "%s%s%s", VolumeStateText(s),
             s == VolumeState::kUnusable ? ": " : "",
             s == VolumeState::kUnusable ? v.reason() : "");
    list->Text(ids[i][0], labels[i][0], state);
    list->Boolean(ids[i][1], labels[i][1], config_.pc_access[i]);
    list->Integer(ids[i][2], labels[i][2], static_cast<int64_t>(v.bytes_used()),
                  "B", DisplayHint::kBytes);
    list->Integer(ids[i][3], labels[i][3],
                  static_cast<int64_t>(v.bytes_total()), "B",
                  DisplayHint::kBytes);
  }
  list->Boolean("applicationLogging", "Application Logging",
                application_logging());
  list->Integer("rowsLost", "Rows lost", logs_.rows_lost());
  char folder[24];
  logs_.Folder(0, folder, sizeof(folder));
  list->Text("sdLogFolder", "SD card log folder", folder);
  logs_.Folder(1, folder, sizeof(folder));
  list->Text("usbLogFolder", "USB stick log folder", folder);
}

size_t StorageService::GetActions(ServiceAction *out, size_t max) {
  static const char *const labels[kVolumeCount] = {"Format SD card",
                                                   "Format USB stick"};
  size_t n = 0;
  for (size_t i = 0; i < kVolumeCount && n < max; i++)
    if (volumes_[i].CanFormat() && !logs_.IsDestination(i))
      out[n++] = {kFormatId[i], labels[i], "Format",
                  "Every file on it will be erased."};
  return n;
}

bool StorageService::DoAction(const char *id) {
  char reason[64];
  for (size_t i = 0; i < kVolumeCount; i++)
    if (!strcmp(id, kFormatId[i]))
      return StartFormat(i, reason, sizeof(reason));
  return false;
}

// ------------------------------------------------------------------- SCPI

namespace {

// The Volume named by parameter 0, or nullptr (error added).
Volume *VolumeParam(ScpiCall *c) {
  const char *name = c->param(0);
  for (size_t i = 0; i < kVolumeCount && !c->quoted(0); i++)
    if (!strcasecmp(name, kScpiName[i])) return &storage_service().volume(i);
  c->Error(scpi_errors::kIllegalParameterValue, "SD or USB");
  return nullptr;
}

void FormatStart(ScpiCall *c) {
  if (!c->ExpectParams(2)) return;
  Volume *v = VolumeParam(c);
  const char *confirm;
  if (!v || !c->StringParam(1, &confirm)) return;
  if (strcmp(confirm, "ERASE")) {
    c->Error(scpi_errors::kIllegalParameterValue, "Confirm with \"ERASE\"");
    return;
  }
  char info[64];
  if (!storage_service().StartFormat(v - &storage_service().volume(size_t{0}),
                                     info, sizeof(info)))
    c->Error(scpi_errors::kSettingsConflict, info);
}

void FormatQuery(ScpiCall *c) {
  if (!c->ExpectParams(1)) return;
  Volume *v = VolumeParam(c);
  if (!v) return;
  static const char *const names[] = {"IDLE", "RUNNING", "OK", "FAILED"};
  c->out()->print(names[static_cast<size_t>(v->format_result())]);
  c->out()->print(",");
  c->out()->print(v->format_percent());
}

void DiagDetect(ScpiCall *c) {
  int32_t on;
  if (c->ExpectParams(1) && c->IntegerParam(0, 0, 1, &on))
    storage_service().sd_card().SetSlotEmpty(on == 0);
}

}  // namespace

void StorageService::RegisterScpiCommands(ScpiRegistry *r) {
  /** @scpi
   * command: SYSTem:GTE:STORage:FORMat
   * form: set
   * syntax: SYSTem:GTE:STORage:FORMat SD|USB,"ERASE"
   * brief: Format a Volume, erasing every file on it.
   * details: Starts the Format and returns; follow it with the query, or wait with *OPC?: the Format is a Pending Operation, and ABORt and *RST leave it running. FAT32 up to 32 GB, exFAT above. Refused (-221) while the Volume is absent, has PC Access on, is already being formatted or is being written by Application Logging.
   * param: volume | SD or USB | The SD card or the USB stick
   * param: confirmation | string | Must be "ERASE"
   * errors: -104, -221, -224
   * group: Storage
   * example: SYST:GTE:STOR:FORM SD,"ERASE" | Formats the SD card.
   */
  r->Register("SYSTem:GTE:STORage:FORMat", FormatStart);

  /** @scpi
   * command: SYSTem:GTE:STORage:FORMat
   * form: query
   * syntax: SYSTem:GTE:STORage:FORMat? SD|USB
   * brief: The progress of the last Format of a Volume since the start.
   * param: volume | SD or USB | The SD card or the USB stick
   * response: IDLE, RUNNING, OK or FAILED, then the percentage done
   * errors: -224
   * group: Storage
   * example: SYST:GTE:STOR:FORM? SD | RUNNING,42 | The SD card is being formatted and is 42 % done.
   */
  r->Register("SYSTem:GTE:STORage:FORMat?", FormatQuery);

  /** @scpi
   * command: DIAGnostic:STORage:DETect
   * form: set
   * syntax: DIAGnostic:STORage:DETect <0|1>
   * brief: Treat the SD card slot as empty (0), or go by its card-detect switch (1).
   * details: Lasts until the next restart.
   * param: state | integer 0-1 | 0 for an empty slot
   * errors: -203, -222
   * group: Engineering
   * example: DIAG:STOR:DET 0 | The SD card is treated as removed.
   */
  r->Register("DIAGnostic:STORage:DETect", DiagDetect, nullptr, kScpiProtected);
}

}  // namespace gte

// ----------------------------------------- TinyUSB callbacks (USB_DEVICE task)

namespace {

gte::Volume *DriveVolume(uint8_t drive) {
  return drive < gte::kVolumeCount
             ? &gte::storage_service().volume(static_cast<size_t>(drive))
             : nullptr;
}

}  // namespace

extern "C" {

uint8_t tud_msc_get_maxlun_cb(void) { return gte::kVolumeCount; }

uint32_t tud_msc_inquiry2_cb(uint8_t lun, scsi_inquiry_resp_t *response,
                             uint32_t size) {
  (void)size;
  memcpy(response->vendor_id, "GTE     ", 8);
  memcpy(response->product_id,
         lun == 0 ? "SD card         " : "USB stick       ", 16);
  memcpy(response->product_rev, "1.0 ", 4);
  return sizeof(scsi_inquiry_resp_t);
}

bool tud_msc_test_unit_ready_cb(uint8_t lun) {
  gte::Volume *v = DriveVolume(lun);
  if (!v || !v->PcReady()) return gte::NoMedium(lun);
  if (v->PcTakeMediumChanged()) {
    // Not ready to ready change: the medium may have changed
    tud_msc_set_sense(lun, SCSI_SENSE_UNIT_ATTENTION, 0x28, 0x00);
    return false;
  }
  return true;
}

void tud_msc_capacity_cb(uint8_t lun, uint32_t *blocks, uint16_t *block_size) {
  gte::Volume *v = DriveVolume(lun);
  *blocks = v ? v->PcBlocks() : 0;
  *block_size = gte::BlockDevice::kBlockSize;
}

bool tud_msc_start_stop_cb(uint8_t lun, uint8_t power_condition, bool start,
                           bool load_eject) {
  (void)power_condition;
  gte::Volume *v = DriveVolume(lun);
  if (v && load_eject && !start) v->PcEject();
  return true;
}

int32_t tud_msc_read10_cb(uint8_t lun, uint32_t lba, uint32_t offset,
                          void *buffer, uint32_t size) {
  return gte::StartTransfer(false, lun, lba, offset, buffer, size);
}

int32_t tud_msc_write10_cb(uint8_t lun, uint32_t lba, uint32_t offset,
                           uint8_t *buffer, uint32_t size) {
  return gte::StartTransfer(true, lun, lba, offset, buffer, size);
}

int32_t tud_msc_scsi_cb(uint8_t lun, uint8_t const command[16], void *buffer,
                        uint16_t size) {
  (void)buffer;
  (void)size;
  constexpr uint8_t kSynchronizeCache = 0x35;
  if (command[0] == kSynchronizeCache) return 0;  // writes aren't cached
  tud_msc_set_sense(lun, SCSI_SENSE_ILLEGAL_REQUEST, 0x20, 0x00);
  return -1;
}

}  // extern "C"
