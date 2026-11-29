// The STORAGE Service (issue #47): the two Volumes (SD card and USB stick),
// PC Access, Format, and the two mass-storage drives the Connected PC sees.
//
// All firmware file access goes through volume(): nothing else calls FatFs.
// Drive 0 is always the SD card and drive 1 the USB stick; a drive has no
// medium unless its Volume is the PC's. Transfers run in a task of their own,
// so a slow card doesn't hold up the USB_DEVICE task (and SCPI with it).
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/base_service.h"
#include "gte/error_code.h"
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
  bool any_pc_access() const {
    return volumes_[0].pc_access() || volumes_[1].pc_access();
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
  // Off at every start, whatever was saved.
  struct Config {
    bool pc_access[kVolumeCount] = {false, false};
  };
  void ApplyPcAccess();
  Config config_;
  SdCard sd_;
  Volume volumes_[kVolumeCount];
};

StorageService &storage_service();

}  // namespace gte
