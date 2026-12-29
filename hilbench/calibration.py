"""Two-point ADC calibration for a fixture, with a due date.

Procedure: connect ADC2 to ground, read; connect it to the fixture's 2.500 V
reference, read. That gives the gain and offset of the fixture's ADC path,
which the station then removes from every rail measurement. The result is
stored per fixture with a due date; the station refuses to test with an
expired or missing calibration unless explicitly overridden.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

from .sim import ADC_FULL_SCALE, ADC_VREF, REF_VOLTS
from .transport import Transport


@dataclass
class Calibration:
    fixture: str
    gain: float  # measured counts per ideal count
    offset: float  # counts at 0 V
    ref_volts: float
    zero_counts: float
    ref_counts: float
    performed: str  # ISO date
    due: str
    noise_counts: float

    def counts_to_volts(self, counts: float) -> float:
        ideal = (counts - self.offset) / self.gain
        return ideal / ADC_FULL_SCALE * ADC_VREF

    def is_due(self, today: date | None = None) -> bool:
        return (today or date.today()) > date.fromisoformat(self.due)

    def save(self, folder: str | Path) -> Path:
        p = Path(folder) / f"{self.fixture}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(asdict(self), indent=2))
        return p

    @classmethod
    def load(cls, folder: str | Path, fixture: str) -> Calibration | None:
        p = Path(folder) / f"{fixture}.json"
        return cls(**json.loads(p.read_text())) if p.exists() else None


NOMINAL = Calibration("nominal", 1.0, 0.0, REF_VOLTS, 0, 0, "1970-01-01", "9999-12-31", 0.0)


def calibrate(
    transport: Transport,
    fixture: str,
    samples: int = 8,
    interval_days: int = 90,
    today: date | None = None,
    ref_volts: float = REF_VOLTS,
) -> Calibration:
    def read() -> list[float]:
        return [float(transport.query("RAIL:V? 2")) for _ in range(samples)]

    transport.set_cal_source("gnd")
    zero = read()
    transport.set_cal_source("ref")
    ref = read()
    z, r = sum(zero) / samples, sum(ref) / samples
    ideal_ref = ref_volts / ADC_VREF * ADC_FULL_SCALE
    gain = (r - z) / ideal_ref
    if not 0.9 < gain < 1.1:
        raise ValueError(f"fixture {fixture}: ADC gain {gain:.3f} outside +/-10 %, check reference wiring")
    spread = max(ref) - min(ref)
    d = today or date.today()
    return Calibration(
        fixture=fixture,
        gain=gain,
        offset=z,
        ref_volts=ref_volts,
        zero_counts=z,
        ref_counts=r,
        performed=d.isoformat(),
        due=(d + timedelta(days=interval_days)).isoformat(),
        noise_counts=spread,
    )
