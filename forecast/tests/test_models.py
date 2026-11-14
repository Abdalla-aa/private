import numpy as np
import pytest
from conftest import make_series

from rfa_forecast.models import (
    InsufficientHistory,
    compute_calibration,
    forecast_unit,
    seasonal_naive,
    select_model,
    sigma,
)


def test_seasonal_naive_repeats_last_season():
    y = np.arange(36, dtype=float)
    pred = seasonal_naive(y, 12)
    assert list(pred.p50) == list(y[-12:])


def test_seasonal_naive_band_widens_each_season():
    y = np.array(make_series(48))
    pred = seasonal_naive(y, 24)
    width = pred.hi80 - pred.lo80
    assert np.all(width[12:] > width[:12])


@pytest.mark.parametrize("seed", [1, 2, 3, 7])
def test_selection_picks_the_lower_cv_error(seed):
    model, scores = select_model(np.array(make_series(48, kind="seasonal", seed=seed)), short=False)
    assert set(scores) == {"seasonal_naive", "ets"}
    best = "seasonal_naive" if scores["seasonal_naive"] <= scores["ets"] else "ets"
    assert model == best


def test_ties_go_to_the_simpler_model():
    y = np.tile(np.array([80.0, 82, 84, 83, 81, 79, 78, 80, 82, 84, 83, 81]), 4)
    model, scores = select_model(y, short=False)
    assert scores["seasonal_naive"] == 0.0 and model == "seasonal_naive"


def test_selection_prefers_ets_on_flat_noise():
    model, _ = select_model(np.array(make_series(48, kind="stable", seed=3)), short=False)
    assert model == "ets"


def test_sigma_has_a_floor():
    assert sigma(np.full(30, 50.0)) == 0.5


def test_forecast_is_ordered_and_bounded(calibration_rows):
    result = forecast_unit(make_series(60), calibration_rows)
    assert len(result.p50) == 12
    assert np.all(result.p10 <= result.p50) and np.all(result.p50 <= result.p90)
    assert np.all(result.p10 >= 0) and np.all(result.p90 <= 100)
    assert result.history_months == 60 and not result.short_history


def test_low_series_is_clipped_at_zero(calibration_rows):
    result = forecast_unit(make_series(48, kind="low"), calibration_rows)
    assert result.clipped
    assert float(result.p10.min()) == 0.0


def test_short_history_uses_one_origin_and_nonseasonal_ets(calibration_rows):
    result = forecast_unit(make_series(30, kind="stable"), calibration_rows)
    assert result.short_history
    assert result.model_spec in {"ETS(A,N,N)", "ETS(A,Ad,N)", "SNAIVE(12)"}


def test_insufficient_history_is_rejected(calibration_rows):
    with pytest.raises(InsufficientHistory):
        forecast_unit(make_series(23), calibration_rows)


def test_invalid_values_are_rejected(calibration_rows):
    bad = make_series(36)
    bad[5] = float("nan")
    with pytest.raises(ValueError):
        forecast_unit(bad, calibration_rows)


def test_calibration_pools_residuals_per_horizon():
    series = {f"U{i:02d}": make_series(48, kind="seasonal" if i % 2 else "stable", seed=i) for i in range(1, 7)}
    series["U07"] = make_series(30)  # too short to be a member
    rows, n_residuals, members = compute_calibration(series)
    assert members == 6
    assert [r["h"] for r in rows] == list(range(1, 13))
    assert all(r["q10"] < r["q90"] for r in rows)
    # 6 members x origins (18, 15, 12): h=1 has 18 residuals, h=12 has 6 x (1 + 4 + 7)... only those inside history
    assert n_residuals > 0
