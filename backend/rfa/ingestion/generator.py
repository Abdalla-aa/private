"""Deterministic synthetic data for 50 units x 60 months in four source exports (generator ``gen-2.0``).

Readiness reproduces the V1 generator draw for draw (same seed -> the same series used in the architecture
experiments), so evaluation results stay comparable. Budget, maintenance and personnel come from a second,
independent random stream and are linked to readiness (a readiness shock raises the work-order backlog and lowers
budget execution). A handful of deliberately invalid rows exercises validation and quarantine.

All data is synthetic. Usage: ``rfa generate --out artifacts/raw --seed 20261006``.
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np

GENERATOR_VERSION = "gen-2.0"
N_MONTHS = 60
START_YEAR, START_MONTH = 2021, 11  # month 60 = 2026-10
PROBE_UNIT = "U99"
SOURCES = ("readiness", "budget", "maintenance", "personnel")


def month_label(index: int) -> str:
    """0-based month index -> 'YYYY-MM'."""
    total = START_YEAR * 12 + (START_MONTH - 1) + index
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def month_date(label: str) -> date:
    """The first day of a ``YYYY-MM`` month."""
    year, month = label.split("-")
    return date(int(year), int(month), 1)


def regime_of(unit_number: int) -> str:
    """The regime of a unit by its number: 1-17 stable, 18-34 seasonal, 35-50 shock."""
    return "stable" if unit_number <= 17 else "seasonal" if unit_number <= 34 else "shock"


@dataclass
class Dataset:
    """The generated exports, aliases and regimes for one seed."""

    rows: dict[str, list[dict[str, str]]]
    aliases: dict[str, dict[str, str]]  # source -> alias -> unit_id
    regimes: dict[str, str]
    seed: int

    def write(self, out_dir: Path, drop_date: str) -> dict[str, Path]:
        """Write one CSV per source to ``out_dir/<source>/<drop_date>/<source>.csv``; returns the paths."""
        paths: dict[str, Path] = {}
        for source, rows in self.rows.items():
            folder = out_dir / source / drop_date
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{source}.csv"
            with path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            paths[source] = path
        return paths

    def sha256(self) -> str:
        """Hash of every row of every source, to confirm two runs generated the same data."""
        digest = hashlib.sha256()
        for source in SOURCES:
            for row in self.rows[source]:
                digest.update(repr(sorted(row.items())).encode())
        return digest.hexdigest()


def _aliases(n_units: int) -> dict[str, dict[str, str]]:
    """Each source system names units differently; the alias map ties them to the canonical id."""
    out: dict[str, dict[str, str]] = {s: {} for s in SOURCES}
    for u in [*range(1, n_units + 1), 99]:
        unit_id = f"U{u:02d}"
        out["readiness"][unit_id] = unit_id
        out["budget"][f"CC-{1000 + u}"] = unit_id
        out["maintenance"][f"DEP-{u:03d}"] = unit_id
        out["personnel"][f"HR{u:02d}"] = unit_id
    return out


def generate(seed: int = 20261006, n_units: int = 50, *, with_defects: bool = True) -> Dataset:
    """The synthetic dataset: four monthly exports for ``n_units`` units in three regimes, plus the probe unit.

    Two random streams keep readiness identical to validation experiment V1: ``rng`` draws only readiness, in the
    same call order as V1, and ``aux`` draws everything else. Changing the order of draws changes every result.
    """
    rng = np.random.default_rng(seed)  # V1 stream: readiness only, identical call order
    aux = np.random.default_rng(seed + 1)  # independent stream for the other three sources
    regimes = ["stable"] * 17 + ["seasonal"] * 17 + ["shock"] * 16
    regimes = (regimes * ((n_units // 50) + 1))[:n_units]
    aliases = _aliases(n_units)
    by_unit_alias = {s: {v: k for k, v in m.items()} for s, m in aliases.items()}
    rows: dict[str, list[dict[str, str]]] = {s: [] for s in SOURCES}
    regime_map: dict[str, str] = {}
    for u, regime in enumerate(regimes, start=1):
        unit_id = f"U{u:02d}"
        regime_map[unit_id] = regime
        assigned, ready_series = _readiness_series(rng, regime)
        _unit_rows(rows, aux, unit_id, by_unit_alias, assigned, ready_series)
    _add_probe_unit(rows, aux)
    if with_defects:
        _inject_defects(rows, aux)
    return Dataset(rows=rows, aliases=aliases, regimes=regime_map, seed=seed)


def _readiness_series(rng: np.random.Generator, regime: str) -> tuple[int, list[int]]:
    """Assigned assets and 60 months of ready assets for one unit: exactly the V1 generator, draw for draw."""
    assigned = int(rng.integers(40, 201))
    base = rng.uniform(0.72, 0.90)
    trend = rng.uniform(-0.0006, 0.0006)
    amp = rng.uniform(0.04, 0.08) if regime == "seasonal" else rng.uniform(0.0, 0.01)
    phase = rng.uniform(0, 2 * np.pi)
    shock_m = int(rng.integers(20, 56)) if regime == "shock" else -1
    shock_d = rng.uniform(0.10, 0.25)
    ready_series: list[int] = []
    for m in range(N_MONTHS):
        p = base + trend * m + amp * np.sin(2 * np.pi * m / 12 + phase)
        if shock_m >= 0 and m >= shock_m:
            p -= shock_d * max(0.0, 1 - (m - shock_m) / 6)
        p = float(np.clip(p, 0.05, 0.99))
        ready_series.append(int(rng.binomial(assigned, p)))
    return assigned, ready_series


def _unit_rows(
    rows: dict[str, list[dict[str, str]]],
    aux: np.random.Generator,
    unit_id: str,
    by_unit_alias: dict[str, dict[str, str]],
    assigned: int,
    ready_series: list[int],
) -> None:
    """Append one unit's monthly rows for all four sources; budget, maintenance and staffing follow readiness."""
    planned_base = float(aux.uniform(0.8, 3.5)) * 1_000_000
    authorised = int(aux.integers(80, 400))
    fill = float(aux.uniform(0.86, 0.98))
    for m in range(N_MONTHS):
        label = month_label(m)
        ready = ready_series[m]
        pct = ready / assigned
        rows["readiness"].append(
            {
                "unit": unit_id,
                "month": label,
                "ready_assets": str(ready),
                "assigned_assets": str(assigned),
                "record_id": f"RDY-{unit_id}-{label}",
            }
        )
        month_of_year = (START_MONTH - 1 + m) % 12
        planned = planned_base * (1.25 if month_of_year in (10, 11) else 1.0)
        execution = float(np.clip(aux.normal(0.93, 0.04) - 0.6 * max(0.0, 0.85 - pct), 0.55, 1.08))
        rows["budget"].append(
            {
                "cost_centre": by_unit_alias["budget"][unit_id],
                "period": label,
                "planned_aed": f"{planned:.2f}",
                "actual_aed": f"{planned * execution:.2f}",
                "currency": "AED",
                "record_id": f"BDG-{unit_id}-{label}",
            }
        )
        open_wo = int(max(0, aux.normal(assigned * (1 - pct) * 0.9, 2.5)))
        closed_wo = int(max(0, aux.normal(assigned * 0.12, 3)))
        backlog = float(max(0.0, aux.normal(4 + 40 * (1 - pct), 2.0)))
        rows["maintenance"].append(
            {
                "depot_code": by_unit_alias["maintenance"][unit_id],
                "month": label,
                "open_work_orders": str(open_wo),
                "closed_work_orders": str(closed_wo),
                "backlog_days": f"{backlog:.1f}",
                "record_id": f"MNT-{unit_id}-{label}",
            }
        )
        assigned_staff = int(min(authorised, round(authorised * float(np.clip(aux.normal(fill, 0.015), 0.7, 1.0)))))
        trained = round(assigned_staff * float(np.clip(aux.normal(0.88, 0.04), 0.6, 1.0)))
        rows["personnel"].append(
            {
                "hr_unit": by_unit_alias["personnel"][unit_id],
                "month": label,
                "authorised": str(authorised),
                "assigned": str(assigned_staff),
                "trained": str(trained),
                "record_id": f"PER-{unit_id}-{label}",
            }
        )


def _add_probe_unit(rows: dict[str, list[dict[str, str]]], aux: np.random.Generator) -> None:
    """U99: a small, steady synthetic unit used only by the availability probe account."""
    for m in range(N_MONTHS - 36, N_MONTHS):
        label = month_label(m)
        ready = int(aux.binomial(50, 0.85))
        rows["readiness"].append(
            {
                "unit": PROBE_UNIT,
                "month": label,
                "ready_assets": str(ready),
                "assigned_assets": "50",
                "record_id": f"RDY-{PROBE_UNIT}-{label}",
            }
        )
        rows["budget"].append(
            {
                "cost_centre": "CC-1099",
                "period": label,
                "planned_aed": "500000.00",
                "actual_aed": "470000.00",
                "currency": "AED",
                "record_id": f"BDG-{PROBE_UNIT}-{label}",
            }
        )
        rows["maintenance"].append(
            {
                "depot_code": "DEP-099",
                "month": label,
                "open_work_orders": "4",
                "closed_work_orders": "6",
                "backlog_days": "6.0",
                "record_id": f"MNT-{PROBE_UNIT}-{label}",
            }
        )
        rows["personnel"].append(
            {
                "hr_unit": "HR99",
                "month": label,
                "authorised": "60",
                "assigned": "57",
                "trained": "52",
                "record_id": f"PER-{PROBE_UNIT}-{label}",
            }
        )


def _inject_defects(rows: dict[str, list[dict[str, str]]], aux: np.random.Generator) -> None:
    """Append rows that must be quarantined, one per defect class (deterministic)."""
    rows["readiness"].append(
        {"unit": "U07", "month": "2026-10", "ready_assets": "90", "assigned_assets": "60", "record_id": "RDY-U07-2026-10-dup"}
    )  # ready > assigned (and duplicate)
    rows["readiness"].append(
        {"unit": "U70", "month": "2026-09", "ready_assets": "10", "assigned_assets": "20", "record_id": "RDY-U70-2026-09"}
    )  # unknown unit alias
    rows["budget"].append(
        {
            "cost_centre": "CC-1003",
            "period": "2026/09",
            "planned_aed": "100.00",
            "actual_aed": "90.00",
            "currency": "AED",
            "record_id": "BDG-bad-month",
        }
    )  # bad month format
    rows["budget"].append(
        {
            "cost_centre": "CC-1004",
            "period": "2026-08",
            "planned_aed": "100.00",
            "actual_aed": "90.00",
            "currency": "USD",
            "record_id": "BDG-usd",
        }
    )  # wrong currency
    rows["maintenance"].append(
        {
            "depot_code": "DEP-005",
            "month": "2026-07",
            "open_work_orders": "-3",
            "closed_work_orders": "1",
            "backlog_days": "2.0",
            "record_id": "MNT-neg",
        }
    )  # negative
    rows["personnel"].append(
        {
            "hr_unit": "HR06",
            "month": "2026-06",
            "authorised": "100",
            "assigned": "90",
            "trained": "95",
            "record_id": "PER-trained-gt-assigned",
        }
    )  # trained > assigned
    _ = aux  # the defects are fixed; the generator keeps its signature for future random defects
