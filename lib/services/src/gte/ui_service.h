// The UI Service (issue #50, decided in #17): pages, the Soft Key Legend,
// Warning popups and navigation. Everything except Initialise() runs in the
// Display Service's task (or the boot code, before the scheduler), the only
// one that calls lv_*().
//
// The carousel: the Application's pages, one page per Service (registration
// order; CORE's holds the About values), then Warnings. Soft Key 1 is Next
// everywhere. On a Service or the Warnings page: Soft Keys 2/3 scroll (only
// when the page is too long to fit) and 4 is Edit, which opens the selection
// list (UP DOWN Edit Back). On Warnings, Edit gives UP DOWN Clear, Clear all
// (hold Clear all 2 s = Back). On an Application page, Soft Keys 2-4 are the
// page's own.
//
// Editing (issue #51): every Config Parameter can be edited on the device. In
// the selection list, Edit (Soft Key 3) on a Config Parameter row opens its
// editor (blank on a Status Value row). The editor works on its own copy; Save
// goes through BaseService::SetConfig(), the web page's and SCPI's path.
//  - Numbers and enums: UP DOWN Save Back. UP/DOWN step (a number by its
//    step) and wrap at the ends; held, they repeat from 0.5 s, 10 a second.
//  - Booleans: UP/DOWN toggle; Save Back.
//  - Colours: UP/DOWN step through the eight Channel Colours (Colour 1 to 8,
//    drawn as a swatch) and wrap; Save Back. A custom colour, set from the
//    web or SCPI, can't be made here: it shows as "Custom", which Save keeps,
//    until UP/DOWN moves to Colour 1/8 (issue #90).
//  - Text: UP DOWN RIGHT Del. UP/DOWN cycle the highlighted character through
//    the editable character list (editable_chars.h; a character not in it
//    jumps to the start); RIGHT moves right, one past the end to extend the
//    text, and wraps; Del deletes. Hold RIGHT 2 s = Save, Del 2 s = Back.
//    IPv4 addresses: the same, with 0-9 and ".".
//  - Secrets are shown as dots in their row. Their editor starts blank and
//    shows only what is typed into it.
// A refused Save is a popup (the reason) that needs OK, then the editor again,
// value kept. A saved Reset-mode parameter offers Restart now / Later.
//
// The Icon Window (issue #71, amending #17's "no status bar"): status icons in
// a 170 x 20 px window at the top right (application_page.h) of every carousel
// page, over Application pages too, on its own opaque background; not on the
// startup, prompt, Factory Reset or Fatal Error screens. Fixed slots, left to
// right, so nothing moves; an inactive icon leaves its slot empty. Nothing
// blinks. Each icon reads the same function as its Status Value, every 200 ms:
//  1 "REM"        remote operation (the SCPI Service's remote)       white
//  2 circle       Application Logging (applicationLogging)           red
//  3 desktop      the PC (pcConnected)                               white
//  4 network      Ethernet: a link and an address (Online())         white
//  5 "NTP"        the time is current (NtpCurrent())                 white
//  6 SD card      the Volume is not Absent: white, green while the PC has
//  7 USB stick    it (PC Access on, or Releasing), red when Unusable
//  8 thermometer  reserved for the Warning temperature (issue #52)
//  9 triangle     the active Warnings, with their count               amber
// Core's page titles stop before it (142 px, then dots).
//
// The legend floats over the page. It is always visible, except on
// Application pages in local operation, where it hides 5 s after the last
// press; the first press after that only shows it again. A new Warning pops
// up for 2 s over the page (several queue); keys keep working underneath.
//
// Remote operation (issue #68, the SCPI Service's remote()): every Soft Key
// but Local is refused silently, on every page, and the legend is always shown
// with only Soft Key 4, "Local" (hold 3 s), which closes the SCPI session.
// When it starts, anything in progress (a selection list, an editor, a
// confirmation or message) is cancelled without saving, back to browsing the
// same page. The progress overlay stays. A key already down when it starts or
// stops is ignored until released.
//
// A Service's actions (Format, issue #47) are rows after its values. Choosing
// one asks first (hold Yes 3 s).
//
// Updates (issue #94): when an Update asks something (a newer image found on a
// stick or card, the second confirmation for an older one, or "install now"
// after a held restart), the same confirmation pops up over whatever page is
// showing, once nothing else is open and the Instrument is in local operation.
// Yes runs CORE's action; No leaves it on CORE's page.
//
// The progress overlay (issue #72): while any Pending Operation runs, whoever
// started it, a modal overlay covers the page with one line for each: its
// name and its percentage (one alone has a bar). Soft Key 3 is Abort (hold
// 3 s) while any can be cancelled, in remote operation too: it tears down all
// of those, logging "<name> aborted from front panel". Soft Key 4 is Local in
// remote operation, except while a Format runs. No other key does anything.
//
// The Buzzer (issue #51) belongs to the UI Service, with a Config Parameter for
// each use, all ON by default:
//  - keyBeep: a 30 ms blip for each Soft Key press that does something (a press
//    on a blank legend cell is silent);
//  - startupBeep: Morse "?" at 24 WPM when the UI Service starts (issue #82);
//  - warningBeep: a 250 ms blip for each new Warning (none for one raised
//    again);
//  - errorBeep: on the Fatal Error screen, the tone while the red LED is lit;
//  - remoteBeep: one blip when remote operation starts, two when it stops
//    (sounded by the SCPI Service, issue #68).
#pragma once
#include <lvgl.h>

#include <cstddef>
#include <cstdint>

#include "gte/application_page.h"
#include "gte/base_service.h"
#include "gte/buzzer.h"
#include "gte/config.h"
#include "gte/logging_helper.h"
#include "gte/status.h"
#include "gte/ui_state.h"

namespace gte {

class ApplicationService;

class UiService : public BaseService {
 public:
  UiService() : BaseService(ServiceId::kUi) {}
  const char *DisplayName() const override { return "User Interface"; }

  static constexpr int kLegendH = 30;     // every legend, label and hold line
  static constexpr int kVisibleRows = 6;  // 18 px rows above the legend
  static constexpr uint32_t kLegendHideMs = 5000;
  static constexpr uint32_t kPopupMs = 2000;
  static constexpr uint32_t kEditorHoldMs = 2000;   // "hold 2 s" shortcuts
  static constexpr uint32_t kConfirmHoldMs = 3000;  // "hold 3 s": it destroys

  // ---- Display task / boot code only.
  void CreateWidgets();  // the legend, popup and Icon Window (lv_layer_top)
  void SetLegend(const char *const labels[4], const char *const holds[4]);
  void SetLegendVisible(bool visible);
  void ShowHold(uint8_t keys, uint32_t percent);  // keys: mask; 0 = none
  // Build the carousel (after every Service is initialised) and show the
  // first page. Keys already down are ignored until released.
  void StartCarousel(ApplicationService *app);
  void Poll();  // every Display tick

  // Any task: remote operation started (true) or stopped (false), issue #68.
  void RemoteOperationSound(bool started);
  // The Fatal Error loop's Buzzer (SetFatalTone), registered at boot before
  // config loads: errorBeep's default is ON.
  static void FatalTone(bool on);

 protected:
  void Initialise() override;
  void DeclareConfig(ConfigList *list) override;
  ConfigBlock GetConfigBlock() override {
    return {&config_, sizeof(config_), 1};
  }

 private:
  enum class Action : uint8_t {
    kNone,
    kNext,
    kScrollUp,
    kScrollDown,
    kEdit,
    kSelectUp,
    kSelectDown,
    kBack,
    kClear,
    kClearAll,
    kAppKey,
    kAction,
    kActionNo,
    kActionYes,
    kOpenEditor,
    kEditUp,
    kEditDown,
    kEditRight,
    kEditDel,
    kEditSave,
    kEditBack,
    kRestartNow,
    kRestartLater,
    kLocal,
    kAbort,
  };
  struct Binding {
    const char *label = "";
    const char *hold_label = "";
    Action click = Action::kNone;  // on press (or on release if it has a hold)
    Action hold = Action::kNone;
    uint32_t hold_ms = 0;
    bool repeat = false;  // held: click again from 0.5 s, 10 a second
  };
  // The open editor's copy of its parameter and value.
  struct Editor {
    UiEditor kind = UiEditor::kNone;
    BaseService *service = nullptr;
    const char *id = "";
    const char *label = "";
    const char *unit = "";
    // Numbers: the value is min + index * step (shown units); enums: names
    // [index]; booleans: index 0/1; colours: Channel Colour index + 1, or -1
    // for the custom colour in text ("Custom" until UP or DOWN). index wraps
    // at count.
    bool integer = false;
    double min = 0, step = 1;
    uint8_t decimals = 0;
    const char *const *names = nullptr;
    int32_t index = 0, count = 1;
    // Text and IPv4
    char text[kConfigValueText] = {};
    size_t cursor = 0, max_len = 0;
    bool text_like() const {
      return kind == UiEditor::kText || kind == UiEditor::kIp;
    }
  };
  struct Page {
    UiPageKind kind;
    BaseService *service;
    ApplicationPage *app;
    lv_obj_t *screen;  // Application pages: their own, made on first show
  };
  struct Popup {
    uint16_t code;
    const char *message;
    char supplementary[kSupplementaryText];
  };

  struct Settings {
    bool key_beep = true;
    bool warning_beep = true;
    bool error_beep = true;
    bool remote_beep = true;
    bool startup_beep = true;
  };
  Settings config_;

  static void OnWarning(void *self, const Warning &w, bool is_new);
  void KeyBlip();
  void OpenEditor();
  void EditStep(int dir);
  void EditRight();
  void EditDel();
  void EditSave();
  void EditorValue(char *buf, size_t size) const;  // as Save sends it
  void DrawEditor();
  const char *PageTitle() const;
  void ShowPage(bool page_changed);
  void BuildRows();  // read the page's values; true rows into row_text_
  void DrawRows();   // the visible rows, the selection
  const ServiceAction *SelectedAction() const;
  void UpdateBindings();
  void Run(Action a, int key);
  void Keys(uint32_t now);
  void Popups(uint32_t now);
  void Icons();
  void PollProgress();
  void PollRemote();
  void PollUpdate();
  void ShowDialog(UiDialog dialog, const char *title, const char *text);
  void PublishState();
  const Page &page() const { return pages_[current_]; }
  bool app_page() const { return page().kind == UiPageKind::kApplication; }

  static constexpr size_t kMaxPages = 40;
  Page pages_[kMaxPages] = {};
  size_t page_count_ = 0;
  size_t current_ = 0;
  bool started_ = false;
  bool remote_ = false;  // as last seen from the SCPI Service
  uint32_t remote_starts_ = 0;
  UiMode mode_ = UiMode::kBrowse;
  int scroll_ = 0;
  int selected_ = 0;
  int row_count_ = 0;
  int config_rows_ = 0;  // Service pages: the first rows
  Editor editor_;
  char row_text_[kUiRows][48] = {};
  uint16_t row_codes_[kUiRows] = {};    // Warnings page: each row's code
  ServiceAction actions_[kMaxActions];  // Service pages: the last rows
  int action_count_ = 0;
  // Dialog
  UiDialog dialog_ = UiDialog::kNone;
  ServiceAction confirming_;
  BaseService *confirming_service_ = nullptr;
  int dialog_percent_ = -1;
  uint32_t update_prompt_seq_ = 0;   // the Update's last question shown
  bool progress_abortable_ = false;  // the overlay's operations
  bool progress_formatting_ = false;
  char status_text_[96] = {};
  uint32_t rows_changed_ms_ = 0;
  uint32_t last_refresh_ms_ = 0;
  uint32_t page_changed_ms_ = 0;
  uint32_t page_changes_ = 0;

  Binding bindings_[4];
  bool bindings_shown_ = false;
  uint8_t hold_keys_shown_ = 0xFF;
  uint32_t hold_percent_shown_ = 0xFFFFFFFF;
  bool legend_visible_ = false;
  uint32_t legend_changed_ms_ = 0;
  // Keys
  uint8_t raw_ = 0, stable_ = 0;
  uint32_t raw_since_ = 0;
  bool wait_release_ = true;
  int active_ = 0;  // the key being handled (1-4), 0 = none
  Binding active_binding_;
  uint32_t down_ms_ = 0, last_key_ms_ = 0;
  bool hold_fired_ = false, wake_only_ = false;
  uint32_t hold_progress_ = 0;
  uint32_t repeats_ = 0;  // auto-repeats of the key held
  // Popups
  void *popup_queue_ = nullptr;  // FreeRTOS queue of Popup
  Popup waiting_[16];
  size_t waiting_count_ = 0;
  Popup current_popup_ = {};
  uint32_t popup_shown_ms_ = 0;
  bool popup_up_ = false;
  bool dirty_ = true;
  // Widgets
  lv_obj_t *list_ = nullptr;  // the screen for Service pages and Warnings
  lv_obj_t *title_ = nullptr;
  lv_obj_t *empty_ = nullptr;
  lv_obj_t *row_box_[kVisibleRows] = {};
  lv_obj_t *row_label_[kVisibleRows] = {};
  lv_obj_t *row_value_[kVisibleRows] = {};
  lv_obj_t *legend_ = nullptr;
  lv_obj_t *cell_[4] = {};
  lv_obj_t *cell_label_[4] = {};
  lv_obj_t *cell_hold_[4] = {};
  lv_obj_t *cell_bar_[4] = {};
  lv_obj_t *popup_ = nullptr;
  lv_obj_t *popup_text_[3] = {};
  // The Icon Window: each slot's box and glyph (slot 9 adds the count)
  lv_obj_t *icon_window_ = nullptr;
  lv_obj_t *icon_box_[kUiIcons] = {};
  lv_obj_t *icon_label_[kUiIcons] = {};
  lv_obj_t *warning_count_ = nullptr;
  UiIcon icons_[kUiIcons] = {};  // as drawn
  lv_obj_t *dialog_box_ = nullptr;
  lv_obj_t *dialog_title_ = nullptr;
  lv_obj_t *dialog_text_ = nullptr;
  lv_obj_t *dialog_bar_ = nullptr;
  lv_obj_t *edit_box_ = nullptr;  // the value, with the highlighted character
  lv_obj_t *edit_before_ = nullptr;
  lv_obj_t *edit_cursor_box_ = nullptr;
  lv_obj_t *edit_cursor_ = nullptr;
  lv_obj_t *edit_after_ = nullptr;
  uint32_t last_app_refresh_ms_ = 0;
};

UiService &ui();

}  // namespace gte
