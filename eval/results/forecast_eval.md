# Forecast evaluation (EVAL-FC)

Generator `gen-2.0`, seed 20261006, 50 units x 60 months (17 stable, 17 seasonal, 16 shock). Policy `auto-cv-v2`. 600 unit-month points per window.

## Validation replay (origin 36, months 37-48)

MAE 4.126 (design 4.13), coverage 494/600 = 82.3% (design 494/600). Reproduces the design-time validation: **yes**.

## Final test, run once (origin 48, months 49-60)

Run at 2026-11-14T17:44:32+00:00 on commit 7edac25.

| Scope | MAE | Seasonal-naive MAE | 80% coverage | Mean width | MAPE | 3-class direction |
| --- | --- | --- | --- | --- | --- | --- |
| Pooled | 3.983 | 4.587 | 506/600 (84.3%) | 14.75 | 5.02% | 52.7% |
| seasonal | 3.851 | 4.107 | 171/204 (83.8%) | 14.38 | 4.86% | 66.7% |
| shock | 4.529 | 5.652 | 161/192 (83.9%) | 17.85 | 5.82% | 47.9% |
| stable | 3.601 | 4.065 | 174/204 (85.3%) | 12.19 | 4.42% | 43.1% |
| h = 3 | 4.789 | 4.644 | 82.0% | 14.28 | 6.16% | 48.0% |
| h = 6 | 3.627 | 4.072 | 84.0% | 14.59 | 4.55% | 58.0% |
| h = 12 | 4.02 | 4.05 | 86.0% | 14.53 | 5.0% | 30.0% |

| Gate (fixed before the run) | Result |
| --- | --- |
| pooled_mae_le_5 | pass |
| pooled_mae_le_seasonal_naive | pass |
| every_regime_mae_le_6 | pass |
| pooled_coverage_70_90 | pass |
| every_regime_coverage_ge_70 | pass |

All gates passed: **yes**.
