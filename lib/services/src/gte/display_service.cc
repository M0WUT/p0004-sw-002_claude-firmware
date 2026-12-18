#include "gte/display_service.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>

#include <cstdio>
#include <cstring>

#include "generated/version.h"
#include "gte/fatal.h"
#include "gte/gte.h"
#include "gte/logos.h"
#include "gte/tft.h"
#include "gte/ui_service.h"
#include "gte/ui_state.h"

namespace gte {

lv_color_t ColourBackground() { return lv_color_hex(0x080808); }
lv_color_t ColourOrange() { return lv_color_hex(0xE1970C); }
lv_color_t ColourAmber() { return lv_palette_main(LV_PALETTE_AMBER); }
lv_color_t ColourRed() { return lv_palette_main(LV_PALETTE_RED); }

lv_color_t ChannelColour(int channel) {
  // Orange, then LVGL's LIGHT_BLUE, LIGHT_GREEN, PINK, YELLOW and PURPLE, mint
  // (Material's TEAL A400, which LVGL's palette lacks) and LVGL's INDIGO.
  static constexpr uint32_t kChannels[kChannelColourCount] = {
      0xE1970C, 0x03A9F4, 0x8BC34A, 0xE91E63,
      0xFFEB3B, 0x9C27B0, 0x1DE9B6, 0x3F51B5};
  int i = (channel - 1) % kChannelColourCount;  // 0 to 7, wrapping both ways
  if (i < 0) i += kChannelColourCount;
  return lv_color_hex(kChannels[i]);
}

void ColourText(lv_color_t c, char *buf, size_t size) {
  snprintf(buf, size, "#%02X%02X%02X", c.red, c.green, c.blue);
}

namespace {

// sw-001's panel settings: the controller is 240 x 320 portrait; this 170-line
// glass sits 35 lines in, and is used rotated to landscape.
constexpr uint16_t kGapX = 0, kGapY = 0x23;
constexpr size_t kBufferLines = 34;  // 1/5 screen: 21,760 B per buffer
constexpr size_t kBufferBytes = Tft::kWidth * kBufferLines * 2;
constexpr uint32_t kFullFrame = Tft::kWidth * Tft::kHeight;
static_assert(kFullFrame * 2 <= ram::kShadowFramebuffer.size,
              "the shadow framebuffer holds a whole frame");

// In AXI SRAM (.bss), where DMA1 can read them; aligned to the D-cache line.
alignas(32) uint8_t g_buf1[kBufferBytes];
alignas(32) uint8_t g_buf2[kBufferBytes];

volatile TaskHandle_t g_flush_waiter = nullptr;
lv_area_t g_area;  // the area being flushed
uint32_t g_refresh_start_us = 0;
uint32_t g_refresh_pixels = 0;  // pixels flushed in this refresh
volatile bool g_last_area = false;
volatile bool g_first_frame_pending = true;

uint32_t TickMs() { return millis(); }

bool SchedulerRunning() {
  return xTaskGetSchedulerState() == taskSCHEDULER_RUNNING;
}

// From the SPI interrupt (DMA), or inline (polled).
void FlushDone() {
  UiState &s = ui_state();
  s.dma_errors = tft().dma_errors();
  if (g_last_area && g_refresh_pixels >= kFullFrame) {
    s.full_frame_us = micros() - g_refresh_start_us;
    s.full_frames = s.full_frames + 1;
    if (g_first_frame_pending) {
      g_first_frame_pending = false;
      s.first_frame_ms = millis();
    }
  }
  lv_display_flush_ready(display().display());
  TaskHandle_t w = g_flush_waiter;
  if (w && __get_IPSR()) {
    BaseType_t woken = pdFALSE;
    vTaskNotifyGiveFromISR(w, &woken);
    portYIELD_FROM_ISR(woken);
  }
}

void SendCommand(lv_display_t *, const uint8_t *cmd, size_t cmd_size,
                 const uint8_t *param, size_t param_size) {
  tft().Command(cmd, cmd_size, param, param_size);
}

void SendColour(lv_display_t *disp, const uint8_t *cmd, size_t cmd_size,
                uint8_t *param, size_t param_size) {
  UiState &s = ui_state();
#ifdef GTE_TEST_HOOKS
  // The shadow framebuffer: what the panel is being sent (big-endian RGB565).
  uint8_t *shadow = reinterpret_cast<uint8_t *>(kShadowAddr);
  const int32_t w = lv_area_get_width(&g_area);
  for (int32_t y = g_area.y1; y <= g_area.y2; y++) {
    if (y < 0 || y >= Tft::kHeight || g_area.x1 < 0 || g_area.x2 >= Tft::kWidth)
      continue;
    memcpy(shadow + (y * Tft::kWidth + g_area.x1) * 2,
           param + (y - g_area.y1) * w * 2, w * 2);
  }
#endif
  g_refresh_pixels += lv_area_get_size(&g_area);
  g_last_area = lv_display_flush_is_last(disp);
  const bool dma = SchedulerRunning();
  s.flushes = s.flushes + 1;
  if (dma) s.dma_flushes = s.dma_flushes + 1;
  tft().Pixels(cmd, cmd_size, param, param_size, dma);
#ifdef GTE_TEST_HOOKS
  if (dma && display().fatal_in_flush_) display().fatal_in_flush_();
#endif
}

void WaitForFlush(lv_display_t *) {
  if (!SchedulerRunning()) {
    while (tft().busy()) {
    }
    return;
  }
  g_flush_waiter = xTaskGetCurrentTaskHandle();
  while (tft().busy()) ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(5));
  g_flush_waiter = nullptr;
}

void OnDisplayEvent(lv_event_t *e) {
  switch (lv_event_get_code(e)) {
    case LV_EVENT_REFR_START:
      g_refresh_start_us = micros();
      g_refresh_pixels = 0;
      break;
    case LV_EVENT_FLUSH_START:
      g_area = *static_cast<lv_area_t *>(lv_event_get_param(e));
      break;
    default:
      break;
  }
}

// ---- The Fatal Error screen: drawn straight from Montserrat's glyph data with
// polled SPI, because the task that was inside LVGL may have been stopped
// anywhere.

struct TextLine {
  const lv_font_t *font;
  uint16_t colour;  // RGB565
  int16_t x, y;
  const char *text;
  size_t len;
};

uint16_t To565(lv_color_t c) {
  return static_cast<uint16_t>(((c.red >> 3) << 11) | ((c.green >> 2) << 5) |
                               (c.blue >> 3));
}

uint16_t Blend(uint16_t fg, uint16_t bg, uint8_t a) {  // a: 0-15
  auto mix = [a](uint32_t f, uint32_t b) {
    return (f * a + b * (15 - a)) / 15;
  };
  uint32_t r = mix(fg >> 11, bg >> 11);
  uint32_t g = mix((fg >> 5) & 0x3F, (bg >> 5) & 0x3F);
  uint32_t b = mix(fg & 0x1F, bg & 0x1F);
  return static_cast<uint16_t>((r << 11) | (g << 5) | b);
}

const lv_font_fmt_txt_glyph_dsc_t *Glyph(const lv_font_t *font, char c) {
  // The built-in Montserrat fonts map ASCII 0x20-0x7E as glyphs 1-95.
  const auto *f = static_cast<const lv_font_fmt_txt_dsc_t *>(font->dsc);
  if (c < 0x20 || c > 0x7E) c = '?';
  const auto &cmap = f->cmaps[0];
  uint32_t gid =
      cmap.glyph_id_start + (static_cast<uint8_t>(c) - cmap.range_start);
  return &f->glyph_dsc[gid];
}

int TextWidth(const lv_font_t *font, const char *s, size_t n) {
  int w = 0;
  for (size_t i = 0; i < n; i++) w += Glyph(font, s[i])->adv_w;
  return (w + 8) / 16;
}

// Greedy word wrap of `text` into lines at most `width` px wide.
size_t Wrap(const lv_font_t *font, uint16_t colour, int x, int y, int width,
            const char *text, TextLine *out, size_t max) {
  size_t n = 0;
  const int line_h = font->line_height;
  while (*text && n < max) {
    size_t len = strlen(text), fit = 0, last_space = 0;
    while (fit < len && TextWidth(font, text, fit + 1) <= width) {
      if (text[fit] == ' ') last_space = fit;
      fit++;
    }
    if (fit < len && last_space) fit = last_space;
    out[n++] = {font, colour, static_cast<int16_t>(x), static_cast<int16_t>(y),
                text, fit};
    text += fit;
    while (*text == ' ') text++;
    y += line_h;
  }
  return n;
}

void DrawText(const TextLine &l, uint16_t bg, uint16_t *strip, int sy, int sh) {
  const auto *f = static_cast<const lv_font_fmt_txt_dsc_t *>(l.font->dsc);
  int pen = l.x * 16;
  for (size_t i = 0; i < l.len; i++) {
    const auto *g = Glyph(l.font, l.text[i]);
    const int gx = pen / 16 + g->ofs_x;
    const int gy =
        l.y + (l.font->line_height - l.font->base_line) - g->box_h - g->ofs_y;
    const uint8_t *bm = f->glyph_bitmap + g->bitmap_index;
    for (int r = 0; r < g->box_h; r++) {
      const int y = gy + r;
      if (y < sy || y >= sy + sh) continue;
      for (int c = 0; c < g->box_w; c++) {
        const int x = gx + c;
        if (x < 0 || x >= Tft::kWidth) continue;
        const uint32_t bit = (r * g->box_w + c) * 4;
        const uint8_t a = (bm[bit / 8] >> (bit % 8 ? 0 : 4)) & 0x0F;
        if (a) strip[(y - sy) * Tft::kWidth + x] = Blend(l.colour, bg, a);
      }
    }
    pen += g->adv_w;
  }
}

// What the Fatal Error screen shows, kept so the bottom band (the blocked
// reason and the Restart key's legend cell) can be redrawn on its own.
struct FatalView {
  TextLine lines[12];
  size_t count = 0;
  char reason[64] = "";
  const char *label = "Restart";
  uint32_t percent = 0;
};
FatalView g_fatal;

constexpr int kFatalReasonY = 116;  // the "Restart blocked: ..." line
constexpr int kFatalLegendY = Tft::kHeight - UiService::kLegendH;
constexpr int kFatalCellX = 3 * 80;  // Soft Key 4's cell

void FillRect(uint16_t *strip, int sy, int sh, int x0, int y0, int x1, int y1,
              uint16_t colour) {
  for (int y = y0 > sy ? y0 : sy; y < y1 && y < sy + sh; y++)
    for (int x = x0; x < x1; x++) strip[(y - sy) * Tft::kWidth + x] = colour;
}

// Draw rows [y0, y1) of the Fatal Error screen, in strips, polled.
void FatalRender(int y0, int y1) {
  const uint16_t bg = To565(lv_color_hex(0x1A0000));
  const uint16_t red = To565(ColourRed());
  const uint16_t orange = To565(ColourOrange());
  const uint16_t legend_bg = To565(lv_color_hex(0x161616));
  const uint16_t grey = To565(lv_palette_main(LV_PALETTE_GREY));
  const uint16_t amber = To565(ColourAmber());
  const bool held = g_fatal.percent > 0;
  const uint16_t cell_bg = held ? orange : legend_bg;

  TextLine extra[3];
  size_t n_extra = 0;
  if (*g_fatal.reason)
    extra[n_extra++] = {
        &lv_font_montserrat_14, amber,          12,
        kFatalReasonY,          g_fatal.reason, strlen(g_fatal.reason)};
  const lv_font_t *f14 = &lv_font_montserrat_14;
  const int lw = TextWidth(f14, g_fatal.label, strlen(g_fatal.label));
  extra[n_extra++] = {f14,
                      held ? bg : orange,
                      static_cast<int16_t>(kFatalCellX + (80 - lw) / 2),
                      kFatalLegendY + 3,
                      g_fatal.label,
                      strlen(g_fatal.label)};
  static const char kHold[] = "hold 3 s";
  const lv_font_t *f10 = &lv_font_montserrat_10;
  const int hw = TextWidth(f10, kHold, strlen(kHold));
  extra[n_extra++] = {f10,
                      held ? bg : grey,
                      static_cast<int16_t>(kFatalCellX + (80 - hw) / 2),
                      kFatalLegendY + 15,
                      kHold,
                      strlen(kHold)};

  uint16_t *strip = reinterpret_cast<uint16_t *>(g_buf1);
  for (int sy = y0; sy < y1; sy += kBufferLines) {
    const int sh = sy + static_cast<int>(kBufferLines) > y1
                       ? y1 - sy
                       : static_cast<int>(kBufferLines);
    for (int y = 0; y < sh; y++) {
      for (int x = 0; x < Tft::kWidth; x++) {
        const int yy = sy + y;
        const bool border =
            x < 2 || x >= Tft::kWidth - 2 || yy < 2 || yy >= Tft::kHeight - 2;
        strip[y * Tft::kWidth + x] = border ? red : bg;
      }
    }
    for (size_t i = 0; i < g_fatal.count; i++)
      if (g_fatal.lines[i].y + g_fatal.lines[i].font->line_height <=
          (*g_fatal.reason ? kFatalReasonY : kFatalLegendY))
        DrawText(g_fatal.lines[i], bg, strip, sy, sh);
    // The legend: only Soft Key 4's cell is labelled.
    FillRect(strip, sy, sh, 0, kFatalLegendY, Tft::kWidth, Tft::kHeight,
             legend_bg);
    FillRect(strip, sy, sh, 0, kFatalLegendY, Tft::kWidth, kFatalLegendY + 1,
             orange);
    FillRect(strip, sy, sh, kFatalCellX, kFatalLegendY + 1, Tft::kWidth,
             Tft::kHeight, cell_bg);
    FillRect(strip, sy, sh, kFatalCellX, kFatalLegendY + 1, kFatalCellX + 1,
             Tft::kHeight, To565(lv_color_hex(0x2A2A2A)));
    if (held)
      FillRect(strip, sy, sh, kFatalCellX, Tft::kHeight - 2,
               kFatalCellX + 80 * static_cast<int>(g_fatal.percent) / 100,
               Tft::kHeight, 0xFFFF);
    for (size_t i = 0; i < n_extra; i++)
      DrawText(extra[i], i + 1 == n_extra || i + 2 == n_extra ? cell_bg : bg,
               strip, sy, sh);
    // To big-endian, as the panel (and the shadow) take it.
    for (int i = 0; i < sh * Tft::kWidth; i++)
      strip[i] = static_cast<uint16_t>((strip[i] >> 8) | (strip[i] << 8));
#ifdef GTE_TEST_HOOKS
    memcpy(reinterpret_cast<uint8_t *>(kShadowAddr) + sy * Tft::kWidth * 2,
           strip, sh * Tft::kWidth * 2);
#endif
    const uint16_t x1 = kGapX, x2 = kGapX + Tft::kWidth - 1;
    const uint16_t ya = kGapY + sy, yb = kGapY + sy + sh - 1;
    const uint8_t caset[] = {0x2A}, raset[] = {0x2B}, ramwr[] = {0x2C};
    const uint8_t cols[] = {
        static_cast<uint8_t>(x1 >> 8), static_cast<uint8_t>(x1),
        static_cast<uint8_t>(x2 >> 8), static_cast<uint8_t>(x2)};
    const uint8_t rows[] = {
        static_cast<uint8_t>(ya >> 8), static_cast<uint8_t>(ya),
        static_cast<uint8_t>(yb >> 8), static_cast<uint8_t>(yb)};
    tft().Command(caset, 1, cols, 4);
    tft().Command(raset, 1, rows, 4);
    tft().Pixels(ramwr, 1, reinterpret_cast<uint8_t *>(strip),
                 sh * Tft::kWidth * 2, false);
  }
}

void FatalDraw(const char *source, const ErrorCode &code,
               const char *supplementary) {
  (void)source;
  tft().AbortForFatal();
  UiState &s = ui_state();
  UiStateBegin();
  s.screen = UiScreen::kFatal;
  snprintf(s.fatal[0], sizeof(s.fatal[0]), "Fatal Error %u", code.code);
  UiCopy(s.fatal[1], sizeof(s.fatal[1]), code.message);
  UiCopy(s.fatal[2], sizeof(s.fatal[2]), supplementary);
  s.legend_visible = 1;
  for (int i = 0; i < 4; i++) {
    UiCopy(s.legend[i], sizeof(s.legend[i]), i == 3 ? "Restart" : "");
    UiCopy(s.legend_hold[i], sizeof(s.legend_hold[i]),
           i == 3 ? "hold 3 s" : "");
  }
  s.status_text[0] = 0;
  memset(s.icons, 0, sizeof(s.icons));  // no Icon Window (issue #71)
  s.popup_code = 0;
  s.held_key = 0;
  s.hold_progress = 0;
  UiStateEnd();

  const uint16_t white = 0xFFFF;
  const uint16_t dim = To565(lv_palette_main(LV_PALETTE_GREY));
  size_t n = 0;
  TextLine *lines = g_fatal.lines;
  lines[n++] = {&lv_font_montserrat_16, To565(ColourRed()), 12, 10, s.fatal[0],
                strlen(s.fatal[0])};
  n += Wrap(&lv_font_montserrat_16, white, 12, 36, 296, code.message, lines + n,
            6);
  if (supplementary && *supplementary)
    n += Wrap(&lv_font_montserrat_14, dim, 12,
              lines[n - 1].y + 2 * lv_font_montserrat_16.line_height, 296,
              supplementary, lines + n, 12 - n);
  g_fatal.count = n;
  FatalRender(0, Tft::kHeight);
  if (!tft().backlight()) tft().SetBacklight(100);
}

void FatalUpdate(const char *label, uint32_t percent, const char *reason) {
  g_fatal.label = label;
  g_fatal.percent = percent;
  if (*reason)
    snprintf(g_fatal.reason, sizeof(g_fatal.reason), "Restart blocked: %s",
             reason);
  else
    g_fatal.reason[0] = 0;
  FatalRender(kFatalReasonY - 2, Tft::kHeight);
  UiState &s = ui_state();
  UiStateBegin();
  UiCopy(s.legend[3], sizeof(s.legend[3]), label);
  UiCopy(s.status_text, sizeof(s.status_text), g_fatal.reason);
  s.held_key = percent ? 4 : 0;
  s.hold_progress = percent;
  UiStateEnd();
}

lv_obj_t *NewScreen() {
  lv_obj_t *scr = lv_obj_create(nullptr);
  lv_obj_set_style_bg_color(scr, ColourBackground(), LV_PART_MAIN);
  lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, LV_PART_MAIN);
  lv_obj_set_scrollable(scr, false);
  return scr;
}

lv_obj_t *WhiteLabel(lv_obj_t *parent) {
  lv_obj_t *l = lv_label_create(parent);
  lv_obj_set_style_text_color(l, lv_color_white(), LV_PART_MAIN);
  lv_label_set_text(l, "");
  return l;
}

}  // namespace

static DisplayService g_display;
DisplayService &display() { return g_display; }

void DisplayService::Begin() {
  UiStateReset();
  tft().Begin();
  tft().SetDoneCallback(FlushDone);
  lv_init();
  lv_tick_set_cb(TickMs);
  display_ = lv_st7789_create(Tft::kHeight, Tft::kWidth, LV_LCD_FLAG_NONE,
                              SendCommand, SendColour);
  lv_st7789_set_gap(display_, kGapX, kGapY);
  lv_st7789_set_invert(display_, true);
  lv_display_set_rotation(display_, LV_DISPLAY_ROTATION_90);
  lv_display_set_buffers(display_, g_buf1, g_buf2, kBufferBytes,
                         LV_DISPLAY_RENDER_MODE_PARTIAL);
  lv_display_set_flush_wait_cb(display_, WaitForFlush);
  lv_display_add_event_cb(display_, OnDisplayEvent, LV_EVENT_REFR_START,
                          nullptr);
  lv_display_add_event_cb(display_, OnDisplayEvent, LV_EVENT_FLUSH_START,
                          nullptr);
  FatalScreen fatal;
  fatal.draw = FatalDraw;
  fatal.update = FatalUpdate;
  SetFatalScreen(fatal);

  // sw-001's startup screen: magic numbers, as its layout never changes.
  startup_ = NewScreen();
  lv_obj_t *logo = lv_image_create(startup_);
  lv_image_set_src(logo, &kM0wutLogo);
  lv_obj_set_style_image_recolor(logo, lv_color_white(), LV_PART_MAIN);
  lv_obj_set_style_image_recolor_opa(logo, LV_OPA_COVER, LV_PART_MAIN);
  lv_obj_align(logo, LV_ALIGN_TOP_LEFT, 7, 10);
  lv_obj_t *gte = lv_image_create(startup_);
  lv_image_set_src(gte, &kGteLogo);
  lv_obj_set_style_image_recolor(gte, ColourOrange(), LV_PART_MAIN);
  lv_obj_set_style_image_recolor_opa(gte, LV_OPA_COVER, LV_PART_MAIN);
  lv_obj_align(gte, LV_ALIGN_TOP_RIGHT, -7, 10);
  // An Instrument version is up to 43 characters (ImageInfo), then the time
  char version[72];
  snprintf(version, sizeof(version), "%s       %s", GTE_INSTRUMENT_VERSION,
           BUILD_TIMESTAMP);
  lv_obj_t *ver = WhiteLabel(startup_);
  lv_label_set_text(ver, version);
  lv_obj_align(ver, LV_ALIGN_BOTTOM_MID, 0, -25);
  boot_label_ = WhiteLabel(startup_);
  lv_obj_align(boot_label_, LV_ALIGN_BOTTOM_MID, 0, -7);

  prompt_ = NewScreen();
  prompt_label_ = WhiteLabel(prompt_);
  lv_label_set_long_mode(prompt_label_, LV_LABEL_LONG_MODE_WRAP);
  lv_obj_set_width(prompt_label_, Tft::kWidth - 16);
  lv_obj_align(prompt_label_, LV_ALIGN_TOP_LEFT, 8, 8);

  ui().CreateWidgets();
  lv_screen_load(startup_);

  UiState &s = ui_state();
  UiStateBegin();
  s.screen = UiScreen::kStartup;
  UiCopy(s.version, sizeof(s.version), version);
  UiStateEnd();

  Refresh();  // the first full frame, then the backlight
  tft().SetBacklight(100);
  UiStateBegin();
  s.backlight_on_ms = millis();
  s.backlight_percent = 100;
  UiStateEnd();
  BootLine("By Dan M0WUT");
}

void DisplayService::Refresh() { lv_refr_now(display_); }

void DisplayService::BootLine(const char *text) {
  lv_label_set_text(boot_label_, text);
  UiBootLine(text);
  Refresh();
}

void DisplayService::BootPrompt(const char *message, int key, const char *label,
                                uint32_t hold_ms) {
  lv_label_set_text(prompt_label_, message);
  const char *labels[4] = {"", "", "", ""};
  const char *holds[4] = {"", "", "", ""};
  char hold[16];
  snprintf(hold, sizeof(hold), "hold %u s",
           static_cast<unsigned>(hold_ms / 1000));
  labels[key - 1] = label;
  holds[key - 1] = hold;
  ui().SetLegend(labels, holds);
  ui().SetLegendVisible(true);
  lv_screen_load(prompt_);
  UiState &s = ui_state();
  UiStateBegin();
  s.screen = UiScreen::kPrompt;
  UiCopy(s.status_text, sizeof(s.status_text), message);
  UiStateEnd();
  Refresh();
}

void DisplayService::BootFactoryReset(uint32_t hold_ms) {
  BootPrompt("Factory Reset: keep holding Soft Keys 1+4", 4, "Reset", hold_ms);
  const char *labels[4] = {"Reset", "", "", "Reset"};
  char hold[16];
  snprintf(hold, sizeof(hold), "hold %u s",
           static_cast<unsigned>(hold_ms / 1000));
  const char *holds[4] = {hold, "", "", hold};
  ui().SetLegend(labels, holds);
  UiStateBegin();
  ui_state().screen = UiScreen::kFactoryReset;
  UiStateEnd();
  Refresh();
}

void DisplayService::BootHold(uint8_t keys, uint32_t held_ms,
                              uint32_t hold_ms) {
  uint32_t pct = hold_ms ? held_ms * 100 / hold_ms : 0;
  if (pct > 100) pct = 100;
  ui().ShowHold(keys, pct);
  Refresh();
}

void DisplayService::BootEndPrompt() {
  ui().ShowHold(0, 0);
  ui().SetLegendVisible(false);
  lv_screen_load(startup_);
  UiStateBegin();
  ui_state().screen = UiScreen::kStartup;
  UiStateEnd();
  Refresh();
}

void DisplayService::Initialise() {
  tft().SetBacklight(static_cast<uint8_t>(config_.backlight));
  UiStateBegin();
  ui_state().backlight_percent = config_.backlight;
  UiStateEnd();
}

void DisplayService::Tick() {
  UiState &s = ui_state();
  if (s.backlight_percent != static_cast<uint32_t>(config_.backlight)) {
    UiStateBegin();
    s.backlight_percent = config_.backlight;
    UiStateEnd();
  }
  ui().Poll();
  lv_timer_handler();
}

void DisplayService::DeclareConfig(ConfigList *list) {
  list->Integer("backlight", "Backlight", &config_.backlight, 5, 100, 1, "%");
}

void DisplayService::OnConfigChanged(const char *id) {
  // Runs in the setting task: the timer is safe to touch from any task. The
  // state block catches up in Tick().
  if (strcmp(id, "backlight") == 0)
    tft().SetBacklight(static_cast<uint8_t>(config_.backlight));
}

void DisplayService::GetStatus(StatusList *list) {
  const UiState &s = ui_state();
  list->Number("frameTime", "Frame time", s.full_frame_us / 1000.0f, 1, "ms");
  list->Integer("flushErrors", "Flush errors", s.dma_errors);
}

}  // namespace gte
