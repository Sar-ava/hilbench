"""End-to-end studies run against the simulator (or real hardware where noted)."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .calibration import NOMINAL, Calibration, calibrate
from .diagnosis import DIAGNOSIS, diagnose
from .grr import GRRResult, anova_grr
from .qual import QualPlan, UnitOutcome, WeibullFit, bootstrap_b10_lower, fit_weibull
from .sim import Fixture, SimTransport, build_unit
from .station import Result, Station, Store


# ---------------------------------------------------------------- fixtures
def make_fixtures(rng: np.random.Generator, n: int = 3) -> list[Fixture]:
    return [Fixture.random(f"FX-{i + 1:02d}", rng) for i in range(n)]


def calibrate_fixtures(fixtures, rng, folder: str | None = None, interval_days: int = 90) -> dict[str, Calibration]:
    cals = {}
    for fx in fixtures:
        tr = SimTransport(fx, rng)
        tr.load(build_unit("CAL-GOLDEN", rng, faults=[]))
        cals[fx.name] = calibrate(tr, fx.name, interval_days=interval_days)
        if folder:
            cals[fx.name].save(folder)
    return cals


# ---------------------------------------------------------------- production lot
def production_lot(cfg, rng, fixtures, cals, units: int, store: Store | None = None) -> list[Result]:
    transports = {fx.name: SimTransport(fx, rng) for fx in fixtures}
    stations = {fx.name: Station(cfg, transports[fx.name], fx.name, cal=cals[fx.name]) for fx in fixtures}
    results = []
    for i in range(units):
        unit = build_unit(f"SN-{i + 1:05d}", rng)
        for attempt in range(1, cfg.get("retest_limit", 0) + 2):
            fx = fixtures[(i + attempt - 1) % len(fixtures)]  # retest on a different fixture
            transports[fx.name].load(unit)
            r = stations[fx.name].run(unit.serial, attempt)
            r.truth = unit.active_faults()
            results.append(r)
            if store:
                store.save(r, "production")
            if r.passed:
                break
    return results


# ---------------------------------------------------------------- GR&R
@dataclass
class GRRStudy:
    raw: GRRResult
    calibrated: GRRResult
    data_raw: np.ndarray
    data_cal: np.ndarray
    fixtures: list[str]


def grr_study(cfg, rng, fixtures, cals, parts: int = 10, trials: int = 3) -> GRRStudy:
    """10 parts x 3 fixtures x 3 trials on the 3V3 rail, before and after calibration.

    Parts are picked to span the process (AIAG guidance), so their true
    voltages are spread across the observed range rather than drawn at random.
    """
    lim = next(t["limits"]["rail_3v3"] for t in cfg["tests"] if "rail_3v3" in t["limits"])
    tol = lim.high - lim.low
    units = [build_unit(f"GRR-{p + 1:02d}", rng, faults=[]) for p in range(parts)]
    for u, v in zip(units, np.linspace(3.272, 3.328, parts), strict=True):
        u.v3v3 = float(v)
    out = {}
    for label, use_cal in (("raw", False), ("cal", True)):
        data = np.zeros((parts, len(fixtures), trials))
        for j, fx in enumerate(fixtures):
            tr = SimTransport(fx, rng)
            st = Station(cfg, tr, fx.name, cal=cals[fx.name] if use_cal else NOMINAL)
            for k in range(trials):
                for u in rng.permutation(parts):  # randomised run order
                    tr.load(units[u])
                    data[u, j, k] = st.rail_volts(0)
        out[label] = data
    return GRRStudy(anova_grr(out["raw"], tol), anova_grr(out["cal"], tol), out["raw"], out["cal"], [f.name for f in fixtures])


# ---------------------------------------------------------------- qualification
@dataclass
class QualStudy:
    plan: QualPlan
    outcomes: list[UnitOutcome]
    fit: WeibullFit
    true_beta: float
    true_eta: float
    failures_by_readout: dict[int, int] = field(default_factory=dict)
    b10_lower: float = float("nan")  # 90 % lower confidence bound, test cycles

    def to_field_years(self, test_cycles: float) -> float:
        return test_cycles * self.plan.acceleration_factor / self.plan.field_cycles_per_day / 365

    @property
    def b10_field_years(self) -> float:
        return self.to_field_years(self.fit.b_life(0.10))


def qualification(
    cfg,
    rng,
    fixture: Fixture,
    cal: Calibration,
    plan: QualPlan | None = None,
    true_beta: float = 3.5,
    true_eta: float = 1400.0,
    store: Store | None = None,
) -> QualStudy:
    """Cycle units; at each readout run the full functional test; record first failure.

    Each simulated unit gets a solder-fatigue life drawn from Weibull(true_beta,
    true_eta). The analysis never sees those values: it only sees which units
    failed the functional test at which readout, exactly like a real lab.
    """
    plan = plan or QualPlan()
    tr = SimTransport(fixture, rng)
    st = Station(cfg, tr, fixture.name, cal=cal)
    units = []
    for i in range(plan.units):
        u = build_unit(f"QUAL-{i + 1:02d}", rng, faults=[])
        u.fatigue_life_cycles = float(true_eta * rng.weibull(true_beta))
        u.fatigue_mode = str(rng.choice(["gpio_open", "can_fault", "bme_missing"], p=[0.6, 0.25, 0.15]))
        units.append(u)

    outcomes, failed_at = [], {}
    last_pass = {u.serial: 0 for u in units}
    alive = list(units)
    by_readout = {}
    for ro in plan.readouts:
        n_fail = 0
        for u in list(alive):
            u.cycles = ro
            tr.load(u)
            r = st.run(u.serial)
            r.truth = u.active_faults()
            if store:
                store.save(r, f"qual@{ro}")
            if r.passed:
                last_pass[u.serial] = ro
            else:
                label = next(lab for name, _, _, lab in DIAGNOSIS if name == diagnose(r)[2]) if diagnose(r)[2] else "Unclassified"
                failed_at[u.serial] = (ro, label)
                alive.remove(u)
                n_fail += 1
        by_readout[ro] = n_fail
    for u in units:
        if u.serial in failed_at:
            ro, why = failed_at[u.serial]
            outcomes.append(UnitOutcome(u.serial, last_pass[u.serial], ro, why))
        else:
            outcomes.append(UnitOutcome(u.serial, plan.readouts[-1], None))
    return QualStudy(
        plan, outcomes, fit_weibull(outcomes), true_beta, true_eta, by_readout, bootstrap_b10_lower(outcomes, plan.readouts)
    )
