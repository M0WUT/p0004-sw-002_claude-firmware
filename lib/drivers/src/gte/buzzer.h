// The Buzzer (issue #51, decided in #19 and #17): the passive sound output on
// the LCD Board, PB0 through a BS170, driven by TIM3 CH3 (AF2). TIM3 is 16-bit:
// the 32-bit TIM2 and TIM5 stay free for Applications.
//
// One tone, 600 Hz at 50 % duty. Silence is TIM3's output forced low, so the
// transistor is off and no DC sits through the Buzzer. TIM3 keeps counting
// while silent, and its update interrupt (one per tone period, 1/600 s) times
// every sound, so sounds play the same before the scheduler starts, from any
// task, and while a task is busy. The interrupt's priority is above FreeRTOS's
// syscall limit, so nothing but a Fatal Error masks it; it calls no FreeRTOS
// API.
//
// Sounds queue: one never cuts into another. Each plays whole, after a short
// gap, once the one before it ends. The UI Service decides what plays and when
// (its keyBeep, warningBeep, errorBeep and remoteBeep Config Parameters).
//
// Every tone played is written to the buzzer log in DTCM, which pytest reads
// over SWD (hardware_tests/lcd.py).
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/ram_layout.h"

namespace gte {

// What a sound is for: the buzzer log records it with each tone.
enum class Sound : uint32_t {
  kNone = 0,
  kKey = 1,
  kWarning = 2,
  kMorse = 3,
  kRemoteStart = 4,
  kRemoteStop = 5,
};

// One step of a sound: the tone, or silence, for `ms` (a multiple of 5 ms,
// three tone periods).
struct ToneStep {
  bool on;
  uint16_t ms;
};

struct BuzzerLogEntry {
  uint32_t start_ms, length_ms;
  Sound sound;
};
constexpr size_t kBuzzerLogSize = 32;
struct BuzzerLog {
  uint32_t magic;  // kBuzzerLogMagic once started
  uint32_t count;  // tones since boot; the last 32 are in entries[count % 32]
  BuzzerLogEntry entries[kBuzzerLogSize];
};
constexpr uint32_t kBuzzerLogMagic = 0x5A425447;  // "GTBZ"
static_assert(ram::kBuzzerLog.address() == 0x2001D000,
              "hardware_tests/lcd.py reads the buzzer log here");

class Buzzer {
 public:
  static constexpr uint32_t kToneHz = 600;
  static constexpr uint32_t kGapMs = 50;  // between queued sounds

  // Boot code, first thing: TIM3, PB0 (silent) and the log.
  void Begin();
  // Queue a sound (any task, or the boot code). False, and nothing queued, if
  // there isn't room for all of it.
  bool Play(Sound sound, const ToneStep *steps, size_t count);
  // The Fatal Error loop only (interrupts masked): drop everything queued and
  // set the tone directly.
  void FatalTone(bool on);

  void OnUpdate();  // TIM3's update interrupt

 private:
  struct Step {
    Sound sound;
    bool on;
    uint16_t periods;
  };
  void Next();  // start the next queued step, or go idle
  void Output(bool on);

  static constexpr size_t kQueueSize = 64;
  Step queue_[kQueueSize] = {};
  size_t head_ = 0, count_ = 0;
  Step current_ = {};
  uint32_t left_ = 0;  // periods left in current_
  bool playing_ = false;
  bool sounding_ = false;
  uint32_t tone_started_ms_ = 0;
  bool begun_ = false;
};

Buzzer &buzzer();

}  // namespace gte
