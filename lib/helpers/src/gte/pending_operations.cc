#include "gte/pending_operations.h"

#include <STM32FreeRTOS.h>

#include <cstdio>

#include "gte/core_errors.h"
#include "gte/fatal.h"

namespace gte {

namespace {

// The scheduler suspended: no other task runs (so no owner is part way
// through Begin or End), and teardowns run as they must. Interrupts stay on.
class Suspended {
 public:
  Suspended() : suspended_(xTaskGetSchedulerState() == taskSCHEDULER_RUNNING) {
    if (suspended_) vTaskSuspendAll();
  }
  ~Suspended() {
    if (suspended_) xTaskResumeAll();
  }

 private:
  bool suspended_;
};

}  // namespace

PendingOperations &operations() {
  static PendingOperations set;
  return set;
}

bool PendingOperations::Handle::cancelled() const {
  return !operations().Holds(*this);
}

bool PendingOperations::Holds(const Handle &h) const {
  return h.generation_ != 0 && h.slot_ < kSlots &&
         slots_[h.slot_].generation == h.generation_;
}

PendingOperations::Handle PendingOperations::Begin(const char *source,
                                                   const char *name,
                                                   OperationTeardown teardown,
                                                   OperationProgress progress,
                                                   void *context) {
  if (!teardown) Fatal(source, errors::kOperationNoTeardown, name);
  return Add(name, teardown, progress, context);
}

PendingOperations::Handle PendingOperations::BeginUncancellable(
    const char *name, OperationProgress progress, void *context) {
  return Add(name, nullptr, progress, context);
}

PendingOperations::Handle PendingOperations::Add(const char *name,
                                                 OperationTeardown teardown,
                                                 OperationProgress progress,
                                                 void *context) {
  Handle h;
  Suspended s;
  for (size_t i = 0; i < kSlots; i++) {
    Slot &slot = slots_[i];
    if (slot.generation) continue;
    const uint32_t generation = next_generation_++;
    if (!next_generation_) next_generation_ = 1;  // 0 means free
    slot.order = generation;
    snprintf(slot.name, sizeof(slot.name), "%s", name);
    slot.teardown = teardown;
    slot.progress = progress;
    slot.context = context;
    slot.generation = generation;
    h.slot_ = static_cast<uint8_t>(i);
    h.generation_ = generation;
    break;
  }
  return h;
}

void PendingOperations::End(Handle h) {
  Suspended s;
  if (Holds(h)) slots_[h.slot_].generation = 0;
}

bool PendingOperations::Empty() const {
  Suspended s;
  for (const Slot &slot : slots_)
    if (slot.generation) return false;
  return true;
}

bool PendingOperations::AnyAbortable() const {
  Suspended s;
  for (const Slot &slot : slots_)
    if (slot.generation && slot.teardown) return true;
  return false;
}

size_t PendingOperations::Abort(Info *aborted, size_t max) {
  size_t n = 0;
  Suspended s;
  for (Slot &slot : slots_) {
    if (!slot.generation || !slot.teardown) continue;
    // Out of the set first: a Fatal Error raised inside the teardown doesn't
    // run it again.
    slot.generation = 0;
    slot.teardown(slot.context);
    if (n < max) {
      snprintf(aborted[n].name, sizeof(aborted[n].name), "%s", slot.name);
      aborted[n].progress = -1;
      aborted[n].abortable = true;
    }
    n++;
  }
  return n;
}

size_t PendingOperations::List(Info *out, size_t max) {
  size_t n = 0;
  Suspended s;
  // Oldest first: repeatedly the slot with the least order above the last.
  uint32_t after = 0;
  for (;;) {
    const Slot *next = nullptr;
    for (const Slot &slot : slots_) {
      if (slot.generation && slot.order > after &&
          (!next || slot.order < next->order))
        next = &slot;
    }
    if (!next) break;
    after = next->order;
    if (n == max) break;
    Info &info = out[n++];
    snprintf(info.name, sizeof(info.name), "%s", next->name);
    info.progress = next->progress ? next->progress(next->context) : -1;
    if (info.progress > 100) info.progress = 100;
    if (info.progress < -1) info.progress = -1;
    info.abortable = next->teardown != nullptr;
  }
  return n;
}

void PendingOperations::TeardownForFatal() {
  for (Slot &slot : slots_)
    if (slot.generation && slot.teardown) slot.teardown(slot.context);
}

}  // namespace gte
