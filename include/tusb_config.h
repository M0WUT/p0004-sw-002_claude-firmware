// TinyUSB configuration for GTE Core (lib/tinyusb). The device port is the
// OTG_HS core with its internal full-speed PHY; which rhport that is comes from
// the board's pin map (GTE_USB_DEVICE_RHPORT in the variant header).
#pragma once

#define CFG_TUSB_MCU OPT_MCU_STM32H7
#define CFG_TUSB_OS OPT_OS_FREERTOS
#define CFG_TUSB_DEBUG 0
// TinyUSB halts the core (BKPT) on a failed check or a request it doesn't know
// whenever DHCSR says a debugger is attached; that bit stays set after the
// STLINK has flashed the board, until it is powered off, so a PC sending an
// odd request stopped the whole board on the bench. Refusing the request is
// enough: this does nothing (usb_device_service.cc).
#define CFG_TUSB_DEBUG_BREAKPOINT GteTusbBreakpoint
// STM32duino FreeRTOS 10.3.2 is kernel V10.3.1, which predates pdTICKS_TO_MS.
#ifndef pdTICKS_TO_MS
#define pdTICKS_TO_MS(t) \
  ((uint32_t)(((uint64_t)(t) * 1000u) / configTICK_RATE_HZ))
#endif

// ---- Device: CDC (SCPI) and MSC (the SD card and USB stick drives, #47).
#define CFG_TUD_ENABLED 1
#define CFG_TUD_MAX_SPEED OPT_MODE_FULL_SPEED
#define CFG_TUD_ENDPOINT0_SIZE 64
#define CFG_TUD_MEM_ALIGN __attribute__((aligned(32)))
// Bound each tud_task_ext() call, so the USB_DEVICE task always gets back to
// its watchdog check-in, however busy the bus is.
#define CFG_TUD_TASK_EVENTS_PER_RUN 16
#define CFG_TUD_CDC 1
#define CFG_TUD_CDC_RX_BUFSIZE 512
#define CFG_TUD_CDC_TX_BUFSIZE 512
#define CFG_TUD_CDC_EP_BUFSIZE 64
#define CFG_TUD_MSC 1
// One card or stick transfer. Bigger is faster; the Storage Service has a
// buffer the same size.
#define CFG_TUD_MSC_EP_BUFSIZE 16384

// ---- Host: one USB stick, no hubs (the USB_HOST Service).
#define CFG_TUH_ENABLED 1
#define CFG_TUH_MAX_SPEED OPT_MODE_FULL_SPEED
#define CFG_TUH_ENUMERATION_BUFSIZE 256
#define CFG_TUH_HUB 0
#define CFG_TUH_DEVICE_MAX 1
#define CFG_TUH_MSC 1
#define CFG_TUH_MSC_MAXLUN 4
#define CFG_TUH_MEM_ALIGN __attribute__((aligned(32)))
#define CFG_TUH_TASK_EVENTS_PER_RUN 16
