// Pending Operations (issue #72): long work that something started and that
// is still running, such as a Format or an Application's measurement. The
// owner begins one when the work starts and ends it when the work is done,
// whatever started it (SCPI, a Soft Key, the web page). *OPC, *OPC? and *WAI
// wait for the set to be empty; the LCD's progress overlay and the web page's
// strip list it.
//
// An operation with a teardown can be cancelled: ABORt, *RST, the LCD's Abort
// key and the web page's Abort button tear down every such operation, and a
// Fatal Error tears down all of them before anything else. A teardown is a
// real teardown, run only when something has gone wrong:
//  - It runs with the scheduler suspended (vTaskSuspendAll()), or in the Fatal
//    Error with interrupts masked: polled hardware only, with no RTOS calls,
//    locks, heap or delays.
//  - It returns only once the hardware is safe, touching only the operation's
//    own control lines and peripherals, and copes with a transfer that was cut
//    off part way (the owner's task may have been anywhere when it ran).
//  - The set removes the operation itself; the owner doesn't End() it. The
//    owner's task sees cancelled() and drops the work without touching the
//    hardware again.
// Assert, HardFault and watchdog resets run no teardown: an Instrument's
// hardware must come up safe from reset.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

using OperationTeardown = void (*)(void *context);
// The percentage done, 0-100, or -1 if the operation can't say. Called from
// the UI and WEB tasks with the scheduler suspended: cheap, and safe to call
// from any task.
using OperationProgress = int (*)(void *context);

class PendingOperations {
 public:
  static constexpr size_t kSlots = 8;
  static constexpr size_t kNameSize = 32;  // with its terminator

  class Handle {
   public:
    // False if the operation could not begin (the set was full).
    bool valid() const { return generation_ != 0; }
    // True once the operation has been torn down (or ended, or never began):
    // the owner must not touch its hardware again.
    bool cancelled() const;

   private:
    friend class PendingOperations;
    uint8_t slot_ = 0;
    uint32_t generation_ = 0;
  };

  struct Info {
    char name[kNameSize];
    int progress;  // -1: not known
    bool abortable;
  };

  // Begin a cancellable operation. A null teardown is a Fatal Error (raised as
  // `source`). Returns an invalid handle if all kSlots are in use.
  Handle Begin(const char *source, const char *name, OperationTeardown teardown,
               OperationProgress progress, void *context);
  // The owner's work is done. Does nothing for an operation torn down already.
  void End(Handle handle);

  bool Empty() const;
  // Tear down every cancellable operation, each removed from the set; those
  // that can't be cancelled carry on. Their names go in `aborted` (up to
  // `max`). Returns how many were torn down.
  size_t Abort(Info *aborted = nullptr, size_t max = 0);
  // Copy the set into `out`, oldest first. Returns how many it copied.
  size_t List(Info *out, size_t max);
  bool AnyAbortable() const;

  // Fatal(): every teardown, with interrupts masked. The set is left as it is.
  void TeardownForFatal();

 private:
  // Core-only: an operation that can't be cancelled (Format, which would leave
  // corrupt storage if it stopped part way).
  friend class Volume;
  Handle BeginUncancellable(const char *name, OperationProgress progress,
                            void *context);
  Handle Add(const char *name, OperationTeardown teardown,
             OperationProgress progress, void *context);
  bool Holds(const Handle &handle) const;

  struct Slot {
    uint32_t generation = 0;  // 0: free
    uint32_t order = 0;       // when it began, for List()
    char name[kNameSize] = {};
    OperationTeardown teardown = nullptr;
    OperationProgress progress = nullptr;
    void *context = nullptr;
  };
  Slot slots_[kSlots];
  uint32_t next_generation_ = 1;
};

PendingOperations &operations();

}  // namespace gte
