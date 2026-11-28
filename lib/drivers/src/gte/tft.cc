#include "gte/tft.h"

#include <Arduino.h>
#include <HardwareTimer.h>

namespace gte {

static Tft g_tft;
Tft &tft() { return g_tft; }

namespace {

// PE0 RST, PE1 DC, PE4 CS (outputs); PE2 SCK, PE6 MOSI (SPI4, AF5); PE5
// backlight (TIM15 CH1, AF4). See variant_p0004_pcb_001_v1.h.
constexpr uint32_t kRst = 1u << 0, kDc = 1u << 1, kCs = 1u << 4;
constexpr size_t kMaxChunk = 65535;  // SPI TSIZE and DMA NDTR are 16-bit
constexpr uint32_t kDmaStream0Flags = 0x3D;  // FEIF0 DMEIF0 TEIF0 HTIF0 TCIF0
constexpr uint32_t kIrqPriority = 6;  // within FreeRTOS's FromISR range (>= 5)

HardwareTimer *g_backlight_timer = nullptr;

inline void PinHigh(uint32_t m) { GPIOE->BSRR = m; }
inline void PinLow(uint32_t m) { GPIOE->BSRR = m << 16; }

void SpiOff() {
  SPI4->IER = 0;
  SPI4->CR1 &= ~SPI_CR1_SPE;
  SPI4->CFG1 &= ~SPI_CFG1_TXDMAEN;
  SPI4->IFCR = 0xFF8;  // every clearable flag
}

void DmaOff() {
  DMA1_Stream0->CR &= ~DMA_SxCR_EN;
  while (DMA1_Stream0->CR & DMA_SxCR_EN) {
  }
  DMA1->LIFCR = kDmaStream0Flags;
}

}  // namespace

void Tft::Begin() {
  __HAL_RCC_GPIOE_CLK_ENABLE();
  // Backlight off first, so nothing shows until the first frame is drawn.
  pinMode(GTE_PIN_TFT_BL, OUTPUT);
  digitalWrite(GTE_PIN_TFT_BL, LOW);
  pinMode(GTE_PIN_TFT_RST, OUTPUT);
  pinMode(GTE_PIN_TFT_DC, OUTPUT);
  pinMode(GTE_PIN_TFT_CS, OUTPUT);
  PinHigh(kCs | kDc | kRst);

  GPIO_InitTypeDef g = {};
  g.Pin = GPIO_PIN_2 | GPIO_PIN_6;
  g.Mode = GPIO_MODE_AF_PP;
  g.Pull = GPIO_NOPULL;
  g.Speed = GPIO_SPEED_FREQ_VERY_HIGH;
  g.Alternate = GPIO_AF5_SPI4;
  HAL_GPIO_Init(GPIOE, &g);

  // SPI4 from APB2 (the reset default for SPI45SEL), /2: 60 MHz, mode 0, MSB
  // first, 8-bit, simplex transmit, software NSS (CS is a GPIO). AFCNTR keeps
  // the pins driven between transfers.
  __HAL_RCC_SPI4_CLK_ENABLE();
  __HAL_RCC_SPI4_FORCE_RESET();
  __HAL_RCC_SPI4_RELEASE_RESET();
  SPI4->CR1 = SPI_CR1_SSI;
  SPI4->CFG1 = (0u << SPI_CFG1_MBR_Pos) | (7u << SPI_CFG1_DSIZE_Pos);
  SPI4->CFG2 = SPI_CFG2_MASTER | SPI_CFG2_SSM | SPI_CFG2_AFCNTR |
               (1u << SPI_CFG2_COMM_Pos);

  __HAL_RCC_DMA1_CLK_ENABLE();
  DmaOff();
  DMAMUX1_Channel0->CCR = DMA_REQUEST_SPI4_TX;
  DMA1_Stream0->PAR = reinterpret_cast<uint32_t>(&SPI4->TXDR);
  DMA1_Stream0->FCR = 0;  // direct mode
  NVIC_SetPriority(SPI4_IRQn, kIrqPriority);
  NVIC_EnableIRQ(SPI4_IRQn);
  NVIC_SetPriority(DMA1_Stream0_IRQn, kIrqPriority);
  NVIC_EnableIRQ(DMA1_Stream0_IRQn);

  // Hardware reset (sw-001's timing).
  PinLow(kRst);
  delay(10);
  PinHigh(kRst);
  delay(10);
}

void Tft::Transmit(const uint8_t *data, size_t size) {
  while (size) {
    size_t n = size > kMaxChunk ? kMaxChunk : size;
    SPI4->CR2 = n;
    SPI4->CR1 |= SPI_CR1_SPE;
    SPI4->CR1 |= SPI_CR1_CSTART;
    for (size_t i = 0; i < n; i++) {
      while (!(SPI4->SR & SPI_SR_TXP)) {
      }
      *reinterpret_cast<volatile uint8_t *>(&SPI4->TXDR) = data[i];
    }
    while (!(SPI4->SR & SPI_SR_EOT)) {
    }
    SpiOff();
    data += n;
    size -= n;
  }
}

void Tft::Command(const uint8_t *cmd, size_t cmd_size, const uint8_t *params,
                  size_t param_size) {
  while (busy_) {
  }
  PinLow(kCs | kDc);
  Transmit(cmd, cmd_size);
  PinHigh(kDc);
  if (param_size) Transmit(params, param_size);
  PinHigh(kCs);
}

void Tft::Pixels(const uint8_t *cmd, size_t cmd_size, const uint8_t *pixels,
                 size_t size, bool dma) {
  while (busy_) {
  }
  busy_ = true;
  PinLow(kCs | kDc);
  Transmit(cmd, cmd_size);
  PinHigh(kDc);
  if (!dma) {
    Transmit(pixels, size);
    Finish();
    return;
  }
  // The pixels may still be in the D-cache: write them out to AXI SRAM, where
  // DMA reads them.
  SCB_CleanDCache_by_Addr(
      reinterpret_cast<uint32_t *>(const_cast<uint8_t *>(pixels)),
      static_cast<int32_t>(size));
  StartDma(pixels, size);
}

void Tft::StartDma(const uint8_t *data, size_t size) {
  size_t n = size > kMaxChunk ? kMaxChunk : size;
  dma_next_ = data + n;
  dma_left_ = size - n;
  DmaOff();
  DMA1_Stream0->M0AR = reinterpret_cast<uint32_t>(data);
  DMA1_Stream0->NDTR = n;
  DMA1_Stream0->CR = DMA_SxCR_DIR_0 | DMA_SxCR_MINC | DMA_SxCR_PL_0 |
                     DMA_SxCR_TEIE | DMA_SxCR_DMEIE;
  DMA1_Stream0->CR |= DMA_SxCR_EN;
  SPI4->CR2 = n;
  SPI4->CFG1 |= SPI_CFG1_TXDMAEN;
  SPI4->IER = SPI_IER_EOTIE;
  SPI4->CR1 |= SPI_CR1_SPE;
  SPI4->CR1 |= SPI_CR1_CSTART;
}

void Tft::Finish() {
  PinHigh(kCs);
  busy_ = false;
  if (done_) done_();
}

void Tft::OnSpiIrq() {
  if (!(SPI4->SR & SPI_SR_EOT)) {
    SPI4->IFCR = 0xFF8;
    return;
  }
  SpiOff();
  DmaOff();
  if (dma_left_) {
    StartDma(dma_next_, dma_left_);
    return;
  }
  dma_transfers_ = dma_transfers_ + 1;
  Finish();
}

void Tft::OnDmaIrq() {
  if (DMA1->LISR & (DMA_LISR_TEIF0 | DMA_LISR_DMEIF0)) {
    dma_errors_ = dma_errors_ + 1;
    SpiOff();
    DmaOff();
    dma_left_ = 0;
    Finish();
    return;
  }
  DMA1->LIFCR = kDmaStream0Flags;
}

void Tft::AbortForFatal() {
  NVIC_DisableIRQ(SPI4_IRQn);
  NVIC_DisableIRQ(DMA1_Stream0_IRQn);
  if (SPI4->CR1 & SPI_CR1_CSTART) SPI4->CR1 |= SPI_CR1_CSUSP;
  DmaOff();
  SpiOff();
  dma_left_ = 0;
  done_ = nullptr;
  busy_ = false;
  PinHigh(kCs);
}

void Tft::SetBacklight(uint8_t percent) {
  if (percent > 100) percent = 100;
  if (!g_backlight_timer) {
    g_backlight_timer = new HardwareTimer(TIM15);
    g_backlight_timer->setPWM(1, GTE_PIN_TFT_BL, kBacklightHz, percent);
  } else {
    g_backlight_timer->setCaptureCompare(1, percent, PERCENT_COMPARE_FORMAT);
  }
  backlight_ = percent;
}

}  // namespace gte

extern "C" void SPI4_IRQHandler(void) { gte::tft().OnSpiIrq(); }
extern "C" void DMA1_Stream0_IRQHandler(void) { gte::tft().OnDmaIrq(); }
