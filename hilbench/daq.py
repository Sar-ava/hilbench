"""Waveform capture from the DUT ADC and the metrics a test engineer checks."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .calibration import Calibration
from .sim import DIVIDER


@dataclass
class Capture:
    volts: np.ndarray  # rail-referred volts
    rate_hz: float

    @property
    def mean(self) -> float:
        return float(self.volts.mean())

    @property
    def ripple_pp_mv(self) -> float:
        # 99.5th - 0.5th percentile: robust peak-to-peak that ignores single-sample glitches
        lo, hi = np.percentile(self.volts, [0.5, 99.5])
        return float((hi - lo) * 1000)

    @property
    def noise_rms_mv(self) -> float:
        return float(self.volts.std() * 1000)

    def dominant_freq_hz(self) -> float:
        x = self.volts - self.volts.mean()
        spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        freqs = np.fft.rfftfreq(len(x), 1 / self.rate_hz)
        return float(freqs[1:][np.argmax(spec[1:])])


def capture(transport, cal: Calibration, channel: int = 0, n: int = 256, rate_hz: int = 10000) -> Capture:
    raw = transport.query(f"RAIL:STREAM? {channel},{n},{rate_hz}")
    if raw == "ERR":
        raise RuntimeError(f"stream failed: {transport.query('SYST:ERR?')}")
    counts = np.array([int(c) for c in raw.split(",")], dtype=float)
    volts = np.array([cal.counts_to_volts(c) for c in counts]) / DIVIDER[channel]
    return Capture(volts, rate_hz)
