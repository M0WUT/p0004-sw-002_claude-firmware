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
// The legend floats over the page. It is always visible, except on
// Application pages, where it hides 5 s after the last press; the first press
// after that only shows it again. A new Warning pops up for 2 s over the page
// (several queue); keys keep working underneath.
//
// A Service's actions (Format, issue #47) are rows after its values. Choosing
// one asks first (hold Yes 3 s). While a Format runs, whoever started it, a
// progress overlay covers the page and no key does anything.
#pragma once
#include <lvgl.h>

#include <cstddef>
#include <cstdint>

#include "gte/application_page.h"
#include "gte/base_service.h"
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
  void CreateWidgets();  // the legend, popup and indicators (lv_layer_top)
  void SetLegend(const char *const labels[4], const char *const holds[4]);
  void SetLegendVisible(bool visible);
  void ShowHold(uint8_t keys, uint32_t percent);  // keys: mask; 0 = none
  // Build the carousel (after every Service is initialised) and show the
  // first page. Keys already down are ignored until released.
  void StartCarousel(ApplicationService *app);
  void Poll();  // every Display tick

 protected:
  void Initialise() override {}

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
  };
  struct Binding {
    const char *label = "";
    const char *hold_label = "";
    Action click = Action::kNone;  // on press (or on release if it has a hold)
    Action hold = Action::kNone;
    uint32_t hold_ms = 0;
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

  static void OnWarning(void *self, const Warning &w, bool is_new);
  void ShowPage(bool page_changed);
  void BuildRows();  // read the page's values; true rows into row_text_
  void DrawRows();   // the visible rows, the selection
  const ServiceAction *SelectedAction() const;
  void UpdateBindings();
  void Run(Action a, int key);
  void Keys(uint32_t now);
  void Popups(uint32_t now);
  void Indicators();
  void PollProgress();
  void ShowDialog(UiDialog dialog, const char *title, const char *text);
  void PublishState();
  const Page &page() const { return pages_[current_]; }
  bool app_page() const { return page().kind == UiPageKind::kApplication; }

  static constexpr size_t kMaxPages = 40;
  Page pages_[kMaxPages] = {};
  size_t page_count_ = 0;
  size_t current_ = 0;
  bool started_ = false;
  UiMode mode_ = UiMode::kBrowse;
  int scroll_ = 0;
  int selected_ = 0;
  int row_count_ = 0;
  char row_text_[kUiRows][48] = {};
  uint16_t row_codes_[kUiRows] = {};    // Warnings page: each row's code
  ServiceAction actions_[kMaxActions];  // Service pages: the last rows
  int action_count_ = 0;
  // Dialog
  UiDialog dialog_ = UiDialog::kNone;
  ServiceAction confirming_;
  BaseService *confirming_service_ = nullptr;
  int dialog_percent_ = -1;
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
  lv_obj_t *indicator_ = nullptr;
  uint32_t indicator_count_ = 0;
  bool pc_access_shown_ = false;
  lv_obj_t *dialog_box_ = nullptr;
  lv_obj_t *dialog_title_ = nullptr;
  lv_obj_t *dialog_text_ = nullptr;
  lv_obj_t *dialog_bar_ = nullptr;
  uint32_t last_app_refresh_ms_ = 0;
};

UiService &ui();

}  // namespace gte
