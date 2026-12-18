#include "gte/fatal.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>

#include <cstdio>
#include <cstring>

#include "gte/config_storage.h"
#include "gte/gte.h"
#include "gte/logging_helper.h"
#include "gte/pending_operations.h"
#include "gte/soft_keys.h"
#include "gte/time_helper.h"
#include "gte/watchdog.h"

namespace gte {

static FatalScreen g_screen;
void SetFatalScreen(const FatalScreen &screen) { g_screen = screen; }

static FatalTone g_tone = nullptr;
void SetFatalTone(FatalTone tone) { g_tone = tone; }

static volatile FatalRollback g_rollback = nullptr;
static volatile uint32_t g_rollback_ms = 0;
void SetFatalRollback(FatalRollback rollback, uint32_t after_ms) {
  g_rollback_ms = after_ms;
  g_rollback = rollback;
}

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

// The Fatal Error loop's clock: TIM7, free-running in 0.1 ms ticks. Interrupts
// are masked, so millis() has stopped, and a debugger connecting can reset or
// stop the DWT cycle counter. TIM7 has no pins; the 32-bit TIM2 and TIM5 are
// kept free for Applications. Its 16 bits wrap every 6.5 s, far longer than one
// step of the loop.
constexpr uint32_t kTicksPerMs = 10;

static void StartClock() {
  __HAL_RCC_TIM7_CLK_ENABLE();
  __HAL_RCC_TIM7_FORCE_RESET();
  __HAL_RCC_TIM7_RELEASE_RESET();
  // Stopped, like the watchdog, while a debugger halts the core: otherwise the
  // whole halt would count towards a Restart hold.
  DBGMCU->APB1LFZ1 |= DBGMCU_APB1LFZ1_DBG_TIM7;
  // APB1 timers run at PCLK1, or twice that if APB1 is divided (TIMPRE = 0).
  const bool divided =
      (RCC->D2CFGR & RCC_D2CFGR_D2PPRE1) != RCC_D2CFGR_D2PPRE1_DIV1;
  const uint32_t clk = HAL_RCC_GetPCLK1Freq() * (divided ? 2 : 1);
  TIM7->PSC = clk / (kTicksPerMs * 1000) - 1;
  TIM7->ARR = 0xFFFF;
  TIM7->EGR = TIM_EGR_UG;  // load the prescaler
  TIM7->CR1 = TIM_CR1_CEN;
}

static uint16_t ClockTicks() { return static_cast<uint16_t>(TIM7->CNT); }

static uint16_t TicksSince(uint16_t start) {
  return static_cast<uint16_t>(ClockTicks() - start);
}

static void WaitMs(uint32_t ms) {
  const uint16_t start = ClockTicks();
  while (TicksSince(start) < ms * kTicksPerMs) {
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
  if (g_tone) g_tone(false);  // whatever was playing stops now
  // Every Pending Operation's hardware is made safe first (issue #72), once: a
  // Fatal Error inside a teardown doesn't run them again.
  static bool torn_down = false;
  if (!torn_down) {
    torn_down = true;
    Watchdog::Feed();
    operations().TeardownForFatal();
  }

  StartClock();

  char ts[32];
  time().Format(ts, sizeof(ts));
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
  const FatalRollback rollback = g_rollback;
  const uint32_t rollback_ms = g_rollback_ms;
  if (rollback) UartPut("Fatal Error during the Trial: rolling back soon\r\n");
  FatalScreen screen = g_screen;
  g_screen = {};  // a Fatal Error inside the screen code doesn't recurse
  if (screen.draw) {
    Watchdog::Feed();
    screen.draw(source, code, supplementary);
    Watchdog::Feed();
  }

  // The loop runs in 20 ms steps plus whatever drawing takes: the LED toggles
  // every second, the UART line repeats every 2 s, the restart check runs every
  // second, and Soft Key 4 is read every step.
  const RestartCheck check = CheckFor(code.code);
  constexpr uint32_t kStepMs = 20;
  bool led = true, allowed = true, first = true;
  char reason[48] = "";
  uint32_t now_ms = 0, ticks = 0;
  uint16_t last_tick = ClockTicks();
  uint32_t next_second = 0, next_uart = 2000, held_ms = 0;
  uint32_t shown_percent = 0xFFFFFFFF;
  const char *shown_label = nullptr;
  char shown_reason[48] = "";
  for (;;) {
    Watchdog::Feed();
    const uint16_t step = TicksSince(last_tick);
    last_tick = static_cast<uint16_t>(last_tick + step);
    ticks += step;
    const uint32_t elapsed = ticks / kTicksPerMs;
    ticks %= kTicksPerMs;
    now_ms += elapsed;
    if (now_ms >= next_second) {
      next_second += 1000;
      LedRed(led);
      if (g_tone) g_tone(led);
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
    if (rollback && now_ms >= rollback_ms) {
      UartPut("Rolling back\r\n");
      rollback(code.code);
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
