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


def test_a_model_change_is_detected_for_the_next_run(seeded):
    """The check behind both re-embedding paths: the next ingestion run and the scheduler's start-up."""
    from rfa.ai.embed import HashingEmbedder
    from rfa.config import get_settings
    from rfa.db import Database
    from rfa.ingestion.pipeline import current_snapshot_needs_embedding

    settings = get_settings()
    db = Database(settings.dsn("ingest"), name="ingest-model-check", max_size=1)
    db.open()
    try:
        with db.tx() as conn:
            assert not current_snapshot_needs_embedding(conn, HashingEmbedder.name)
            assert current_snapshot_needs_embedding(conn, _OtherModel.name)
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


def test_only_one_ingestion_runs_at_a_time(seeded):
    from rfa.ai.embed import HashingEmbedder
    from rfa.config import get_settings
    from rfa.db import Database
    from rfa.scheduler import jobs

    settings = get_settings()
    holder = Database(settings.dsn("ingest"), name="lock-holder", max_size=1)
    db = Database(settings.dsn("ingest"), name="lock-test", max_size=2)
    holder.open()
    db.open()
    deps = jobs.SchedulerDeps(
        settings=settings,
        ingest_db=db,
        retention_db=None,
        scheduler_db=None,
        embedder=HashingEmbedder(),
        forecast_client=None,
    )
    try:
        with holder.advisory_lock(jobs.INGEST_LOCK_KEY) as taken:
            assert taken
            out = jobs.ingest(deps)  # returns before touching anything
            assert out["ingest"] == {"status": "skipped", "message": "another ingestion is running"}
        with db.advisory_lock(jobs.INGEST_LOCK_KEY) as taken_again:
            assert taken_again  # released when the holder's block ended
    finally:
        holder.close()
        db.close()
