#include "protocol.h"

#include <ctype.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

namespace dut {

namespace {

// Copy and normalise: trim, upper-case the command word only.
void splitCommand(const char* line, char* cmd, size_t cmd_cap, const char** args) {
  while (*line == ' ' || *line == '\t') ++line;
  size_t i = 0;
  while (line[i] && line[i] != ' ' && i + 1 < cmd_cap) {
    cmd[i] = static_cast<char>(toupper(static_cast<unsigned char>(line[i])));
    ++i;
  }
  cmd[i] = '\0';
  const char* rest = line + i;
  while (*rest == ' ') ++rest;
  *args = rest;
}

// Parse up to `max` comma-separated non-negative integers. Returns count, or
// -1 if anything is malformed.
int parseInts(const char* s, long* vals, int max) {
  int n = 0;
  while (*s) {
    if (n == max) return -1;
    char* end = nullptr;
    long v = strtol(s, &end, 10);
    if (end == s || v < 0) return -1;
    vals[n++] = v;
    while (*end == ' ') ++end;
    if (*end == ',') {
      ++end;
    } else if (*end != '\0') {
      return -1;
    }
    s = end;
  }
  return n;
}

size_t reply(char* out, size_t cap, const char* fmt, ...) __attribute__((format(printf, 3, 4)));
size_t reply(char* out, size_t cap, const char* fmt, ...) {
  va_list ap;
  va_start(ap, fmt);
  int n = vsnprintf(out, cap, fmt, ap);
  va_end(ap);
  if (n < 0) {
    out[0] = '\0';
    return 0;
  }
  return static_cast<size_t>(n) < cap ? static_cast<size_t>(n) : cap - 1;
}

}  // namespace

void Protocol::pushError(int code, const char* msg) {
  if (err_count_ == kQueue) {
    // queue overflow: overwrite the newest entry, as SCPI instruments do
    err_code_[kQueue - 1] = -350;
    err_msg_[kQueue - 1] = "Queue overflow";
    return;
  }
  err_code_[err_count_] = code;
  err_msg_[err_count_] = msg;
  ++err_count_;
}

size_t Protocol::popError(char* out, size_t cap) {
  if (err_count_ == 0) return reply(out, cap, "0,\"No error\"");
  size_t n = reply(out, cap, "%d,\"%s\"", err_code_[0], err_msg_[0]);
  for (int i = 1; i < err_count_; ++i) {
    err_code_[i - 1] = err_code_[i];
    err_msg_[i - 1] = err_msg_[i];
  }
  --err_count_;
  return n;
}

size_t Protocol::handle(const char* line, char* out, size_t cap) {
  if (cap == 0) return 0;
  char cmd[24];
  const char* args = nullptr;
  splitCommand(line, cmd, sizeof cmd, &args);
  long v[3];

  if (strcmp(cmd, "*IDN?") == 0) {
    return reply(out, cap, "HILBench,SensorNode,%08lX,%s",
                 static_cast<unsigned long>(hal_.uniqueId()), kFirmwareVersion);
  }
  if (strcmp(cmd, "FW?") == 0) return reply(out, cap, "%s", kFirmwareVersion);
  if (strcmp(cmd, "SYST:ERR?") == 0) return popError(out, cap);

  if (strcmp(cmd, "RAIL:V?") == 0) {
    if (parseInts(args, v, 1) != 1 || v[0] > 2) {
      pushError(-222, "Data out of range");
      return reply(out, cap, "ERR");
    }
    uint32_t sum = 0;
    for (int i = 0; i < 16; ++i) sum += hal_.adcRead(static_cast<uint8_t>(v[0]));
    return reply(out, cap, "%lu", static_cast<unsigned long>((sum + 8) / 16));
  }

  if (strcmp(cmd, "RAIL:STREAM?") == 0) {
    if (parseInts(args, v, 3) != 3 || v[0] > 2 || v[1] < 1 || v[1] > kMaxStream || v[2] < 1 ||
        v[2] > 50000) {
      pushError(-222, "Data out of range");
      return reply(out, cap, "ERR");
    }
    uint32_t period_us = static_cast<uint32_t>(1000000L / v[2]);
    size_t n = 0;
    for (long i = 0; i < v[1]; ++i) {
      uint16_t s = hal_.adcRead(static_cast<uint8_t>(v[0]));
      n += reply(out + n, cap - n, i ? ",%u" : "%u", s);
      if (n + 8 >= cap) {
        pushError(-363, "Output buffer overrun");
        return reply(out, cap, "ERR");
      }
      hal_.delayMicros(period_us);
    }
    return n;
  }

  if (strcmp(cmd, "I2C:SCAN?") == 0) {
    size_t n = 0;
    for (uint8_t a = 0x08; a < 0x78; ++a) {
      if (hal_.i2cProbe(a)) n += reply(out + n, cap - n, n ? " 0x%02X" : "0x%02X", a);
    }
    return n ? n : reply(out, cap, "NONE");
  }

  if (strcmp(cmd, "ENV:TEMP?") == 0 || strcmp(cmd, "ENV:HUM?") == 0) {
    EnvReading r = hal_.readEnvironment();
    if (!r.ok) {
      pushError(-240, "Sensor not responding");
      return reply(out, cap, "ERR");
    }
    float val = (cmd[4] == 'T') ? r.temp_c : r.humidity_pct;
    return reply(out, cap, "%.2f", static_cast<double>(val));
  }

  if (strcmp(cmd, "CAN:LOOP?") == 0) {
    if (parseInts(args, v, 1) != 1 || v[0] < 1 || v[0] > 1000) {
      pushError(-222, "Data out of range");
      return reply(out, cap, "ERR");
    }
    uint16_t got = hal_.canLoopback(static_cast<uint16_t>(v[0]));
    return reply(out, cap, "%u/%ld", got, v[0]);
  }

  if (strcmp(cmd, "GPIO:LOOP?") == 0) {
    uint32_t fail = 0;
    for (uint8_t p = 0; p < hal_.gpioPairCount(); ++p) {
      bool ok = true;
      for (int level = 0; level < 2; ++level) {  // check both stuck-at-0 and stuck-at-1
        hal_.gpioWrite(p, level != 0);
        hal_.delayMicros(50);
        if (hal_.gpioRead(p) != (level != 0)) ok = false;
      }
      hal_.gpioWrite(p, false);
      if (!ok) fail |= (1u << p);
    }
    return fail ? reply(out, cap, "FAIL:%lu", static_cast<unsigned long>(fail)) : reply(out, cap, "OK");
  }

  if (strcmp(cmd, "SELFTEST?") == 0) {
    if (!hal_.i2cProbe(0x76) && !hal_.i2cProbe(0x77)) return reply(out, cap, "FAIL:ENV_SENSOR");
    if (hal_.canLoopback(4) != 4) return reply(out, cap, "FAIL:CAN");
    return reply(out, cap, "PASS");
  }

  pushError(-113, "Undefined header");
  return reply(out, cap, "ERR");
}

}  // namespace dut
