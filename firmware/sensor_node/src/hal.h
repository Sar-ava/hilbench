// Hardware abstraction layer for the sensor-node DUT firmware.
//
// The command protocol (protocol.cpp) only talks to this interface, so it can
// be compiled and unit-tested on a PC with a mock HAL (see test/), and run on
// the RP2040 with the Arduino implementation (hal_arduino.cpp).
#pragma once
#include <stddef.h>
#include <stdint.h>

namespace dut {

struct EnvReading {
  bool ok;
  float temp_c;
  float humidity_pct;
};

class Hal {
 public:
  virtual ~Hal() = default;

  // ADC: raw 12-bit counts for a channel (0..2 map to GPIO26..28).
  virtual uint16_t adcRead(uint8_t channel) = 0;
  virtual void delayMicros(uint32_t us) = 0;

  // I2C: returns true if a device ACKs at this 7-bit address.
  virtual bool i2cProbe(uint8_t address) = 0;
  virtual EnvReading readEnvironment() = 0;  // BME280 on I2C

  // CAN: put the controller in loopback mode, send `count` frames, return
  // how many came back intact.
  virtual uint16_t canLoopback(uint16_t count) = 0;

  // GPIO loopback: drive output pin of pair i, read input pin of pair i.
  // Pairs are jumpered on the fixture (design-for-test loopback).
  virtual uint8_t gpioPairCount() const = 0;
  virtual void gpioWrite(uint8_t pair, bool level) = 0;
  virtual bool gpioRead(uint8_t pair) = 0;

  virtual uint32_t uniqueId() = 0;
};

}  // namespace dut
