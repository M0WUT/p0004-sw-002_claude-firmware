#include "gte/usb_host_service.h"

#include <Arduino.h>
#include <STM32FreeRTOS.h>
#include <semphr.h>

#include <cinttypes>
#include <cstdio>
#include <cstring>

#include "gte/gte.h"
#include "gte/logging_helper.h"
#include "gte/scpi.h"
#include "gte/watchdog.h"
#include "tusb.h"  // NOLINT(build/include_subdir): TinyUSB names it so

namespace gte {

static UsbHostService g_usb_host;
UsbHostService &usb_host() { return g_usb_host; }

namespace {

constexpr uint8_t kRhport = GTE_USB_HOST_RHPORT;
constexpr uint8_t kLun = 0;
// Sticks can stall for seconds while they reorganise their flash.
constexpr uint32_t kTransferMs = 5000;
constexpr uint32_t kPowerCycleMs = 500;
constexpr uint32_t kFaultDebounceMs = 20;
constexpr uint32_t kFaultWarnMs = 250;
// TinyUSB takes a transfer's length as 16 bits.
constexpr uint32_t kMaxBlocks = 64;

void HardwareInit() {
#if GTE_USB_HOST_OTG_FS
  // PA11 = D-, PA12 = D+, AF10: OTG_FS (the HAL calls it OTG2).
  __HAL_RCC_GPIOA_CLK_ENABLE();
  GPIO_InitTypeDef g = {};
  g.Pin = GPIO_PIN_11 | GPIO_PIN_12;
  g.Mode = GPIO_MODE_AF_PP;
  g.Pull = GPIO_NOPULL;
  g.Speed = GPIO_SPEED_FREQ_HIGH;
  g.Alternate = GPIO_AF10_OTG2_HS;
  HAL_GPIO_Init(GPIOA, &g);
  HAL_PWREx_EnableUSBVoltageDetector();
  __HAL_RCC_USB2_OTG_FS_CLK_ENABLE();
  NVIC_SetPriority(OTG_FS_IRQn, configLIBRARY_MAX_SYSCALL_INTERRUPT_PRIORITY);
#else
#error "Only the OTG_FS host port is supported"
#endif
}

bool Complete(uint8_t address, tuh_msc_complete_data_t const *data) {
  (void)address;
  // TinyUSB calls this whatever became of the data and status stages, and
  // leaves the last command's status behind if this one's never came: check it
  // is ours and complete, then wipe it.
  msc_csw_t *csw = const_cast<msc_csw_t *>(data->csw);
  const bool ok = csw->signature == MSC_CSW_SIGNATURE &&
                  csw->tag == data->cbw->tag && csw->data_residue == 0 &&
                  csw->status == MSC_CSW_STATUS_PASSED;
  *csw = msc_csw_t{};
  usb_host().OnComplete(data->user_arg, ok);
  return true;
}

// A fixed-width SCSI string, without its trailing spaces.
void CopyTrimmed(char *dst, const uint8_t *src, size_t n) {
  memcpy(dst, src, n);
  dst[n] = 0;
  while (n && (dst[n - 1] == ' ' || !dst[n - 1])) dst[--n] = 0;
}

}  // namespace

void UsbHostService::Initialise() {
  done_ = xSemaphoreCreateBinary();
  pinMode(GTE_PIN_USB_HOST_VBUS_FAULT, INPUT_PULLUP);
  pinMode(GTE_PIN_USB_HOST_VBUS_EN, OUTPUT);
  digitalWrite(GTE_PIN_USB_HOST_VBUS_EN, LOW);
  HardwareInit();
}

void UsbHostService::Tick() {
  if (!started_) {
    started_ = true;
    tusb_rhport_init_t init = {TUSB_ROLE_HOST, TUSB_SPEED_AUTO};
    if (!tusb_init(kRhport, &init)) Warn(kUsbHostInitFailed, "tusb_init");
  }
  PollVbus();
  tuh_task_ext(1, false);
}

void UsbHostService::PollVbus() {
  const uint32_t now = millis();
  if (vbus_on_ && (recover_ || !vbus_wanted_)) {
    LogInfo(recover_ ? "The USB stick stopped answering: power-cycling the port"
                     : "VBUS off");
    recover_ = false;
    digitalWrite(GTE_PIN_USB_HOST_VBUS_EN, LOW);
    vbus_on_ = false;
    vbus_off_ms_ = now;
  } else if (!vbus_on_ && vbus_wanted_ &&
             (!vbus_off_ms_ || now - vbus_off_ms_ >= kPowerCycleMs)) {
    digitalWrite(GTE_PIN_USB_HOST_VBUS_EN, HIGH);
    vbus_on_ = true;
    recover_ = false;
    LogInfo("VBUS on");
  }
  // The switch pulls its fault output low; inrush may blip it.
  const bool fault =
      vbus_on_ && digitalRead(GTE_PIN_USB_HOST_VBUS_FAULT) == LOW;
  if (fault == fault_) {
    fault_change_ms_ = now;
  } else if (now - fault_change_ms_ >= kFaultDebounceMs) {
    Lock();
    fault_ = fault;
    Unlock();
    if (!fault) ClearWarning(kUsbHostVbusFault);
  }
  // Again if the user clears it while the fault is still there (issue #19).
  if (fault_ && now - fault_warn_ms_ >= kFaultWarnMs) {
    fault_warn_ms_ = now;
    if (!log().WarningActive(kUsbHostVbusFault.code)) Warn(kUsbHostVbusFault);
  }
}

void UsbHostService::OnStick(uint8_t address, bool mounted) {
  if (mounted && !address_) {
    blocks_ = tuh_msc_get_block_count(address, kLun);
    address_ = address;
    other_device_ = false;
    LogInfo("USB stick connected");
  } else if (!mounted && address == address_) {
    address_ = 0;
    xSemaphoreGive(static_cast<SemaphoreHandle_t>(done_));
    LogInfo("USB stick disconnected");
  }
}

void UsbHostService::OnDevice(bool mounted) {
  other_device_ = mounted && !address_;
  if (other_device_) LogInfo("USB device connected that isn't a USB stick");
}

void UsbHostService::OnComplete(uintptr_t transfer, bool ok) {
  if (transfer != transfer_) return;  // one already given up on
  transfer_ok_ = ok;
  transfer_ = 0;
  xSemaphoreGive(static_cast<SemaphoreHandle_t>(done_));
}

// One SCSI command, start to finish. The Volume's lock lets only one task in.
bool UsbHostService::Transfer(Command command, uint32_t block, uint32_t count,
                              void *data) {
  static uintptr_t last = 0;
  const uint8_t address = address_;
  if (!address) return false;
  if (!++last) ++last;
  const uintptr_t id = last;
  SemaphoreHandle_t done = static_cast<SemaphoreHandle_t>(done_);
  xSemaphoreTake(done, 0);
  transfer_ok_ = false;
  transfer_ = id;
  bool queued = false;
  switch (command) {
    case Command::kInquiry:
      queued = tuh_msc_inquiry(address, kLun,
                               static_cast<scsi_inquiry_resp_t *>(data),
                               Complete, id);
      break;
    case Command::kRead:
      queued = tuh_msc_read10(address, kLun, data, block,
                              static_cast<uint16_t>(count), Complete, id);
      break;
    case Command::kWrite:
      queued = tuh_msc_write10(address, kLun, data, block,
                               static_cast<uint16_t>(count), Complete, id);
      break;
  }
  if (!queued) {
    transfer_ = 0;
    return false;
  }
  const uint32_t start = millis();
  while (transfer_ == id && address_ == address) {
    watchdog().CheckinCurrent();
    xSemaphoreTake(done, pdMS_TO_TICKS(100));
    if (millis() - start <= kTransferMs) continue;
    // Not answering: power-cycle it. Only return once it's gone, as until then
    // the host controller may still write to `data`.
    transfer_ = 0;
    recover_ = true;
    for (int i = 0; i < 30 && address_ == address; i++) {
      watchdog().CheckinCurrent();
      vTaskDelay(pdMS_TO_TICKS(100));
    }
    return false;
  }
  const bool ok = transfer_ok_;
  transfer_ = 0;
  if (address_ != address) vTaskDelay(pdMS_TO_TICKS(10));
  return ok && address_ == address;
}

bool UsbHostService::Open(char *why, size_t size) {
  const uint8_t address = address_;
  if (!address) {
    snprintf(why, size, "not a USB stick");
    return false;
  }
  const uint32_t block_size = tuh_msc_get_block_size(address, kLun);
  if (block_size != kBlockSize) {
    snprintf(why, size, "%" PRIu32 "-byte sectors", block_size);
    return false;
  }
  alignas(32) static scsi_inquiry_resp_t inquiry;
  name_[0] = 0;
  if (Transfer(Command::kInquiry, 0, 0, &inquiry)) {
    char vendor[9], product[17];
    CopyTrimmed(vendor, inquiry.vendor_id, 8);
    CopyTrimmed(product, inquiry.product_id, 16);
    snprintf(name_, sizeof(name_), "%s %s", vendor, product);
  }
  return true;
}

bool UsbHostService::Read(uint32_t block, uint32_t count, uint8_t *data) {
  while (count) {
    const uint32_t n = count < kMaxBlocks ? count : kMaxBlocks;
    if (!Transfer(Command::kRead, block, n, data)) return false;
    block += n;
    count -= n;
    data += n * kBlockSize;
  }
  return true;
}

bool UsbHostService::Write(uint32_t block, uint32_t count,
                           const uint8_t *data) {
  while (count) {
    const uint32_t n = count < kMaxBlocks ? count : kMaxBlocks;
    if (!Transfer(Command::kWrite, block, n, const_cast<uint8_t *>(data)))
      return false;
    block += n;
    count -= n;
    data += n * kBlockSize;
  }
  return true;
}

void UsbHostService::Describe(char *buf, size_t size) const {
  snprintf(buf, size, "%s, %" PRIu32 " blocks x 512 B = %" PRIu32 " MiB", name_,
           blocks_, blocks_ / 2048);
}

void UsbHostService::GetStatus(StatusList *list) {
  list->Boolean("vbusFault", "USB-A power fault", fault_);
}

// ------------------------------------------------------------------- SCPI

namespace {

void DiagVbus(ScpiCall *c) {
  int32_t on;
  if (c->ExpectParams(1) && c->IntegerParam(0, 0, 1, &on))
    usb_host().SetVbus(on != 0);
}

}  // namespace

void UsbHostService::RegisterScpiCommands(ScpiRegistry *r) {
  /** @scpi
   * command: DIAGnostic:USBHost:VBUS
   * form: set
   * syntax: DIAGnostic:USBHost:VBUS <0|1>
   * brief: Switch the USB-A port's power off (0) or on (1), so a USB stick really disconnects.
   * details: Lasts until the next restart.
   * param: state | integer 0-1 | 0 switches it off
   * errors: -203, -222
   * group: Engineering
   * example: DIAG:USBH:VBUS 0 | The USB stick loses power, as if it were unplugged.
   */
  r->Register("DIAGnostic:USBHost:VBUS", DiagVbus, nullptr, kScpiProtected);
}

}  // namespace gte

// ------------------------------------------------------- TinyUSB callbacks

extern "C" void OTG_FS_IRQHandler(void) {
  tusb_int_handler(GTE_USB_HOST_RHPORT, true);
}

void tuh_msc_mount_cb(uint8_t address) {
  gte::usb_host().OnStick(address, true);
}

void tuh_mount_cb(uint8_t address) {
  (void)address;
  gte::usb_host().OnDevice(true);
}

void tuh_umount_cb(uint8_t address) {
  (void)address;
  gte::usb_host().OnDevice(false);
}

void tuh_msc_umount_cb(uint8_t address) {
  gte::usb_host().OnStick(address, false);
}
