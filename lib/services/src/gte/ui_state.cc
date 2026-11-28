#include "gte/ui_state.h"

#include <Arduino.h>

#include <cstdio>
#include <cstring>

namespace gte {

void UiStateReset() {
  memset(&ui_state(), 0, sizeof(UiState));
  ui_state().magic = kUiStateMagic;
}

void UiStateBegin() {
  UiState &s = ui_state();
  s.seq = s.seq | 1u;
  __DMB();
}

void UiStateEnd() {
  UiState &s = ui_state();
  s.changed_ms = millis();
  s.now_ms = s.changed_ms;
  __DMB();
  s.seq = (s.seq | 1u) + 1u;
}

void UiCopy(char *dst, size_t size, const char *src) {
  snprintf(dst, size, "%s", src ? src : "");
}

void UiBootLine(const char *text) {
  UiState &s = ui_state();
  UiStateBegin();
  UiCopy(s.status_text, sizeof(s.status_text), text);
  if (s.boot_line_count < kUiBootLines) {
    UiCopy(s.boot_lines[s.boot_line_count], sizeof(s.boot_lines[0]), text);
    s.boot_line_ms[s.boot_line_count] = millis();
    s.boot_line_count++;
  }
  UiStateEnd();
}

void UiAction(const char *name) {
  // Called inside the caller's UiStateBegin/End. Keeps the latest
  // kUiActionLog actions.
  UiState &s = ui_state();
  if (s.action_count == kUiActionLog) {
    memmove(s.actions[0], s.actions[1],
            sizeof(s.actions[0]) * (kUiActionLog - 1));
    s.action_count--;
  }
  UiCopy(s.actions[s.action_count], sizeof(s.actions[0]), name);
  s.action_count++;
}

}  // namespace gte
