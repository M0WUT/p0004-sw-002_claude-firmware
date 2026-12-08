// LVGL's memory pool (lv_conf.h's LV_MEM_POOL_ALLOC): a slot outside AXI SRAM
// (ram_layout.h). C, as LVGL is.
#pragma once
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

// The pool, `size` bytes (LV_MEM_SIZE); lv_init() calls it once.
void *gte_lvgl_pool(size_t size);

#ifdef __cplusplus
}
#endif
