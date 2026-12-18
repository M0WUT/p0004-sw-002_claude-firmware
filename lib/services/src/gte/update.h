// Updates (issue #94; the map is #92): installing an image from a file on a
// USB stick or the SD card, the Trial, and Rollback. #96's download will put
// its image in the same place, the spare flash bank, and install it the same
// way.
//
// Offering: whenever a Volume is mounted or goes, the .bin files in its root
// folder (the first 32) are read for their image details (image_info.h). One
// that names this LCD Board and this Instrument, and isn't the version rolled
// back last, may be offered; the newest is. A version higher than the running
// one pops up on the LCD; an older or the same one is only offered on CORE's
// page and over SCPI.
//
// Installing (Install()): refused while Application Logging is on, a Pending
// Operation is running, the Volume is the PC's (PC Access), or a Trial is
// running; refused for a file that isn't a GTE image, is for another LCD Board
// or Instrument, or doesn't fit a bank. A version that isn't higher needs a
// second confirmation, as a Factory Reset may be needed. Then the CORE task
// copies the file into the spare bank (the Instrument stays usable) and checks
// its CRC-32 and image details again. If Application Logging or a Pending
// Operation started meanwhile, the restart is held, and GTE asks again when it
// ends (and holds it again if one starts before the answer). Otherwise GTE
// writes the Update record, swaps banks and restarts.
//
// The Trial: the new firmware's first 60 s from when every Service has
// started. Nothing is written to the config area meanwhile (ConfigStorage::
// HoldWrites); the config is saved when it passes. A Fatal Error (after 10 s
// on its screen), a watchdog reset, a hang before the usual watchdog starts
// (the IWDG runs at 32 s from the start of the boot) or a third restart rolls
// back: the banks are swapped back, and the old firmware raises a Warning
// naming the version and why, and stops offering that version. A power cut
// counts as a restart, unless it came before the swap: then the Update never
// started. Flashing over the STLINK is not an Update: an image with no CRC
// stamped (an ELF) or another version clears the record.
//
// The Update record, 64 bytes at EEPROM 0x6040:
//   "UR", state (0 none, 1 Trial), starts, the Trial's SWAP_BANK value, why it
//   rolled back (0 none, 1 Fatal Error, 2 watchdog, 3 restarts), that Fatal
//   Error's code (16-bit LE), the version on trial (28, NUL-padded), the
//   version last rolled back (27), CRC8.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/base_service.h"
#include "gte/image_info.h"

namespace gte {

class Update {
 public:
  static constexpr uint32_t kTrialMs = 60000;
  static constexpr uint32_t kMaxStarts = 3;  // the 3rd restart rolls back
  static constexpr uint32_t kFatalRollbackMs = 10000;
  static constexpr size_t kPathSize = 80;  // "USB:/name.bin"
  // CORE's actions, on its LCD page and in the pop-up.
  static constexpr const char *kActionInstall = "installUpdate";
  static constexpr const char *kActionInstallNow = "installUpdateNow";
  static constexpr const char *kActionInstallConfirmed =
      "installUpdateConfirmed";

  enum class State : uint8_t {
    kIdle,
    kCopying,
    kHeld,   // copied and checked; waiting for Application Logging or a
             // Pending Operation to end
    kReady,  // held, and now free: asking again
    kRestarting,
    kTrial,
  };

  // Boot code, before any Service loads its config: the Trial and Rollback.
  // May not return (a Rollback restarts).
  void Boot();
  // The CORE task, every second: the offer, the copy, the Trial.
  void Tick();

  // Start an Update from `path` ("USB:/name.bin"), or from the file offered if
  // it's null or "". `confirmed`: the second confirmation, for a version that
  // isn't higher. False, with why, if it's refused. With the image already
  // copied (held, then free), null installs it.
  bool Install(const char *path, bool confirmed, char *why, size_t why_size);

  // For CORE's Status Values and SCPI.
  void StateText(char *buf, size_t size);
  // The file offered: "" if none.
  void Offered(char *path, size_t path_size, char *version, size_t version_size,
               bool *needs_confirmation);
  const char *rolled_back() const { return rolled_back_; }
  bool in_trial() const { return state_ == State::kTrial; }

  // CORE's LCD page: its action, if there's anything to install.
  size_t Actions(ServiceAction *out, size_t max);
  bool RunAction(const char *id);
  // The LCD pop-up: changes whenever there's something new to ask; the action
  // to confirm with a hold, on CORE. False if there's nothing to ask now.
  uint32_t prompt_seq() const { return prompt_seq_; }
  bool Prompt(ServiceAction *out);
  static bool IsUpdateAction(const char *id);

 private:
  struct Offer {
    char path[kPathSize] = "";
    char version[sizeof(ImageInfo::version)] = "";
    uint32_t size = 0;
    int volume = -1;
  };
  struct Record;
  bool ReadRecord(Record *r);
  void WriteRecord(Record *r);
  [[noreturn]] void RollBack(Record *r, uint8_t why, uint16_t code);
  static void FatalRollback(uint16_t code);
  void Scan();
  bool ReadDetails(int volume, const char *name, ImageInfo *info,
                   uint32_t *size);
  bool Suits(const ImageInfo &info, uint32_t size, char *why,
             size_t why_size) const;
  bool ParsePath(const char *path, int *volume, const char **name) const;
  const char *Busy() const;  // why the restart must wait, or nullptr
  void Copy();
  void InstallNow();
  void PassTrial();
  void OfferText(char *buf, size_t size) const;
  void ReadyText(char *buf, size_t size) const;
  void Ask(const char *id, const char *title, const char *text);
  void Withdraw();
  void Lock();
  void Unlock();

  void *mutex_ = nullptr;
  volatile State state_ = State::kIdle;
  char refused_[64] = "";  // why the last Update was refused, until the next
  const char *held_ = "";  // why the restart waits
  Offer offer_;
  bool offer_needs_confirmation_ = false;
  bool popped_ = false;  // the offer has popped up
  Offer copying_;        // the file being, or that was, copied
  volatile int percent_ = 0;
  bool mounted_[2] = {};
  uint32_t media_[2] = {};
  bool rescan_ = true;
  // The Trial
  uint32_t trial_started_ms_ = 0;
  char trial_version_[28] = "";
  char rolled_back_[28] = "";
  // The pop-up
  volatile uint32_t prompt_seq_ = 0;
  ServiceAction prompt_;
  bool prompt_valid_ = false;
  char prompt_title_[32] = "";
  char prompt_text_[96] = "";
  char action_label_[48] = "";
  char action_text_[96] = "";
};

Update &update();

}  // namespace gte
