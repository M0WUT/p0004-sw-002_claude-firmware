#include "gte/heap.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>

#include <cstdint>

namespace gte {

namespace {
// Nothing has reached it before the first malloc.
volatile size_t g_lowest = SIZE_MAX;
bool g_measuring = false;  // under the malloc lock
}  // namespace

size_t HeapFree() { return xPortGetFreeHeapSize(); }

void HeapResetLowest() { g_lowest = HeapFree(); }

size_t HeapLowest() {
  const size_t lowest = g_lowest;
  return lowest == SIZE_MAX ? HeapFree() : lowest;
}

}  // namespace gte

// newlib calls __malloc_unlock as each malloc, free and realloc ends, with the
// heap still locked (platformio.ini wraps it; the FreeRTOS library already
// wraps malloc and _malloc_r). Measuring takes the lock again, and unlocks it
// once more: g_measuring stops that measuring too.
extern "C" void __real___malloc_unlock(struct _reent *r);
extern "C" void __wrap___malloc_unlock(struct _reent *r) {
  if (!gte::g_measuring) {
    gte::g_measuring = true;
    const size_t now = gte::HeapFree();
    if (now < gte::g_lowest) gte::g_lowest = now;
    gte::g_measuring = false;
  }
  __real___malloc_unlock(r);
}
