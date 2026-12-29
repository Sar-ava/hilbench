"""Thermal-cycling qualification: test plan, readout analysis, Weibull life.

Units are cycled per JEDEC JESD22-A104 (condition G: -40/+125 C) and
functionally tested at readouts. A unit that fails at a readout is known to
have failed somewhere in the interval since the previous readout, so the
Weibull fit uses an interval-censored likelihood; survivors are right-censored.
Field life uses the Coffin-Manson relation for solder-joint fatigue.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy import optimize, stats


@dataclass
class QualPlan:
    units: int = 40
    readouts: tuple[int, ...] = (100, 200, 300, 400, 500, 600, 700, 800, 900, 1000)
    t_min_c: float = -40.0
    t_max_c: float = 125.0
    field_delta_t_c: float = 40.0  # outdoor enclosure day/night swing (assumption, stated in the report)
    field_cycles_per_day: float = 2.0  # day/night plus one power cycle
    coffin_manson_n: float = 2.0  # typical for SnAgCu solder fatigue
    standard: str = "JESD22-A104 condition G"

    @property
    def delta_t_c(self) -> float:
        return self.t_max_c - self.t_min_c

    @property
    def acceleration_factor(self) -> float:
        return (self.delta_t_c / self.field_delta_t_c) ** self.coffin_manson_n


@dataclass
class UnitOutcome:
    serial: str
    lo: float  # last readout passed
    hi: float | None  # readout where it first failed (None = survived)
    failure: str | None = None  # first failing measurement


@dataclass
class WeibullFit:
    beta: float
    eta: float
    n: int
    failures: int
    beta_ci: tuple[float, float]
    eta_ci: tuple[float, float]
    loglik: float

    def cdf(self, t: float) -> float:
        return 1 - math.exp(-((t / self.eta) ** self.beta))

    def b_life(self, p: float) -> float:
        """Time by which fraction p has failed (B10 -> p=0.10)."""
        return self.eta * (-math.log(1 - p)) ** (1 / self.beta)


def _loglik(params, outcomes):
    lb, le = params
    beta, eta = math.exp(lb), math.exp(le)

    def S(t):
        return math.exp(-((t / eta) ** beta)) if t > 0 else 1.0

    ll = 0.0
    for u in outcomes:
        if u.hi is None:
            ll += -((u.lo / eta) ** beta)  # log S(lo)
        else:
            p = S(u.lo) - S(u.hi)
            ll += math.log(max(p, 1e-300))
    return ll


def fit_weibull(outcomes: list[UnitOutcome]) -> WeibullFit:
    fails = [u for u in outcomes if u.hi is not None]
    if len(fails) < 2:
        raise ValueError("need at least 2 failures to fit a Weibull")
    mid = np.array([(u.lo + u.hi) / 2 for u in fails])
    x0 = [math.log(2.0), math.log(mid.mean() * 1.5)]
    res = optimize.minimize(
        lambda p: -_loglik(p, outcomes), x0, method="Nelder-Mead", options={"xatol": 1e-6, "fatol": 1e-8, "maxiter": 4000}
    )
    lb, le = res.x
    # 90 % two-sided intervals from the profile-free Wald approximation on log scale
    h = _hessian(lambda p: -_loglik(p, outcomes), res.x)
    try:
        cov = np.linalg.inv(h)
        z = stats.norm.ppf(0.95)
        sb, se = math.sqrt(max(cov[0, 0], 0)), math.sqrt(max(cov[1, 1], 0))
        beta_ci = (math.exp(lb - z * sb), math.exp(lb + z * sb))
        eta_ci = (math.exp(le - z * se), math.exp(le + z * se))
    except np.linalg.LinAlgError:
        beta_ci = eta_ci = (float("nan"), float("nan"))
    return WeibullFit(math.exp(lb), math.exp(le), len(outcomes), len(fails), beta_ci, eta_ci, -res.fun)


def bootstrap_b10_lower(
    outcomes: list[UnitOutcome], readouts: tuple[int, ...], reps: int = 200, conf: float = 0.90, seed: int = 0
) -> float:
    """One-sided lower confidence bound on B10 by parametric bootstrap.

    Each replicate simulates lives from the fitted Weibull, applies the same
    readout schedule (so it is interval-censored like the real data), refits,
    and records B10.
    """
    fit = fit_weibull(outcomes)
    rng = np.random.default_rng(seed)
    grid = (0,) + tuple(readouts)
    b10s = []
    for _ in range(reps):
        lives = fit.eta * rng.weibull(fit.beta, size=len(outcomes))
        sim = []
        for i, t in enumerate(lives):
            k = next((j for j in range(1, len(grid)) if t <= grid[j]), None)
            sim.append(UnitOutcome(str(i), grid[-1], None) if k is None else UnitOutcome(str(i), grid[k - 1], grid[k]))
        try:
            b10s.append(fit_weibull(sim).b_life(0.10))
        except ValueError:
            continue
    return float(np.quantile(b10s, 1 - conf))


def _hessian(f, x, eps=1e-4):
    x = np.asarray(x, dtype=float)
    n = len(x)
    h = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            e_i, e_j = np.eye(n)[i] * eps, np.eye(n)[j] * eps
            h[i, j] = (f(x + e_i + e_j) - f(x + e_i - e_j) - f(x - e_i + e_j) + f(x - e_i - e_j)) / (4 * eps**2)
    return h


def plotting_positions(outcomes: list[UnitOutcome]) -> list[tuple[float, float]]:
    """(time, unreliability) points for a Weibull probability plot.

    Failures are placed at their interval midpoint; Johnson's adjusted ranks
    account for the survivors, then Benard's approximation gives F.
    """
    n = len(outcomes)
    order = sorted(outcomes, key=lambda u: ((u.lo + u.hi) / 2) if u.hi is not None else u.lo + 1e9)
    pts, prev_rank = [], 0.0
    for i, u in enumerate(order):
        if u.hi is None:
            continue
        reverse_rank = n - i
        inc = (n + 1 - prev_rank) / (1 + reverse_rank)
        prev_rank += inc
        pts.append(((u.lo + u.hi) / 2, (prev_rank - 0.3) / (n + 0.4)))
    return pts
