// Host-side unit tests for the firmware command protocol, using a mock HAL.
// Build and run:  make -C firmware test
#include <stdio.h>
#include <string.h>

#include <string>

#include "../sensor_node/src/protocol.h"

using dut::EnvReading;

class MockHal : public dut::Hal {
 public:
  uint16_t adc[3] = {2048, 1365, 3103};
  bool bme_present = true;
  uint16_t can_drop = 0;  // frames lost per loopback call
  uint32_t stuck_low_mask = 0;
  int adc_calls = 0;
  uint32_t delayed_us = 0;
  bool out_level[4] = {false, false, false, false};

  uint16_t adcRead(uint8_t ch) override {
    ++adc_calls;
    return adc[ch];
  }
  void delayMicros(uint32_t us) override { delayed_us += us; }
  bool i2cProbe(uint8_t a) override { return bme_present && a == 0x76; }
  EnvReading readEnvironment() override { return {bme_present, 23.5f, 41.25f}; }
  uint16_t canLoopback(uint16_t n) override { return n > can_drop ? n - can_drop : 0; }
  uint8_t gpioPairCount() const override { return 4; }
  void gpioWrite(uint8_t p, bool level) override { out_level[p] = level; }
  bool gpioRead(uint8_t p) override { return (stuck_low_mask & (1u << p)) ? false : out_level[p]; }
  uint32_t uniqueId() override { return 0xC0FFEE42; }
};

static int failures = 0, checks = 0;

static void expect_eq(const std::string& got, const std::string& want, const char* what) {
  ++checks;
  if (got != want) {
    ++failures;
    printf("FAIL %s\n   got:  '%s'\n   want: '%s'\n", what, got.c_str(), want.c_str());
  }
}

static std::string run(dut::Protocol& p, const char* cmd) {
  char out[dut::kMaxReply];
  p.handle(cmd, out, sizeof out);
  return out;
}

int main() {
  MockHal hal;
  dut::Protocol p(hal);

  expect_eq(run(p, "*IDN?"), "HILBench,SensorNode,C0FFEE42,1.2.0", "idn");
  expect_eq(run(p, "fw?"), "1.2.0", "case-insensitive command");
  expect_eq(run(p, "  FW?"), "1.2.0", "leading whitespace");

  expect_eq(run(p, "RAIL:V? 0"), "2048", "rail average");
  ++checks;
  if (hal.adc_calls != 16) {
    ++failures;
    printf("FAIL rail should average 16 samples, took %d\n", hal.adc_calls);
  }
  expect_eq(run(p, "RAIL:V? 7"), "ERR", "rail channel out of range");
  expect_eq(run(p, "SYST:ERR?"), "-222,\"Data out of range\"", "error queued");
  expect_eq(run(p, "SYST:ERR?"), "0,\"No error\"", "error queue drained");

  expect_eq(run(p, "RAIL:STREAM? 1,4,1000"), "1365,1365,1365,1365", "stream");
  ++checks;
  if (hal.delayed_us != 4000) {
    ++failures;
    printf("FAIL stream pacing: %u us\n", hal.delayed_us);
  }
  expect_eq(run(p, "RAIL:STREAM? 1,0,1000"), "ERR", "stream zero samples rejected");
  expect_eq(run(p, "RAIL:STREAM? 1,4"), "ERR", "stream missing arg");
  expect_eq(run(p, "RAIL:STREAM? 1,4,abc"), "ERR", "stream malformed arg");
  run(p, "SYST:ERR?");
  run(p, "SYST:ERR?");
  run(p, "SYST:ERR?");

  expect_eq(run(p, "I2C:SCAN?"), "0x76", "i2c scan");
  expect_eq(run(p, "ENV:TEMP?"), "23.50", "temperature");
  expect_eq(run(p, "ENV:HUM?"), "41.25", "humidity");

  expect_eq(run(p, "CAN:LOOP? 20"), "20/20", "can loopback ok");
  hal.can_drop = 3;
  expect_eq(run(p, "CAN:LOOP? 20"), "17/20", "can loopback losses");
  expect_eq(run(p, "SELFTEST?"), "FAIL:CAN", "selftest catches CAN");
  hal.can_drop = 0;

  expect_eq(run(p, "GPIO:LOOP?"), "OK", "gpio loopback ok");
  hal.stuck_low_mask = 0b0100;
  expect_eq(run(p, "GPIO:LOOP?"), "FAIL:4", "gpio open on pair 2");
  hal.stuck_low_mask = 0;

  hal.bme_present = false;
  expect_eq(run(p, "I2C:SCAN?"), "NONE", "i2c none");
  expect_eq(run(p, "ENV:TEMP?"), "ERR", "env missing");
  expect_eq(run(p, "SYST:ERR?"), "-240,\"Sensor not responding\"", "env error code");
  expect_eq(run(p, "SELFTEST?"), "FAIL:ENV_SENSOR", "selftest catches sensor");
  hal.bme_present = true;
  expect_eq(run(p, "SELFTEST?"), "PASS", "selftest pass");

  expect_eq(run(p, "BOGUS"), "ERR", "unknown command");
  expect_eq(run(p, "SYST:ERR?"), "-113,\"Undefined header\"", "unknown command error");

  // queue overflow keeps the newest slot as an overflow marker
  for (int i = 0; i < 10; ++i) run(p, "BOGUS");
  for (int i = 0; i < 7; ++i) run(p, "SYST:ERR?");
  expect_eq(run(p, "SYST:ERR?"), "-350,\"Queue overflow\"", "queue overflow");

  // small output buffer must not overflow
  char tiny[8];
  p.handle("*IDN?", tiny, sizeof tiny);
  ++checks;
  if (strlen(tiny) != 7) {
    ++failures;
    printf("FAIL truncation: '%s'\n", tiny);
  }

  printf("%d/%d checks passed\n", checks - failures, checks);
  return failures ? 1 : 0;
}
