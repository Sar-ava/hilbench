# HILBench

A hardware-in-the-loop (HIL) production test station for a small sensor-node PCBA built around the Raspberry Pi Pico (RP2040). It covers firmware, functional test, ADC calibration, Gauge R&R, design-for-test coverage and thermal-cycling reliability analysis.

> **Status: simulation only.** Every result in this README comes from the built-in simulator. The real-hardware path (firmware, serial transport and wiring guide) is written, but it has **not been built or run on physical hardware**. No measured hardware results exist yet.

## What it does and why I built it

I built HILBench as a personal project. I wanted to show the full workflow a test engineer follows between "the board exists" and "we can ship it", in one small, reproducible repo:

| Area | What is in the repo |
|---|---|
| Firmware | C++ firmware for the Pico (arduino-pico core) with a SCPI-style command protocol over USB serial. The protocol logic sits behind a hardware abstraction layer (`hal.h`), so it is unit-tested on a PC. |
| Functional test | YAML-driven test sequence with limits: firmware version, self-test, 3V3/VBUS rails, rail ripple, I2C (BME280), CAN loopback (MCP2515), GPIO loopback pairs. Results are logged to SQLite. |
| DAQ | Rail capture with ripple peak-to-peak, RMS noise and FFT dominant frequency. |
| Calibration | Two-point ADC calibration per fixture against a 2.500 V reference, with a due date. The station refuses to test if a fixture's calibration is missing or expired. |
| Gauge R&R | ANOVA Gauge R&R across fixtures, before and after calibration. |
| Design for test | Board fault model in YAML → coverage matrix by fault class, list of gaps and a recommended fix for each. |
| Reliability | JESD22-A104-style thermal-cycling plan, interval-censored Weibull fit with confidence intervals, B10 life, bootstrap lower bound and Coffin-Manson acceleration to field years. |

## Hardware

The hardware is designed but **not built** (see Status). Parts as specified in `hardware/wiring.md`:

| Item | Exact part | Notes |
|---|---|---|
| Board (DUT) | Raspberry Pi Pico (RP2040) | |
| Sensor | BME280 breakout, I2C address 0x76 | Temperature / humidity |
| CAN | MCP2515 + TJA1050 module, 8 MHz crystal | Exact module vendor: not known |
| Calibration reference | LM4040 2.5 V shunt reference (or TL431 set to 2.500 V) + 1 kΩ | |
| Dividers | 2 × 10 kΩ 0.1 % (3V3 ÷ 2); 20 kΩ + 10 kΩ 0.1 % (VBUS ÷ 3) | |
| Power supply | USB VBUS (5 V) from the laptop. No bench supply. | |
| Other | Breadboard, USB cable, 4 jumper wires (GPIO loopback), 3-pin header + jumper (CAL select) | |

Wiring (full table and bring-up steps are in [`hardware/wiring.md`](hardware/wiring.md)):

| Pico pin | Connects to |
|---|---|
| GP26 / ADC0 | Midpoint of 10 k / 10 k divider from 3V3(OUT) to GND |
| GP27 / ADC1 | Midpoint of 20 k (top) / 10 k (bottom) divider from VBUS to GND |
| GP28 / ADC2 | CAL jumper: GND or LM4040 2.500 V |
| GP4 / GP5 | BME280 SDA / SCL (I2C0) |
| GP16 / GP18 / GP19 / GP17 | MCP2515 SO / SCK / SI / CS (SPI0) |
| GP6→GP7, GP8→GP9, GP10→GP11, GP12→GP13 | Jumper wires (GPIO loopback) |
| 3V3(OUT), GND | BME280 VCC; the MCP2515/TJA1050 module needs 5 V from VBUS |

There are no schematics, CAD files, PCB layouts, photos or scope captures. The wiring table is the only wiring documentation.

## Install and run

Requirements: Python 3.10 or newer, plus `g++` and `make` for the firmware host tests.

```bash
# 1. Get the code
git clone https://github.com/Sar-ava/hilbench.git
cd hilbench

# 2. Create a virtual environment and install
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"            # or: pip install -r requirements.txt && pip install -e .

# 3. Run the Python tests
pytest -q

# 4. Run the firmware protocol tests on the PC (Linux/macOS, needs g++ with sanitizers)
make -C firmware test

# 5. Run the full simulated demo (writes out/report.html and out/results.db)
hilbench demo
```

Real-hardware commands (written but **untested on hardware**):

```bash
hilbench calibrate --port COM5 --fixture FX-01
hilbench test --port COM5 --serial SN-00001 --fixture FX-01
```

To build the firmware, the GitHub Actions workflow (`.github/workflows/ci.yml`) compiles a `.uf2` with arduino-cli. Whether that CI job has passed on GitHub: not known.

## What was tested, and results

### Software checks (run on 2026-12-29, Python 3.13 on Linux)

| Check | Result |
|---|---|
| `pytest -q` | 21 passed |
| `make -C firmware test` (host build, ASan + UBSan) | 30/30 checks passed |
| `ruff check .` and `ruff format --check .` | Passed |
| `hilbench demo` | Completed; output in `sample_results/` |

### Simulated results (from `hilbench demo`; these are not measurements)

The simulator models three fixtures and a 400-board lot with injected defects. These numbers show the method works. They say nothing about real boards.

| Result | Simulated value |
|---|---|
| Fixture calibration gains | FX-01 1.0000, FX-02 0.9978, FX-03 0.9964 |
| First-pass yield | 94.0 % (400 units) |
| 3V3 Gauge R&R, % of tolerance | 58.3 % before calibration → 4.8 % after |
| DFT coverage | 75 % of fault opportunities; 6 parts with gaps (incl. CAN transceiver, CAN termination, status LED) |
| Thermal cycling (simulated 40 units, −40/+125 °C) | β = 2.39, η = 1688 cycles |
| B10 field life | 15.4 years (assumes ΔT = 40 °C, 2 cycles/day, Coffin-Manson exponent 2) |

Also from the same simulated run, as shown in `sample_results/report.html`:

| Result | Simulated value |
|---|---|
| Escapes (bad board passed) / false failures (good board failed) | 0 / 0 |
| Diagnosis matched the injected defect | 24 of 24 failing boards |
| Number of distinct categories (ndc) | 2 → 24 after calibration |
| 3V3 ripple | 11.3 mV p-p good board; 65.6 mV p-p with missing output cap (limit 30 mV) |
| B10 in test | 659 cycles (90 % lower bound 543) |
| Acceleration factor | 17.0× (Coffin-Manson, n = 2) |
| B10 field life, 90 % lower bound | 12.6 years |

One design finding from the DFT model: the MCP2515's internal loopback never leaves the controller. The CAN test as written would not catch a dead TJA1050 transceiver. The fix is a CAN node on the fixture running in normal mode.

### Sample results included

`sample_results/` contains output from one simulated run:
- `report.html`: full HTML report
- `runs.csv`: 798 test runs (one row per board attempt)
- `meas.csv`: 7,926 individual measurements with limits and pass/fail
- `fixture_calibration/FX-0*.json`: simulated calibration records

## Real hardware vs. simulation

| Part | Status |
|---|---|
| Python station, calibration, GR&R, DFT, Weibull/qualification code | Runs; exercised only with simulated data |
| Firmware protocol logic | Unit-tested on a PC with a mock HAL |
| Firmware on an actual Pico | Not run (not known whether the `.uf2` has been built) |
| Serial transport to a real board | Written, not tested |
| Breadboard build from `wiring.md` | Not built |
| Thermal cycling | Simulated only; needs a thermal chamber |

## Known limits and unfinished parts

- No physical build yet, so there are no measured results.
- **Check before building:** if the MCP2515 module runs from 5 V, its SO (MISO) output may swing to 5 V. RP2040 GPIOs are 3.3 V only. Check the module, and add level shifting or run the MCP2515 at 3.3 V if needed.
- The CAN test does not cover the TJA1050 transceiver or the 120 Ω termination (see DFT finding).
- Field-life numbers depend on an assumed use profile and Coffin-Manson exponent.
- Firmware library versions are not pinned.
- `hardware/wiring.md` step 4 refers to an "old firmware tag 1.1.0"; whether that tag exists: not known.
- No schematic, PCB layout or photos.

## Layout

```
firmware/sensor_node/      C++ firmware for the Pico (protocol, HAL, Arduino sketch)
firmware/test/             host unit tests with a mock HAL
hilbench/                  Python package (station, sim, calibration, daq, grr, dft, qual, report, cli)
configs/                   test limits (sensor_node.yaml) and DFT fault model (board_dft.yaml)
hardware/wiring.md         BOM, pin map, bring-up steps
tests/                     pytest suite
sample_results/            output of one simulated demo run
.github/workflows/ci.yml   CI: lint, tests, demo, firmware host tests, .uf2 build
```

## License

MIT (see `LICENSE`).
