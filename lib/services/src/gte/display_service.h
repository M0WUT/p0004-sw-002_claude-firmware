// The DISPLAY Service (issue #50): the TFT panel, its backlight, the LVGL task
// and the Fatal Error screen. Pages, the legend, popups and navigation are the
// UI Service's (ui_service.h), run from this Service's task.
//
// Only one task calls lv_*(): before the scheduler starts that's the boot code
// (gte::Start), through the Boot*() calls below; after it, only this Service's
// Tick(). Other tasks reach the UI through the generic Config/Status paths and
// the Warning list, which the UI reads.
//
// The panel starts first thing in gte::Start(), so config prompts, the Factory
// Reset hold and early Fatal Errors all show on the LCD.
#pragma once
#include <lvgl.h>

#include <cstdint>

#include "gte/base_service.h"

namespace gte {

class DisplayService : public BaseService {
 public:
  DisplayService()
      : BaseService(ServiceId::kDisplay, TaskSettings{5, 2048, 3}) {}
  const char *DisplayName() const override { return "Display"; }

  // ---- Boot code only (before the scheduler starts).
  // The panel, LVGL and the startup screen; the backlight comes on once the
  // first frame is out. Registers the Fatal Error screen.
  void Begin();
  void BootLine(const char *text);  // the startup screen's label
  // The blank/corrupt config prompt: `message`, with Soft Key `key` labelled
  // `label` and a "hold <n> s" line.
  void BootPrompt(const char *message, int key, const char *label,
                  uint32_t hold_ms);
  void BootFactoryReset(uint32_t hold_ms);  // Soft Keys 1+4 held at power-on
  void BootHold(uint8_t keys, uint32_t held_ms, uint32_t hold_ms);  // progress
  void BootEndPrompt();  // back to the startup screen

  lv_display_t *display() { return display_; }

#ifdef GTE_TEST_HOOKS
  // Run `fn` (which raises a Fatal Error) right after the next DMA flush has
  // started, so the Fatal Error screen has to abort it.
  void ArmFatalInFlush(void (*fn)()) { fatal_in_flush_ = fn; }
  void (*fatal_in_flush_)() = nullptr;
#endif

 protected:
  void Initialise() override;
  void Tick() override;
  void DeclareConfig(ConfigList *list) override;
  void OnConfigChanged(const char *id) override;
  void GetStatus(StatusList *list) override;
  ConfigBlock GetConfigBlock() override {
    return {&config_, sizeof(config_), 1};
  }

 private:
  struct Config {
    int32_t backlight = 100;  // %
  };
  void Refresh();  // draw anything invalid now (boot code)
  Config config_;
  lv_display_t *display_ = nullptr;
  lv_obj_t *startup_ = nullptr;
  lv_obj_t *boot_label_ = nullptr;
  lv_obj_t *prompt_ = nullptr;
  lv_obj_t *prompt_label_ = nullptr;
};

DisplayService &display();

// The colours (sw-001's colours.h, plus #17's).
lv_color_t ColourBackground();  // #080808
lv_color_t ColourOrange();      // #e1970c, M0WUT orange
lv_color_t ColourAmber();       // Warnings
lv_color_t ColourRed();         // Fatal Errors

// The Channel Colours (issue #89): the default colour of each of an
// Application's channels, traces or series, on the LCD and (from /gte.js) on
// the web. Channel 1 is M0WUT orange, then light blue, light green, pink,
// yellow, purple, mint and indigo. Any Channel may be used, in any order;
// numbers outside 1 to 8 wrap round (9 is 1, 0 is 8).
constexpr int kChannelColourCount = 8;
lv_color_t ChannelColour(int channel);
// "#RRGGBB" (upper case), as a Colour Parameter is written (issue #90).
void ColourText(lv_color_t c, char *buf, size_t size);

}  // namespace gte
