// HILBench sensor-node DUT firmware (Raspberry Pi Pico / RP2040, arduino-pico core).
// Reads newline-terminated commands on USB serial and answers per src/protocol.h.
#include "src/hal_arduino.h"
#include "src/protocol.h"

static dut::ArduinoHal hal;
static dut::Protocol protocol(hal);
static char line[dut::kMaxLine];
static size_t line_len = 0;
static char reply_buf[dut::kMaxReply];

void setup() {
  Serial.begin(115200);
  hal.begin();
}

void loop() {
  while (Serial.available()) {
    char c = static_cast<char>(Serial.read());
    if (c == '\r') continue;
    if (c == '\n') {
      line[line_len] = '\0';
      if (line_len) {
        protocol.handle(line, reply_buf, sizeof reply_buf);
        Serial.println(reply_buf);
      }
      line_len = 0;
    } else if (line_len + 1 < sizeof line) {
      line[line_len++] = c;
    } else {
      line_len = 0;  // over-long line: drop it
      Serial.println("ERR");
    }
  }
}
