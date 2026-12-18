#include "gte/ui_service.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>
#include <queue.h>

#include <cinttypes>
#include <cmath>
#include <cstdio>
#include <cstring>

#include "gte/application_service.h"
#include "gte/display_service.h"
#include "gte/editable_chars.h"
#include "gte/gte.h"
#include "gte/network_service.h"
#include "gte/pending_operations.h"
#include "gte/scpi_service.h"
#include "gte/service_helper.h"
#include "gte/soft_keys.h"
#include "gte/storage_service.h"
#include "gte/tft.h"
#include "gte/update.h"

// The Icon Window's glyphs (icon_font_12.c, made by scripts/icon_font.py)
LV_FONT_DECLARE(gte_icon_font_12)

namespace gte {

static UiService g_ui;
UiService &ui() { return g_ui; }

namespace {

constexpr int kTitleH = 22, kRowH = 18, kCellW = 80, kDialogBarW = 272;
constexpr uint32_t kRefreshMs = 200;     // Service and Warnings page values
constexpr uint32_t kAppRefreshMs = 100;  // Application pages' Refresh()
constexpr uint32_t kDebounceMs = 10;
constexpr uint32_t kRepeatDelayMs = 500, kRepeatMs = 100;  // held UP/DOWN
const char kRestartText[] = "Saved. Applies after a restart.";

// The Service page's Config Parameters, as last read (BuildRows): an editor
// opens on one of them.
ConfigList g_config;
const char kSecretShown[] = "\xE2\x80\xA2\xE2\x80\xA2\xE2\x80\xA2\xE2\x80\xA2";

lv_obj_t *Plain(lv_obj_t *parent) {
  lv_obj_t *o = lv_obj_create(parent);
  lv_obj_remove_style_all(o);
  lv_obj_set_scrollable(o, false);
  return o;
}

lv_obj_t *Label(lv_obj_t *parent, lv_color_t colour, const lv_font_t *font) {
  lv_obj_t *l = lv_label_create(parent);
  lv_obj_set_style_text_color(l, colour, LV_PART_MAIN);
  lv_obj_set_style_text_font(l, font, LV_PART_MAIN);
  lv_label_set_text(l, "");
  return l;
}

void SetText(lv_obj_t *label, const char *text) {
  if (strcmp(lv_label_get_text(label), text) != 0)
    lv_label_set_text(label, text);
}

void Show(lv_obj_t *o, bool show) { lv_obj_set_hidden(o, !show); }

void LogAction(const char *name) {
  UiStateBegin();
  UiAction(name);
  UiStateEnd();
}

// The sounds (issue #51 plan answers). Morse "?" is ..--.. at 24 WPM: a 50 ms
// dot, a 150 ms dash, a dot's silence between elements.
constexpr uint16_t kDot = 50, kDash = 3 * kDot;
constexpr ToneStep kKeyBlip[] = {{true, 30}};
constexpr ToneStep kWarningBlip[] = {{true, 250}};
constexpr ToneStep kStartupMorse[] = {
    {true, kDot},  {false, kDot}, {true, kDot},  {false, kDot},
    {true, kDash}, {false, kDot}, {true, kDash}, {false, kDot},
    {true, kDot},  {false, kDot}, {true, kDot}};
constexpr ToneStep kRemoteStart[] = {{true, 30}};
constexpr ToneStep kRemoteStop[] = {{true, 30}, {false, 100}, {true, 30}};

template <size_t N>
void PlaySound(gte::Sound sound, const ToneStep (&steps)[N]) {
  buzzer().Play(sound, steps, N);
}

// The Icon Window's slots (ui_service.h, issue #71): width, and the glyph (in
// the icon font, scripts/icon_font.py) or text (Montserrat 10).
constexpr int kTitleW = 142;  // Core's page titles stop before the window
constexpr int kWarningCountW = 8;
struct IconSlot {
  int width;
  const char *glyph;
  bool text;
};
constexpr IconSlot kIconSlots[kUiIcons] = {
    {26, "REM", true},            // remote operation
    {16, "\xEF\x84\x91", false},  // circle: Application Logging
    {16, "\xEF\x84\x88", false},  // desktop: the PC
    {16, "\xEF\x9B\xBF", false},  // network-wired: Ethernet
    {24, "NTP", true},            // the clock is current: NTP or satellite
    {16, "\xEF\x9F\x82", false},  // sd-card
    {16, "\xEF\x8A\x87", false},  // usb: the USB stick
    {16, "\xEF\x8B\x87", false},  // thermometer-full (issue #52)
    {16 + kWarningCountW, "\xEF\x81\xB1", false},  // exclamation-triangle
};
constexpr char kSatellite[] = "\xEF\x9E\xBF";  // the clock slot, for GNSS
constexpr int IconSlotsWidth() {
  int w = 0;
  for (const IconSlot &slot : kIconSlots) w += slot.width;
  return w;
}
static_assert(IconSlotsWidth() == kIconWindowW, "the slots fill the window");
constexpr uint32_t kIconWhite = 0xFFFFFF;
constexpr uint32_t kIconRed = 0xF44336;    // LV_PALETTE_RED
constexpr uint32_t kIconGreen = 0x4CAF50;  // LV_PALETTE_GREEN
constexpr uint32_t kIconAmber = 0xFFC107;  // LV_PALETTE_AMBER

// A Volume's icon: white while GTE has it, green while the PC has, red when
// it's unusable; hidden when Absent.
UiIcon VolumeIcon(VolumeState state) {
  switch (state) {
    case VolumeState::kAbsent:
      return {};
    case VolumeState::kPc:
    case VolumeState::kReleasing:
      return {1, kIconGreen, ""};
    case VolumeState::kUnusable:
      return {1, kIconRed, ""};
    case VolumeState::kMounting:
    case VolumeState::kGte:
    case VolumeState::kFormatting:
      break;
  }
  return {1, kIconWhite, ""};
}

}  // namespace

// ----------------------------------------------------------------- Buzzer

void UiService::Initialise() {
  if (config_.startup_beep) PlaySound(gte::Sound::kMorse, kStartupMorse);
}

void UiService::DeclareConfig(ConfigList *list) {
  list->Boolean("keyBeep", "Beep on key press", &config_.key_beep);
  list->Boolean("warningBeep", "Beep on Warning", &config_.warning_beep);
  list->Boolean("errorBeep", "Beep on Fatal Error", &config_.error_beep);
  list->Boolean("remoteBeep", "Beep on remote operation", &config_.remote_beep);
  list->Boolean("startupBeep", "Beep on startup", &config_.startup_beep);
}

void UiService::KeyBlip() {
  if (config_.key_beep) PlaySound(gte::Sound::kKey, kKeyBlip);
}

void UiService::RemoteOperationSound(bool started) {
  if (!config_.remote_beep) return;
  if (started)
    PlaySound(gte::Sound::kRemoteStart, kRemoteStart);
  else
    PlaySound(gte::Sound::kRemoteStop, kRemoteStop);
}

void UiService::FatalTone(bool on) {
  buzzer().FatalTone(on && g_ui.config_.error_beep);
}

// ---------------------------------------------------------------- widgets

void UiService::CreateWidgets() {
  popup_queue_ = xQueueCreate(8, sizeof(Popup));
  log().AddWarningListener(OnWarning, this);

  list_ = lv_obj_create(nullptr);
  lv_obj_set_style_bg_color(list_, ColourBackground(), LV_PART_MAIN);
  lv_obj_set_style_bg_opa(list_, LV_OPA_COVER, LV_PART_MAIN);
  lv_obj_set_scrollable(list_, false);
  title_ = Label(list_, ColourOrange(), &lv_font_montserrat_14);
  lv_label_set_long_mode(title_, LV_LABEL_LONG_MODE_DOTS);
  lv_obj_set_size(title_, kTitleW, kRowH - 2);
  lv_obj_set_pos(title_, 6, 3);
  for (int i = 0; i < kVisibleRows; i++) {
    lv_obj_t *b = Plain(list_);
    lv_obj_set_size(b, Tft::kWidth, kRowH);
    lv_obj_set_pos(b, 0, kTitleH + kRowH * i);
    lv_obj_set_style_bg_color(b, ColourOrange(), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(b, LV_OPA_TRANSP, LV_PART_MAIN);
    row_box_[i] = b;
    row_label_[i] = Label(b, lv_color_white(), &lv_font_montserrat_14);
    lv_label_set_long_mode(row_label_[i], LV_LABEL_LONG_MODE_DOTS);
    lv_obj_set_size(row_label_[i], 140, kRowH - 2);
    lv_obj_align(row_label_[i], LV_ALIGN_LEFT_MID, 6, 0);
    row_value_[i] = Label(b, lv_color_white(), &lv_font_montserrat_14);
    lv_label_set_long_mode(row_value_[i], LV_LABEL_LONG_MODE_DOTS);
    lv_obj_set_size(row_value_[i], 166, kRowH - 2);
    lv_obj_set_style_text_align(row_value_[i], LV_TEXT_ALIGN_RIGHT,
                                LV_PART_MAIN);
    lv_obj_align(row_value_[i], LV_ALIGN_RIGHT_MID, -6, 0);
  }
  empty_ = Label(list_, lv_color_white(), &lv_font_montserrat_14);
  lv_obj_align(empty_, LV_ALIGN_TOP_MID, 0, 60);
  Show(empty_, false);

  // The editor: the value centred, the text editor's character highlighted.
  edit_box_ = Plain(list_);
  lv_obj_set_size(edit_box_, Tft::kWidth, 40);
  lv_obj_set_pos(edit_box_, 0, 50);
  lv_obj_set_flex_flow(edit_box_, LV_FLEX_FLOW_ROW);
  lv_obj_set_flex_align(edit_box_, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER,
                        LV_FLEX_ALIGN_CENTER);
  edit_before_ = Label(edit_box_, lv_color_white(), &lv_font_montserrat_16);
  edit_cursor_box_ = Plain(edit_box_);
  lv_obj_set_size(edit_cursor_box_, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
  lv_obj_set_style_min_width(edit_cursor_box_, 10, LV_PART_MAIN);
  lv_obj_set_style_pad_hor(edit_cursor_box_, 1, LV_PART_MAIN);
  lv_obj_set_style_bg_color(edit_cursor_box_, ColourOrange(), LV_PART_MAIN);
  lv_obj_set_style_bg_opa(edit_cursor_box_, LV_OPA_COVER, LV_PART_MAIN);
  edit_cursor_ =
      Label(edit_cursor_box_, ColourBackground(), &lv_font_montserrat_16);
  lv_obj_center(edit_cursor_);
  edit_after_ = Label(edit_box_, lv_color_white(), &lv_font_montserrat_16);
  Show(edit_box_, false);

  // The Soft Key Legend: four 80 px cells, cell n over key n, floating over
  // the page on the top layer.
  legend_ = Plain(lv_layer_top());
  lv_obj_set_size(legend_, Tft::kWidth, kLegendH);
  lv_obj_align(legend_, LV_ALIGN_BOTTOM_LEFT, 0, 0);
  lv_obj_set_style_bg_color(legend_, lv_color_hex(0x161616), LV_PART_MAIN);
  lv_obj_set_style_bg_opa(legend_, LV_OPA_COVER, LV_PART_MAIN);
  lv_obj_set_style_border_color(legend_, ColourOrange(), LV_PART_MAIN);
  lv_obj_set_style_border_width(legend_, 1, LV_PART_MAIN);
  lv_obj_set_style_border_side(legend_, LV_BORDER_SIDE_TOP, LV_PART_MAIN);
  for (int i = 0; i < 4; i++) {
    lv_obj_t *c = Plain(legend_);
    lv_obj_set_size(c, kCellW, kLegendH - 1);
    lv_obj_set_pos(c, kCellW * i, 1);
    lv_obj_set_style_bg_color(c, ColourOrange(), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(c, LV_OPA_TRANSP, LV_PART_MAIN);
    if (i) {
      lv_obj_set_style_border_color(c, lv_color_hex(0x2A2A2A), LV_PART_MAIN);
      lv_obj_set_style_border_width(c, 1, LV_PART_MAIN);
      lv_obj_set_style_border_side(c, LV_BORDER_SIDE_LEFT, LV_PART_MAIN);
    }
    cell_[i] = c;
    // The label always in the same place, the hold line (if any) under it.
    cell_label_[i] = Label(c, ColourOrange(), &lv_font_montserrat_14);
    lv_obj_align(cell_label_[i], LV_ALIGN_TOP_MID, 0, 2);
    cell_hold_[i] =
        Label(c, lv_palette_main(LV_PALETTE_GREY), &lv_font_montserrat_10);
    lv_obj_align(cell_hold_[i], LV_ALIGN_BOTTOM_MID, 0, -3);
    Show(cell_hold_[i], false);
    cell_bar_[i] = Plain(c);
    lv_obj_set_size(cell_bar_[i], 0, 2);
    lv_obj_align(cell_bar_[i], LV_ALIGN_BOTTOM_LEFT, 0, 0);
    lv_obj_set_style_bg_color(cell_bar_[i], lv_color_white(), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(cell_bar_[i], LV_OPA_COVER, LV_PART_MAIN);
    Show(cell_bar_[i], false);
  }
  Show(legend_, false);

  popup_ = Plain(lv_layer_top());
  lv_obj_set_size(popup_, 292, 84);
  lv_obj_set_pos(popup_, 14, 30);
  lv_obj_set_style_bg_color(popup_, lv_color_hex(0x121212), LV_PART_MAIN);
  lv_obj_set_style_bg_opa(popup_, LV_OPA_COVER, LV_PART_MAIN);
  lv_obj_set_style_border_color(popup_, ColourAmber(), LV_PART_MAIN);
  lv_obj_set_style_border_width(popup_, 1, LV_PART_MAIN);
  lv_obj_set_style_radius(popup_, 4, LV_PART_MAIN);
  const lv_color_t colours[3] = {ColourAmber(), lv_color_white(),
                                 lv_palette_main(LV_PALETTE_GREY)};
  for (int i = 0; i < 3; i++) {
    popup_text_[i] = Label(popup_, colours[i], &lv_font_montserrat_14);
    lv_label_set_long_mode(popup_text_[i], LV_LABEL_LONG_MODE_DOTS);
    lv_obj_set_size(popup_text_[i], 272, kRowH - 2);
    lv_obj_set_pos(popup_text_[i], 10, 8 + 22 * i);
  }
  Show(popup_, false);

  dialog_box_ = Plain(lv_layer_top());
  lv_obj_set_size(dialog_box_, 292, 110);
  lv_obj_set_pos(dialog_box_, 14, 20);
  lv_obj_set_style_bg_color(dialog_box_, lv_color_hex(0x121212), LV_PART_MAIN);
  lv_obj_set_style_bg_opa(dialog_box_, LV_OPA_COVER, LV_PART_MAIN);
  lv_obj_set_style_border_color(dialog_box_, ColourOrange(), LV_PART_MAIN);
  lv_obj_set_style_border_width(dialog_box_, 1, LV_PART_MAIN);
  lv_obj_set_style_radius(dialog_box_, 4, LV_PART_MAIN);
  dialog_title_ = Label(dialog_box_, ColourOrange(), &lv_font_montserrat_14);
  lv_obj_set_pos(dialog_title_, 10, 8);
  dialog_text_ = Label(dialog_box_, lv_color_white(), &lv_font_montserrat_14);
  lv_obj_set_pos(dialog_text_, 10, 34);
  lv_obj_t *track = Plain(dialog_box_);
  lv_obj_set_size(track, kDialogBarW, 12);
  lv_obj_set_pos(track, 10, 70);
  lv_obj_set_style_bg_color(track, lv_color_hex(0x2A2A2A), LV_PART_MAIN);
  lv_obj_set_style_bg_opa(track, LV_OPA_COVER, LV_PART_MAIN);
  dialog_bar_ = Plain(track);
  lv_obj_set_size(dialog_bar_, 0, 12);
  lv_obj_set_style_bg_color(dialog_bar_, ColourOrange(), LV_PART_MAIN);
  lv_obj_set_style_bg_opa(dialog_bar_, LV_OPA_COVER, LV_PART_MAIN);
  Show(dialog_box_, false);

  // The Icon Window, shown with the carousel (StartCarousel).
  icon_window_ = Plain(lv_layer_top());
  lv_obj_set_size(icon_window_, kIconWindowW, kIconWindowH);
  lv_obj_set_pos(icon_window_, kIconWindowX, kIconWindowY);
  lv_obj_set_style_bg_color(icon_window_, ColourBackground(), LV_PART_MAIN);
  lv_obj_set_style_bg_opa(icon_window_, LV_OPA_COVER, LV_PART_MAIN);
  int x = 0;
  for (size_t i = 0; i < kUiIcons; i++) {
    const IconSlot &slot = kIconSlots[i];
    lv_obj_t *b = Plain(icon_window_);
    lv_obj_set_size(b, slot.width, kIconWindowH);
    lv_obj_set_pos(b, x, 0);
    x += slot.width;
    icon_box_[i] = b;
    icon_label_[i] =
        Label(b, lv_color_white(),
              slot.text ? &lv_font_montserrat_10 : &gte_icon_font_12);
    lv_label_set_text(icon_label_[i], slot.glyph);
    Show(b, false);
  }
  const size_t warnings = static_cast<size_t>(UiIconSlot::kWarnings);
  lv_obj_align(icon_label_[warnings], LV_ALIGN_LEFT_MID, 0, 0);
  for (size_t i = 0; i < warnings; i++)
    lv_obj_align(icon_label_[i], LV_ALIGN_CENTER, 0, 0);
  warning_count_ = Label(icon_box_[warnings], lv_color_hex(kIconAmber),
                         &lv_font_montserrat_10);
  lv_obj_set_width(warning_count_, kWarningCountW);
  lv_obj_set_style_text_align(warning_count_, LV_TEXT_ALIGN_CENTER,
                              LV_PART_MAIN);
  lv_obj_align(warning_count_, LV_ALIGN_RIGHT_MID, 0, 0);
  Show(icon_window_, false);
}

void UiService::SetLegend(const char *const labels[4],
                          const char *const holds[4]) {
  UiState &s = ui_state();
  UiStateBegin();
  for (int i = 0; i < 4; i++) {
    const char *l = labels[i] ? labels[i] : "";
    const char *h = holds[i] ? holds[i] : "";
    SetText(cell_label_[i], l);
    SetText(cell_hold_[i], h);
    Show(cell_hold_[i], *h);
    UiCopy(s.legend[i], sizeof(s.legend[i]), l);
    UiCopy(s.legend_hold[i], sizeof(s.legend_hold[i]), h);
  }
  UiStateEnd();
}

void UiService::SetLegendVisible(bool visible) {
  if (visible == legend_visible_ && legend_changed_ms_) return;
  legend_visible_ = visible;
  legend_changed_ms_ = millis();
  Show(legend_, visible);
  UiState &s = ui_state();
  UiStateBegin();
  s.legend_visible = visible;
  s.legend_changed_ms = legend_changed_ms_;
  UiStateEnd();
}

void UiService::ShowHold(uint8_t keys, uint32_t percent) {
  if (keys == hold_keys_shown_ && percent == hold_percent_shown_) return;
  hold_keys_shown_ = keys;
  hold_percent_shown_ = percent;
  int first = 0;
  for (int i = 0; i < 4; i++) {
    const bool held = keys & (1u << i);
    if (held && !first) first = i + 1;
    lv_obj_set_style_bg_opa(cell_[i], held ? LV_OPA_COVER : LV_OPA_TRANSP,
                            LV_PART_MAIN);
    lv_obj_set_style_text_color(cell_label_[i],
                                held ? ColourBackground() : ColourOrange(),
                                LV_PART_MAIN);
    const bool bar = held && percent > 0;
    Show(cell_bar_[i], bar);
    if (bar) lv_obj_set_width(cell_bar_[i], kCellW * percent / 100);
  }
  UiState &s = ui_state();
  UiStateBegin();
  s.held_key = first;
  s.hold_progress = percent;
  UiStateEnd();
}

// --------------------------------------------------------------- carousel

void UiService::StartCarousel(ApplicationService *app) {
  page_count_ = 0;
  if (app) {
    PageList pl;
    app->DeclarePages(&pl);
    for (size_t i = 0; i < pl.count() && page_count_ < kMaxPages - 1; i++)
      pages_[page_count_++] = {UiPageKind::kApplication, app, pl[i], nullptr};
  }
  for (size_t i = 0; i < services().count() && page_count_ < kMaxPages - 1; i++)
    pages_[page_count_++] = {UiPageKind::kService, services().At(i), nullptr,
                             nullptr};
  pages_[page_count_++] = {UiPageKind::kWarnings, nullptr, nullptr, nullptr};
  current_ = 0;
  raw_ = stable_ = keys().Mask();
  wait_release_ = stable_ != 0;
  last_key_ms_ = millis();
  bindings_shown_ = false;  // the boot prompts used the legend
  started_ = true;
  ShowPage(true);
  SetLegendVisible(true);
  Show(icon_window_, true);
  Icons();
  PublishState();
}

void UiService::ShowPage(bool page_changed) {
  Page &p = pages_[current_];
  if (page_changed) {
    mode_ = UiMode::kBrowse;
    scroll_ = 0;
    selected_ = 0;
    page_changed_ms_ = millis();
    page_changes_++;
  }
  if (p.kind == UiPageKind::kApplication) {
    if (!p.screen) {
      p.screen = lv_obj_create(nullptr);
      lv_obj_set_style_bg_color(p.screen, ColourBackground(), LV_PART_MAIN);
      lv_obj_set_style_bg_opa(p.screen, LV_OPA_COVER, LV_PART_MAIN);
      lv_obj_set_scrollable(p.screen, false);
      p.app->Create(p.screen);
    }
    if (lv_screen_active() != p.screen) lv_screen_load(p.screen);
  } else {
    if (lv_screen_active() != list_) lv_screen_load(list_);
  }
  BuildRows();
  DrawRows();
  UpdateBindings();
  dirty_ = true;
}

void UiService::BuildRows() {
  ConfigList &config = g_config;
  static StatusList status;
  char rows[kUiRows][48];
  uint16_t codes[kUiRows] = {};
  int n = 0;
  const Page &p = page();
  status_text_[0] = 0;
  action_count_ = 0;
  config_rows_ = 0;
  if (p.kind == UiPageKind::kService) {
    config.Clear();
    status = StatusList();
    p.service->Config(&config);
    p.service->Status(&status);
    char v[kConfigValueText + 8];
    for (size_t i = 0; i < config.count() && n < static_cast<int>(kUiRows);
         i++) {
      const ConfigParam &c = config[i];
      if (c.secret)
        snprintf(v, sizeof(v), "%s", kSecretShown);
      else
        c.Display(v, sizeof(v));
      snprintf(rows[n++], sizeof(rows[0]), "%s\t%s", c.label, v);
    }
    config_rows_ = n;
    for (size_t i = 0; i < status.count() && n < static_cast<int>(kUiRows);
         i++) {
      status[i].Display(v, sizeof(v));
      snprintf(rows[n++], sizeof(rows[0]), "%s\t%s", status[i].label, v);
    }
    const int room = static_cast<int>(kUiRows) - n;
    action_count_ = static_cast<int>(p.service->Actions(
        actions_, room < static_cast<int>(kMaxActions) ? room : kMaxActions));
    for (int i = 0; i < action_count_; i++)
      snprintf(rows[n++], sizeof(rows[0]), "%s\t", actions_[i].label);
  } else if (p.kind == UiPageKind::kWarnings) {
    Warning w[kMaxWarnings];
    const size_t count = log().Warnings(w, kMaxWarnings);
    for (size_t i = 0; i < count; i++) {
      const CivilTime t = time().PrimaryTime(w[i].time_ms);  // Primary clock
      snprintf(rows[n], sizeof(rows[0]), "%u %s%s%s\t%02u:%02u:%02u", w[i].code,
               w[i].message, *w[i].supplementary ? ": " : "",
               w[i].supplementary, static_cast<unsigned>(t.hour),
               static_cast<unsigned>(t.minute),
               static_cast<unsigned>(t.second));
      codes[n++] = w[i].code;
    }
    if (!count)
      snprintf(status_text_, sizeof(status_text_), "No active warnings");
  }
  bool changed = n != row_count_;
  for (int i = 0; i < n && !changed; i++)
    changed = strcmp(rows[i], row_text_[i]) != 0;
  if (changed) {
    for (int i = 0; i < n; i++) memcpy(row_text_[i], rows[i], sizeof(rows[0]));
    memcpy(row_codes_, codes, sizeof(codes));
    row_count_ = n;
    rows_changed_ms_ = millis();
    dirty_ = true;
  }
  const int max_scroll =
      row_count_ > kVisibleRows ? row_count_ - kVisibleRows : 0;
  if (scroll_ > max_scroll) scroll_ = max_scroll;
  if (mode_ == UiMode::kSelect) {
    if (!row_count_) {
      mode_ = UiMode::kBrowse;
    } else {
      if (selected_ >= row_count_) selected_ = row_count_ - 1;
      if (selected_ < scroll_) scroll_ = selected_;
      if (selected_ >= scroll_ + kVisibleRows)
        scroll_ = selected_ - kVisibleRows + 1;
    }
  }
}

void UiService::DrawRows() {
  if (app_page()) return;
  const bool editing = mode_ == UiMode::kEdit;
  SetText(title_, PageTitle());
  Show(edit_box_, editing);
  if (editing) {
    for (int i = 0; i < kVisibleRows; i++) Show(row_box_[i], false);
    Show(empty_, false);
    DrawEditor();
    return;
  }
  for (int i = 0; i < kVisibleRows; i++) {
    const int r = scroll_ + i;
    if (r >= row_count_) {
      Show(row_box_[i], false);
      continue;
    }
    Show(row_box_[i], true);
    char label[48];
    snprintf(label, sizeof(label), "%s", row_text_[r]);
    char *tab = strchr(label, '\t');
    const char *value = "";
    if (tab) {
      *tab = 0;
      value = tab + 1;
    }
    SetText(row_label_[i], label);
    SetText(row_value_[i], value);
    const bool sel = mode_ == UiMode::kSelect && r == selected_;
    lv_obj_set_style_bg_opa(row_box_[i], sel ? LV_OPA_COVER : LV_OPA_TRANSP,
                            LV_PART_MAIN);
    const lv_color_t fg = sel ? ColourBackground() : lv_color_white();
    lv_obj_set_style_text_color(row_label_[i], fg, LV_PART_MAIN);
    lv_obj_set_style_text_color(row_value_[i], fg, LV_PART_MAIN);
  }
  SetText(empty_, status_text_);
  Show(empty_, *status_text_);
}

// The action whose row is selected, if it is one: they're the last rows.
const ServiceAction *UiService::SelectedAction() const {
  const int a = selected_ - (row_count_ - action_count_);
  return a >= 0 && a < action_count_ ? &actions_[a] : nullptr;
}

void UiService::UpdateBindings() {
  Binding b[4];
  const Page &p = page();
  const bool long_page = row_count_ > kVisibleRows;
  if (dialog_ == UiDialog::kProgress) {
    if (progress_abortable_)
      b[2] = {"Abort", "hold 3 s", Action::kNone, Action::kAbort,
              kConfirmHoldMs};
    if (remote_ && !progress_formatting_)
      b[3] = {"Local", "hold 3 s", Action::kNone, Action::kLocal,
              kConfirmHoldMs};
  } else if (remote_) {
    b[3] = {"Local", "hold 3 s", Action::kNone, Action::kLocal, kConfirmHoldMs};
  } else if (dialog_ == UiDialog::kConfirm) {
    b[0] = {"No", "", Action::kActionNo};
    b[3] = {"Yes", "hold 3 s", Action::kNone, Action::kActionYes,
            kConfirmHoldMs};
  } else if (dialog_ == UiDialog::kMessage) {
    b[3] = {"OK", "", Action::kActionNo};
  } else if (dialog_ == UiDialog::kRestart) {
    b[0] = {"Restart", "", Action::kRestartNow};
    b[3] = {"Later", "", Action::kRestartLater};
  } else if (p.kind == UiPageKind::kApplication) {
    b[0] = {"Next", "", Action::kNext};
    for (int k = 2; k <= 4; k++) {
      const char *l = p.app->KeyLabel(k);
      if (l && *l) b[k - 1] = {l, "", Action::kAppKey};
    }
  } else if (mode_ == UiMode::kEdit) {
    if (editor_.text_like()) {
      b[0] = {LV_SYMBOL_UP, "", Action::kEditUp};
      b[1] = {LV_SYMBOL_DOWN, "", Action::kEditDown};
      b[2] = {LV_SYMBOL_RIGHT, "hold 2 s: Save", Action::kEditRight,
              Action::kEditSave, kEditorHoldMs};
      b[3] = {"Del", "hold 2 s: Back", Action::kEditDel, Action::kEditBack,
              kEditorHoldMs};
    } else {
      const bool repeat = editor_.kind != UiEditor::kBoolean;
      b[0] = {LV_SYMBOL_UP, "", Action::kEditUp, Action::kNone, 0, repeat};
      b[1] = {LV_SYMBOL_DOWN, "", Action::kEditDown, Action::kNone, 0, repeat};
      b[2] = {"Save", "", Action::kEditSave};
      b[3] = {"Back", "", Action::kEditBack};
    }
  } else if (mode_ == UiMode::kBrowse) {
    b[0] = {"Next", "", Action::kNext};
    if (long_page) {
      b[1] = {LV_SYMBOL_UP, "", Action::kScrollUp};
      b[2] = {LV_SYMBOL_DOWN, "", Action::kScrollDown};
    }
    if (row_count_ > 0) b[3] = {"Edit", "", Action::kEdit};
  } else {
    b[0] = {LV_SYMBOL_UP, "", Action::kSelectUp};
    b[1] = {LV_SYMBOL_DOWN, "", Action::kSelectDown};
    if (p.kind == UiPageKind::kWarnings) {
      b[2] = {"Clear", "", Action::kClear};
      b[3] = {"Clear all", "hold 2 s: Back", Action::kClearAll, Action::kBack,
              kEditorHoldMs};
    } else {
      // Edit on a Config Parameter (#51, #57); blank on a Status Value.
      if (selected_ < config_rows_)
        b[2] = {"Edit", "", Action::kOpenEditor};
      else if (const ServiceAction *a = SelectedAction())
        b[2] = {a->key, "", Action::kAction};
      b[3] = {"Back", "", Action::kBack};
    }
  }
  bool same = true;
  for (int i = 0; i < 4 && same; i++)
    same = !strcmp(b[i].label, bindings_[i].label) &&
           !strcmp(b[i].hold_label, bindings_[i].hold_label) &&
           b[i].click == bindings_[i].click && b[i].hold == bindings_[i].hold &&
           b[i].repeat == bindings_[i].repeat;
  for (int i = 0; i < 4; i++) bindings_[i] = b[i];
  if (same && bindings_shown_) return;
  bindings_shown_ = true;
  const char *labels[4], *holds[4];
  for (int i = 0; i < 4; i++) {
    labels[i] = b[i].label;
    holds[i] = b[i].hold_label;
  }
  SetLegend(labels, holds);
}

void UiService::Run(Action a, int key) {
  const int max_scroll =
      row_count_ > kVisibleRows ? row_count_ - kVisibleRows : 0;
  switch (a) {
    case Action::kNone:
      return;
    case Action::kNext:
      current_ = (current_ + 1) % page_count_;
      LogAction("next");
      ShowPage(true);
      return;
    case Action::kScrollUp:
      if (scroll_ > 0) scroll_--;
      LogAction("up");
      break;
    case Action::kScrollDown:
      if (scroll_ < max_scroll) scroll_++;
      LogAction("down");
      break;
    case Action::kEdit:
      if (!row_count_) return;
      mode_ = UiMode::kSelect;
      selected_ = scroll_;
      LogAction("edit");
      break;
    case Action::kSelectUp:
      if (selected_ > 0) selected_--;
      if (selected_ < scroll_) scroll_ = selected_;
      LogAction("up");
      break;
    case Action::kSelectDown:
      if (selected_ < row_count_ - 1) selected_++;
      if (selected_ >= scroll_ + kVisibleRows)
        scroll_ = selected_ - kVisibleRows + 1;
      LogAction("down");
      break;
    case Action::kBack:
      mode_ = UiMode::kBrowse;
      LogAction("back");
      break;
    case Action::kClear:
      if (selected_ < row_count_) log().ClearWarning(row_codes_[selected_]);
      LogAction("clear");
      break;
    case Action::kClearAll:
      log().ClearAllWarnings();
      mode_ = UiMode::kBrowse;
      LogAction("clear_all");
      break;
    case Action::kAppKey:
      page().app->OnKey(key);
      LogAction("app_key");
      break;
    case Action::kAction: {
      const ServiceAction *a = SelectedAction();
      if (!a) return;
      confirming_ = *a;
      confirming_service_ = page().service;
      ShowDialog(UiDialog::kConfirm, confirming_.label, confirming_.warning);
      LogAction("action");
      return;
    }
    case Action::kActionNo:
      ShowDialog(UiDialog::kNone, "", "");
      LogAction("no");
      return;
    case Action::kOpenEditor:
      if (selected_ >= config_rows_) return;
      OpenEditor();
      LogAction("edit");
      break;
    case Action::kEditUp:
    case Action::kEditDown:
      EditStep(a == Action::kEditUp ? 1 : -1);
      LogAction(a == Action::kEditUp ? "up" : "down");
      break;
    case Action::kEditRight:
      EditRight();
      LogAction("right");
      break;
    case Action::kEditDel:
      EditDel();
      LogAction("del");
      break;
    case Action::kEditSave:
      LogAction("save");
      EditSave();
      return;
    case Action::kEditBack:
      mode_ = UiMode::kSelect;
      LogAction("back");
      break;
    case Action::kRestartNow:
      LogAction("restart");
      Restart("UI", "Restart now, after a setting change");
    case Action::kRestartLater:
      ShowDialog(UiDialog::kNone, "", "");
      LogAction("later");
      return;
    case Action::kLocal:
      scpi().RequestLocal(remote_starts_);
      LogAction("local");
      return;
    case Action::kAbort:
      AbortOperations(name(), "front panel");
      LogAction("abort");
      PollProgress();
      return;
    case Action::kActionYes:
      ShowDialog(UiDialog::kNone, "", "");
      LogAction("yes");
      if (!confirming_service_->RunAction(confirming_.id))
        ShowDialog(UiDialog::kMessage, confirming_.label,
                   "Refused: not possible now.");
      PollProgress();
      return;
  }
  BuildRows();
  DrawRows();
  UpdateBindings();
  dirty_ = true;
}

// ---------------------------------------------------------------- editors

const char *UiService::PageTitle() const {
  if (mode_ == UiMode::kEdit) return editor_.label;
  const Page &p = page();
  if (p.kind == UiPageKind::kWarnings) return "Warnings";
  if (p.kind == UiPageKind::kApplication) return p.app->Title();
  return p.service->DisplayName();
}

void UiService::OpenEditor() {
  const ConfigParam &c = g_config[selected_];
  Editor e;
  e.service = page().service;
  e.id = c.id;
  e.label = c.label;
  e.unit = c.unit ? c.unit : "";
  char now[kConfigValueText] = "";
  if (!c.secret) e.service->CurrentText(c.id, now, sizeof(now));
  switch (c.type) {
    case ParamType::kInteger:
    case ParamType::kFloat: {
      e.kind = UiEditor::kNumber;
      e.integer = c.type == ParamType::kInteger;
      e.decimals = c.decimals;
      e.min = c.min;
      e.step = c.step > 0 ? c.step : e.integer ? 1 : pow(10.0, -c.decimals);
      e.count = static_cast<int32_t>(lround((c.max - c.min) / e.step)) + 1;
      const int32_t k =
          static_cast<int32_t>(lround((strtod(now, nullptr) - c.min) / e.step));
      e.index = k < 0 ? 0 : k >= e.count ? e.count - 1 : k;
      break;
    }
    case ParamType::kBoolean:
      e.kind = UiEditor::kBoolean;
      e.count = 2;
      e.index = !strcmp(now, "ON") ? 1 : 0;
      break;
    case ParamType::kEnum:
      e.kind = UiEditor::kEnum;
      e.names = c.enum_names;
      e.count = c.enum_count ? c.enum_count : 1;
      for (int32_t i = 0; i < c.enum_count; i++)
        if (!strcmp(now, c.enum_names[i])) e.index = i;
      break;
    case ParamType::kColour:
      // The Channel Colours only; a custom colour is kept as "Custom".
      e.kind = UiEditor::kColour;
      e.count = kChannelColourCount;
      e.index = -1;
      snprintf(e.text, sizeof(e.text), "%s", now);
      for (int32_t i = 0; i < e.count; i++) {
        char hex[8];
        ColourText(ChannelColour(i + 1), hex, sizeof(hex));
        if (!strcmp(now, hex)) e.index = i;
      }
      break;
    case ParamType::kText:
    case ParamType::kIpAddress:
      e.kind = c.type == ParamType::kText ? UiEditor::kText : UiEditor::kIp;
      snprintf(e.text, sizeof(e.text), "%s", now);  // a secret starts blank
      e.max_len = c.type == ParamType::kText ? c.text_capacity - 1 : 15;
      if (e.max_len > sizeof(e.text) - 1) e.max_len = sizeof(e.text) - 1;
      break;
  }
  editor_ = e;
  mode_ = UiMode::kEdit;
}

void UiService::EditStep(int dir) {
  Editor &e = editor_;
  if (!e.text_like()) {
    if (e.index < 0)  // a custom colour: to Colour 1 or 8
      e.index = dir > 0 ? 0 : e.count - 1;
    else
      e.index = (e.index + dir + e.count) % e.count;  // wraps (#51 Q8)
    return;
  }
  const char *chars = e.kind == UiEditor::kIp ? kIpChars : kEditableChars;
  const size_t n = strlen(chars), len = strlen(e.text);
  if (e.cursor >= len) {  // past the end: a new character
    if (len >= e.max_len) return;
    e.text[len] = chars[dir > 0 ? 0 : n - 1];
    e.text[len + 1] = 0;
    return;
  }
  const char *at = strchr(chars, e.text[e.cursor]);
  if (!at || !*at) {  // not in the list: to its start (#51 Q9)
    e.text[e.cursor] = chars[0];
    return;
  }
  e.text[e.cursor] = chars[(static_cast<size_t>(at - chars) + n + dir) % n];
}

void UiService::EditRight() {
  Editor &e = editor_;
  const size_t len = strlen(e.text);
  e.cursor = e.cursor < len ? e.cursor + 1 : 0;
  // One past the end only while the text can grow
  if (e.cursor == len && len >= e.max_len) e.cursor = 0;
}

void UiService::EditDel() {
  Editor &e = editor_;
  const size_t len = strlen(e.text);
  if (e.cursor >= len) return;
  memmove(&e.text[e.cursor], &e.text[e.cursor + 1], len - e.cursor);
}

void UiService::EditorValue(char *buf, size_t size) const {
  const Editor &e = editor_;
  switch (e.kind) {
    case UiEditor::kNumber: {
      const double v = e.min + e.index * e.step;
      if (e.integer)
        snprintf(buf, size, "%" PRId32, static_cast<int32_t>(lround(v)));
      else
        snprintf(buf, size, "%.*f", e.decimals, v);
      return;
    }
    case UiEditor::kBoolean:
      snprintf(buf, size, "%s", e.index ? "ON" : "OFF");
      return;
    case UiEditor::kEnum:
      snprintf(buf, size, "%s", e.names ? e.names[e.index] : "");
      return;
    case UiEditor::kColour:
      if (e.index < 0)
        snprintf(buf, size, "%s", e.text);  // the custom colour, kept
      else
        ColourText(ChannelColour(e.index + 1), buf, size);
      return;
    case UiEditor::kText:
    case UiEditor::kIp:
      snprintf(buf, size, "%s", e.text);
      return;
    case UiEditor::kNone:
      break;
  }
  if (size) buf[0] = 0;
}

void UiService::EditSave() {
  char value[kConfigValueText];
  EditorValue(value, sizeof(value));
  const ConfigResult r = editor_.service->SetConfig(editor_.id, value);
  if (!r.ok) {  // OK returns to the editor, the value kept (#51 Q7)
    ShowDialog(UiDialog::kMessage, editor_.label, r.message);
    return;
  }
  mode_ = UiMode::kSelect;
  if (r.restart_required)
    ShowDialog(UiDialog::kRestart, editor_.label, kRestartText);
  else
    ShowDialog(UiDialog::kNone, "", "");  // redraws the list
}

void UiService::DrawEditor() {
  const Editor &e = editor_;
  // The box is the text editor's highlighted character, or a colour's swatch.
  if (e.kind == UiEditor::kColour) {
    constexpr int32_t kSwatchW = 40, kSwatchH = 24;
    const bool custom = e.index < 0;
    const lv_color_t c = custom ? lv_color_hex(static_cast<uint32_t>(
                                      strtoul(e.text + 1, nullptr, 16)))
                                : ChannelColour(e.index + 1);
    lv_obj_set_style_bg_color(edit_cursor_box_, c, LV_PART_MAIN);
    lv_obj_set_size(edit_cursor_box_, kSwatchW, kSwatchH);
    char name[16];
    if (custom)
      snprintf(name, sizeof(name), "  Custom");
    else
      snprintf(name, sizeof(name), "  Colour %d",
               static_cast<int>(e.index + 1));
    SetText(edit_before_, "");
    SetText(edit_cursor_, "");
    SetText(edit_after_, name);
    Show(edit_cursor_box_, true);
    return;
  }
  lv_obj_set_style_bg_color(edit_cursor_box_, ColourOrange(), LV_PART_MAIN);
  lv_obj_set_size(edit_cursor_box_, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
  if (e.text_like()) {
    const size_t len = strlen(e.text);
    char before[kConfigValueText], at[2] = " ";
    snprintf(before, sizeof(before), "%.*s", static_cast<int>(e.cursor),
             e.text);
    if (e.cursor < len) at[0] = e.text[e.cursor];
    SetText(edit_before_, before);
    SetText(edit_cursor_, at);
    SetText(edit_after_, e.cursor < len ? &e.text[e.cursor + 1] : "");
    Show(edit_cursor_box_, true);
    return;
  }
  char value[kConfigValueText + 8];
  EditorValue(value, sizeof(value));
  if (e.kind == UiEditor::kNumber && *e.unit) {
    const size_t n = strlen(value);
    snprintf(value + n, sizeof(value) - n, " %s", e.unit);
  }
  SetText(edit_before_, value);
  SetText(edit_after_, "");
  Show(edit_cursor_box_, false);
}

// ------------------------------------------------------------------ keys

void UiService::Keys(uint32_t now) {
  const uint8_t m = keys().Mask();
  if (m != raw_) {
    raw_ = m;
    raw_since_ = now;
  }
  if (raw_ != stable_ && now - raw_since_ >= kDebounceMs) {
    const uint8_t prev = stable_;
    stable_ = raw_;
    if (wait_release_) {
      if (!stable_) wait_release_ = false;
      return;
    }
    if (!active_) {
      const uint8_t down = stable_ & ~prev;
      for (int k = 1; k <= 4 && down; k++) {
        if (!(down & (1u << (k - 1)))) continue;
        active_ = k;
        active_binding_ = bindings_[k - 1];
        down_ms_ = last_key_ms_ = now;
        hold_fired_ = wake_only_ = false;
        hold_progress_ = 0;
        repeats_ = 0;
        dirty_ = true;
        if (app_page() && !legend_visible_ && dialog_ == UiDialog::kNone) {
          wake_only_ = true;  // the first press after hiding only shows it
          SetLegendVisible(true);
          LogAction("wake");
          KeyBlip();
        } else {
          // Blank cells are silent.
          if (active_binding_.click != Action::kNone ||
              active_binding_.hold != Action::kNone)
            KeyBlip();
          if (active_binding_.hold == Action::kNone)
            Run(active_binding_.click, k);
        }
        break;
      }
    } else if (!(stable_ & (1u << (active_ - 1)))) {
      last_key_ms_ = now;
      if (!wake_only_ && active_binding_.hold != Action::kNone && !hold_fired_)
        Run(active_binding_.click, active_);
      active_ = 0;
      hold_progress_ = 0;
      dirty_ = true;
    }
  }
  if (active_ && !wake_only_ && active_binding_.hold != Action::kNone &&
      !hold_fired_) {
    const uint32_t held = now - down_ms_;
    hold_progress_ = held * 100 / active_binding_.hold_ms;
    if (hold_progress_ > 99) hold_progress_ = 99;
    if (held >= active_binding_.hold_ms) {
      hold_fired_ = true;
      hold_progress_ = 0;
      Run(active_binding_.hold, active_);
    }
  }
  if (active_ && !wake_only_ && active_binding_.repeat) {
    const uint32_t held = now - down_ms_;
    const uint32_t due =
        held < kRepeatDelayMs ? 0 : 1 + (held - kRepeatDelayMs) / kRepeatMs;
    while (repeats_ < due && active_) {
      repeats_++;
      Run(active_binding_.click, active_);
    }
  }
  ShowHold(active_ ? 1u << (active_ - 1) : 0, hold_progress_);
}

// ---------------------------------------------------------------- popups

void UiService::OnWarning(void *self, const Warning &w, bool is_new) {
  // Runs in the raising task with the Warning list locked: just queue it.
  UiService &u = *static_cast<UiService *>(self);
  if (!is_new) return;
  if (u.config_.warning_beep) PlaySound(gte::Sound::kWarning, kWarningBlip);
  if (!u.popup_queue_) return;
  Popup p;
  p.code = w.code;
  p.message = w.message;
  snprintf(p.supplementary, sizeof(p.supplementary), "%s", w.supplementary);
  xQueueSend(static_cast<QueueHandle_t>(u.popup_queue_), &p, 0);
}

void UiService::Popups(uint32_t now) {
  Popup p;
  while (xQueueReceive(static_cast<QueueHandle_t>(popup_queue_), &p, 0) ==
         pdTRUE) {
    if (waiting_count_ < sizeof(waiting_) / sizeof(waiting_[0]))
      waiting_[waiting_count_++] = p;
    dirty_ = true;
  }
  UiState &s = ui_state();
  if (popup_up_ && now - popup_shown_ms_ >= kPopupMs) {
    popup_up_ = false;
    Show(popup_, false);
    UiStateBegin();
    if (s.popup_log_count)
      s.popup_log[(s.popup_log_count - 1) % kUiPopupLog].hidden_ms = now;
    UiStateEnd();
    dirty_ = true;
  }
  if (!popup_up_ && waiting_count_) {
    current_popup_ = waiting_[0];
    memmove(&waiting_[0], &waiting_[1], sizeof(Popup) * (waiting_count_ - 1));
    waiting_count_--;
    char code[24];
    snprintf(code, sizeof(code), "Warning %u", current_popup_.code);
    SetText(popup_text_[0], code);
    SetText(popup_text_[1], current_popup_.message);
    SetText(popup_text_[2], current_popup_.supplementary);
    Show(popup_, true);
    popup_up_ = true;
    popup_shown_ms_ = now;
    UiStateBegin();
    if (s.popup_log_count == kUiPopupLog) {
      memmove(&s.popup_log[0], &s.popup_log[1],
              sizeof(UiPopupLog) * (kUiPopupLog - 1));
      s.popup_log_count--;
    }
    s.popup_log[s.popup_log_count++] = {current_popup_.code, now, 0};
    UiCopy(s.popup[0], sizeof(s.popup[0]), code);
    UiCopy(s.popup[1], sizeof(s.popup[1]), current_popup_.message);
    UiCopy(s.popup[2], sizeof(s.popup[2]), current_popup_.supplementary);
    UiStateEnd();
    dirty_ = true;
  }
}

// Each icon from the same function as its Status Value (ui_service.h).
void UiService::Icons() {
  UiIcon next[kUiIcons] = {};
  auto set = [&next](UiIconSlot slot, bool on, uint32_t colour,
                     const char *text = "") {
    if (!on) return;
    UiIcon &icon = next[static_cast<size_t>(slot)];
    icon.shown = 1;
    icon.colour = colour;
    snprintf(icon.text, sizeof(icon.text), "%s", text);
  };
  set(UiIconSlot::kRemote, scpi().remote(), kIconWhite, "REM");
  set(UiIconSlot::kLogging, storage_service().application_logging(), kIconRed);
  set(UiIconSlot::kPc, StorageService::PcConnected(), kIconWhite);
  set(UiIconSlot::kEthernet, network().Online(), kIconWhite);
  const TimeSource source = CurrentTimeSource();
  // GNSS: the satellite glyph (text ""); NTP: the text (issue #88).
  set(UiIconSlot::kClock, source != TimeSource::kNone, kIconWhite,
      source == TimeSource::kGnss ? "" : "NTP");
  next[static_cast<size_t>(UiIconSlot::kSd)] =
      VolumeIcon(storage_service().volume(0).state());
  next[static_cast<size_t>(UiIconSlot::kUsbStick)] =
      VolumeIcon(storage_service().volume(1).state());
  // kTemperature: drawn by issue #52
  const uint32_t n = log().WarningCount();
  char count[4];
  snprintf(count, sizeof(count), "%u", static_cast<unsigned>(n));
  set(UiIconSlot::kWarnings, n > 0, kIconAmber, count);
  if (!memcmp(next, icons_, sizeof(next))) return;
  for (size_t i = 0; i < kUiIcons; i++) {
    const UiIcon &icon = next[i];
    if (!memcmp(&icon, &icons_[i], sizeof(icon))) continue;
    lv_obj_set_style_text_color(icon_label_[i], lv_color_hex(icon.colour),
                                LV_PART_MAIN);
    if (i == static_cast<size_t>(UiIconSlot::kClock) && icon.shown) {
      const bool satellite = !icon.text[0];
      lv_obj_set_style_text_font(
          icon_label_[i],
          satellite ? &gte_icon_font_12 : &lv_font_montserrat_10, LV_PART_MAIN);
      lv_label_set_text(icon_label_[i], satellite ? kSatellite : icon.text);
    }
    Show(icon_box_[i], icon.shown != 0);
  }
  SetText(warning_count_,
          next[static_cast<size_t>(UiIconSlot::kWarnings)].text);
  memcpy(icons_, next, sizeof(icons_));
  dirty_ = true;
}

// ---------------------------------------------------------------- dialog

void UiService::ShowDialog(UiDialog dialog, const char *title,
                           const char *text) {
  dialog_ = dialog;
  dialog_percent_ = -1;
  active_ = 0;  // whatever key is down belongs to what was there before
  wait_release_ = stable_ != 0;
  hold_progress_ = 0;
  last_key_ms_ = millis();
  SetText(dialog_title_, title);
  SetText(dialog_text_, text);
  Show(dialog_box_, dialog != UiDialog::kNone);
  Show(lv_obj_get_parent(dialog_bar_), dialog == UiDialog::kProgress);
  UiState &s = ui_state();
  UiStateBegin();
  UiCopy(s.dialog_text, sizeof(s.dialog_text), title);
  UiCopy(s.dialog_message, sizeof(s.dialog_message), text);
  UiStateEnd();
  if (dialog != UiDialog::kNone) SetLegendVisible(true);
  BuildRows();
  DrawRows();
  UpdateBindings();
  dirty_ = true;
}

// Remote operation starting or stopping (the SCPI Service's task changes it).
void UiService::PollRemote() {
  const bool remote = scpi().remote();
  const uint32_t starts = scpi().remote_starts();
  if (remote == remote_ && starts == remote_starts_) return;
  const bool started = starts != remote_starts_;
  remote_ = remote;
  remote_starts_ = starts;
  last_key_ms_ = millis();  // the legend shows for its full time after
  if (started) {
    // Cancelled without saving, back to browsing the same page
    mode_ = UiMode::kBrowse;
    if (dialog_ != UiDialog::kNone && dialog_ != UiDialog::kProgress)
      ShowDialog(UiDialog::kNone, "", "");
  }
  // A key already down belongs to what was there before, even one still
  // being debounced.
  active_ = 0;
  wait_release_ = stable_ != 0 || keys().Mask() != 0;
  hold_progress_ = 0;
  SetLegendVisible(true);
  BuildRows();
  DrawRows();
  UpdateBindings();
  dirty_ = true;
}

// An Update's question pops up as CORE's action would ask it, when nothing else
// is open (issue #94).
void UiService::PollUpdate() {
  const uint32_t seq = update().prompt_seq();
  BaseService *core = services().Get(ServiceId::kCore);
  // An Update pop-up still open is out of date once the Update moves on.
  const bool stale = dialog_ == UiDialog::kConfirm && core &&
                     confirming_service_ == core &&
                     Update::IsUpdateAction(confirming_.id);
  if (seq == update_prompt_seq_ || remote_ || active_ ||
      (dialog_ != UiDialog::kNone && !stale) || mode_ != UiMode::kBrowse)
    return;
  update_prompt_seq_ = seq;
  ServiceAction a;
  if (!core || !update().Prompt(&a)) {
    if (stale) ShowDialog(UiDialog::kNone, "", "");
    return;
  }
  confirming_ = a;
  confirming_service_ = core;
  ShowDialog(UiDialog::kConfirm, a.label, a.warning);
  LogAction("update");
}

// The progress overlay: up for as long as any Pending Operation runs.
void UiService::PollProgress() {
  PendingOperations::Info ops[PendingOperations::kSlots];
  const size_t n = operations().List(ops, PendingOperations::kSlots);
  if (!n) {
    if (dialog_ == UiDialog::kProgress) ShowDialog(UiDialog::kNone, "", "");
    return;
  }
  bool abortable = false, formatting = false;
  for (size_t i = 0; i < n; i++) {
    abortable |= ops[i].abortable;
    formatting |= !ops[i].abortable;  // only a Format can't be cancelled
  }
  // One alone: its name above, its percentage and a bar. Several: a line each.
  char title[PendingOperations::kNameSize + 4];
  char text[128] = "";
  int percent = -1;
  if (n == 1) {
    snprintf(title, sizeof(title), "%s", ops[0].name);
    percent = ops[0].progress;
    if (percent >= 0) snprintf(text, sizeof(text), "%d %%", percent);
  } else {
    snprintf(title, sizeof(title), "%u operations", static_cast<unsigned>(n));
    constexpr size_t kLines = 4;
    size_t used = 0;
    for (size_t i = 0; i < n && used < sizeof(text); i++) {
      const char *sep = i ? "\n" : "";
      if (i == kLines - 1 && n > kLines) {
        snprintf(text + used, sizeof(text) - used, "%sand %u more", sep,
                 static_cast<unsigned>(n - i));
        break;
      }
      if (ops[i].progress >= 0)
        used += snprintf(text + used, sizeof(text) - used, "%s%s  %d %%", sep,
                         ops[i].name, ops[i].progress);
      else
        used += snprintf(text + used, sizeof(text) - used, "%s%s", sep,
                         ops[i].name);
    }
  }
  bool fresh = false;
  if (dialog_ != UiDialog::kProgress ||
      strcmp(lv_label_get_text(dialog_title_), title)) {
    ShowDialog(UiDialog::kProgress, title, "");
    fresh = true;
  }
  if (abortable != progress_abortable_ || formatting != progress_formatting_) {
    progress_abortable_ = abortable;
    progress_formatting_ = formatting;
    UpdateBindings();
  }
  if (!fresh && percent == dialog_percent_ &&
      !strcmp(lv_label_get_text(dialog_text_), text))
    return;
  dialog_percent_ = percent;
  SetText(dialog_text_, text);
  Show(lv_obj_get_parent(dialog_bar_), percent >= 0);
  lv_obj_set_width(dialog_bar_,
                   kDialogBarW * (percent < 0 ? 0 : percent) / 100);
  UiState &s = ui_state();
  UiStateBegin();
  UiCopy(s.dialog_message, sizeof(s.dialog_message), text);
  UiStateEnd();
  dirty_ = true;
}

// ------------------------------------------------------------------ poll

void UiService::PublishState() {
  if (!dirty_) return;
  dirty_ = false;
  UiState &s = ui_state();
  const Page &p = page();
  UiStateBegin();
  s.screen = UiScreen::kPage;
  s.page_index = current_;
  s.page_count = page_count_;
  s.page_kind = p.kind;
  s.page_changed_ms = page_changed_ms_;
  s.page_changes = page_changes_;
  s.mode = mode_;
  s.selected = selected_;
  s.scroll = scroll_;
  s.row_count = row_count_;
  s.visible_rows = kVisibleRows;
  s.last_key_ms = last_key_ms_;
  s.popup_code = popup_up_ ? current_popup_.code : 0;
  s.popup_shown_ms = popup_shown_ms_;
  s.popup_queue = waiting_count_;
  memcpy(s.icons, icons_, sizeof(s.icons));
  s.dialog = dialog_;
  s.dialog_percent = dialog_percent_ < 0 ? 0 : dialog_percent_;
  s.rows_changed_ms = rows_changed_ms_;
  UiCopy(s.title, sizeof(s.title), PageTitle());
  const bool editing = mode_ == UiMode::kEdit;
  s.edit_kind = editing ? editor_.kind : UiEditor::kNone;
  s.edit_cursor = editing ? editor_.cursor : 0;
  UiCopy(s.edit_id, sizeof(s.edit_id), editing ? editor_.id : "");
  char value[kConfigValueText] = "";
  if (editing) EditorValue(value, sizeof(value));
  UiCopy(s.edit_text, sizeof(s.edit_text), value);
  UiCopy(s.status_text, sizeof(s.status_text), status_text_);
  for (int i = 0; i < row_count_; i++)
    memcpy(s.rows[i], row_text_[i], sizeof(s.rows[0]));
  UiStateEnd();
}

void UiService::Poll() {
  if (!started_) return;
  const uint32_t now = millis();
  Popups(now);
  PollProgress();
  PollRemote();
  PollUpdate();
  Keys(now);
  if (app_page() && legend_visible_ && !active_ && dialog_ == UiDialog::kNone &&
      !remote_ && now - last_key_ms_ >= kLegendHideMs) {
    SetLegendVisible(false);
    dirty_ = true;
  }
  if (now - last_refresh_ms_ >= kRefreshMs) {
    last_refresh_ms_ = now;
    BuildRows();
    if (dirty_) DrawRows();
    UpdateBindings();
    Icons();
  }
  if (app_page() && now - last_app_refresh_ms_ >= kAppRefreshMs) {
    last_app_refresh_ms_ = now;
    page().app->Refresh();
  }
  PublishState();
  ui_state().now_ms = now;
}

}  // namespace gte
