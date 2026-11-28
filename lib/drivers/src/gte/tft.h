// The LCD Board's TFT (issue #50): an ST7789 320x170 panel on SPI4 (sw-001's
// pins), written by DMA1 Stream 0, and its backlight on PE5 (TIM15 CH1 PWM at
// sw-001's 25 kHz).
//
// SPI4 runs write-only (simplex transmit) from APB2: 120 MHz / 2 = 60 MHz, just
// under the panel's 62.5 MHz limit. Commands go out polled. Pixel data goes by
// DMA once interrupts are usable (after the scheduler starts), and polled
// before that; either way the done callback runs when the last bit is out.
// The Fatal Error screen aborts any DMA and uses the polled path with
// interrupts masked.
#pragma once
#include <cstddef>
#include <cstdint>

namespace gte {

class Tft {
 public:
  static constexpr int kWidth = 320;  // as drawn (landscape)
  static constexpr int kHeight = 170;
  static constexpr uint32_t kBacklightHz = 25000;

  // Pins, SPI4, DMA and the backlight timer; resets the panel. The backlight
  // stays off until SetBacklight().
  void Begin();

  // Polled: DC low for `cmd`, then DC high for `params` (if any).
  void Command(const uint8_t *cmd, size_t cmd_size, const uint8_t *params,
               size_t param_size);
  // `cmd` polled, then `pixels`: by DMA if `dma`, else polled. `done` runs when
  // the transfer has finished (from the SPI interrupt for DMA).
  void Pixels(const uint8_t *cmd, size_t cmd_size, const uint8_t *pixels,
              size_t size, bool dma);
  void SetDoneCallback(void (*done)()) { done_ = done; }
  bool busy() const { return busy_; }

  void SetBacklight(uint8_t percent);  // 0-100
  uint8_t backlight() const { return backlight_; }

  // For the Fatal Error screen (interrupts masked): stop any DMA transfer and
  // leave SPI4 ready for polled writes.
  void AbortForFatal();

  uint32_t dma_transfers() const { return dma_transfers_; }
  uint32_t dma_errors() const { return dma_errors_; }

  // Interrupt handlers' bodies.
  void OnSpiIrq();
  void OnDmaIrq();

 private:
  void Transmit(const uint8_t *data, size_t size);  // polled
  void StartDma(const uint8_t *data, size_t size);
  void Finish();
  volatile bool busy_ = false;
  void (*done_)() = nullptr;
  const uint8_t *dma_next_ = nullptr;  // the rest of a > 64 KB transfer
  size_t dma_left_ = 0;
  uint8_t backlight_ = 0;
  volatile uint32_t dma_transfers_ = 0;
  volatile uint32_t dma_errors_ = 0;
};

Tft &tft();

}  // namespace gte
