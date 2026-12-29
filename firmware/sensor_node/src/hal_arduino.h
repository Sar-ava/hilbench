// Arduino (arduino-pico core) implementation of the HAL for the RP2040 DUT.
#pragma once
#ifdef ARDUINO
#include "hal.h"

namespace dut {

class ArduinoHal : public Hal {
 public:
  void begin();

  uint16_t adcRead(uint8_t channel) override;
  void delayMicros(uint32_t us) override;
  bool i2cProbe(uint8_t address) override;
  EnvReading readEnvironment() override;
  uint16_t canLoopback(uint16_t count) override;
  uint8_t gpioPairCount() const override;
  void gpioWrite(uint8_t pair, bool level) override;
  bool gpioRead(uint8_t pair) override;
  uint32_t uniqueId() override;

 private:
  bool env_ok_ = false;
  bool can_ok_ = false;
};

}  // namespace dut
#endif
