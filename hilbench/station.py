"""Functional test station: runs the configured tests on one DUT.

Tests yield readings; limits from the YAML decide pass/fail. Rail readings
are converted with the fixture's calibration so every fixture reports the same
volts for the same board.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import yaml

from .calibration import NOMINAL, Calibration
from .daq import capture
from .sim import DIVIDER


@dataclass
class Limit:
    low: float | None = None
    high: float | None = None
    equals: str | None = None
    units: str = ""

    def check(self, value) -> bool:
        if value is None:
            return False
        if self.equals is not None:
            return str(value) == self.equals
        v = float(value)
        return (self.low is None or v >= self.low) and (self.high is None or v <= self.high)


@dataclass
class Measurement:
    test: str
    name: str
    value: float | str | None
    limit: Limit
    passed: bool


@dataclass
class Result:
    serial: str
    fixture: str
    attempt: int
    started: str
    passed: bool = True
    first_fail: str | None = None
    measurements: list[Measurement] = field(default_factory=list)
    truth: list[str] = field(default_factory=list)  # simulator ground truth only


def load_config(path: str | Path) -> dict:
    cfg = yaml.safe_load(Path(path).read_text())
    for t in cfg["tests"]:
        if t["id"] not in TESTS:
            raise ValueError(f"unknown test {t['id']!r}")
        t["limits"] = {k: Limit(**v) for k, v in (t.get("limits") or {}).items()}
    return cfg


# ---------------------------------------------------------------- tests
TestFn = Callable[["Station", dict], Iterator[tuple[str, object]]]
TESTS: dict[str, TestFn] = {}


def test(name: str):
    def reg(fn):
        TESTS[name] = fn
        return fn

    return reg


@test("firmware")
def t_firmware(st, p):
    yield "fw_version", st.q("FW?")


@test("selftest")
def t_selftest(st, p):
    yield "selftest", st.q("SELFTEST?")


@test("rails")
def t_rails(st, p):
    yield "rail_3v3", st.rail_volts(0)
    yield "rail_vbus", st.rail_volts(1)


@test("ripple")
def t_ripple(st, p):
    cap = capture(st.transport, st.cal, p.get("channel", 0), p.get("samples", 256), p.get("rate_hz", 10000))
    st.last_capture = cap
    yield "ripple_3v3_pp", round(cap.ripple_pp_mv, 2)


@test("i2c")
def t_i2c(st, p):
    found = st.q("I2C:SCAN?")
    yield "i2c_bme280_present", "yes" if "0x76" in found.split() else "no"
    t = st.q("ENV:TEMP?")
    yield "env_temp_delta", None if t == "ERR" else round(float(t) - st.ambient_c, 2)
    h = st.q("ENV:HUM?")
    yield "env_humidity", None if h == "ERR" else float(h)


@test("can")
def t_can(st, p):
    n = p.get("frames", 100)
    got, sent = st.q(f"CAN:LOOP? {n}").split("/")
    yield "can_loopback_ratio", int(got) / int(sent)


@test("gpio")
def t_gpio(st, p):
    yield "gpio_loopback", st.q("GPIO:LOOP?")


# ---------------------------------------------------------------- station
class CalibrationError(RuntimeError):
    pass


class Station:
    def __init__(
        self,
        cfg: dict,
        transport,
        fixture: str,
        ambient_c: float = 23.0,
        cal: Calibration | None = None,
        allow_uncalibrated: bool = False,
    ):
        self.cfg = cfg
        self.transport = transport
        self.fixture = fixture
        self.ambient_c = ambient_c
        self.last_capture = None
        if cal is None:
            cal = Calibration.load(cfg["calibration"]["folder"], fixture)
        if cal is None or cal.is_due():
            if cfg["calibration"].get("enforce", True) and not allow_uncalibrated:
                why = "missing" if cal is None else f"expired on {cal.due}"
                raise CalibrationError(f"fixture {fixture} calibration {why}: run `hilbench calibrate`")
            cal = NOMINAL
        self.cal = cal

    def q(self, cmd: str) -> str:
        return self.transport.query(cmd)

    def rail_volts(self, ch: int) -> float:
        counts = float(self.q(f"RAIL:V? {ch}"))
        return round(self.cal.counts_to_volts(counts) / DIVIDER[ch], 4)

    def run(self, serial: str, attempt: int = 1) -> Result:
        res = Result(serial, self.fixture, attempt, datetime.now().isoformat(timespec="seconds"))
        for t in self.cfg["tests"]:
            failed_here = False
            for name, value in TESTS[t["id"]](self, t.get("params") or {}):
                lim = t["limits"].get(name, Limit())
                ok = lim.check(value)
                res.measurements.append(Measurement(t["id"], name, value, lim, ok))
                if not ok:
                    failed_here = True
                    if res.passed:
                        res.passed, res.first_fail = False, name
            if failed_here and t.get("critical"):
                break
        return res


# ---------------------------------------------------------------- storage
SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (run_id INTEGER PRIMARY KEY, serial TEXT, fixture TEXT, attempt INT,
  started TEXT, passed INT, first_fail TEXT, truth TEXT, context TEXT);
CREATE TABLE IF NOT EXISTS meas (run_id INT, test TEXT, name TEXT, value REAL, text TEXT,
  low REAL, high REAL, units TEXT, passed INT);
"""


class Store:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)

    def save(self, r: Result, context: str = "production") -> int:
        cur = self.conn.execute(
            "INSERT INTO runs (serial, fixture, attempt, started, passed, first_fail, truth, context) VALUES (?,?,?,?,?,?,?,?)",
            (r.serial, r.fixture, r.attempt, r.started, int(r.passed), r.first_fail, json.dumps(r.truth), context),
        )
        rid = cur.lastrowid
        self.conn.executemany(
            "INSERT INTO meas VALUES (?,?,?,?,?,?,?,?,?)",
            [
                (
                    rid,
                    m.test,
                    m.name,
                    m.value if isinstance(m.value, (int, float)) else None,
                    None if isinstance(m.value, (int, float)) else (None if m.value is None else str(m.value)),
                    m.limit.low,
                    m.limit.high,
                    m.limit.units,
                    int(m.passed),
                )
                for m in r.measurements
            ],
        )
        self.conn.commit()
        return rid
