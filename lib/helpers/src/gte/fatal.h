// Fatal Errors (issues #9, #10, #19): the device stops normal operation. The
// raising code suspends the scheduler and masks interrupts, calls every
// Pending Operation's teardown (issue #72), then loops: the
// error is printed on the debug UART at once and every 2 s after (polled, no
// interrupts), the red LED blinks at 0.5 Hz (with the Buzzer, if its
// errorBeep is ON), and the IWDG keeps being fed so
// the board never reboots itself.
//
// The one way out short of a power cycle (issue #50): holding Soft Key 4 for
// 3 s restarts the device, unless the Service that owns the Error Code has
// registered a restart check that refuses for now (the critical temperature
// Fatal Error, until the board has cooled below the warning temperature: #52).
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/error_code.h"

namespace gte {

constexpr uint32_t kFatalRestartHoldMs = 3000;

// The LCD's Fatal Error screen, registered by the Display Service. Both run
// with interrupts masked: Draw once before the loop, Update whenever the
// Restart key's state changes. `label` is "Restart" or "Blocked", `percent`
// the hold progress, `reason` why a restart is blocked ("" if it isn't).
struct FatalScreen {
  void (*draw)(const char *source, const ErrorCode &code,
               const char *supplementary) = nullptr;
  void (*update)(const char *label, uint32_t percent,
                 const char *reason) = nullptr;
};
void SetFatalScreen(const FatalScreen &screen);

// The Buzzer on the Fatal Error screen, registered by the UI Service (issue
// #51): called with false as soon as the Fatal Error is raised, so whatever was
// playing stops, then in step with the red LED (true while it's lit). Runs with
// interrupts masked.
using FatalTone = void (*)(bool on);
void SetFatalTone(FatalTone tone);

// May the device restart from Fatal Error `code` now? Return false, with a
// short reason, to refuse. Runs about once a second with interrupts masked and
// the scheduler stopped, so it may only use polled hardware access.
using RestartCheck = bool (*)(char *reason, size_t reason_size);
void SetRestartCheck(uint16_t code, RestartCheck check);

// During an Update's Trial (issue #94): called once the Fatal Error has been
// on screen for `after_ms`, with interrupts masked, to roll back. It doesn't
// return. nullptr: none (the Fatal Error stays until a restart).
using FatalRollback = void (*)(uint16_t code);
void SetFatalRollback(FatalRollback rollback, uint32_t after_ms);

[[noreturn]] void Fatal(const char *source, const ErrorCode &code,
                        const char *supplementary = nullptr);

}  // namespace gte
