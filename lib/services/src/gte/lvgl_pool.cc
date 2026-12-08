#include "gte/lvgl_pool.h"

#include <lv_conf.h>

#include "gte/ram_layout.h"

static_assert(LV_MEM_SIZE <= gte::ram::kLvglPool.size,
              "LV_MEM_SIZE is bigger than its RAM slot");

extern "C" void *gte_lvgl_pool(size_t size) {
  (void)size;  // LV_MEM_SIZE, checked above
  gte::ram::Enable(gte::ram::kLvglPool);
  return reinterpret_cast<void *>(gte::ram::kLvglPool.address());
}
