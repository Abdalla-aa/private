import pytest
from conftest import make_series, months
from fastapi.testclient import TestClient
from rfa_contracts import CalibrationResponse, ForecastResponse

from rfa_forecast.app import create_app

TOKEN = "test-internal-token"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("RFA_INTERNAL_TOKEN", TOKEN)
    return TestClient(create_app())


def body(n=48, calibration=None, **extra):
    calibration = calibration or [{"h": h, "q10": -1.3, "q90": 1.2} for h in range(1, 13)]
    return {
        "request_id": "req-1",
        "unit_id": "U12",
        "as_of": "2025-10",
        "horizon": 12,
        "policy": "auto-cv-v2",
        "snapshot_version": "synth-v1.0",
        "series": [{"month": m, "value": v} for m, v in zip(months(n), make_series(n), strict=True)],
        "calibration": calibration,
        **extra,
    }


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_token_is_required(client):
    assert client.post("/v1/forecast", json=body()).status_code == 401
    assert client.post("/v1/forecast", json=body(), headers={"X-Internal-Token": "wrong"}).status_code == 401


def test_forecast_matches_the_contract(client):
    res = client.post("/v1/forecast", json=body(), headers={"X-Internal-Token": TOKEN})
    assert res.status_code == 200
    parsed = ForecastResponse.model_validate(res.json())
    assert len(parsed.quantiles.p50) == 12 and parsed.policy == "auto-cv-v2"


def test_unknown_fields_are_rejected(client):
    res = client.post("/v1/forecast", json=body(extra_field=1), headers={"X-Internal-Token": TOKEN})
    assert res.status_code == 422


def test_gap_in_months_is_rejected(client):
    payload = body()
    payload["series"].pop(10)
    res = client.post("/v1/forecast", json=payload, headers={"X-Internal-Token": TOKEN})
    assert res.status_code == 422 and res.json()["title"] == "invalid_series"


def test_short_series_fails_contract_validation(client):
    res = client.post("/v1/forecast", json=body(n=20), headers={"X-Internal-Token": TOKEN})
    assert res.status_code == 422


def test_calibration_endpoint(client):
    units = [
        {
            "unit_id": f"U{i:02d}",
            "series": [{"month": m, "value": v} for m, v in zip(months(40), make_series(40, seed=i), strict=True)],
        }
        for i in range(1, 5)
    ]
    res = client.post(
        "/v1/calibration",
        json={"request_id": "c1", "snapshot_version": "s1", "units": units},
        headers={"X-Internal-Token": TOKEN},
    )
    assert res.status_code == 200
    parsed = CalibrationResponse.model_validate(res.json())
    assert parsed.members == 4 and len(parsed.rows) == 12


def test_metrics_exposed(client):
    client.post("/v1/forecast", json=body(), headers={"X-Internal-Token": TOKEN})
    text = client.get("/metrics").text
    assert "rfa_forecast_compute_seconds" in text
