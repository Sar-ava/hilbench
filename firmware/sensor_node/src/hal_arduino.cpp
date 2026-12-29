#ifdef ARDUINO
#include "hal_arduino.h"

#include <Adafruit_BME280.h>
#include <Arduino.h>
#include <SPI.h>
#include <Wire.h>
#include <mcp2515.h>
#include <pico/unique_id.h>

namespace dut {

namespace {
// Pin map (see hardware/wiring.md)
constexpr uint8_t kAdcPins[3] = {26, 27, 28};   // 3V3 divider, VBUS divider, 2.500 V reference
constexpr uint8_t kSda = 4, kScl = 5;           // I2C0 -> BME280
constexpr uint8_t kCanCs = 17;                  // SPI0 CS -> MCP2515
// Fixture loopback pairs: output pin -> input pin, jumpered on the fixture
constexpr uint8_t kGpioOut[4] = {6, 8, 10, 12};
constexpr uint8_t kGpioIn[4] = {7, 9, 11, 13};

Adafruit_BME280 bme;
MCP2515 can(kCanCs);
}  // namespace

void ArduinoHal::begin() {
  analogReadResolution(12);
  Wire.setSDA(kSda);
  Wire.setSCL(kScl);
  Wire.begin();
  env_ok_ = bme.begin(0x76, &Wire) || bme.begin(0x77, &Wire);
  SPI.begin();
  can_ok_ = (can.reset() == MCP2515::ERROR_OK) && (can.setBitrate(CAN_500KBPS, MCP_8MHZ) == MCP2515::ERROR_OK) &&
            (can.setLoopbackMode() == MCP2515::ERROR_OK);
  for (uint8_t i = 0; i < 4; ++i) {
    pinMode(kGpioOut[i], OUTPUT);
    digitalWrite(kGpioOut[i], LOW);
    pinMode(kGpioIn[i], INPUT_PULLDOWN);
  }
}

uint16_t ArduinoHal::adcRead(uint8_t channel) { return static_cast<uint16_t>(analogRead(kAdcPins[channel])); }

void ArduinoHal::delayMicros(uint32_t us) { delayMicroseconds(us); }

bool ArduinoHal::i2cProbe(uint8_t address) {
  Wire.beginTransmission(address);
  return Wire.endTransmission() == 0;
}

EnvReading ArduinoHal::readEnvironment() {
  if (!env_ok_) return {false, 0.0f, 0.0f};
  return {true, bme.readTemperature(), bme.readHumidity()};
}

uint16_t ArduinoHal::canLoopback(uint16_t count) {
  if (!can_ok_) return 0;
  uint16_t ok = 0;
  for (uint16_t i = 0; i < count; ++i) {
    struct can_frame tx {};
    tx.can_id = 0x123;
    tx.can_dlc = 8;
    for (uint8_t b = 0; b < 8; ++b) tx.data[b] = static_cast<uint8_t>(i + b * 31);
    if (can.sendMessage(&tx) != MCP2515::ERROR_OK) continue;
    struct can_frame rx {};
    uint32_t t0 = millis();
    while (millis() - t0 < 10) {
      if (can.readMessage(&rx) == MCP2515::ERROR_OK) {
        if (rx.can_id == tx.can_id && rx.can_dlc == tx.can_dlc && memcmp(rx.data, tx.data, 8) == 0) ++ok;
        break;
      }
    }
  }
  return ok;
}

uint8_t ArduinoHal::gpioPairCount() const { return 4; }
void ArduinoHal::gpioWrite(uint8_t pair, bool level) { digitalWrite(kGpioOut[pair], level ? HIGH : LOW); }
bool ArduinoHal::gpioRead(uint8_t pair) { return digitalRead(kGpioIn[pair]) == HIGH; }

uint32_t ArduinoHal::uniqueId() {
  pico_unique_board_id_t id;
  pico_get_unique_board_id(&id);
  return (static_cast<uint32_t>(id.id[4]) << 24) | (static_cast<uint32_t>(id.id[5]) << 16) |
         (static_cast<uint32_t>(id.id[6]) << 8) | id.id[7];
}

}  // namespace dut
#endif
