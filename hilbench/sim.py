"""Simulated sensor-node DUT and fixture.

The model reproduces what matters for test engineering:
  * unit-to-unit spread on rails, sensor offset and ripple
  * per-fixture ADC gain/offset error (what calibration removes)
  * per-insertion contact noise (what GR&R repeatability sees)
  * manufacturing defects with realistic signatures
  * solder-joint fatigue that appears after N thermal cycles (for qualification)
"""

from __future__ import annotations

import math
import re
import zlib
from dataclasses import dataclass, field

import numpy as np

ADC_FULL_SCALE = 4095
ADC_VREF = 3.300
DIVIDER = {0: 1 / 2, 1: 1 / 3, 2: 1.0}  # ch0 3V3/2, ch1 VBUS/3, ch2 direct (cal input)
REF_VOLTS = 2.500

FAULT_RATES = {
    "rail_3v3_low": 0.010,  # LDO/buck output low (wrong feedback resistor)
    "bme_missing": 0.012,  # sensor not placed / open I2C joint
    "can_fault": 0.012,  # MCP2515 cracked crystal or SPI open
    "gpio_open": 0.015,  # open solder joint on a header pin
    "bad_decap": 0.012,  # missing / wrong output capacitor -> ripple
    "wrong_fw": 0.005,  # board shipped with old firmware
}


@dataclass
class Fixture:
    """A physical test fixture: its ADC path is never perfect."""

    name: str
    adc_gain: float = 1.0  # multiplicative error of the whole ADC path
    adc_offset: float = 0.0  # counts
    contact_sigma_mv: float = 0.8  # per-insertion contact/IR noise referred to the rail

    @classmethod
    def random(cls, name: str, rng: np.random.Generator) -> Fixture:
        return cls(
            name, adc_gain=float(rng.normal(1.0, 0.008)), adc_offset=float(abs(rng.normal(10, 6)))
        )  # RP2040 ADC offset is positive in practice


@dataclass
class SimUnit:
    serial: str
    v3v3: float
    vbus: float
    ripple_mv: float
    temp_offset_c: float
    humidity_pct: float
    faults: list[str] = field(default_factory=list)
    fatigue_life_cycles: float = math.inf  # cycles to solder-joint failure
    fatigue_mode: str = "gpio_open"
    gpio_bad_pair: int = 0
    cycles: int = 0  # thermal cycles accumulated

    def active_faults(self) -> list[str]:
        f = list(self.faults)
        if self.cycles >= self.fatigue_life_cycles and self.fatigue_mode not in f:
            f.append(self.fatigue_mode)
        return f


def build_unit(
    serial: str, rng: np.random.Generator, faults: list[str] | None = None, fault_rates: dict[str, float] | None = None
) -> SimUnit:
    rates = FAULT_RATES if fault_rates is None else fault_rates
    chosen = list(faults) if faults is not None else [k for k, p in rates.items() if rng.random() < p]
    u = SimUnit(
        serial=serial,
        v3v3=float(rng.normal(3.300, 0.012)),
        vbus=float(rng.normal(5.00, 0.05)),
        ripple_mv=float(rng.lognormal(math.log(7.0), 0.25)),
        temp_offset_c=float(rng.normal(0.4, 0.5)),  # self-heating + sensor tolerance
        humidity_pct=float(rng.normal(42, 3)),
        faults=chosen,
        gpio_bad_pair=int(rng.integers(0, 4)),
    )
    if "rail_3v3_low" in chosen:
        u.v3v3 = float(rng.normal(3.08, 0.03))
    if "bad_decap" in chosen:
        u.ripple_mv = float(rng.uniform(40, 90))
    return u


class SimTransport:
    """Answers the firmware protocol for whichever unit is in the fixture."""

    def __init__(self, fixture: Fixture, rng: np.random.Generator, ambient_c: float = 23.0):
        self.fixture = fixture
        self.rng = rng
        self.ambient_c = ambient_c
        self.unit: SimUnit | None = None
        self.cal_source = "ref"
        self._insertion_err_v = 0.0
        self._errors: list[str] = []

    # fixture operations ------------------------------------------------
    def load(self, unit: SimUnit) -> None:
        self.unit = unit
        # each insertion re-seats pogo pins: a small, fixed-for-this-insertion error
        self._insertion_err_v = float(self.rng.normal(0, self.fixture.contact_sigma_mv / 1000))

    def set_cal_source(self, source: str) -> None:
        assert source in ("gnd", "ref")
        self.cal_source = source

    def close(self) -> None:
        pass

    # ADC model ---------------------------------------------------------
    def _pin_volts(self, ch: int, t: float = 0.0) -> float:
        u = self.unit
        if ch == 2:
            return 0.0 if self.cal_source == "gnd" else REF_VOLTS
        rail = u.v3v3 if ch == 0 else u.vbus
        v = rail + self._insertion_err_v
        if ch == 0:
            # switching ripple on the 3V3 rail (aliased to ~1.3 kHz at the sample rate)
            v += (u.ripple_mv / 2000) * math.sin(2 * math.pi * 1300 * t)
        return v * DIVIDER[ch]

    def _adc(self, ch: int, t: float = 0.0) -> int:
        counts = self._pin_volts(ch, t) / ADC_VREF * ADC_FULL_SCALE
        counts = counts * self.fixture.adc_gain + self.fixture.adc_offset + self.rng.normal(0, 1.2)
        return int(min(max(round(counts), 0), ADC_FULL_SCALE))

    # protocol ----------------------------------------------------------
    def query(self, command: str) -> str:
        cmd, _, args = command.strip().partition(" ")
        cmd = cmd.upper()
        u = self.unit
        faults = u.active_faults() if u else []

        if cmd == "*IDN?":
            return f"HILBench,SensorNode,{zlib.crc32(u.serial.encode()):08X},{self._fw(faults)}"
        if cmd == "FW?":
            return self._fw(faults)
        if cmd == "SYST:ERR?":
            return self._errors.pop(0) if self._errors else '0,"No error"'
        if cmd == "RAIL:V?":
            ch = self._ints(args, 1)
            if ch is None or ch[0] > 2:
                return self._err(-222, "Data out of range")
            return str(round(sum(self._adc(ch[0]) for _ in range(16)) / 16))
        if cmd == "RAIL:STREAM?":
            a = self._ints(args, 3)
            if a is None or a[0] > 2 or not 1 <= a[1] <= 256 or not 1 <= a[2] <= 50000:
                return self._err(-222, "Data out of range")
            ch, n, hz = a
            t0 = float(self.rng.uniform(0, 1))
            return ",".join(str(self._adc(ch, t0 + i / hz)) for i in range(n))
        if cmd == "I2C:SCAN?":
            return "NONE" if "bme_missing" in faults else "0x76"
        if cmd in ("ENV:TEMP?", "ENV:HUM?"):
            if "bme_missing" in faults:
                return self._err(-240, "Sensor not responding")
            if cmd == "ENV:TEMP?":
                return f"{self.ambient_c + u.temp_offset_c + self.rng.normal(0, 0.05):.2f}"
            return f"{u.humidity_pct + self.rng.normal(0, 0.3):.2f}"
        if cmd == "CAN:LOOP?":
            a = self._ints(args, 1)
            if a is None or not 1 <= a[0] <= 1000:
                return self._err(-222, "Data out of range")
            n = a[0]
            got = int(self.rng.binomial(n, 0.25)) if "can_fault" in faults else n
            return f"{got}/{n}"
        if cmd == "GPIO:LOOP?":
            return f"FAIL:{1 << u.gpio_bad_pair}" if "gpio_open" in faults else "OK"
        if cmd == "SELFTEST?":
            if "bme_missing" in faults:
                return "FAIL:ENV_SENSOR"
            if "can_fault" in faults:
                return "FAIL:CAN"
            return "PASS"
        return self._err(-113, "Undefined header")

    @staticmethod
    def _fw(faults: list[str]) -> str:
        return "1.1.0" if "wrong_fw" in faults else "1.2.0"

    def _err(self, code: int, msg: str) -> str:
        self._errors.append(f'{code},"{msg}"')
        return "ERR"

    @staticmethod
    def _ints(args: str, n: int) -> list[int] | None:
        parts = [p.strip() for p in args.split(",")] if args.strip() else []
        if len(parts) != n or not all(re.fullmatch(r"\d+", p) for p in parts):
            return None
        return [int(p) for p in parts]
