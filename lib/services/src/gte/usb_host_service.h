// The USB_HOST Service (issue #47): TinyUSB's host stack on the USB-A port, its
// VBUS switch, and the USB stick plugged into it. The Storage Service uses the
// stick as a BlockDevice. One stick, first LUN, no hubs.
#pragma once
#include <cstddef>
#include <cstdint>

#include "gte/base_service.h"
#include "gte/block_device.h"
#include "gte/error_code.h"

namespace gte {

GTE_ERROR_CODE(kUsbHostVbusFault, 1001, kWarning,
               "USB-A port overcurrent or power fault");
GTE_ERROR_CODE(kUsbHostInitFailed, 1002, kWarning,
               "USB host stack failed to start");
static_assert(CodeBelongsTo(kUsbHostVbusFault.code, ServiceId::kUsbHost),
              "USB_HOST codes are 1001-1099");

class UsbHostService : public BaseService, public BlockDevice {
 public:
  // USB Services run at the highest priority (issue #10).
  UsbHostService()
      : BaseService(ServiceId::kUsbHost, TaskSettings{1, 2048, 4}) {}
  const char *DisplayName() const override { return "USB Host"; }
  void RegisterScpiCommands(ScpiRegistry *registry) override;

  bool stick_connected() const { return address_ != 0; }
  // Switch the port's power (DIAG); a stick really disconnects.
  void SetVbus(bool on) { vbus_wanted_ = on; }

  // BlockDevice: the stick. Not from the USB_HOST task.
  bool Present() override { return address_ != 0 || other_device_; }
  bool Open(char *why, size_t size) override;
  void Close() override {}
  uint32_t blocks() const override { return blocks_; }
  bool Read(uint32_t block, uint32_t count, uint8_t *data) override;
  bool Write(uint32_t block, uint32_t count, const uint8_t *data) override;
  void Describe(char *buf, size_t size) const override;

  // TinyUSB callbacks (USB_HOST task).
  void OnStick(uint8_t address, bool mounted);
  void OnDevice(bool mounted);  // any device at all
  void OnComplete(uintptr_t transfer, bool ok);

 protected:
  void Initialise() override;
  void Tick() override;
  void GetStatus(StatusList *list) override;

 private:
  enum class Command : uint8_t { kInquiry, kRead, kWrite };
  bool Transfer(Command command, uint32_t block, uint32_t count, void *data);
  void PollVbus();

  bool started_ = false;
  volatile uint8_t address_ = 0;        // the stick's, 0 = none
  volatile bool other_device_ = false;  // something, but not a stick
  volatile bool vbus_wanted_ = true;
  volatile bool recover_ = false;  // power-cycle the port
  bool vbus_on_ = false;
  uint32_t vbus_off_ms_ = 0;
  bool fault_ = false;
  uint32_t fault_change_ms_ = 0;
  uint32_t fault_warn_ms_ = 0;
  void *done_ = nullptr;  // FreeRTOS semaphore
  volatile uintptr_t transfer_ = 0;
  volatile bool transfer_ok_ = false;
  uint32_t blocks_ = 0;
  char name_[28] = "";
};

UsbHostService &usb_host();

}  // namespace gte
