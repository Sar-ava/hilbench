"""Self-contained HTML report: production, calibration + GR&R, DAQ, DFT, qualification."""

from __future__ import annotations

import html
import math
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np

from .diagnosis import DIAGNOSIS, diagnose  # noqa: F401  (re-exported for callers)

esc = html.escape


def _f(v, d=3):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    return f"{v:.{d}f}"


# ------------------------------------------------------------------ SVG helpers
def _ticks(lo, hi, n=5):
    span = hi - lo or 1
    raw = span / n
    mag = 10 ** math.floor(math.log10(raw))
    step = min((s * mag for s in (1, 2, 2.5, 5, 10) if s * mag >= raw), default=mag * 10)
    t, out = math.ceil(lo / step) * step, []
    while t <= hi + 1e-9:
        out.append(round(t, 10))
        t += step
    return out


def svg_hbars(rows, unit="", w=520, label_w=200, max_v=None, cls="s1"):
    """rows: [(label, value, tooltip)]"""
    if not rows:
        return "<p class='muted'>None.</p>"
    rh, gap = 22, 8
    h = len(rows) * (rh + gap)
    vmax = max_v or max(r[1] for r in rows) or 1
    pw = w - label_w - 70
    o = [f'<svg viewBox="0 0 {w} {h}" class="chart" role="img">']
    for i, (lab, v, tip) in enumerate(rows):
        y = i * (rh + gap)
        bw = max(3, v / vmax * pw)
        o.append(
            f'<text x="{label_w - 8}" y="{y + 15}" class="lbl" text-anchor="end">{esc(lab)}</text>'
            f'<g class="hit" data-tip="{esc(tip)}"><rect x="{label_w}" y="{y - 4}" width="{pw + 70}" height="{rh + 8}" fill="transparent"/>'
            f'<path d="M{label_w},{y} h{bw - 4:.1f} a4,4 0 0 1 4,4 v{rh - 8} a4,4 0 0 1 -4,4 h-{bw - 4:.1f} z" class="bar {cls}"/></g>'
            f'<text x="{label_w + bw + 6:.1f}" y="{y + 15}" class="val">{v:g}{unit}</text>'
        )
    o.append(f'<line x1="{label_w}" x2="{label_w}" y1="-4" y2="{h}" class="axis"/></svg>')
    return "".join(o)


def svg_grr(raw, cal, w=520):
    """Grouped bars: %GRR of tolerance contributions before vs after calibration."""
    cats = [
        ("Repeatability", lambda g: 100 * 6 * math.sqrt(g.var_repeatability) / g.tolerance),
        ("Reproducibility", lambda g: 100 * 6 * math.sqrt(g.var_reproducibility) / g.tolerance),
        ("Total GR&R", lambda g: g.pct_tolerance),
    ]
    label_w, rh, gap, grp = 130, 16, 4, 14
    vmax = max(raw.pct_tolerance, 35)
    pw = w - label_w - 60
    h = len(cats) * (2 * rh + gap + grp) + 10

    def x(v):
        return label_w + v / vmax * pw

    o = [f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="GR&R before and after calibration">']
    for ref, lab in ((10, "10 %"), (30, "30 %")):
        o.append(
            f'<line x1="{x(ref):.1f}" x2="{x(ref):.1f}" y1="0" y2="{h - 10}" class="ref"/>'
            f'<text x="{x(ref) + 3:.1f}" y="{h - 1}" class="tick">{lab}</text>'
        )
    for i, (lab, fn) in enumerate(cats):
        y0 = i * (2 * rh + gap + grp)
        o.append(f'<text x="{label_w - 8}" y="{y0 + rh + 5}" class="lbl" text-anchor="end">{lab}</text>')
        for k, (g, cls, name) in enumerate(((raw, "s2", "before"), (cal, "s1", "after"))):
            v = fn(g)
            y = y0 + k * (rh + gap)
            bw = max(3, min(v, vmax) / vmax * pw)
            o.append(
                f'<g class="hit" data-tip="{esc(f"{lab} {name} calibration: {v:.1f} % of tolerance")}">'
                f'<path d="M{label_w},{y} h{bw - 4:.1f} a4,4 0 0 1 4,4 v{rh - 8} a4,4 0 0 1 -4,4 h-{bw - 4:.1f} z" class="bar {cls}"/></g>'
                f'<text x="{label_w + bw + 6:.1f}" y="{y + 12}" class="val small">{v:.1f}%</text>'
            )
    o.append("</svg>")
    return "".join(o)


def svg_waveforms(caps, w=520, h=220):
    """caps: [(label, Capture, cls)] rail volts vs time (ms)."""
    left, right, top, bottom = 52, 12, 10, 34
    pw, ph = w - left - right, h - top - bottom
    allv = np.concatenate([c.volts for _, c, _ in caps])
    lo, hi = float(allv.min()), float(allv.max())
    pad = (hi - lo) * 0.1 or 0.01
    lo, hi = lo - pad, hi + pad
    n = len(caps[0][1].volts)
    tmax = (n - 1) / caps[0][1].rate_hz * 1000

    def sx(i, rate):
        return left + (i / rate * 1000) / tmax * pw

    def sy(v):
        return top + (hi - v) / (hi - lo) * ph

    o = [f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="3V3 rail capture">']
    for t in _ticks(lo, hi, 4):
        o.append(
            f'<line x1="{left}" x2="{left + pw}" y1="{sy(t):.1f}" y2="{sy(t):.1f}" class="grid"/>'
            f'<text x="{left - 6}" y="{sy(t) + 4:.1f}" class="tick" text-anchor="end">{t:.3f}</text>'
        )
    for t in _ticks(0, tmax, 5):
        o.append(f'<text x="{left + t / tmax * pw:.1f}" y="{h - 16}" class="tick" text-anchor="middle">{t:g}</text>')
    o.append(f'<text x="{left + pw / 2}" y="{h - 2}" class="tick" text-anchor="middle">time (ms) · rail volts</text>')
    for _lab, c, cls in caps:
        pts = " ".join(f"{sx(i, c.rate_hz):.1f},{sy(v):.1f}" for i, v in enumerate(c.volts))
        o.append(f'<polyline points="{pts}" class="line {cls}"/>')
    o.append("</svg>")
    return "".join(o)


def svg_weibull(study, w=520, h=320):
    from .qual import plotting_positions

    fit = study.fit
    pts = plotting_positions(study.outcomes)
    left, right, top, bottom = 56, 16, 12, 40
    pw, ph = w - left - right, h - top - bottom
    t_lo, t_hi = 100, 4000
    f_lo, f_hi = 0.01, 0.99

    def ly(F):
        return math.log(-math.log(1 - F))

    def sx(t):
        return left + (math.log(t) - math.log(t_lo)) / (math.log(t_hi) - math.log(t_lo)) * pw

    def sy(F):
        return top + (ly(f_hi) - ly(F)) / (ly(f_hi) - ly(f_lo)) * ph

    o = [f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="Weibull probability plot">']
    for F in (0.01, 0.05, 0.1, 0.2, 0.5, 0.632, 0.9, 0.99):
        o.append(
            f'<line x1="{left}" x2="{left + pw}" y1="{sy(F):.1f}" y2="{sy(F):.1f}" class="grid"/>'
            f'<text x="{left - 6}" y="{sy(F) + 4:.1f}" class="tick" text-anchor="end">{F * 100:g}%</text>'
        )
    for t in (100, 200, 500, 1000, 2000, 4000):
        o.append(
            f'<line x1="{sx(t):.1f}" x2="{sx(t):.1f}" y1="{top}" y2="{top + ph}" class="grid"/>'
            f'<text x="{sx(t):.1f}" y="{h - 22}" class="tick" text-anchor="middle">{t}</text>'
        )
    o.append(f'<text x="{left + pw / 2}" y="{h - 4}" class="tick" text-anchor="middle">thermal cycles (-40/+125 °C)</text>')
    # fitted line
    ts = np.geomspace(t_lo, t_hi, 60)
    line = [(sx(t), sy(fit.cdf(t))) for t in ts if f_lo <= fit.cdf(t) <= f_hi]
    o.append('<polyline points="' + " ".join(f"{a:.1f},{b:.1f}" for a, b in line) + '" class="line s1 fit"/>')
    b10 = fit.b_life(0.10)
    o.append(
        f'<line x1="{sx(b10):.1f}" x2="{sx(b10):.1f}" y1="{sy(0.10):.1f}" y2="{top + ph}" class="ref"/>'
        f'<text x="{sx(b10) + 4:.1f}" y="{top + ph - 6}" class="tick">B10 = {b10:.0f}</text>'
    )
    for t, F in pts:
        o.append(
            f'<g class="hit" data-tip="{esc(f"failure near {t:.0f} cycles · F = {F * 100:.1f} %")}">'
            f'<circle cx="{sx(t):.1f}" cy="{sy(F):.1f}" r="8" fill="transparent"/>'
            f'<circle cx="{sx(t):.1f}" cy="{sy(F):.1f}" r="4" class="pt"/></g>'
        )
    o.append("</svg>")
    return "".join(o)


# ------------------------------------------------------------------ page
def build(out_path, cfg, results, cals, grr, captures, cov, qual) -> Path:
    first = [r for r in results if r.attempt == 1]
    final = {}
    for r in results:
        final[r.serial] = r
    units = len(first)
    fpy = sum(r.passed for r in first) / units
    fy = sum(r.passed for r in final.values()) / units

    fails = [r for r in first if not r.passed]
    diag = [(r, *diagnose(r)[:2]) for r in fails]
    short = {cause: lab for _, cause, _, lab in DIAGNOSIS}
    pareto = Counter(short.get(c, c) for _, c, _ in diag).most_common()
    correct = sum(1 for r, _, fault in diag if fault and fault in r.truth)
    escapes = sum(1 for r in final.values() if r.passed and r.truth)
    false_fails = sum(1 for r in fails if not r.truth)

    tiles = [
        ("Units tested", f"{units}", f"{len(results)} runs incl. retests"),
        ("First-pass yield", f"{fpy * 100:.1f}%", f"final {fy * 100:.1f}% · {escapes} escapes"),
        ("Test coverage", f"{cov.pct:.0f}%", f"{cov.detected}/{cov.opportunities} fault opportunities"),
        (
            "GR&R after cal",
            f"{grr.calibrated.pct_tolerance:.1f}%",
            f"was {grr.raw.pct_tolerance:.0f}% · ndc {grr.calibrated.ndc}",
        ),
        ("B10 field life", f"{qual.b10_field_years:.0f} yr", f"90% lower bound {qual.to_field_years(qual.b10_lower):.0f} yr"),
    ]
    tiles_html = "".join(
        f'<div class="tile"><div class="tl">{esc(a)}</div><div class="tv">{esc(b)}</div><div class="ts">{esc(c)}</div></div>'
        for a, b, c in tiles
    )

    par_rows = [(c, n, f"{c}: {n} units") for c, n in pareto]
    cal_rows = "".join(
        f"<tr><td class='mono'>{esc(c.fixture)}</td><td class='n'>{c.gain:.4f}</td><td class='n'>{c.offset:.1f}</td>"
        f"<td class='n'>{c.noise_counts:.0f}</td><td class='mono'>{esc(c.performed)}</td><td class='mono'>{esc(c.due)}</td></tr>"
        for c in cals.values()
    )

    cap_rows = "".join(
        f"<tr><td>{esc(lab)}</td><td class='n'>{c.mean:.4f}</td><td class='n'>{c.ripple_pp_mv:.1f}</td>"
        f"<td class='n'>{c.noise_rms_mv:.2f}</td><td class='n'>{c.dominant_freq_hz():.0f}</td></tr>"
        for lab, c, _ in captures
    )

    cls_rows = [(k, round(100 * d / t, 0) if t else 0, f"{k}: {d}/{t} detected") for k, (d, t) in cov.by_class().items()]
    badge = {
        "full": "<span class='badge good'>● full</span>",
        "partial": "<span class='badge warning'>▲ partial</span>",
        "none": "<span class='badge critical'>■ none</span>",
    }
    comp_rows = "".join(
        f"<tr><td class='mono'>{ref}</td><td>{esc(c['desc'])}</td><td>{badge[cov.status(ref)]}</td>"
        f"<td class='muted'>{esc(', '.join(sorted({t for f in c['faults'] for t in cov.covered[ref][f]})) or '—')}</td></tr>"
        for ref, c in cov.components.items()
    )
    gap_rows = "".join(
        f"<tr><td class='mono'>{ref}</td><td>{esc(desc)}</td><td>{esc(', '.join(miss))}</td><td class='muted'>{esc(rec)}</td></tr>"
        for ref, desc, miss, rec in cov.gaps()
    )

    p = qual.plan
    ro_rows = "".join(f"<tr><td class='n'>{ro}</td><td class='n'>{n}</td></tr>" for ro, n in qual.failures_by_readout.items())
    modes = Counter(u.failure for u in qual.outcomes if u.failure)
    mode_txt = ", ".join(f"{k} ({v})" for k, v in modes.most_common())
    f = qual.fit

    disp_rows = "".join(
        f"<tr><td class='mono'>{esc(r.serial)}</td><td class='mono'>{esc(r.fixture)}</td><td>{esc(r.first_fail or '')}</td>"
        f"<td>{esc(cause)}</td><td><span class='{'ok' if fault and fault in r.truth else 'bad'}'>"
        f"{'✓' if fault and fault in r.truth else '✗'}</span> {esc(', '.join(r.truth) or 'none')}</td></tr>"
        for r, cause, fault in diag
    )

    page = TEMPLATE.format(
        product=esc(cfg["product"]),
        pn=esc(cfg["part_number"]),
        generated=datetime.now().strftime("%Y-%m-%d %H:%M"),
        tiles=tiles_html,
        pareto=svg_hbars(par_rows, label_w=170),
        correct=correct,
        nfail=len(diag),
        false_fails=false_fails,
        escapes=escapes,
        disp_rows=disp_rows,
        cal_rows=cal_rows,
        grr_chart=svg_grr(grr.raw, grr.calibrated),
        raw_pct=f"{grr.raw.pct_tolerance:.1f}",
        cal_pct=f"{grr.calibrated.pct_tolerance:.1f}",
        raw_verdict=grr.raw.verdict,
        cal_verdict=grr.calibrated.verdict,
        raw_ndc=grr.raw.ndc,
        cal_ndc=grr.calibrated.ndc,
        grr_n=f"{grr.raw.parts} parts × {grr.raw.operators} fixtures × {grr.raw.trials} trials",
        wave=svg_waveforms(captures),
        cap_rows=cap_rows,
        cov_pct=f"{cov.pct:.0f}",
        cov_chart=svg_hbars(cls_rows, unit="%", max_v=100, label_w=110),
        comp_rows=comp_rows,
        gap_rows=gap_rows,
        weibull=svg_weibull(qual),
        beta=f"{f.beta:.2f}",
        beta_ci=f"{f.beta_ci[0]:.2f}–{f.beta_ci[1]:.2f}",
        eta=f"{f.eta:.0f}",
        eta_ci=f"{f.eta_ci[0]:.0f}–{f.eta_ci[1]:.0f}",
        fails=f.failures,
        n=f.n,
        b10=f"{f.b_life(0.10):.0f}",
        b10_lo=f"{qual.b10_lower:.0f}",
        af=f"{p.acceleration_factor:.1f}",
        b10_years=f"{qual.b10_field_years:.1f}",
        b10_lo_years=f"{qual.to_field_years(qual.b10_lower):.1f}",
        std=esc(p.standard),
        tmin=f"{p.t_min_c:g}",
        tmax=f"{p.t_max_c:g}",
        dtf=f"{p.field_delta_t_c:g}",
        cpd=f"{p.field_cycles_per_day:g}",
        cmn=f"{p.coffin_manson_n:g}",
        ro_rows=ro_rows,
        modes=esc(mode_txt),
        last_ro=p.readouts[-1],
        true_beta=qual.true_beta,
        true_eta=f"{qual.true_eta:.0f}",
    )
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out


TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>HILBench Report</title>
<style>
:root {{ color-scheme: light; --surface-0:#f4f4f2; --surface-1:#fcfcfb; --border:#e3e2de; --text-primary:#0b0b0b;
  --text-secondary:#52514e; --text-muted:#7a7974; --series-1:#2a78d6; --series-2:#eb6834; --grid:#ecebe7;
  --good:#0ca30c; --warning:#b97f00; --critical:#d03b3b; }}
@media (prefers-color-scheme: dark) {{ :root:where(:not([data-theme="light"])) {{ color-scheme: dark; --surface-0:#121211;
  --surface-1:#1a1a19; --border:#2e2e2b; --text-primary:#f0efec; --text-secondary:#c3c2b7; --text-muted:#8f8e86;
  --series-1:#3987e5; --series-2:#d95926; --grid:#262624; --warning:#fab219; }} }}
:root[data-theme="dark"] {{ color-scheme: dark; --surface-0:#121211; --surface-1:#1a1a19; --border:#2e2e2b; --text-primary:#f0efec;
  --text-secondary:#c3c2b7; --text-muted:#8f8e86; --series-1:#3987e5; --series-2:#d95926; --grid:#262624; --warning:#fab219; }}
* {{ box-sizing:border-box }}
body {{ margin:0; background:var(--surface-0); color:var(--text-primary); font:14px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif }}
main {{ max-width:1080px; margin:0 auto; padding:28px 16px 60px }}
h1 {{ margin:0; font-size:24px }} h2 {{ font-size:17px; margin:34px 0 10px }} h3 {{ font-size:14px; margin:0 0 4px }}
.meta, .muted {{ color:var(--text-muted) }} .small {{ font-size:12px }}
.simnote {{ font-size:12.5px; color:var(--text-secondary); border-left:3px solid var(--border); padding:2px 10px; margin:14px 0 0 }}
.tiles {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:10px; margin-top:20px }}
.tile, .card {{ background:var(--surface-1); border:1px solid var(--border); border-radius:10px; padding:14px 16px }}
.card {{ margin-bottom:12px; overflow:hidden }}
.tl {{ color:var(--text-secondary); font-size:12.5px }} .tv {{ font-size:28px; font-weight:650; font-variant-numeric:tabular-nums }} .ts {{ color:var(--text-muted); font-size:12px }}
.grid2 {{ display:grid; grid-template-columns:1fr 1fr; gap:12px }} @media (max-width:820px) {{ .grid2 {{ grid-template-columns:1fr }} }}
svg.chart {{ width:100%; height:auto; display:block; margin-top:6px; overflow:visible }}
.chart text {{ fill:var(--text-secondary); font-size:12px }} .chart .lbl, .chart .val {{ fill:var(--text-primary) }}
.chart .tick {{ fill:var(--text-muted); font-size:11px }} .chart .small {{ font-size:11px }}
.bar.s1 {{ fill:var(--series-1) }} .bar.s2 {{ fill:var(--series-2) }}
.line {{ fill:none; stroke-width:1.5 }} .line.s1 {{ stroke:var(--series-1) }} .line.s2 {{ stroke:var(--series-2) }} .line.fit {{ stroke-width:2 }}
.pt {{ fill:var(--series-2); stroke:var(--surface-1); stroke-width:2 }}
.grid {{ stroke:var(--grid) }} .axis {{ stroke:var(--border) }} .ref {{ stroke:var(--text-muted); stroke-dasharray:4 4 }}
.legend {{ display:flex; flex-wrap:wrap; gap:16px; font-size:12px; color:var(--text-secondary); margin-top:6px }}
.sw {{ display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:6px; vertical-align:middle }}
.sw.s1 {{ background:var(--series-1) }} .sw.s2 {{ background:var(--series-2) }}
table {{ width:100%; border-collapse:collapse; font-size:12.5px }} th {{ text-align:left; color:var(--text-secondary); font-weight:600; border-bottom:1px solid var(--border); padding:6px 8px }}
td {{ padding:6px 8px; border-bottom:1px solid var(--grid); vertical-align:top }} td.n, th.n {{ text-align:right; font-variant-numeric:tabular-nums }}
.mono {{ font-family:ui-monospace,Menlo,monospace; font-size:12px; white-space:nowrap }} .scroll {{ overflow-x:auto }}
.badge {{ white-space:nowrap }} .badge.good {{ color:var(--good) }} .badge.warning {{ color:var(--warning) }} .badge.critical {{ color:var(--critical) }}
.ok {{ color:var(--good); font-weight:700 }} .bad {{ color:var(--critical); font-weight:700 }}
.kv {{ display:grid; grid-template-columns:auto 1fr; gap:4px 14px; font-size:13px }} .kv b {{ font-variant-numeric:tabular-nums }}
#tip {{ position:fixed; pointer-events:none; background:var(--text-primary); color:var(--surface-1); padding:5px 9px; border-radius:6px; font-size:12px; opacity:0; z-index:10 }}
footer {{ margin-top:40px; color:var(--text-muted); font-size:12px }}
</style></head><body><main>
<h1>{product} test &amp; qualification report</h1>
<div class="meta">P/N {pn} · generated {generated}</div>
<p class="simnote">Generated by HILBench in simulation mode. Defects, fixture errors and solder fatigue are injected on purpose; the analysis only sees what the test station measured.</p>
<section class="tiles">{tiles}</section>

<h2>Production test</h2>
<div class="grid2">
  <div class="card"><h3>Likely cause of first-pass failures</h3>{pareto}</div>
  <div class="card"><h3>How well the station judged the boards</h3>
   <div class="kv"><span>Diagnosis matched the injected defect</span><b>{correct} / {nfail}</b>
   <span>False failures (good board failed)</span><b>{false_fails}</b><span>Escapes (bad board passed)</span><b>{escapes}</b></div>
   <p class="small muted">Cause is taken from the most specific failing measurement, not just the first one: a self-test failure plus a missing I2C device points at the sensor, not at "self-test".</p></div>
</div>
<div class="card scroll"><table><thead><tr><th>Serial</th><th>Fixture</th><th>First fail</th><th>Likely cause</th><th>Injected defect</th></tr></thead><tbody>{disp_rows}</tbody></table></div>

<h2>Fixture calibration and Gauge R&amp;R</h2>
<div class="grid2">
 <div class="card"><h3>Two-point ADC calibration (0 V and 2.500 V reference)</h3>
  <table><thead><tr><th>Fixture</th><th class='n'>Gain</th><th class='n'>Offset</th><th class='n'>Noise p-p</th><th>Performed</th><th>Due</th></tr></thead><tbody>{cal_rows}</tbody></table>
  <p class="small muted">Gain and offset are in ADC counts relative to an ideal converter; noise is the peak-to-peak spread of 8 reference readings. The station refuses to test on a fixture whose calibration is missing or past due.</p></div>
 <div class="card"><h3>3V3 rail GR&amp;R, % of tolerance ({grr_n})</h3>{grr_chart}
  <div class="legend"><span><i class="sw s2"></i>before calibration: {raw_pct}% ({raw_verdict}, ndc {raw_ndc})</span><span><i class="sw s1"></i>after calibration: {cal_pct}% ({cal_verdict}, ndc {cal_ndc})</span></div>
  <p class="small muted">ANOVA method (AIAG MSA). Fixtures are the "operators". Reproducibility (fixture-to-fixture ADC gain error) dominates until calibration removes it.</p></div>
</div>

<h2>Rail capture (DAQ)</h2>
<div class="grid2">
 <div class="card"><h3>3V3 rail, 256 samples at 10 kHz</h3>{wave}
  <div class="legend"><span><i class="sw s1"></i>good board</span><span><i class="sw s2"></i>missing output capacitor</span></div></div>
 <div class="card"><h3>Capture metrics</h3><table><thead><tr><th>Board</th><th>Mean (V)</th><th>Ripple p-p (mV)</th><th>Noise RMS (mV)</th><th>Dominant freq (Hz)</th></tr></thead><tbody>{cap_rows}</tbody></table>
 <p class="small muted">Ripple limit 30 mV p-p. Peak-to-peak uses the 0.5–99.5 percentile range so a single-sample glitch does not fail a board.</p></div>
</div>

<h2>Design-for-test coverage</h2>
<div class="grid2">
 <div class="card"><h3>Coverage by fault class ({cov_pct}% overall)</h3>{cov_chart}</div>
 <div class="card scroll"><h3>Gaps and how to close them</h3><table><thead><tr><th>Ref</th><th>Part</th><th>Undetected</th><th>Recommendation</th></tr></thead><tbody>{gap_rows}</tbody></table></div>
</div>
<div class="card scroll"><table><thead><tr><th>Ref</th><th>Part</th><th>Coverage</th><th>Tests</th></tr></thead><tbody>{comp_rows}</tbody></table></div>

<h2>Thermal-cycling qualification</h2>
<div class="grid2">
 <div class="card"><h3>Weibull probability plot</h3>{weibull}
  <p class="small muted">Failures plotted at the middle of their readout interval (Johnson adjusted ranks, Benard F). The line is the interval-censored maximum-likelihood fit, not a fit to the plotted points.</p></div>
 <div class="card"><h3>Result</h3>
  <div class="kv">
   <span>Profile</span><b>{std}: {tmin} / +{tmax} °C, readouts every 100 cycles to {last_ro}</b>
   <span>Failures</span><b>{fails} of {n} units</b>
   <span>Weibull β (shape)</span><b>{beta} (90% CI {beta_ci})</b>
   <span>Weibull η (scale)</span><b>{eta} cycles (90% CI {eta_ci})</b>
   <span>B10 in test</span><b>{b10} cycles (90% lower bound {b10_lo})</b>
   <span>Acceleration factor</span><b>{af}× (Coffin-Manson, n = {cmn})</b>
   <span>B10 in the field</span><b>{b10_years} years (lower bound {b10_lo_years})</b>
   <span>Failure modes</span><b>{modes}</b>
  </div>
  <p class="small muted">Field assumptions: ΔT = {dtf} °C, {cpd} cycles/day. β &gt; 1 means wear-out, which is what solder fatigue should look like; β ≈ 1 would point at random defects instead.
  The simulator's hidden truth was β = {true_beta}, η = {true_eta}.</p>
  <table><thead><tr><th class='n'>Readout (cycles)</th><th class='n'>New failures</th></tr></thead><tbody>{ro_rows}</tbody></table></div>
</div>
<footer>HILBench: firmware, test station and analysis are in the repository; every number here is reproducible with <code>hilbench demo</code>.</footer>
</main><div id="tip"></div>
<script>(function(){{var t=document.getElementById('tip');document.addEventListener('mousemove',function(e){{var g=e.target.closest&&e.target.closest('[data-tip]');
if(!g){{t.style.opacity=0;return}}t.textContent=g.getAttribute('data-tip');var x=e.clientX+14,y=e.clientY+14,r=t.getBoundingClientRect();
if(x+r.width>innerWidth-8)x=e.clientX-r.width-14;if(y+r.height>innerHeight-8)y=e.clientY-r.height-14;t.style.left=x+'px';t.style.top=y+'px';t.style.opacity=1}})}})();</script>
</body></html>
"""
