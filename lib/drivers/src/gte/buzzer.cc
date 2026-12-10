#include "gte/buzzer.h"

#include <Arduino.h>
#include <HardwareTimer.h>

namespace gte {

static Buzzer g_buzzer;
Buzzer &buzzer() { return g_buzzer; }

namespace {

// Above configLIBRARY_MAX_SYSCALL_INTERRUPT_PRIORITY (5): never masked by a
// FreeRTOS critical section, or before the scheduler starts.
constexpr uint32_t kIrqPriority = 4;
constexpr uint32_t kCcmrPwm = 6u << TIM_CCMR2_OC3M_Pos;  // PWM mode 1
constexpr uint32_t kCcmrLow = 4u << TIM_CCMR2_OC3M_Pos;  // forced inactive

BuzzerLog &Log() { return ram::At<BuzzerLog, ram::kBuzzerLog>(); }

// Blocks every interrupt for a few instructions, restoring what was there
// (it may already be masked, e.g. in the boot code).
class IrqLock {
 public:
  IrqLock() : primask_(__get_PRIMASK()) { __disable_irq(); }
  ~IrqLock() { __set_PRIMASK(primask_); }

 private:
  uint32_t primask_;
};

uint16_t Periods(uint16_t ms) {
  return static_cast<uint16_t>(ms * Buzzer::kToneHz / 1000);
}

}  // namespace

void Buzzer::Begin() {
  BuzzerLog &log = Log();
  log.magic = kBuzzerLogMagic;
  log.count = 0;

  __HAL_RCC_GPIOB_CLK_ENABLE();
  // STM32duino's HardwareTimer owns TIM3_IRQHandler: it clears the update
  // flag and calls OnUpdate(). Everything else is set here, by register.
  HardwareTimer *timer = new HardwareTimer(TIM3);
  timer->setInterruptPriority(kIrqPriority, 0);
  timer->attachInterrupt([] { buzzer().OnUpdate(); });
  TIM3->CR1 = 0;
  // APB1 timers run at PCLK1, or twice that if APB1 is divided (TIMPRE = 0).
  const bool divided =
      (RCC->D2CFGR & RCC_D2CFGR_D2PPRE1) != RCC_D2CFGR_D2PPRE1_DIV1;
  const uint32_t clk = HAL_RCC_GetPCLK1Freq() * (divided ? 2 : 1);
  TIM3->PSC = clk / 1000000 - 1;  // a 1 MHz count
  TIM3->ARR = 1000000 / kToneHz - 1;
  TIM3->CCR3 = (TIM3->ARR + 1) / 2;
  TIM3->CCMR2 = kCcmrLow;
  TIM3->CCER = TIM_CCER_CC3E;  // active high
  TIM3->EGR = TIM_EGR_UG;
  TIM3->SR = 0;
  TIM3->DIER = 0;  // the update interrupt only while something plays
  TIM3->CR1 = TIM_CR1_ARPE | TIM_CR1_CEN;
  // PB0: alternate function 2 (TIM3_CH3), push-pull, low speed, no pull.
  GPIOB->AFR[0] = (GPIOB->AFR[0] & ~0xFu) | 2u;
  GPIOB->OTYPER &= ~1u;
  GPIOB->OSPEEDR &= ~3u;
  GPIOB->PUPDR &= ~3u;
  GPIOB->MODER = (GPIOB->MODER & ~3u) | 2u;
  begun_ = true;
}

void Buzzer::Output(bool on) { TIM3->CCMR2 = on ? kCcmrPwm : kCcmrLow; }

bool Buzzer::Play(Sound sound, const ToneStep *steps, size_t count) {
  if (!begun_ || !count) return false;
  IrqLock lock;
  const bool gap = playing_ || count_;
  if (count_ + count + (gap ? 1 : 0) > kQueueSize) return false;
  auto push = [this](const Step &s) {
    queue_[(head_ + count_) % kQueueSize] = s;
    count_++;
  };
  if (gap) push({Sound::kNone, false, Periods(kGapMs)});
  for (size_t i = 0; i < count; i++)
    push({sound, steps[i].on, Periods(steps[i].ms)});
  if (!playing_) {
    // Start now, on a whole period: the update event comes one period on.
    TIM3->CNT = 0;
    TIM3->SR = ~TIM_SR_UIF;
    TIM3->DIER = TIM_DIER_UIE;
    playing_ = true;
    Next();
  }
  return true;
}

void Buzzer::Next() {
  if (sounding_ && !(count_ && queue_[head_].on)) {
    // The tone ends: log it.
    Output(false);
    sounding_ = false;
    BuzzerLog &log = Log();
    log.entries[log.count % kBuzzerLogSize] = {
        tone_started_ms_, millis() - tone_started_ms_, current_.sound};
    log.count++;
  }
  if (!count_) {
    playing_ = false;
    TIM3->DIER = 0;
    return;
  }
  current_ = queue_[head_];
  head_ = (head_ + 1) % kQueueSize;
  count_--;
  left_ = current_.periods;
  if (current_.on && !sounding_) {
    Output(true);
    sounding_ = true;
    tone_started_ms_ = millis();
  }
  if (!left_) Next();
}

void Buzzer::OnUpdate() {
  if (!playing_) return;
  if (left_ && --left_) return;
  Next();
}

void Buzzer::FatalTone(bool on) {
  if (!begun_) return;
  TIM3->DIER = 0;
  count_ = 0;
  playing_ = sounding_ = false;
  Output(on);
}

}  // namespace gte
