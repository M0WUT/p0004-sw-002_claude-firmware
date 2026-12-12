// The STORAGE Service (issues #47, #48): the two Volumes (SD card and USB
// stick), PC Access, Format, and the two mass-storage drives the Connected PC
// sees.
//
// All firmware file access goes through volume(): nothing else calls FatFs.
// Drive 0 is always the SD card and drive 1 the USB stick; a drive has no
// medium unless its Volume is the PC's. Transfers run in a task of their own,
// so a slow card doesn't hold up the USB_DEVICE task (and SCPI with it).
//
// Application Logging (issue #30) is started, fed and stopped here by the
// Application Service; the Debug log runs by itself. See log_files.h.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/base_service.h"
#include "gte/error_code.h"
#include "gte/log_files.h"
#include "gte/sd_card.h"
#include "gte/volume.h"

namespace gte {

GTE_ERROR_CODE(kSdUnusable, 801, kWarning, "SD card unusable");
GTE_ERROR_CODE(kUsbStickUnusable, 802, kWarning, "USB stick unusable");
GTE_ERROR_CODE(kSdIoError, 803, kWarning, "SD card read or write error");
GTE_ERROR_CODE(kUsbStickIoError, 804, kWarning,
               "USB stick read or write error");
GTE_ERROR_CODE(kSdFormatFailed, 805, kWarning, "SD card Format failed");
GTE_ERROR_CODE(kUsbStickFormatFailed, 806, kWarning, "USB stick Format failed");
GTE_ERROR_CODE(kNoApplicationLoggingVolume, 820, kWarning,
               "Application Logging refused: no Volume is enabled for it");
GTE_ERROR_CODE(kSdApplicationLoggingLost, 821, kWarning,
               "SD card lost during Application Logging");
GTE_ERROR_CODE(kUsbStickApplicationLoggingLost, 822, kWarning,
               "USB stick lost during Application Logging");
GTE_ERROR_CODE(kRowsLost, 823, kWarning, "Application Logging rows lost");
GTE_ERROR_CODE(kSdNoRoom, 824, kWarning, "SD card has too little room to log");
GTE_ERROR_CODE(kUsbStickNoRoom, 825, kWarning,
               "USB stick has too little room to log");
static_assert(CodeBelongsTo(kSdUnusable.code, ServiceId::kStorage),
              "STORAGE codes are 801-899");

constexpr size_t kVolumeCount = 2;  // 0 = SD card, 1 = USB stick

class StorageService : public BaseService {
 public:
  StorageService();
  const char *DisplayName() const override { return "Storage"; }
  void RegisterScpiCommands(ScpiRegistry *registry) override;

  Volume &volume(size_t i) { return volumes_[i]; }
  SdCard &sd_card() { return sd_; }
  // The Status Value pcConnected and the LCD's PC icon (issue #71). This
  // board's device port has no VBUS sensing (#20): an unplugged PC looks like a
  // suspended one.
  static bool PcConnected();

  // ---- Application Logging, for the Application Service (any task).
  // Records rows to every Volume enabled for it, until stopped. Refused, with
  // why, if a Volume enabled for it can't be used, or none is (also a Warning):
  // the Application must then refuse what it was asked to do, with -221 if that
  // came over SCPI.
  bool StartApplicationLogging(const DataColumn *columns, size_t column_count,
                               const RunParameter *parameters,
                               size_t parameter_count, char *reason,
                               size_t reason_size);
  // Never blocks. False if it's off or the row doesn't match the columns.
  bool PushRow(const DataValue *values, size_t count) {
    return logs_.PushRow(values, count);
  }
  // Returns once every row is written (10 s at most). Nothing if it's off. Not
  // with a Service's lock held.
  void StopApplicationLogging() { logs_.Stop(); }
  bool application_logging() const { return logs_.on(); }

  // Erases a Volume; false, with why, if it can't now.
  bool StartFormat(size_t volume, char *reason, size_t reason_size);

  // For LogFiles.
  LogFiles &log_files() { return logs_; }
  bool DebugLogOn(size_t volume) const { return config_.debug_log[volume]; }
  uint32_t flush_ms() const {
    return static_cast<uint32_t>(config_.flush_s) * 1000;
  }

  // Before a restart: close every file, so nothing is lost.
  void Shutdown();

  // For Volume: log at this Service's Log level.
  void VolumeLog(const char *fmt, ...) __attribute__((format(printf, 2, 3)));

 protected:
  void Initialise() override;
  void Tick() override;
  void DeclareConfig(ConfigList *list) override;
  bool ValidateConfigField(const char *id, const ConfigValue &v, char *reason,
                           size_t reason_size) override;
  void OnConfigChanged(const char *id) override;
  void GetStatus(StatusList *list) override;
  size_t GetActions(ServiceAction *out, size_t max) override;
  bool DoAction(const char *id) override;
  ConfigBlock GetConfigBlock() override { return {&config_, sizeof(config_)}; }

 private:
  struct Config {
    // Off at every start, whatever was saved.
    bool pc_access[kVolumeCount] = {false, false};
    bool debug_log[kVolumeCount] = {true, true};
    bool application_logging[kVolumeCount] = {false, false};
    int32_t flush_s = 5;
  };
  void ApplyPcAccess();
  Config config_;
  LogFiles logs_;
  uint32_t handover_ms_[kVolumeCount] = {};  // when PC Access was asked for
  bool handover_[kVolumeCount] = {};
  SdCard sd_;
  Volume volumes_[kVolumeCount];
};

StorageService &storage_service();

}  // namespace gte
