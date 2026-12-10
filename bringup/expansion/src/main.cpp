// Bring-up: the user expansion connectors CN6-CN11 (JST SH, pin 1 = 0V).
//
// Commands on the debug UART (Serial, 115200), one per line; each replies "OK <cmd>":
//   WALK CN<n>  every signal pin of CN<n> as a push-pull output, in 1 ms slots:
//               all high, then each pin alone high (pin 2 first), then all low
//   UART4       CN6: "GTE UART4 <n>\r\n" on TX (PA0) at 115200, every 20 ms
//   LOOP4       CN6 with TX wired to RX: send a line on UART4 and reply
//               "LOOP4 <what came back>" (before the OK)
//   LOOP6       CN9 with MOSI wired to MISO: clock a message out on SPI6 and reply
//               "LOOP6 <what came back>" (before the OK)
//   I2C1/I2C2   CN7/CN8: write A5 5A to address 0x2A at 100 kHz every 10 ms,
//               and toggle ~ALERT as a GPIO
//   SPI6        CN9: "GTE SPI6" at 500 kHz, mode 0, ~CS low around it, every 10 ms
//   PULLDOWN CN<n>  every signal pin of CN<n> as an input with the MCU's weak pull-down:
//               a pin only reads high if something outside pulls it up
//   STOP        every expansion pin back to an input
#include <Arduino.h>
#include <SPI.h>
#include <Wire.h>

struct Connector
{
  const char *name;
  uint8_t count;
  uint32_t pins[5]; // pin 2 upwards
};

static const Connector CONNECTORS[] = {
    {"CN6", 2, {PA0, PA1}},
    {"CN7", 3, {PB6, PB7, PB5}},
    {"CN8", 3, {PB10, PB11, PB12}},
    {"CN9", 4, {PA4, PA5, PA6, PA7}},
    {"CN10", 5, {PC13, PA2, PB1, PC3_C, PB2}},
    {"CN11", 5, {PA3, PC5, PC0, PC15, PC14}},
};

enum class Mode { Idle, Walk, Uart4, I2c1, I2c2, Spi6 };

static Mode mode = Mode::Idle;
static const Connector *walking = nullptr;
static uint8_t slot = 0;
static uint32_t due = 0;
static uint32_t count = 0;

static Uart uart4(PA1, PA0); // RX, TX
static TwoWire i2c1(PB7, PB6); // SDA, SCL
static TwoWire i2c2(PB11, PB10);
static SPIClass spi6(PA7_ALT1, PA6_ALT1, PA5_ALT1); // MOSI, MISO, SCK

static void release()
{
  switch (mode)
  {
  case Mode::Uart4: uart4.end(); break;
  case Mode::I2c1: i2c1.end(); break;
  case Mode::I2c2: i2c2.end(); break;
  case Mode::Spi6: spi6.end(); break;
  default: break;
  }
  for (const Connector &c : CONNECTORS)
    for (uint8_t i = 0; i < c.count; i++)
      pinMode(c.pins[i], INPUT);
  mode = Mode::Idle;
}

static void walkSlot()
{
  // slot 0: all high; 1..count: pin slot-1 alone; count+1: all low
  for (uint8_t i = 0; i < walking->count; i++)
  {
    bool high = slot == 0 || slot == i + 1;
    digitalWrite(walking->pins[i], high ? HIGH : LOW);
  }
  slot = slot >= walking->count + 1 ? 0 : slot + 1;
}

static const Connector *find(const char *name)
{
  for (const Connector &c : CONNECTORS)
    if (strcmp(name, c.name) == 0)
      return &c;
  return nullptr;
}

static bool command(const char *line)
{
  release();
  if (strncmp(line, "PULLDOWN ", 9) == 0)
  {
    const Connector *c = find(line + 9);
    if (!c)
      return false;
    for (uint8_t i = 0; i < c->count; i++)
      pinMode(c->pins[i], INPUT_PULLDOWN);
    return true;
  }
  if (strncmp(line, "WALK ", 5) == 0)
  {
    walking = find(line + 5);
    if (!walking)
      return false;
    for (uint8_t i = 0; i < walking->count; i++)
      pinMode(walking->pins[i], OUTPUT);
    slot = 0;
    mode = Mode::Walk;
    return true;
  }
  if (strcmp(line, "LOOP4") == 0)
  {
    static const char MSG[] = "GTE LOOPBACK 0123456789 ~!@#";
    char got[sizeof(MSG)] = {};
    size_t n = 0;
    uart4.begin(115200);
    while (uart4.available())
      uart4.read();
    uart4.print(MSG);
    uint32_t start = millis();
    while (n < sizeof(MSG) - 1 && millis() - start < 100)
      if (uart4.available())
        got[n++] = (char)uart4.read();
    uart4.end();
    pinMode(PA0, INPUT);
    pinMode(PA1, INPUT);
    Serial.printf("LOOP4 %s\r\n", got);
    return true;
  }
  if (strcmp(line, "LOOP6") == 0)
  {
    static const char MSG[] = "GTE SPI LOOPBACK 0123456789 ~!@#";
    char got[sizeof(MSG)] = {};
    pinMode(PA4, OUTPUT);
    digitalWrite(PA4, HIGH);
    spi6.begin();
    spi6.beginTransaction(SPISettings(500000, MSBFIRST, SPI_MODE0));
    digitalWrite(PA4, LOW);
    for (size_t i = 0; i < sizeof(MSG) - 1; i++)
      got[i] = (char)spi6.transfer(MSG[i]);
    digitalWrite(PA4, HIGH);
    spi6.endTransaction();
    spi6.end();
    for (uint32_t pin : {PA4, PA5, PA6, PA7})
      pinMode(pin, INPUT);
    // replace anything unprintable so the reply stays on one line
    for (size_t i = 0; i < sizeof(MSG) - 1; i++)
      if (got[i] < 0x20 || got[i] > 0x7e)
        got[i] = '?';
    Serial.printf("LOOP6 %s\r\n", got);
    return true;
  }
  if (strcmp(line, "UART4") == 0)
  {
    uart4.begin(115200);
    mode = Mode::Uart4;
  }
  else if (strcmp(line, "I2C1") == 0 || strcmp(line, "I2C2") == 0)
  {
    bool one = line[3] == '1';
    TwoWire &bus = one ? i2c1 : i2c2;
    bus.begin();
    bus.setClock(100000);
    pinMode(one ? PB5 : PB12, OUTPUT);
    mode = one ? Mode::I2c1 : Mode::I2c2;
  }
  else if (strcmp(line, "SPI6") == 0)
  {
    pinMode(PA4, OUTPUT);
    digitalWrite(PA4, HIGH);
    spi6.begin();
    mode = Mode::Spi6;
  }
  else if (strcmp(line, "STOP") != 0)
    return false;
  return true;
}

static void run()
{
  uint32_t now = micros();
  if ((int32_t)(now - due) < 0)
    return;
  switch (mode)
  {
  case Mode::Walk:
    walkSlot();
    due = now + 1000;
    break;
  case Mode::Uart4:
    uart4.printf("GTE UART4 %lu\r\n", (unsigned long)count++);
    due = now + 20000;
    break;
  case Mode::I2c1:
  case Mode::I2c2:
  {
    bool one = mode == Mode::I2c1;
    TwoWire &bus = one ? i2c1 : i2c2;
    bus.beginTransmission(0x2A);
    bus.write(0xA5);
    bus.write(0x5A);
    if (bus.endTransmission() != 0)
    {
      // no device, so a NACK; Wire then times out every later transfer until it's
      // restarted (as Core's I2CBus::Recover() does)
      bus.end();
      bus.begin();
      bus.setClock(100000);
    }
    digitalToggle(one ? PB5 : PB12);
    due = now + 10000;
    break;
  }
  case Mode::Spi6:
  {
    static const char MSG[] = "GTE SPI6";
    spi6.beginTransaction(SPISettings(500000, MSBFIRST, SPI_MODE0));
    digitalWrite(PA4, LOW);
    for (size_t i = 0; i < sizeof(MSG) - 1; i++)
      spi6.transfer(MSG[i]);
    digitalWrite(PA4, HIGH);
    spi6.endTransaction();
    due = now + 10000;
    break;
  }
  default:
    break;
  }
}

void setup()
{
  Serial.begin(115200);
  release();
  Serial.println("EXPANSION READY");
}

void loop()
{
  static char buf[32];
  static size_t len = 0;
  while (Serial.available())
  {
    char c = (char)Serial.read();
    if (c == '\r')
      continue;
    if (c == '\n')
    {
      buf[len] = 0;
      len = 0;
      bool ok = command(buf);
      Serial.printf("%s %s\r\n", ok ? "OK" : "ERR", buf);
    }
    else if (len < sizeof(buf) - 1)
      buf[len++] = c;
  }
  run();
}
