#include "gte/fatal.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>

#include <cstdio>
#include <cstring>

#include "gte/config_storage.h"
#include "gte/gte.h"
#include "gte/logging_helper.h"
#include "gte/soft_keys.h"
#include "gte/time_helper.h"
#include "gte/watchdog.h"

namespace gte {

static FatalScreen g_screen;
void SetFatalScreen(const FatalScreen &screen) { g_screen = screen; }

struct RestartCheckEntry {
  uint16_t code;
  RestartCheck check;
};
static RestartCheckEntry g_checks[8];
static size_t g_check_count = 0;

void SetRestartCheck(uint16_t code, RestartCheck check) {
  for (size_t i = 0; i < g_check_count; i++) {
    if (g_checks[i].code == code) {
      g_checks[i].check = check;
      return;
    }
  }
  if (g_check_count < sizeof(g_checks) / sizeof(g_checks[0]))
    g_checks[g_check_count++] = {code, check};
}

static RestartCheck CheckFor(uint16_t code) {
  for (size_t i = 0; i < g_check_count; i++)
    if (g_checks[i].code == code) return g_checks[i].check;
  return nullptr;
}

static void UartPut(const char *s) {
  while (*s) {
    while (!(USART2->ISR & USART_ISR_TXE_TXFNF)) {
    }
    USART2->TDR = static_cast<uint8_t>(*s++);
  }
  while (!(USART2->ISR & USART_ISR_TC)) {
  }
}

static void WaitMs(uint32_t ms) {
  // Interrupts are masked, so the tick interrupt doesn't run, but SysTick
  // still counts: its COUNTFLAG sets once per 1 ms tick (and clears on read).
  // Not the DWT cycle counter, which a debugger connecting can reset. If
  // SysTick isn't running, fall back to counting core cycles.
  const bool systick = SysTick->CTRL & SysTick_CTRL_ENABLE_Msk;
  const uint32_t per_ms = SystemCoreClock / 1000;
  (void)SysTick->CTRL;  // clear a stale COUNTFLAG
  for (uint32_t i = 0; i < ms; i++) {
    if (systick) {
      while (!(SysTick->CTRL & SysTick_CTRL_COUNTFLAG_Msk)) {
      }
    } else {
      uint32_t start = DWT->CYCCNT;
      while (DWT->CYCCNT - start < per_ms) {
      }
    }
    if (i % 100 == 0) Watchdog::Feed();
  }
}

static void LedRed(bool on) {
  // Direct register writes (active low): PA10 red, PA8 green and PA9 blue off.
  GPIOA->BSRR = (on ? (1u << (10 + 16)) : (1u << 10)) | (1u << 8) | (1u << 9);
}

void Fatal(const char *source, const ErrorCode &code,
           const char *supplementary) {
  bool in_isr = __get_IPSR() != 0;
  if (!in_isr && xTaskGetSchedulerState() == taskSCHEDULER_RUNNING)
    vTaskSuspendAll();
  __disable_irq();

  CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
  DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;

  char ts[32];
  TimeHelper::FormatMs(time().NowMs(), ts, sizeof(ts));
  char line[256];
  LoggingHelper::FormatLine(line, sizeof(line), ts, source, LogLevel::kError,
                            code.code, code.message, supplementary);

  char text[64];
  snprintf(text, sizeof(text), "%s%s%s", code.message,
           supplementary && *supplementary ? ": " : "",
           supplementary ? supplementary : "");
  storage().WriteRecordPolled(RecordKind::kFatal, code.code, source, text);

  UartPut("\r\n\x1b[31m");
  UartPut(line);
  UartPut("\x1b[0m\r\n");
  FatalScreen screen = g_screen;
  g_screen = {};  // a Fatal Error inside the screen code doesn't recurse
  if (screen.draw) {
    Watchdog::Feed();
    screen.draw(source, code, supplementary);
    Watchdog::Feed();
  }

  // The loop runs in 20 ms steps plus whatever drawing takes, timed with the
  // cycle counter: the LED toggles every second, the UART line repeats every
  // 2 s, the restart check runs every second, and Soft Key 4 is read every
  // step. A debugger connecting can reset the cycle counter; a step that seems
  // to go backwards counts as nothing.
  const RestartCheck check = CheckFor(code.code);
  constexpr uint32_t kStepMs = 20;
  const uint32_t per_ms = SystemCoreClock / 1000;
  bool led = true, allowed = true, first = true;
  char reason[48] = "";
  uint32_t now_ms = 0, cycles = 0, last_cycle = DWT->CYCCNT;
  uint32_t next_second = 0, next_uart = 2000, held_ms = 0;
  uint32_t shown_percent = 0xFFFFFFFF;
  const char *shown_label = nullptr;
  char shown_reason[48] = "";
  for (;;) {
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    const uint32_t c = DWT->CYCCNT;
    const uint32_t step = c - last_cycle;
    last_cycle = c;
    uint32_t elapsed = 0;
    if (step < 0x80000000u) {
      cycles += step;
      elapsed = cycles / per_ms;
      cycles %= per_ms;
    }
    now_ms += elapsed;
    if (now_ms >= next_second) {
      next_second += 1000;
      LedRed(led);
      led = !led;
      if (check) {
        reason[0] = 0;
        allowed = check(reason, sizeof(reason));
      }
    }
    if (now_ms >= next_uart) {
      next_uart += 2000;
      UartPut("\x1b[31mFATAL ");
      UartPut(line);
      UartPut("\x1b[0m\r\n");
    }
    held_ms = keys().IsDown(4) && allowed ? held_ms + elapsed : 0;
    if (held_ms >= kFatalRestartHoldMs) {
      UartPut("Soft Key 4 held for 3 s: restarting\r\n");
      NVIC_SystemReset();
    }
    const char *label = allowed ? "Restart" : "Blocked";
    // Progress in 5 % steps: each redraw is a few ms of polled SPI.
    const uint32_t percent = held_ms * 20 / kFatalRestartHoldMs * 5;
    const char *why = allowed ? "" : reason;
    if (screen.update &&
        (first || label != shown_label || percent != shown_percent ||
         strcmp(why, shown_reason) != 0)) {
      first = false;
      shown_label = label;
      shown_percent = percent;
      snprintf(shown_reason, sizeof(shown_reason), "%s", why);
      screen.update(label, percent, why);
    }
    WaitMs(kStepMs);
  }
}

}  // namespace gte
