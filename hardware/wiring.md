# Hardware build (about $35)

The real-hardware version uses off-the-shelf breakout boards on a breadboard
or perfboard. The Pico plays the DUT; your laptop is the test station.

## Bill of materials

| Qty | Part | Purpose | Approx. price |
|---|---|---|---|
| 1 | Raspberry Pi Pico (RP2040) | DUT microcontroller | $4 |
| 1 | BME280 breakout (I2C, address 0x76) | Temperature / humidity sensor | $6 |
| 1 | MCP2515 + TJA1050 CAN module (8 MHz crystal) | CAN controller + transceiver | $4 |
| 1 | LM4040 2.5 V shunt reference (or TL431 set to 2.500 V) + 1 kΩ | Calibration reference | $2 |
| 2 | 10 kΩ 0.1 % resistors | 3V3 divider (÷2) | $2 |
| 1 | 10 kΩ + 20 kΩ 0.1 % resistors | VBUS divider (÷3) | $2 |
| 4 | Jumper wires | GPIO loopback pairs (design-for-test) | — |
| 1 | 3-pin header + jumper | CAL source select (GND / 2.5 V ref) | — |
| 1 | Breadboard, USB cable | — | $8 |
| — | Optional: 100 µF / 10 µF caps | Show the ripple test catching a missing cap | — |

## Wiring

| Pico pin | Connects to | Notes |
|---|---|---|
| GP26 / ADC0 | Midpoint of 10 k / 10 k divider from 3V3(OUT) to GND | Measures 3V3 rail ÷ 2 |
| GP27 / ADC1 | Midpoint of 20 k (top) / 10 k (bottom) divider from VBUS to GND | Measures VBUS ÷ 3 |
| GP28 / ADC2 | CAL jumper: GND **or** LM4040 2.500 V | Two-point calibration input |
| GP4 / GP5 | BME280 SDA / SCL | I2C0, with module pull-ups |
| GP16 / GP18 / GP19 | MCP2515 SO (MISO) / SCK / SI (MOSI) | SPI0 |
| GP17 | MCP2515 CS | |
| GP6→GP7, GP8→GP9, GP10→GP11, GP12→GP13 | Jumper wires | GPIO loopback: pull one to simulate an open joint |
| 3V3(OUT), GND | BME280 VCC, MCP2515 VCC* | *MCP2515 modules with TJA1050 need 5 V: use VBUS for module VCC |

## Bring-up

1. Flash the firmware: build it in CI (download `firmware-uf2`) or with
   arduino-cli locally, hold BOOTSEL, plug in the Pico, copy the `.uf2`.
2. Calibrate the fixture once: `hilbench calibrate --port COM5 --fixture FX-01`
   (it asks you to move the CAL jumper between GND and the reference).
3. Test a board: `hilbench test --port COM5 --serial SN-00001 --fixture FX-01`.
4. Inject defects the way a real line would see them: pull a GPIO jumper
   (open joint), unplug the BME280 (missing part), remove the output cap
   (ripple), flash the old firmware tag `1.1.0` (wrong firmware).
