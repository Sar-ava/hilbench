// Line-based text command protocol exposed on the USB serial port.
//
//   *IDN?                    -> HILBench,SensorNode,<uid hex>,<fw>
//   FW?                      -> firmware version
//   SELFTEST?                -> PASS | FAIL:<reason>
//   RAIL:V? <ch>             -> averaged raw ADC counts (16 samples)
//   RAIL:STREAM? <ch>,<n>,<hz> -> n comma-separated raw samples at hz
//   I2C:SCAN?                -> space-separated hex addresses or NONE
//   ENV:TEMP? / ENV:HUM?     -> BME280 reading or ERR
//   CAN:LOOP? <n>            -> <received>/<sent>
//   GPIO:LOOP?               -> OK | FAIL:<bitmask of failing pairs>
//   SYST:ERR?                -> oldest error or 0,"No error"
//
// Unknown or malformed commands push an error to the queue and reply "ERR".
#pragma once
#include <stddef.h>

#include "hal.h"

namespace dut {

constexpr const char* kFirmwareVersion = "1.2.0";
constexpr size_t kMaxLine = 96;
constexpr size_t kMaxReply = 2048;
constexpr int kMaxStream = 256;

class Protocol {
 public:
  explicit Protocol(Hal& hal) : hal_(hal) {}

  // Handle one command line (no trailing newline). Writes a NUL-terminated
  // reply into `out` (capacity `cap`) and returns its length.
  size_t handle(const char* line, char* out, size_t cap);

 private:
  void pushError(int code, const char* msg);
  size_t popError(char* out, size_t cap);

  Hal& hal_;
  static constexpr int kQueue = 8;
  int err_code_[kQueue] = {0};
  const char* err_msg_[kQueue] = {nullptr};
  int err_count_ = 0;
};

}  // namespace dut
