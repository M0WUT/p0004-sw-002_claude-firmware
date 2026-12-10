// Bring-up: the Buzzer (passive, through a BS170) on PB0, driven by TIM3 CH3
// (AF2) as 600 Hz PWM at 50 % duty. Silence is TIM3's output forced low, so
// the transistor is off and no DC sits through the Buzzer.
//
// The firmware also measures the pin itself: PB0's input data register still
// follows the pin in alternate-function mode, so a tight loop timed by the DWT
// cycle counter sees every edge. That is the "software confirmation" the user
// checks against their ears.
//
// Commands on the debug UART (Serial, 115200), one per line; each replies
// "OK <cmd>" after its results:
//   IDLE        sample PB0 for 200 ms with the tone off:
//               "IDLE high=<samples high> edges=<rising edges>"
//   TONE <ms>   a steady tone: "PIN hz=<Hz x10> duty=<% x10>" (measured over
//               the middle of the tone)
//   BLIP <ms>   one blip                      } each sound reports what the
//   MORSE       "?" (..--..) at 24 WPM        } pin did, one line per tone:
//   FATAL       1 s on, 1 s off, twice, the   } "SEG <start us> <length us>"
//               red LED lit exactly with it    } from the start of the command
//   ASK         wait for Soft Key 1, 2 or 4 (pressed and released):
//               "KEY <n>"
#include <Arduino.h>

namespace {

constexpr uint32_t kToneHz = 600;
constexpr uint32_t kDotMs = 50;  // 24 WPM: 1200 / 24

// ------------------------------------------------------------------ TIM3

void BuzzerBegin() {
  __HAL_RCC_GPIOB_CLK_ENABLE();
  __HAL_RCC_TIM3_CLK_ENABLE();
  __HAL_RCC_TIM3_FORCE_RESET();
  __HAL_RCC_TIM3_RELEASE_RESET();
  // APB1 timers run at PCLK1, or twice that if APB1 is divided (TIMPRE = 0).
  const bool divided =
      (RCC->D2CFGR & RCC_D2CFGR_D2PPRE1) != RCC_D2CFGR_D2PPRE1_DIV1;
  const uint32_t clk = HAL_RCC_GetPCLK1Freq() * (divided ? 2 : 1);
  TIM3->PSC = clk / 1000000 - 1;  // 1 MHz counter
  TIM3->ARR = 1000000 / kToneHz - 1;
  TIM3->CCR3 = (TIM3->ARR + 1) / 2;
  TIM3->CCMR2 = (4u << TIM_CCMR2_OC3M_Pos);  // forced inactive: low
  TIM3->CCER = TIM_CCER_CC3E;                // active high
  TIM3->EGR = TIM_EGR_UG;
  TIM3->CR1 = TIM_CR1_ARPE | TIM_CR1_CEN;
  // PB0: alternate function 2 (TIM3_CH3), push-pull, low speed, no pull.
  GPIOB->AFR[0] = (GPIOB->AFR[0] & ~0xFu) | 2u;
  GPIOB->OTYPER &= ~1u;
  GPIOB->OSPEEDR &= ~3u;
  GPIOB->PUPDR &= ~3u;
  GPIOB->MODER = (GPIOB->MODER & ~3u) | 2u;
}

void Tone(bool on) {
  if (on) {
    TIM3->CNT = 0;  // a whole first cycle
    TIM3->CCMR2 = (6u << TIM_CCMR2_OC3M_Pos) | TIM_CCMR2_OC3PE;  // PWM 1
  } else {
    TIM3->CCMR2 = (4u << TIM_CCMR2_OC3M_Pos);  // forced inactive: low
  }
}

void LedRed(bool on) {  // active low; green and blue off
  GPIOA->BSRR = (on ? (1u << (10 + 16)) : (1u << 10)) | (1u << 8) | (1u << 9);
}

// ------------------------------------------------------- the pin, measured

uint32_t CyclesPerUs() { return SystemCoreClock / 1000000; }

void CyclesBegin() {
  CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
  DWT->LAR = 0xC5ACCE55;  // Cortex-M7: unlock the DWT
  DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
}

bool Pin() { return GPIOB->IDR & 1u; }

// A sequence of tone/silence segments, played and measured in the same loop.
// A tone is "present" while rising edges keep coming: a gap of more than
// 3 ms (nearly two periods) ends it.
struct Segment {
  bool on;
  uint32_t ms;
};

void Play(const Segment *seq, size_t n, bool with_led) {
  const uint32_t per_us = CyclesPerUs();
  const uint64_t gap_cycles = 3000ull * per_us;
  uint64_t t = 0;  // cycles since the start
  uint32_t last = DWT->CYCCNT;
  uint64_t next_change = 0;
  size_t i = 0;
  bool prev = Pin(), sounding = false;
  uint64_t seg_start = 0, last_edge = 0;
  char out[64][32];
  size_t lines = 0;
  for (;;) {
    const uint32_t now = DWT->CYCCNT;
    t += static_cast<uint32_t>(now - last);
    last = now;
    if (i <= n && t >= next_change) {
      const bool on = i < n && seq[i].on;  // after the last: silence
      Tone(on);
      if (with_led) LedRed(on);
      if (i < n)
        next_change += static_cast<uint64_t>(seq[i].ms) * 1000 * per_us;
      i++;
    }
    const bool p = Pin();
    if (p && !prev) {
      if (!sounding) {
        sounding = true;
        seg_start = t;
      }
      last_edge = t;
    }
    prev = p;
    if (sounding && t - last_edge > gap_cycles) {
      sounding = false;
      // The tone ran to the end of its last cycle: a period after its last
      // rising edge.
      const uint64_t end = last_edge + 1000000ull * per_us / kToneHz;
      if (lines < 64)
        snprintf(out[lines++], sizeof(out[0]), "SEG %lu %lu",
                 static_cast<unsigned long>(seg_start / per_us),
                 static_cast<unsigned long>((end - seg_start) / per_us));
    }
    if (i > n && !sounding && t >= next_change + gap_cycles) break;
  }
  Tone(false);
  if (with_led) LedRed(false);
  for (size_t k = 0; k < lines; k++) Serial.println(out[k]);
}

void MeasureTone(uint32_t ms) {
  Tone(true);
  delay(ms / 4);
  const uint32_t per_us = CyclesPerUs();
  const uint64_t window = static_cast<uint64_t>(ms / 2) * 1000 * per_us;
  uint64_t t = 0, high = 0;
  uint32_t last = DWT->CYCCNT, edges = 0;
  uint64_t first_edge = 0, last_edge = 0;
  bool prev = Pin();
  while (t < window) {
    const uint32_t now = DWT->CYCCNT, before = last;
    t += static_cast<uint32_t>(now - last);
    last = now;
    const bool p = Pin();
    if (prev) high += static_cast<uint32_t>(now - before);  // time spent high
    if (p && !prev) {
      if (!edges) first_edge = t;
      last_edge = t;
      edges++;
    }
    prev = p;
  }
  delay(ms - ms / 4 - ms / 2);
  Tone(false);
  const uint64_t hz10 =
      edges > 1 ? 10ull * (edges - 1) * SystemCoreClock / (last_edge - first_edge)
                : 0;
  Serial.printf("PIN hz=%lu duty=%lu\r\n", static_cast<unsigned long>(hz10),
                static_cast<unsigned long>(high * 1000 / t));
}

void Idle() {
  Tone(false);
  const uint32_t start = millis();
  uint32_t high = 0, edges = 0;
  bool prev = Pin();
  while (millis() - start < 200) {
    const bool p = Pin();
    if (p) high++;
    if (p && !prev) edges++;
    prev = p;
  }
  Serial.printf("IDLE high=%lu edges=%lu\r\n", static_cast<unsigned long>(high),
                static_cast<unsigned long>(edges));
}

// ------------------------------------------------------------- Soft Keys

const uint32_t kKeys[4] = {GTE_PIN_SOFTKEY_1, GTE_PIN_SOFTKEY_2,
                           GTE_PIN_SOFTKEY_3, GTE_PIN_SOFTKEY_4};

int KeyDown() {  // 1-4, 0 = none (active low)
  for (int k = 0; k < 4; k++)
    if (digitalRead(kKeys[k]) == LOW) return k + 1;
  return 0;
}

void Ask() {
  while (KeyDown()) delay(10);  // a key still down from before
  int key = 0;
  for (;;) {
    const int k = KeyDown();
    if (k == 1 || k == 2 || k == 4) {
      delay(30);
      if (KeyDown() == k) {
        key = k;
        break;
      }
    }
    delay(5);
  }
  while (KeyDown()) delay(10);
  Serial.printf("KEY %d\r\n", key);
}

void Morse() {
  // ..--.. : dot dot dash dash dot dot, one dot of silence between elements.
  const char *code = "..--..";
  Segment seq[12];
  size_t n = 0;
  for (const char *c = code; *c; c++) {
    seq[n++] = {true, *c == '.' ? kDotMs : 3 * kDotMs};
    if (c[1]) seq[n++] = {false, kDotMs};
  }
  Play(seq, n, false);
}

char line[32];
size_t len = 0;

void Command(char *cmd) {
  if (!strcmp(cmd, "IDLE")) {
    Idle();
  } else if (!strncmp(cmd, "TONE ", 5)) {
    MeasureTone(strtoul(cmd + 5, nullptr, 10));
  } else if (!strncmp(cmd, "BLIP ", 5)) {
    const Segment s = {true, static_cast<uint32_t>(strtoul(cmd + 5, nullptr, 10))};
    Play(&s, 1, false);
  } else if (!strcmp(cmd, "MORSE")) {
    Morse();
  } else if (!strcmp(cmd, "FATAL")) {
    const Segment seq[] = {{true, 1000}, {false, 1000}, {true, 1000}, {false, 1000}};
    Play(seq, 4, true);
  } else if (!strcmp(cmd, "ASK")) {
    Ask();
  } else {
    if (*cmd) Serial.printf("ERR %s\r\n", cmd);
    return;
  }
  Serial.printf("OK %s\r\n", cmd);
}

}  // namespace

void setup() {
  Serial.begin(115200);
  for (uint32_t k : kKeys) pinMode(k, INPUT_PULLUP);
  pinMode(GTE_PIN_LED_RED, OUTPUT);
  pinMode(GTE_PIN_LED_GREEN, OUTPUT);
  pinMode(GTE_PIN_LED_BLUE, OUTPUT);
  LedRed(false);
  CyclesBegin();
  BuzzerBegin();
  Serial.println("BUZZER BRINGUP READY");
}

void loop() {
  while (Serial.available()) {
    const int c = Serial.read();
    if (c == '\n' || c == '\r') {
      line[len] = 0;
      Command(line);
      len = 0;
    } else if (len < sizeof(line) - 1) {
      line[len++] = static_cast<char>(c);
    }
  }
}
