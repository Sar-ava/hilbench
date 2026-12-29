"""hilbench command line."""

from __future__ import annotations

from pathlib import Path

import click
import numpy as np

from . import studies as S
from .calibration import calibrate as do_calibrate
from .daq import capture
from .dft import analyse
from .sim import SimTransport, build_unit
from .station import Station, Store, load_config
from .transport import SerialTransport

CFG = "configs/sensor_node.yaml"
DFT = "configs/board_dft.yaml"


@click.group()
def main():
    """HILBench: hardware-in-the-loop test station for the SensorNode PCBA."""


@main.command()
@click.option("--port", required=True, help="Serial port of the DUT, e.g. COM5 or /dev/ttyACM0")
@click.option("--fixture", default="FX-01", show_default=True)
@click.option("-c", "--config", "cfg_path", default=CFG, show_default=True)
def calibrate(port, fixture, cfg_path):
    """Calibrate a real fixture's ADC path (prompts you to move the CAL jumper)."""
    cfg = load_config(cfg_path)
    tr = SerialTransport(port)
    cal = do_calibrate(tr, fixture, interval_days=cfg["calibration"]["interval_days"])
    click.echo(f"gain {cal.gain:.4f}  offset {cal.offset:.1f} counts  due {cal.due}")
    click.echo(f"saved -> {cal.save(cfg['calibration']['folder'])}")


@main.command()
@click.option("--port", required=True)
@click.option("--serial", "serial_no", required=True, help="Board serial number (scan the label)")
@click.option("--fixture", default="FX-01", show_default=True)
@click.option("--ambient", default=23.0, show_default=True, help="Fixture ambient temperature, °C")
@click.option("-c", "--config", "cfg_path", default=CFG, show_default=True)
@click.option("--db", default="out/results.db", show_default=True)
def test(port, serial_no, fixture, ambient, cfg_path, db):
    """Run the functional test on a real board."""
    cfg = load_config(cfg_path)
    st = Station(cfg, SerialTransport(port), fixture, ambient_c=ambient)
    r = st.run(serial_no)
    for m in r.measurements:
        click.echo(f"{'PASS' if m.passed else 'FAIL'}  {m.name:22s} {m.value}")
    Store(db).save(r)
    click.echo(("PASS" if r.passed else f"FAIL ({r.first_fail})") + f" -> {db}")


@main.command()
@click.option("-n", "--units", default=400, show_default=True)
@click.option("--seed", default=7, show_default=True)
@click.option("--out", "out_dir", default="out", show_default=True)
def demo(units, seed, out_dir):
    """Simulate everything: calibrate 3 fixtures, test a lot, GR&R, DAQ, DFT, qualification, report."""
    from .report import build

    out = Path(out_dir)
    cfg = load_config(CFG)
    rng = np.random.default_rng(seed)
    store = Store(out / "results.db")

    fixtures = S.make_fixtures(rng)
    cals = S.calibrate_fixtures(fixtures, rng, folder=str(out / "fixtures"))
    click.echo("calibrated " + ", ".join(f"{k} (gain {c.gain:.4f})" for k, c in cals.items()))

    results = S.production_lot(cfg, rng, fixtures, cals, units, store)
    first = [r for r in results if r.attempt == 1]
    click.echo(f"lot: {len(first)} units, FPY {sum(r.passed for r in first) / len(first) * 100:.1f}%")

    grr = S.grr_study(cfg, rng, fixtures, cals)
    click.echo(f"GR&R: {grr.raw.pct_tolerance:.1f}% -> {grr.calibrated.pct_tolerance:.1f}% of tolerance after calibration")

    caps = []
    tr = SimTransport(fixtures[0], rng)
    for label, faults, cls in (("Good board", [], "s1"), ("Missing output cap", ["bad_decap"], "s2")):
        tr.load(build_unit(label, rng, faults=faults))
        caps.append((label, capture(tr, cals[fixtures[0].name]), cls))

    cov = analyse(DFT, [t["id"] for t in cfg["tests"]])
    click.echo(f"DFT coverage: {cov.pct:.0f}% ({len(cov.gaps())} parts with gaps)")

    qual = S.qualification(cfg, rng, fixtures[0], cals[fixtures[0].name], store=store)
    click.echo(f"qualification: beta {qual.fit.beta:.2f}, eta {qual.fit.eta:.0f} cycles, B10 field {qual.b10_field_years:.1f} yr")

    path = build(out / "report.html", cfg, results, cals, grr, caps, cov, qual)
    click.echo(f"report -> {path}")


if __name__ == "__main__":
    main()
