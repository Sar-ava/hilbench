"""Test-coverage (design-for-test) analysis from the board DFT model."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass
class Coverage:
    classes: list[str]
    components: dict[str, dict]  # ref -> {desc, faults}
    covered: dict[str, dict[str, list[str]]]  # ref -> fault -> [tests]
    recommendations: dict[str, str]

    @property
    def opportunities(self) -> int:
        return sum(len(c["faults"]) for c in self.components.values())

    @property
    def detected(self) -> int:
        return sum(1 for ref, c in self.components.items() for f in c["faults"] if self.covered[ref][f])

    @property
    def pct(self) -> float:
        return 100 * self.detected / self.opportunities

    def by_class(self) -> dict[str, tuple[int, int]]:
        out = {}
        for k in self.classes:
            tot = sum(1 for c in self.components.values() if k in c["faults"])
            det = sum(1 for ref, c in self.components.items() if k in c["faults"] and self.covered[ref][k])
            out[k] = (det, tot)
        return out

    def status(self, ref: str) -> str:
        faults = self.components[ref]["faults"]
        hit = sum(1 for f in faults if self.covered[ref][f])
        return "full" if hit == len(faults) else ("partial" if hit else "none")

    def gaps(self) -> list[tuple[str, str, list[str], str]]:
        rows = []
        for ref, c in self.components.items():
            missing = [f for f in c["faults"] if not self.covered[ref][f]]
            if missing:
                rows.append((ref, c["desc"], missing, self.recommendations.get(ref, "")))
        return rows


def analyse(path: str | Path, test_ids: list[str] | None = None) -> Coverage:
    d = yaml.safe_load(Path(path).read_text())
    comps = d["components"]
    covered = {ref: {f: [] for f in c["faults"]} for ref, c in comps.items()}
    for tid, t in d["tests"].items():
        if test_ids is not None and tid not in test_ids:
            continue
        for ref, faults in (t.get("covers") or {}).items():
            if ref not in comps:
                raise ValueError(f"test {tid} covers unknown component {ref}")
            for f in faults:
                if f not in covered[ref]:
                    raise ValueError(f"test {tid}: {ref} has no fault class {f}")
                covered[ref][f].append(tid)
    return Coverage(d["fault_classes"], comps, covered, d.get("recommendations") or {})
