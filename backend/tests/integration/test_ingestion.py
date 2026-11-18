"""FR-02: ingestion validates, quarantines, stages, publishes one snapshot, then calibrates and pre-warms."""

import pytest

pytestmark = pytest.mark.integration


def test_publish_report(seeded):
    report = seeded["report"]
    assert report.status == "published" and report.snapshot_version == "synth-v1"
    # 8 units x 60 months + the probe unit's 36 months, plus the injected defects
    assert report.rows["readiness"]["accepted"] == 8 * 60 + 36
    assert report.cards_new == report.cards_total == 4 * (8 * 60 + 36)


def test_defects_are_quarantined_with_reasons(seeded, superuser_conn):
    reasons = dict(
        superuser_conn.execute(
            "SELECT r.source || ':' || q.reason_code, count(*) FROM quarantine_record q "
            "JOIN ingestion_run r ON r.id = q.ingestion_run_id GROUP BY 1"
        ).fetchall()
    )
    assert reasons["readiness:ready_exceeds_assigned"] == 1
    assert reasons["readiness:unknown_unit"] == 1
    assert reasons["budget:invalid_month"] == 1
    assert reasons["budget:wrong_currency"] == 1
    assert reasons["maintenance:negative_count"] == 1
    assert reasons["personnel:trained_exceeds_assigned"] == 1


def test_one_current_snapshot_with_cards_for_every_month(seeded, superuser_conn):
    (current,) = superuser_conn.execute("SELECT snapshot_version FROM data_snapshot WHERE is_current").fetchone()
    assert current == "synth-v1"
    (cards,) = superuser_conn.execute(
        "SELECT count(*) FROM snapshot_evidence WHERE snapshot_version = %s", (current,)
    ).fetchone()
    assert cards == 4 * (8 * 60 + 36)
    (staging,) = superuser_conn.execute("SELECT count(*) FROM evidence_item_staging").fetchone()
    assert staging == 0


def test_card_text_prints_derived_numbers(seeded, superuser_conn):
    (body,) = superuser_conn.execute("SELECT body_en FROM evidence_item WHERE evidence_id = 'EV-RDY-U01-2026-10@v1'").fetchone()
    assert body.startswith("Unit U01 · 2026-10 · Readiness:") and "change since 2026-09" in body


def test_rerun_without_new_files_is_skipped(seeded):
    from rfa.ai.embed import HashingEmbedder
    from rfa.config import get_settings
    from rfa.db import Database
    from rfa.ingestion.pipeline import IngestionPipeline

    settings = get_settings()
    db = Database(settings.dsn("ingest"), name="ingest-rerun", max_size=2)
    db.open()
    try:
        assert IngestionPipeline(settings, db, HashingEmbedder()).run().status == "skipped"
    finally:
        db.close()


def test_documents_indexed(seeded, superuser_conn):
    assert seeded["documents"]["status"] == "indexed"
    (n,) = superuser_conn.execute("SELECT count(*) FROM document_chunk").fetchone()
    assert n >= 8


def test_calibration_and_prewarm(seeded, superuser_conn):
    assert seeded["calibration"]["status"] == "ok" and seeded["calibration"]["members"] == 8
    (rows,) = superuser_conn.execute("SELECT count(*) FROM forecast_calibration").fetchone()
    assert rows == 12
    warm = seeded["prewarm"]
    assert warm == {**warm, "units": 9, "ok": 9, "error": 0, "fallback": 0}  # 8 units + U99


class _OtherModel:
    """The hashing stand-in under another model's name: same vectors, but not comparable by the rules."""

    name = "other-model"
    is_mock = True

    def embed(self, texts: list[str], timeout_s: float = 0.0) -> list[list[float]]:
        from rfa.ai.embed import HashingEmbedder

        return HashingEmbedder().embed(texts, timeout_s)


def test_every_vector_records_its_embedding_model(seeded, superuser_conn):
    from rfa.ai.embed import HashingEmbedder

    for table in ("evidence_item", "document_chunk"):
        models = dict(superuser_conn.execute(f"SELECT embed_model, count(*) FROM {table} GROUP BY 1").fetchall())
        assert set(models) == {HashingEmbedder.name}, table


def test_a_model_change_makes_the_next_run_embed_again(seeded):
    from rfa.ai.embed import HashingEmbedder
    from rfa.config import get_settings
    from rfa.db import Database
    from rfa.ingestion.pipeline import IngestionPipeline

    settings = get_settings()
    db = Database(settings.dsn("ingest"), name="ingest-model-check", max_size=1)
    db.open()
    try:
        with db.tx() as conn:
            assert not IngestionPipeline(settings, db, HashingEmbedder())._current_cards_from_another_model(conn)
            assert IngestionPipeline(settings, db, _OtherModel())._current_cards_from_another_model(conn)
    finally:
        db.close()


def test_retrieval_compares_only_vectors_of_the_model_in_use(seeded):
    """As the worker, under RLS: vectors from another model are never compared, and the result says so."""
    from rfa.ai.embed import HashingEmbedder
    from rfa.ai.retrieval import retrieve
    from rfa.config import get_settings
    from rfa.db import Database

    settings = get_settings()
    db = Database(settings.dsn("worker"), name="worker-retrieval", max_size=1)
    db.open()
    question = "How has readiness changed over the last months?"
    try:
        with db.tx(["U01"]) as conn:
            same = retrieve(
                conn, HashingEmbedder(), unit_id="U01", snapshot="synth-v1", language="en", question=question, seconds_left=30
            )
            other = retrieve(
                conn, _OtherModel(), unit_id="U01", snapshot="synth-v1", language="en", question=question, seconds_left=30
            )
    finally:
        db.close()
    assert same.legs["vector_cards"] > 0 and same.legs["vector_documents"] > 0 and not same.degraded
    assert other.legs["vector_cards"] == 0 and other.legs["vector_documents"] == 0
    assert other.degraded  # keywords and recency only, until the next ingestion re-embeds the cards
    assert other.items and all(item.unit_id in ("U01", None) for item in other.items)
