// RAM outside AXI SRAM (issue #77): every user's slot, in one place, checked at
// compile time.
//
// AXI SRAM (RAM_D1) is the framework linker script's: static data, then the
// heap (every task's stack and every malloc). Nothing here is in it. The other
// regions are outside the linker's view, so their users take their memory from
// the slots below instead of hand-fixed addresses:
//
// - A slot starts at the beginning of its region (First), right after another
//   slot (After), or at a fixed offset after another (Fixed: a few DTCM slots
//   are read by pytest over SWD at fixed addresses, see hardware_tests/lcd.py).
//   A slot that would run past its region's end, or start before the slot it
//   follows ends, stops the build at "slot_does_not_fit_its_region" or
//   "slot_overlaps_the_one_before".
// - Each user checks that what it puts there fits: At<T>() does it, or a
//   static_assert against the slot's size.
// - None of this RAM is cleared or initialised at startup: each user fills its
//   slot before reading it. D2 SRAM is clocked off at reset: each user calls
//   Enable() for its slot first (it's harmless to repeat).
// - Only the CPU uses these slots. D2 and D3 SRAM are cached (write-back); a
//   DMA user would need cache maintenance, or a slot in AXI SRAM. DTCM is never
//   cached, and no DMA but MDMA reaches it.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {
namespace ram {

enum class Region : uint8_t { kDtcm, kD2Sram1, kD2Sram2, kD2Sram3, kD3Sram4 };

constexpr uintptr_t RegionBase(Region r) {
  return r == Region::kDtcm      ? 0x20000000
         : r == Region::kD2Sram1 ? 0x30000000
         : r == Region::kD2Sram2 ? 0x30020000
         : r == Region::kD2Sram3 ? 0x30040000
                                 : 0x38000000;
}

constexpr size_t RegionSize(Region r) {
  return r == Region::kDtcm || r == Region::kD2Sram1 || r == Region::kD2Sram2
             ? 128 * 1024
         : r == Region::kD2Sram3 ? 32 * 1024
                                 : 64 * 1024;
}

constexpr size_t kAlign = 32;  // the D-cache line

struct Slot {
  Region region;
  size_t offset;
  size_t size;
  constexpr uintptr_t address() const { return RegionBase(region) + offset; }
  constexpr size_t end() const { return offset + size; }
};

// Not constexpr: reaching one while the compiler works out a slot stops the
// build, with its name in the error.
void slot_does_not_fit_its_region();
void slot_overlaps_the_one_before();

constexpr Slot Checked(Slot s) {
  if (s.end() > RegionSize(s.region)) slot_does_not_fit_its_region();
  return s;
}

constexpr size_t AlignUp(size_t n) {
  return (n + kAlign - 1) / kAlign * kAlign;
}

constexpr Slot First(Region r, size_t size) { return Checked({r, 0, size}); }

constexpr Slot After(const Slot &before, size_t size) {
  return Checked({before.region, AlignUp(before.end()), size});
}

constexpr Slot Fixed(const Slot &before, size_t offset, size_t size) {
  if (offset < before.end()) slot_overlaps_the_one_before();
  return Checked({before.region, offset, size});
}

// ---------------------------------------------------------------- DTCM
// The shadow framebuffer: every pixel flushed to the panel, RGB565, 320 x 170
// (DisplayService, GTE_TEST_HOOKS builds only; kept free in the others, so
// every build has the same layout).
constexpr Slot kShadowFramebuffer = First(Region::kDtcm, 320 * 170 * 2);
// The UI state block (ui_state.h), read by hardware_tests/lcd.py.
constexpr Slot kUiState = Fixed(kShadowFramebuffer, 0x1C000, 0x1000);
// The buzzer log (buzzer.h): every tone the Buzzer played, read by
// hardware_tests/lcd.py.
constexpr Slot kBuzzerLog = Fixed(kUiState, 0x1D000, 0x200);
// The bench's silent word (gte.cc), written by pytest: every build reads it,
// so an Instrument's test runs are silent too (issues #82, #100).
constexpr Slot kBenchSilent = Fixed(kBuzzerLog, 0x1FFE8, 4);
// The Soft Key override word (soft_keys.h), written by pytest.
constexpr Slot kSoftKeyOverride = Fixed(kBenchSilent, 0x1FFF4, 4);
// The bench's config action word (gte.cc), written by pytest: "fresh" is
// Core's, so an Instrument's tests start from defaults too; the test
// Application's own actions follow it (issue #100).
constexpr Slot kBenchConfigAction = Fixed(kSoftKeyOverride, 0x1FFF8, 4);
// The bench's offline word (gte.cc), written by pytest: every build reads it,
// so an Instrument's shipping firmware starts with NTP off on the bench, which
// has no internet (issue #103).
constexpr Slot kBenchOffline = Fixed(kBenchConfigAction, 0x1FFFC, 4);

// ------------------------------------------------------------ D2 SRAM1
// The log rings and each Volume's write chunk (log_files.cc).
constexpr Slot kLogBuffers = First(Region::kD2Sram1, 56 * 1024);

// ------------------------------------------------------------ D2 SRAM2
// The web clients (web_service.h).
constexpr Slot kWebClients = First(Region::kD2Sram2, 22 * 1024);
// LVGL's memory pool (lv_conf.h's LV_MEM_SIZE, lvgl_pool.cc).
constexpr Slot kLvglPool = After(kWebClients, 96 * 1024);

// ------------------------------------------------------------ D2 SRAM3
// Config storage's scratch copy of the config area (config_storage.cc).
constexpr Slot kConfigScratch = First(Region::kD2Sram3, 24 * 1024);

// ------------------------------------------------------------ D3 SRAM4
// Nothing yet.

// Turns on the slot's region's clock (D2 SRAM is off at reset).
void Enable(const Slot &slot);

// The slot, as a T. It isn't constructed: the user fills it first.
template <typename T, const Slot &S>
T &At() {
  static_assert(sizeof(T) <= S.size, "too big for its RAM slot");
  static_assert(alignof(T) <= kAlign, "aligned more than a RAM slot");
  return *reinterpret_cast<T *>(S.address());
}

}  // namespace ram
}  // namespace gte
