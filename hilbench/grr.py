"""Crossed Gauge R&R by ANOVA (AIAG MSA 4th edition method).

Here the "operators" are test fixtures: the question for a test station is
whether a board reads the same on every fixture, every time.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class GRRResult:
    parts: int
    operators: int
    trials: int
    var_repeatability: float
    var_reproducibility: float  # operator + operator*part interaction
    var_part: float
    tolerance: float
    interaction_p: float

    @property
    def var_grr(self) -> float:
        return self.var_repeatability + self.var_reproducibility

    @property
    def var_total(self) -> float:
        return self.var_grr + self.var_part

    @property
    def pct_tolerance(self) -> float:
        """%GRR of tolerance: 6 sigma_GRR / (USL - LSL)."""
        return 100 * 6 * np.sqrt(self.var_grr) / self.tolerance

    @property
    def pct_study_var(self) -> float:
        return 100 * np.sqrt(self.var_grr / self.var_total)

    @property
    def ndc(self) -> int:
        """Number of distinct categories = 1.41 * sigma_part / sigma_GRR."""
        return int(np.floor(1.41 * np.sqrt(self.var_part / self.var_grr))) if self.var_grr > 0 else 99

    @property
    def verdict(self) -> str:
        p = self.pct_tolerance
        if p < 10:
            return "acceptable"
        if p <= 30:
            return "marginal"
        return "unacceptable"


def anova_grr(data: np.ndarray, tolerance: float) -> GRRResult:
    """data shape: (parts, operators, trials)."""
    from scipy import stats

    p, o, r = data.shape
    grand = data.mean()
    part_means = data.mean(axis=(1, 2))
    op_means = data.mean(axis=(0, 2))
    cell_means = data.mean(axis=2)

    ss_part = o * r * ((part_means - grand) ** 2).sum()
    ss_op = p * r * ((op_means - grand) ** 2).sum()
    ss_cell = r * ((cell_means - grand) ** 2).sum()
    ss_inter = ss_cell - ss_part - ss_op
    ss_error = ((data - cell_means[:, :, None]) ** 2).sum()

    df_part, df_op = p - 1, o - 1
    df_inter, df_error = df_part * df_op, p * o * (r - 1)
    ms_part, ms_op = ss_part / df_part, ss_op / df_op
    ms_inter, ms_error = ss_inter / df_inter, ss_error / df_error

    f_inter = ms_inter / ms_error
    p_inter = float(1 - stats.f.cdf(f_inter, df_inter, df_error))

    if p_inter > 0.25:
        # AIAG: pool a non-significant interaction into repeatability
        ms_pooled = (ss_inter + ss_error) / (df_inter + df_error)
        var_rep = ms_pooled
        var_inter = 0.0
        var_op = max((ms_op - ms_pooled) / (p * r), 0.0)
        var_part = max((ms_part - ms_pooled) / (o * r), 0.0)
    else:
        var_rep = ms_error
        var_inter = max((ms_inter - ms_error) / r, 0.0)
        var_op = max((ms_op - ms_inter) / (p * r), 0.0)
        var_part = max((ms_part - ms_inter) / (o * r), 0.0)

    return GRRResult(p, o, r, var_rep, var_op + var_inter, var_part, tolerance, p_inter)
