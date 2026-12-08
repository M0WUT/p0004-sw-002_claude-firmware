// The heap (issue #77): every task's stack and every malloc, in AXI SRAM after
// the static data (ram_layout.h). How much is free, and the least there has
// been since boot.
#pragma once
#include <cstddef>

namespace gte {

size_t HeapFree();
// The lowest HeapFree() has been: it is checked as every malloc and free ends.
size_t HeapLowest();
// HeapLowest() starts again from now (DIAG:MEMory:RESet).
void HeapResetLowest();

}  // namespace gte
