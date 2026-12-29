from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

from hilbench import studies as S
from hilbench.calibration import Calibration, calibrate
from hilbench.daq import capture
from hilbench.dft import analyse
from hilbench.diagnosis import diagnose
from hilbench.grr import anova_grr
from hilbench.qual import UnitOutcome, fit_weibull, plotting_positions
from hilbench.sim import Fixture, SimTransport, build_unit
from hilbench.station import CalibrationError, Station, load_config

ROOT = Path(__file__).resolve().parents[1]
CFG = load_config(ROOT / "configs/sensor_node.yaml")


@pytest.fixture
def rig():
    rng = np.random.default_rng(42)
    fx = Fixture("FX-T", adc_gain=1.006, adc_offset=12.0)
    tr = SimTransport(fx, rng)
    tr.load(build_unit("GOLD", rng, faults=[]))
    cal = calibrate(tr, "FX-T")
    return rng, tr, Station(CFG, tr, "FX-T", cal=cal)


# ---------------------------------------------------------------- protocol (sim mirrors firmware)
def test_sim_protocol_errors(rig):
    _, tr, _ = rig
    assert tr.query("RAIL:V? 9") == "ERR"
    assert tr.query("SYST:ERR?") == '-222,"Data out of range"'
    assert tr.query("BOGUS") == "ERR"
    assert tr.query("SYST:ERR?").startswith("-113")
    assert tr.query("SYST:ERR?") == '0,"No error"'


# ---------------------------------------------------------------- calibration
def test_calibration_recovers_fixture_error(rig):
    _, tr, st = rig
    assert st.cal.gain == pytest.approx(1.006, abs=0.002)
    assert st.cal.offset == pytest.approx(12.0, abs=1.5)
    tr.load(build_unit("U", np.random.default_rng(1), faults=[]))
    true_v = tr.unit.v3v3
    assert st.rail_volts(0) == pytest.approx(true_v, abs=0.004)


def test_station_refuses_expired_calibration(rig, tmp_path):
    _, tr, st = rig
    old = Calibration(**{**st.cal.__dict__, "due": (date.today() - timedelta(days=1)).isoformat()})
    with pytest.raises(CalibrationError):
        Station(CFG, tr, "FX-T", cal=old)
    Station(CFG, tr, "FX-T", cal=old, allow_uncalibrated=True)  # explicit override works


def test_calibration_roundtrip(rig, tmp_path):
    _, _, st = rig
    st.cal.save(tmp_path)
    assert Calibration.load(tmp_path, "FX-T") == st.cal


# ---------------------------------------------------------------- functional test + diagnosis
def test_good_board_passes(rig):
    rng, tr, st = rig
    tr.load(build_unit("G", rng, faults=[]))
    r = st.run("G")
    assert r.passed, [(m.name, m.value) for m in r.measurements if not m.passed]


@pytest.mark.parametrize("fault", ["rail_3v3_low", "bme_missing", "can_fault", "gpio_open", "bad_decap", "wrong_fw"])
def test_each_fault_is_caught_and_diagnosed(rig, fault):
    rng, tr, st = rig
    tr.load(build_unit("F", rng, faults=[fault]))
    r = st.run("F")
    assert not r.passed
    assert diagnose(r)[1] == fault


def test_critical_failure_stops_sequence(rig):
    rng, tr, st = rig
    tr.load(build_unit("F", rng, faults=["wrong_fw"]))
    r = st.run("F")
    assert {m.test for m in r.measurements} == {"firmware"}


# ---------------------------------------------------------------- DAQ
def test_daq_ripple_and_frequency(rig):
    rng, tr, st = rig
    tr.load(build_unit("D", rng, faults=["bad_decap"]))
    c = capture(tr, st.cal)
    assert c.ripple_pp_mv > 30
    assert c.dominant_freq_hz() == pytest.approx(1300, abs=60)


# ---------------------------------------------------------------- GR&R
def test_grr_known_components():
    rng = np.random.default_rng(0)
    parts, ops, trials = 10, 3, 3
    part = rng.normal(0, 1.0, parts)
    op = np.array([0.0, 0.3, -0.3])
    data = part[:, None, None] + op[None, :, None] + rng.normal(0, 0.1, (parts, ops, trials))
    g = anova_grr(data, tolerance=12.0)
    assert g.var_repeatability == pytest.approx(0.01, rel=0.5)
    assert g.var_reproducibility == pytest.approx(0.09, rel=0.6)
    assert g.ndc >= 3


def test_calibration_fixes_grr():
    rng = np.random.default_rng(5)
    fx = S.make_fixtures(rng)
    cals = S.calibrate_fixtures(fx, rng)
    g = S.grr_study(CFG, rng, fx, cals)
    assert g.calibrated.pct_tolerance < 10 < g.raw.pct_tolerance
    assert g.calibrated.verdict == "acceptable"


# ---------------------------------------------------------------- Weibull
def test_weibull_fit_recovers_parameters():
    rng = np.random.default_rng(3)
    beta, eta = 3.0, 1000.0
    lives = eta * rng.weibull(beta, 400)
    grid = list(range(0, 1601, 100))
    outs = []
    for i, t in enumerate(lives):
        k = next((j for j in range(1, len(grid)) if t <= grid[j]), None)
        outs.append(UnitOutcome(str(i), grid[-1], None) if k is None else UnitOutcome(str(i), grid[k - 1], grid[k]))
    fit = fit_weibull(outs)
    assert fit.beta == pytest.approx(beta, rel=0.12)
    assert fit.eta == pytest.approx(eta, rel=0.05)
    assert fit.beta_ci[0] < fit.beta < fit.beta_ci[1]
    assert fit.b_life(0.632) == pytest.approx(fit.eta, rel=1e-3)
    assert len(plotting_positions(outs)) == sum(1 for o in outs if o.hi is not None)


def test_weibull_needs_failures():
    with pytest.raises(ValueError):
        fit_weibull([UnitOutcome("a", 1000, None), UnitOutcome("b", 1000, None)])


def test_qualification_end_to_end():
    rng = np.random.default_rng(9)
    fx = S.make_fixtures(rng, 1)
    cals = S.calibrate_fixtures(fx, rng)
    q = S.qualification(CFG, rng, fx[0], cals[fx[0].name])
    assert q.fit.failures == sum(q.failures_by_readout.values())
    assert q.fit.beta > 1  # wear-out, as solder fatigue should be
    assert q.b10_lower < q.fit.b_life(0.10)


# ---------------------------------------------------------------- DFT
def test_dft_coverage_and_gaps():
    c = analyse(ROOT / "configs/board_dft.yaml")
    assert 0 < c.pct < 100
    gap_refs = {g[0] for g in c.gaps()}
    assert "U6" in gap_refs  # internal CAN loopback never reaches the transceiver
    assert c.status("U5") == "full"
    fewer = analyse(ROOT / "configs/board_dft.yaml", ["firmware"])
    assert fewer.pct < c.pct


def test_dft_rejects_unknown_component(tmp_path):
    p = tmp_path / "bad.yaml"
    p.write_text("fault_classes: [open]\ncomponents:\n  U1: {desc: x, faults: [open]}\ntests:\n  t: {covers: {U9: [open]}}\n")
    with pytest.raises(ValueError):
        analyse(p)


# ---------------------------------------------------------------- lot
def test_production_lot_no_escapes_or_false_fails():
    rng = np.random.default_rng(7)
    fx = S.make_fixtures(rng)
    cals = S.calibrate_fixtures(fx, rng)
    res = S.production_lot(CFG, rng, fx, cals, 150)
    final = {r.serial: r for r in res}
    assert not [r for r in final.values() if r.passed and r.truth]
    assert not [r for r in res if r.attempt == 1 and not r.passed and not r.truth]
