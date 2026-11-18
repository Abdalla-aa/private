"""UT-INGEST / UT-FLAGS: generator determinism, row validation, cards, PSI, chunking, fallback, flags, RRF."""

import numpy as np
import pytest

from rfa.ai.cards import forecast_card_id, forecast_values, render_cards, render_forecast_card
from rfa.ai.retrieval import ids_query, rrf
from rfa.ai.validator import numbers
from rfa.forecasting.client import InsufficientHistory, compute_flags, seasonal_naive_fallback
from rfa.ingestion.generator import generate, month_label
from rfa.ingestion.pipeline import _psi, card_version, chunk_document, document_index_version
from rfa.ingestion.validation import validate_rows


def test_generator_is_deterministic_and_matches_v1_shape():
    a, b = generate(20261006, n_units=3), generate(20261006, n_units=3)
    assert a.sha256() == b.sha256()
    assert generate(1, n_units=3).sha256() != a.sha256()
    assert month_label(0) == "2021-11" and month_label(59) == "2026-10"
    units = {r["unit"] for r in a.rows["readiness"]}
    assert units == {"U01", "U02", "U03", "U99", "U07", "U70"}  # U07/U70 come from the injected defects


def test_validation_quarantines_each_defect_class():
    aliases = {"U01": "U01", "U07": "U07"}
    rows = [
        {"unit": "U01", "month": "2026-01", "ready_assets": "5", "assigned_assets": "10", "record_id": "a"},
        {"unit": "U01", "month": "2026-01", "ready_assets": "5", "assigned_assets": "10", "record_id": "dup"},
        {"unit": "U07", "month": "2026-13", "ready_assets": "5", "assigned_assets": "10", "record_id": "b"},
        {"unit": "U70", "month": "2026-02", "ready_assets": "5", "assigned_assets": "10", "record_id": "c"},
        {"unit": "U01", "month": "2026-03", "ready_assets": "11", "assigned_assets": "10", "record_id": "d"},
        {"unit": "U01", "month": "2026-04", "ready_assets": "x", "assigned_assets": "10", "record_id": "e"},
        {"unit": "U01", "month": "2026-05", "ready_assets": "", "assigned_assets": "10", "record_id": "f"},
    ]
    out = validate_rows("readiness", rows, aliases)
    assert len(out.accepted) == 1
    assert [r for _, r, _ in out.quarantined] == [
        "duplicate_key",
        "invalid_month",
        "unknown_unit",
        "ready_exceeds_assigned",
        "invalid_number",
        "missing_field",
    ]
    assert out.quarantine_rate == pytest.approx(6 / 7)


def test_budget_and_personnel_rules():
    budget = validate_rows(
        "budget",
        [
            {
                "cost_centre": "CC-1001",
                "period": "2026-01",
                "planned_aed": "10",
                "actual_aed": "9",
                "currency": "USD",
                "record_id": "x",
            }
        ],
        {"CC-1001": "U01"},
    )
    assert budget.quarantined[0][1] == "wrong_currency"
    people = validate_rows(
        "personnel",
        [{"hr_unit": "HR01", "month": "2026-01", "authorised": "10", "assigned": "12", "trained": "5", "record_id": "y"}],
        {"HR01": "U01"},
    )
    assert people.quarantined[0][1] == "assigned_exceeds_authorised"


def test_readiness_cards_print_the_monthly_change():
    rows = [
        {"month": "2026-08", "ready_assets": 40, "assigned_assets": 50},
        {"month": "2026-09", "ready_assets": 38, "assigned_assets": 50},
    ]
    first, second = render_cards("U12", "readiness", rows)
    assert first.base_id == "EV-RDY-U12-2026-08" and "change since" not in first.body_en
    assert second.body_en.endswith("change since 2026-08: -4.0 points")
    assert "التغير منذ 2026-08: -4.0 نقطة" in second.body_ar
    assert first.content_sha256 != second.content_sha256


def test_budget_card_numbers_are_grounded_millions():
    (card,) = render_cards("U01", "budget", [{"month": "2026-09", "planned_aed": 1_671_363.27, "actual_aed": 1_440_288.66}])
    assert "AED 1.44 million spent of AED 1.67 million planned (86.2% executed)" in card.body_en
    assert (86.2, 1) in numbers(card.body_en)


def test_forecast_card_states_gap_and_change():
    q = {k: [70.0 + i for i in range(12)] for k in ("p10", "p50", "p90")}
    q["p10"] = [v - 5 for v in q["p10"]]
    values = forecast_values(q)
    text = render_forecast_card(
        unit_id="U12",
        as_of="2026-10",
        policy="auto-cv-v2",
        model_spec="ETS(A,N,N)",
        values=values,
        last_actual=71.94,
        threshold=65.0,
        fallback=False,
        language="en",
    )
    assert "gap between the 6-month p10 and the threshold: +5.0 points" in text
    assert "change from the last actual to the 6-month p50: +3.1 points" in text
    assert (
        forecast_card_id("U12", "2026-10", "abc").startswith("FC-U12-2026-10@")
        and len(forecast_card_id("U12", "2026-10", "abc").split("@")[1]) == 8
    )


def test_psi_detects_a_shift():
    rng = np.random.default_rng(0)
    ref = list(rng.normal(80, 5, 1000))
    assert _psi(ref, list(rng.normal(80, 5, 500))) < 0.05
    assert _psi(ref, list(rng.normal(70, 5, 500))) > 0.25


def test_chunking_is_heading_aware():
    text = "# Title\n\n## First\nOne. Two.\n\n## Second\nThree."
    assert chunk_document("DOC-PLN-001", text) == [("First", "One. Two."), ("Second", "Three.")]


def test_fallback_and_flags():
    y = [80 + 5 * np.sin(2 * np.pi * m / 12) for m in range(36)]
    q = seasonal_naive_fallback(y)
    assert len(q["p50"]) == 12 and all(a <= b <= c for a, b, c in zip(q["p10"], q["p50"], q["p90"], strict=True))
    with pytest.raises(InsufficientHistory):
        seasonal_naive_fallback(y[:20])
    flags = compute_flags(p10=60, p90=64, p50_h1=50, last_actual=70, threshold=65, large_movement_points=15)
    assert flags == ["lower_bound_below_threshold", "interval_below_threshold", "large_movement"]
    assert compute_flags(p10=66, p90=80, p50_h1=70, last_actual=71, threshold=65, large_movement_points=15) == []


def test_rrf_and_identifier_query():
    fused = rrf([["a", "b", "c"], ["c", "a"], ["d"]])
    assert fused[:2] == ["a", "c"]
    assert ids_query("Backlog at U12 per DOC-PLN-004 and MNT data") == "doc-pln-004 | mnt | u12"
    assert ids_query("no identifiers here") == ""


def test_card_versions_pair_one_text_with_one_models_vectors():
    assert card_version(None, "sha-a", "bge-m3") == (1, True)  # new card
    assert card_version((3, "sha-a", "bge-m3"), "sha-a", "bge-m3") == (3, False)  # unchanged: keep, no embedding
    assert card_version((3, "sha-a", "bge-m3"), "sha-b", "bge-m3") == (4, True)  # new text
    assert card_version((3, "sha-a", "hashing-1024 (mock)"), "sha-a", "bge-m3") == (4, True)  # other model's vectors
    assert card_version((3, "sha-a", "unrecorded"), "sha-a", "bge-m3") == (4, True)  # written before migration 0003


def test_document_index_version_covers_documents_and_model():
    base = document_index_version(["d1", "d2"], "bge-m3")
    assert base.startswith("idx-") and len(base) == 12
    assert document_index_version(["d1", "d2"], "bge-m3") == base
    assert document_index_version(["d1", "d3"], "bge-m3") != base
    assert document_index_version(["d1", "d2"], "hashing-1024 (mock)") != base
