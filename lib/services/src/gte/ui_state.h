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
  uint32_t popup_queue;        // popups waiting behind it
  uint32_t warning_indicator;  // the count shown top right, 0 = hidden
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
  char title[32];                       // 128
  char status_text[96];                 // 160
  char legend[4][16];                   // 256
  char legend_hold[4][16];              // 320
  char popup[3][64];                    // 384
  char version[48];                     // 576
  char rows[kUiRows][48];               // 624: "label\tvalue"
  char boot_lines[kUiBootLines][40];    // 1776
  uint32_t boot_line_ms[kUiBootLines];  // 2736
  char fatal[3][64];                    // 2832
  uint32_t popup_log_count;             // 3024
  UiPopupLog popup_log[kUiPopupLog];    // 3028
  uint32_t action_count;                // 3220
  char actions[kUiActionLog][16];       // 3224
  uint32_t full_frames;                 // 3480
  uint32_t rows_changed_ms;
  uint32_t backlight_percent;
  uint32_t dialog_percent;
  uint32_t pc_access_indicator;  // 3496
  char dialog_text[64];          // the dialog's title
  UiEditor edit_kind;            // 3564
  uint32_t edit_cursor;  // the text editor's character (= length: past the end)
  char edit_id[32];      // 3572: the Config Parameter's id
  char edit_text[48];    // 3604: the value being edited, as Save would send it
  char dialog_message[96];  // 3652: the dialog's text
};

constexpr uint32_t kUiStateMagic = 0x49555447;  // "GTUI"
constexpr uintptr_t kUiStateAddr = ram::kUiState.address();
static_assert(offsetof(UiState, title) == 128, "lcd.py layout");
static_assert(offsetof(UiState, rows) == 624, "lcd.py layout");
static_assert(offsetof(UiState, fatal) == 2832, "lcd.py layout");
static_assert(offsetof(UiState, popup_log) == 3028, "lcd.py layout");
static_assert(offsetof(UiState, actions) == 3224, "lcd.py layout");
static_assert(offsetof(UiState, full_frames) == 3480, "lcd.py layout");
static_assert(offsetof(UiState, pc_access_indicator) == 3496, "lcd.py layout");
static_assert(offsetof(UiState, edit_kind) == 3564, "lcd.py layout");
static_assert(offsetof(UiState, dialog_message) == 3652, "lcd.py layout");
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
