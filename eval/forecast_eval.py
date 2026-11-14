#!/usr/bin/env python3
"""EVAL-FC (architecture D.1): replay the validation window, then run the final test once.

Data: the production generator gen-2.0, seed 20261006, 50 units x 60 months. Its readiness series is the V1
dataset used at design time, draw for draw. Protocol (fixed before any final-test number existed): develop on
months 1-36; select on origin 36 -> months 37-48 (validation); final test ONCE on origin 48 -> months 49-60.

1. Validation replay: the production forecast code (forecast/rfa_forecast/models.py) must reproduce the design-time
   validation result (MAE 4.13, 80% coverage 494/600 = 82.3%) exactly. This shows the shipped service is the
   validated method, not a re-implementation of it.
2. Final test: calibration from months <= 48 only, forecasts for months 49-60, compared with the actual values and
   with the seasonal-naive baseline. Gates: pooled MAE <= 5 and <= seasonal-naive; every regime MAE <= 6.0; pooled
   coverage 70-90%; every regime coverage >= 70%. Secondary: MAPE and three-class direction.

The final test writes eval/results/forecast_final_test.json and refuses to run again unless --force-rerun is given
(a rerun is recorded in the output), so the untouched window is used once.

    cd forecast && uv run python ../eval/forecast_eval.py
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "forecast"), str(ROOT / "backend")]

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from rfa.ingestion.generator import GENERATOR_VERSION, generate  # noqa: E402
from rfa_forecast.models import POLICY, H, compute_calibration, forecast_unit, seasonal_naive  # noqa: E402

RESULTS = ROOT / "eval" / "results"
FINAL = RESULTS / "forecast_final_test.json"
DESIGN_VALIDATION = {"mae": 4.13, "coverage": 0.823, "covered_of": "494/600"}  # architecture D.1 / V1e
GATES = {"pooled_mae_max": 5.0, "regime_mae_max": 6.0, "pooled_coverage": (0.70, 0.90), "regime_coverage_min": 0.70}


def load_series(seed: int) -> tuple[dict[str, np.ndarray], dict[str, str]]:
    data = generate(seed, n_units=50, with_defects=False)
    by_unit: dict[str, list[tuple[str, float]]] = {}
    for row in data.rows["readiness"]:
        if row["unit"] == "U99" or not row["unit"].startswith("U"):
            continue
        pct = round(100.0 * int(row["ready_assets"]) / int(row["assigned_assets"]), 3)
        by_unit.setdefault(row["unit"], []).append((row["month"], pct))
    series = {u: np.array([v for _, v in sorted(rows)]) for u, rows in sorted(by_unit.items())}
    assert len(series) == 50 and all(len(y) == 60 for y in series.values()), "expected 50 units x 60 months"
    return series, data.regimes


def evaluate(series: dict[str, np.ndarray], regimes: dict[str, str], origin: int) -> tuple[pd.DataFrame, dict]:
    hist = {u: y[:origin].tolist() for u, y in series.items()}
    started = time.perf_counter()
    rows_cal, n_resid, members = compute_calibration(hist)
    cal_s = time.perf_counter() - started
    out = []
    for u, y in series.items():
        f = forecast_unit(hist[u], rows_cal)
        sn = seasonal_naive(np.asarray(hist[u]), H)
        actual = y[origin : origin + H]
        last = hist[u][-1]
        for k in range(H):
            out.append(
                {
                    "unit": u,
                    "regime": regimes[u],
                    "h": k + 1,
                    "model": f.model_used,
                    "actual": actual[k],
                    "p10": f.p10[k],
                    "p50": f.p50[k],
                    "p90": f.p90[k],
                    "last": last,
                    "sn_p50": sn.p50[k],
                    "sn_lo": sn.lo80[k],
                    "sn_hi": sn.hi80[k],
                }
            )
    r = pd.DataFrame(out)
    r["ae"] = (r.actual - r.p50).abs()
    r["cov"] = (r.actual >= r.p10) & (r.actual <= r.p90)
    r["width"] = r.p90 - r.p10
    r["ape"] = r.ae / r.actual * 100
    r["sn_ae"] = (r.actual - r.sn_p50).abs()
    r["sn_cov"] = (r.actual >= r.sn_lo) & (r.actual <= r.sn_hi)

    def cls(d: pd.Series) -> np.ndarray:  # proposal: rising above +1, falling below -1, otherwise stable
        return np.where(d > 1.0, "rising", np.where(d < -1.0, "falling", "stable"))

    r["dir3_ok"] = cls(r.actual - r["last"]) == cls(r.p50 - r["last"])
    calibration = {
        "members": members,
        "residuals": n_resid,
        "seconds": round(cal_s, 1),
        "q10_q90_h1_h6_h12": [[round(c["q10"], 3), round(c["q90"], 3)] for c in rows_cal if c["h"] in (1, 6, 12)],
    }
    return r, calibration


def summarise(r: pd.DataFrame) -> dict:
    def block(g: pd.DataFrame) -> dict:
        return {
            "mae": round(float(g.ae.mean()), 3),
            "coverage": round(float(g["cov"].mean()), 4),
            "covered_of": f"{int(g['cov'].sum())}/{len(g)}",
            "width": round(float(g.width.mean()), 2),
            "mape_pct": round(float(g.ape.mean()), 2),
            "direction_3class": round(float(g.dir3_ok.mean()), 3),
            "seasonal_naive_mae": round(float(g.sn_ae.mean()), 3),
            "seasonal_naive_coverage": round(float(g.sn_cov.mean()), 4),
        }

    out = block(r)
    out["by_regime"] = {k: block(g) for k, g in r.groupby("regime")}
    out["by_h"] = {int(h): block(g) for h, g in r.groupby("h") if h in (3, 6, 12)}
    out["models_selected"] = {k: int(v) for k, v in r.drop_duplicates("unit").model.value_counts().items()}
    return out


def gates(s: dict) -> dict:
    lo, hi = GATES["pooled_coverage"]
    checks = {
        "pooled_mae_le_5": s["mae"] <= GATES["pooled_mae_max"],
        "pooled_mae_le_seasonal_naive": s["mae"] <= s["seasonal_naive_mae"],
        "every_regime_mae_le_6": all(v["mae"] <= GATES["regime_mae_max"] for v in s["by_regime"].values()),
        "pooled_coverage_70_90": lo <= s["coverage"] <= hi,
        "every_regime_coverage_ge_70": all(v["coverage"] >= GATES["regime_coverage_min"] for v in s["by_regime"].values()),
    }
    return {"checks": checks, "all_passed": all(checks.values())}


def git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def markdown(validation: dict, final: dict | None) -> str:
    lines = ["# Forecast evaluation (EVAL-FC)", ""]
    lines += [
        "Generator `gen-2.0`, seed 20261006, 50 units x 60 months (17 stable, 17 seasonal, 16 shock). Policy "
        f"`{POLICY}`. 600 unit-month points per window.",
        "",
        "## Validation replay (origin 36, months 37-48)",
        "",
        f"MAE {validation['summary']['mae']} (design {DESIGN_VALIDATION['mae']}), coverage "
        f"{validation['summary']['covered_of']} = {validation['summary']['coverage']:.1%} (design "
        f"{DESIGN_VALIDATION['covered_of']}). Reproduces the design-time validation: "
        f"**{'yes' if validation['reproduces_design'] else 'no'}**.",
        "",
    ]
    if final:
        s = final["summary"]
        lines += [
            "## Final test, run once (origin 48, months 49-60)",
            "",
            f"Run at {final['run_at']} on commit {final['commit']}.",
            "",
            "| Scope | MAE | Seasonal-naive MAE | 80% coverage | Mean width | MAPE | 3-class direction |",
            "| --- | --- | --- | --- | --- | --- | --- |",
            f"| Pooled | {s['mae']} | {s['seasonal_naive_mae']} | {s['covered_of']} ({s['coverage']:.1%}) | {s['width']} | "
            f"{s['mape_pct']}% | {s['direction_3class']:.1%} |",
        ]
        for name, b in s["by_regime"].items():
            lines.append(
                f"| {name} | {b['mae']} | {b['seasonal_naive_mae']} | {b['covered_of']} ({b['coverage']:.1%}) | {b['width']} | "
                f"{b['mape_pct']}% | {b['direction_3class']:.1%} |"
            )
        for h, b in s["by_h"].items():
            lines.append(
                f"| h = {h} | {b['mae']} | {b['seasonal_naive_mae']} | {b['coverage']:.1%} | {b['width']} | "
                f"{b['mape_pct']}% | {b['direction_3class']:.1%} |"
            )
        lines += ["", "| Gate (fixed before the run) | Result |", "| --- | --- |"]
        lines += [f"| {k} | {'pass' if v else 'FAIL'} |" for k, v in final["gates"]["checks"].items()]
        lines += ["", f"All gates passed: **{'yes' if final['gates']['all_passed'] else 'no'}**."]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seed", type=int, default=20261006)
    parser.add_argument("--validation-only", action="store_true", help="replay the validation window and stop")
    parser.add_argument("--force-rerun", action="store_true", help="run the final test again (recorded in the output)")
    args = parser.parse_args()
    RESULTS.mkdir(parents=True, exist_ok=True)
    series, regimes = load_series(args.seed)

    r_val, cal_val = evaluate(series, regimes, 36)
    s_val = summarise(r_val)
    validation = {
        "window": "origin 36 -> months 37-48",
        "calibration": cal_val,
        "summary": s_val,
        "design": DESIGN_VALIDATION,
        "reproduces_design": round(s_val["mae"], 2) == DESIGN_VALIDATION["mae"]
        and s_val["covered_of"] == DESIGN_VALIDATION["covered_of"],
    }
    (RESULTS / "forecast_validation_replay.json").write_text(json.dumps(validation, indent=2))
    print(
        f"validation replay: MAE {s_val['mae']}, coverage {s_val['covered_of']}; "
        f"reproduces design: {validation['reproduces_design']}"
    )

    final = json.loads(FINAL.read_text()) if FINAL.exists() else None
    if not args.validation_only and (final is None or args.force_rerun):
        r_fin, cal_fin = evaluate(series, regimes, 48)
        s_fin = summarise(r_fin)
        final = {
            "window": "origin 48 -> months 49-60 (final test)",
            "run_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "commit": git_commit(),
            "rerun": bool(args.force_rerun and FINAL.exists()),
            "generator": GENERATOR_VERSION,
            "seed": args.seed,
            "policy": POLICY,
            "calibration": cal_fin,
            "summary": s_fin,
            "gates": gates(s_fin),
            "env": {"python": platform.python_version(), "numpy": np.__version__, "pandas": pd.__version__},
        }
        FINAL.write_text(json.dumps(final, indent=2))
        r_fin.round(4).to_csv(RESULTS / "forecast_final_test_points.csv", index=False)
        print(f"final test: MAE {s_fin['mae']} (seasonal-naive {s_fin['seasonal_naive_mae']}), coverage {s_fin['covered_of']}")
        print("gates:", json.dumps(final["gates"]["checks"]))
    elif final is not None:
        print(f"final test already run at {final['run_at']} (commit {final['commit']}); not repeated")
    (RESULTS / "forecast_eval.md").write_text(markdown(validation, final))
    return 0


if __name__ == "__main__":
    sys.exit(main())
