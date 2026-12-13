// The UI state block (issue #50): what the LCD shows, kept up to date by
// whoever draws (the boot code until the scheduler starts, then the Display
// task, and the Fatal Error screen). pytest reads it over SWD, so it lives in
// DTCM at a fixed address: the linker doesn't use DTCM, and the D-cache never
// covers it, so SWD reads see current data. hardware_tests/lcd.py mirrors the
// layout.
//
// Writers bump `seq` to an odd value before a change and to the next even
// value after it, so a reader can tell a torn read.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/ram_layout.h"

namespace gte {

enum class UiScreen : uint32_t {
  kNone = 0,
  kStartup = 1,
  kPrompt = 2,  // the blank/corrupt config prompt
  kFactoryReset = 3,
  kPage = 4,  // the carousel
  kFatal = 5,
};
enum class UiPageKind : uint32_t {
  kApplication = 0,
  kService = 1,
  kWarnings = 2
};
enum class UiMode : uint32_t { kBrowse = 0, kSelect = 1, kEdit = 2 };
// The open editor (issue #51).
enum class UiEditor : uint32_t {
  kNone = 0,
  kNumber = 1,  // integers and floats
  kBoolean = 2,
  kEnum = 3,
  kText = 4,
  kIp = 5,
  kColour = 6,  // the Channel Colours (issue #90)
};
// What stands over the page and takes every key (issue #47).
enum class UiDialog : uint32_t {
  kNone = 0,
  kConfirm = 1,
  kProgress = 2,
  kMessage = 3,
  kRestart = 4,  // saved, applies after a restart: Restart now or Later (#51)
};

constexpr size_t kUiRows = 24;
constexpr size_t kUiBootLines = 24;
constexpr size_t kUiPopupLog = 16;
constexpr size_t kUiActionLog = 16;

struct UiPopupLog {
  uint32_t code, shown_ms, hidden_ms;
};

// The Icon Window's slots, left to right (issue #71).
enum class UiIconSlot : uint32_t {
  kRemote = 0,
  kLogging = 1,
  kPc = 2,
  kEthernet = 3,
  kClock = 4,  // the clock is current (issue #88): NTP or GNSS
  kSd = 5,
  kUsbStick = 6,
  kTemperature = 7,  // reserved for issue #52
  kWarnings = 8,
};
constexpr size_t kUiIcons = 9;

// One slot as drawn: hidden leaves it empty.
struct UiIcon {
  uint32_t shown;
  uint32_t colour;  // 0xRRGGBB
  char text[4];     // the text drawn ("REM", "NTP", the Warning count), or ""
};

struct UiState {
  uint32_t magic;  // kUiStateMagic once initialised
  uint32_t seq;
  UiScreen screen;
  uint32_t changed_ms;
  uint32_t page_index;
  uint32_t page_count;
  UiPageKind page_kind;
  uint32_t page_changed_ms;
  UiMode mode;
  uint32_t selected;
  uint32_t scroll;
  uint32_t row_count;
  uint32_t visible_rows;
  uint32_t legend_visible;
  uint32_t legend_changed_ms;
  uint32_t last_key_ms;    // the last Soft Key press or release
  uint32_t held_key;       // 1-4, 0 = none
  uint32_t hold_progress;  // 0-100 towards the held key's hold action
  uint32_t popup_code;     // the Warning popup showing, 0 = none
  uint32_t popup_shown_ms;
  uint32_t popup_queue;  // popups waiting behind it
  uint32_t flushes;
  uint32_t dma_flushes;
  uint32_t dma_errors;
  uint32_t full_frame_us;  // the last full-screen redraw, render and flush
  uint32_t first_frame_ms;
  uint32_t backlight_on_ms;
  uint32_t boot_line_count;
  uint32_t page_changes;
  uint32_t now_ms;  // heartbeat: firmware ms at the last poll (no seq bump)
  UiDialog dialog;
  char title[32];                       // 124
  char status_text[96];                 // 156
  char legend[4][16];                   // 252
  char legend_hold[4][16];              // 316
  char popup[3][64];                    // 380
  char version[48];                     // 572
  char rows[kUiRows][48];               // 620: "label\tvalue"
  char boot_lines[kUiBootLines][40];    // 1772
  uint32_t boot_line_ms[kUiBootLines];  // 2732
  char fatal[3][64];                    // 2828
  uint32_t popup_log_count;             // 3020
  UiPopupLog popup_log[kUiPopupLog];    // 3024
  uint32_t action_count;                // 3216
  char actions[kUiActionLog][16];       // 3220
  uint32_t full_frames;                 // 3476
  uint32_t rows_changed_ms;
  uint32_t backlight_percent;
  uint32_t dialog_percent;
  char dialog_text[64];  // 3492: the dialog's title
  UiEditor edit_kind;    // 3556
  uint32_t edit_cursor;  // the text editor's character (= length: past the end)
  char edit_id[32];      // 3564: the Config Parameter's id
  char edit_text[48];    // 3596: the value being edited, as Save would send it
  char dialog_message[96];  // 3644: the dialog's text
  UiIcon icons[kUiIcons];   // 3740: the Icon Window's slots (issue #71)
};

constexpr uint32_t kUiStateMagic = 0x49555447;  // "GTUI"
constexpr uintptr_t kUiStateAddr = ram::kUiState.address();
static_assert(offsetof(UiState, title) == 124, "lcd.py layout");
static_assert(offsetof(UiState, rows) == 620, "lcd.py layout");
static_assert(offsetof(UiState, boot_line_ms) == 2732, "lcd.py layout");
static_assert(offsetof(UiState, fatal) == 2828, "lcd.py layout");
static_assert(offsetof(UiState, popup_log_count) == 3020, "lcd.py layout");
static_assert(offsetof(UiState, popup_log) == 3024, "lcd.py layout");
static_assert(offsetof(UiState, action_count) == 3216, "lcd.py layout");
static_assert(offsetof(UiState, actions) == 3220, "lcd.py layout");
static_assert(offsetof(UiState, full_frames) == 3476, "lcd.py layout");
static_assert(offsetof(UiState, dialog_text) == 3492, "lcd.py layout");
static_assert(offsetof(UiState, edit_kind) == 3556, "lcd.py layout");
static_assert(offsetof(UiState, dialog_message) == 3644, "lcd.py layout");
static_assert(offsetof(UiState, icons) == 3740 && sizeof(UiIcon) == 12,
              "lcd.py layout");
static_assert(sizeof(UiState) <= ram::kUiState.size,
              "lcd.py reads 0x1000 bytes");

// The shadow framebuffer (GTE_TEST_HOOKS only): every pixel flushed to the
// panel, RGB565 big-endian, 320 x 170, at the start of DTCM.
constexpr uintptr_t kShadowAddr = ram::kShadowFramebuffer.address();
static_assert(kUiStateAddr == 0x2001C000 && kShadowAddr == 0x20000000,
              "lcd.py reads these addresses");

inline UiState &ui_state() {
  return *reinterpret_cast<UiState *>(kUiStateAddr);
}

// Change helpers: wrap writes in Begin/End so readers can spot a torn read.
void UiStateReset();
void UiStateBegin();
void UiStateEnd();
void UiCopy(char *dst, size_t size, const char *src);
void UiBootLine(const char *text);  // also sets status_text
void UiAction(const char *name);

}  // namespace gte
