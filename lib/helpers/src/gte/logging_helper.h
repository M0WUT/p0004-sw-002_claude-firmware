// The debug UART log, the active Warnings, and the RGB LED's Warning
// indication.
//
// Line format (sw-001's, plus severity and Error Code):
//   <timestamp>\t[<source>]<padding>\t<LEVEL>\t<code or blank>\t<message>[:
//   <supplementary>]
// Warnings are conditions (issue #19): raising an active code updates it in
// place, clearing removes it, and more than 8 active is a Fatal Error. While
// any is active the LED is amber.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/error_code.h"
#include "gte/log_level.h"

namespace gte {

class TimeHelper;

constexpr size_t kMaxWarnings = 8;
constexpr size_t kSupplementaryText = 64;

struct Warning {
  uint16_t code;
  const char *message;
  char source[20];
  char supplementary[kSupplementaryText];
  uint64_t time_ms;
};

// Told of every Warning raise, from the raising task with the Warning list
// locked (so keep it short and never block): `is_new` is false when an active
// Warning was raised again. SCPI queues every raise; the UI pops up new ones.
using WarningListener = void (*)(void *context, const Warning &warning,
                                 bool is_new);

// Given every line as it's printed, with the log locked (so keep it short and
// never block): the Debug log.
using LogSink = void (*)(void *context, const char *timestamp,
                         const char *source, LogLevel level, uint16_t code,
                         const char *message, const char *supplementary);

class LoggingHelper {
 public:
  static constexpr size_t kMaxListeners = 4;
  // Set once, before anything else logs.
  void SetSink(LogSink sink, void *context) {
    sink_context_ = context;
    sink_ = sink;
  }
  void AddWarningListener(WarningListener listener, void *context) {
    if (listener_count_ < kMaxListeners)
      listeners_[listener_count_++] = {listener, context};
  }
  void Begin(TimeHelper *time);
  void Log(const char *source, LogLevel level, uint16_t code,
           const char *message, const char *supplementary = nullptr);

  void RaiseWarning(const char *source, const ErrorCode &code,
                    const char *supplementary);
  bool ClearWarning(uint16_t code);
  void ClearAllWarnings();
  size_t Warnings(Warning *out, size_t max);  // copy of the active list
  size_t WarningCount();
  bool WarningActive(uint16_t code);

  static void FormatLine(char *buf, size_t size, const char *timestamp,
                         const char *source, LogLevel level, uint16_t code,
                         const char *message, const char *supplementary);

 private:
  void Lock();
  void Unlock();
  void UpdateLed();
  TimeHelper *time_ = nullptr;
  void Notify(const Warning &w, bool is_new);
  struct Listener {
    WarningListener fn;
    void *context;
  };
  Listener listeners_[kMaxListeners] = {};
  size_t listener_count_ = 0;
  LogSink sink_ = nullptr;
  void *sink_context_ = nullptr;
  void *mutex_ = nullptr;
  WarningListener listener_ = nullptr;
  Warning warnings_[kMaxWarnings];
  size_t count_ = 0;
};

// RGB LED on the LCD Board (active low): PA10 red, PA8 green, PA9 blue.
void LedSet(bool red, bool green, bool blue);

}  // namespace gte
