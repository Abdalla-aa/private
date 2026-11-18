"""Evidence lookups and the three retrieval legs (D.2.3).

Record cards are unit data (row-level security); public planning-document chunks are not.
Vectors are passed as pgvector text literals.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

from rfa.db import Conn

Row = dict[str, Any]


def vector_literal(vec: Sequence[float]) -> str:
    """A pgvector literal for ``vec``."""
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def get_cards(conn: Conn, evidence_ids: list[str]) -> list[Row]:
    """Evidence cards by id."""
    if not evidence_ids:
        return []
    return conn.execute(
        """SELECT evidence_id, unit_id, source, reporting_month, body_en, body_ar FROM evidence_item
            WHERE evidence_id = ANY(%s)""",
        (evidence_ids,),
    ).fetchall()


def get_chunks(conn: Conn, chunk_ids: list[str]) -> list[Row]:
    """Document chunks by id."""
    if not chunk_ids:
        return []
    return conn.execute(
        "SELECT chunk_id, doc_id, heading, body, language FROM document_chunk WHERE chunk_id = ANY(%s)",
        (chunk_ids,),
    ).fetchall()


def get_card(conn: Conn, evidence_id: str) -> Row | None:
    """One evidence card by id, or None."""
    rows = get_cards(conn, [evidence_id])
    return rows[0] if rows else None


# ------------------------------------------------------------------ leg A: exact cosine over the unit's current cards
def cards_by_vector(
    conn: Conn,
    *,
    unit_id: str,
    snapshot: str,
    language: str,
    vector: Sequence[float],
    embed_model: str,
    limit: int = 20,
    since: date | None = None,
) -> list[Row]:
    """Leg A: the unit's cards in the snapshot nearest to the question vector, optionally from ``since`` onwards.

    Only cards embedded by ``embed_model`` (the model that embedded the question) are compared.
    """
    column = "emb_ar" if language == "ar" else "emb_en"
    return conn.execute(
        f"""SELECT e.evidence_id, e.source, e.reporting_month, e.body_en, e.body_ar,
                   e.{column} <=> %(v)s::vector AS distance
              FROM snapshot_evidence s JOIN evidence_item e ON e.evidence_id = s.evidence_id
             WHERE s.snapshot_version = %(snap)s AND s.unit_id = %(unit)s AND e.embed_model = %(model)s
               AND (%(since)s::date IS NULL OR e.reporting_month >= %(since)s::date)
             ORDER BY e.{column} <=> %(v)s::vector, e.reporting_month DESC LIMIT %(lim)s""",
        {"v": vector_literal(vector), "snap": snapshot, "unit": unit_id, "model": embed_model, "lim": limit, "since": since},
    ).fetchall()


# ------------------------------------------------------------------ leg B: HNSW over public document chunks
def chunks_by_vector(conn: Conn, *, vector: Sequence[float], embed_model: str, limit: int = 20) -> list[Row]:
    """Leg B: the document chunks nearest to the question vector, among chunks embedded by ``embed_model``."""
    conn.execute("SET LOCAL hnsw.ef_search = 100")
    return conn.execute(
        """SELECT chunk_id, doc_id, heading, body, language, embedding <=> %(v)s::vector AS distance
             FROM document_chunk WHERE embed_model = %(model)s ORDER BY embedding <=> %(v)s::vector LIMIT %(lim)s""",
        {"v": vector_literal(vector), "model": embed_model, "lim": limit},
    ).fetchall()


# ------------------------------------------------------------------ leg C: full text (language config + identifiers)
# Any-word matching ranked by ts_rank: the question's lexemes joined with OR. (websearch_to_tsquery requires every
# word, so a natural question such as "what does the guidance say about thresholds" rarely matched anything.)
_ANY_WORD = "replace(plainto_tsquery('{cfg}', %(q)s)::text, ' & ', ' | ')::tsquery"


def cards_by_text(
    conn: Conn,
    *,
    unit_id: str,
    snapshot: str,
    language: str,
    query: str,
    ids_query: str,
    limit: int = 20,
    since: date | None = None,
) -> list[Row]:
    """Leg C (cards): the unit's cards matching any word of the question, or a cited id, ranked by ts_rank."""
    cfg, column = ("arabic", "tsv_ar") if language == "ar" else ("english", "tsv_en")
    return conn.execute(
        f"""WITH q AS (SELECT {_ANY_WORD.format(cfg=cfg)} AS words)
            SELECT e.evidence_id, e.source, e.reporting_month, e.body_en, e.body_ar,
                   ts_rank(e.{column}, q.words) + ts_rank(e.tsv_ids, to_tsquery('simple', %(ids)s)) AS rank
              FROM q, snapshot_evidence s JOIN evidence_item e ON e.evidence_id = s.evidence_id
             WHERE s.snapshot_version = %(snap)s AND s.unit_id = %(unit)s
               AND (%(since)s::date IS NULL OR e.reporting_month >= %(since)s::date)
               AND (e.{column} @@ q.words OR (%(ids)s <> '' AND e.tsv_ids @@ to_tsquery('simple', %(ids)s)))
             ORDER BY rank DESC, e.reporting_month DESC LIMIT %(lim)s""",
        {"q": query, "ids": ids_query, "snap": snapshot, "unit": unit_id, "lim": limit, "since": since},
    ).fetchall()


def chunks_by_text(conn: Conn, *, language: str, query: str, ids_query: str, limit: int = 20) -> list[Row]:
    """Leg C (documents): chunks matching any word of the question, ranked by ts_rank."""
    cfg = "arabic" if language == "ar" else "english"
    return conn.execute(
        f"""WITH q AS (SELECT {_ANY_WORD.format(cfg=cfg)} AS words)
            SELECT chunk_id, doc_id, heading, body, language, ts_rank(tsv, q.words) AS rank
              FROM q, document_chunk
             WHERE tsv @@ q.words OR (%(ids)s <> '' AND tsv_ids @@ to_tsquery('simple', %(ids)s))
             ORDER BY rank DESC LIMIT %(lim)s""",
        {"q": query, "ids": ids_query, "lim": limit},
    ).fetchall()


def latest_cards(conn: Conn, *, unit_id: str, snapshot: str, limit: int = 4) -> list[Row]:
    """The unit's most recent cards, one per source: used when retrieval finds no record card at all."""
    return conn.execute(
        """SELECT DISTINCT ON (e.source) e.evidence_id, e.source, e.reporting_month, e.body_en, e.body_ar
             FROM snapshot_evidence s JOIN evidence_item e ON e.evidence_id = s.evidence_id
            WHERE s.snapshot_version = %s AND s.unit_id = %s
            ORDER BY e.source, e.reporting_month DESC LIMIT %s""",
        (snapshot, unit_id, limit),
    ).fetchall()


def latest_cards_ranked(
    conn: Conn, *, unit_id: str, snapshot: str, language: str, vector: Sequence[float] | None, embed_model: str
) -> list[Row]:
    """Leg D (recency): the unit's latest card per source, closest to the question first when a vector exists.

    Every latest card is returned; only those embedded by ``embed_model`` are ordered by distance, the rest follow.
    """
    column = "emb_ar" if language == "ar" else "emb_en"
    order = "latest.source"
    if vector is not None:
        order = f"CASE WHEN latest.embed_model = %(model)s THEN latest.{column} <=> %(v)s::vector END NULLS LAST, latest.source"
    return conn.execute(
        f"""SELECT latest.evidence_id, latest.source, latest.reporting_month, latest.body_en, latest.body_ar
              FROM (SELECT DISTINCT ON (e.source) e.*
                      FROM snapshot_evidence s JOIN evidence_item e ON e.evidence_id = s.evidence_id
                     WHERE s.snapshot_version = %(snap)s AND s.unit_id = %(unit)s
                     ORDER BY e.source, e.reporting_month DESC) AS latest
             ORDER BY {order}""",
        {
            "v": vector_literal(vector) if vector is not None else None,
            "model": embed_model,
            "snap": snapshot,
            "unit": unit_id,
        },
    ).fetchall()


def latest_month(conn: Conn, *, unit_id: str, snapshot: str) -> date | None:
    """The newest reporting month among the unit's cards in the snapshot."""
    row = conn.execute(
        """SELECT max(e.reporting_month) AS m FROM snapshot_evidence s JOIN evidence_item e ON e.evidence_id = s.evidence_id
            WHERE s.snapshot_version = %s AND s.unit_id = %s""",
        (snapshot, unit_id),
    ).fetchone()
    return row["m"] if row else None


def index_version(conn: Conn) -> str:
    """The version of the document index, recorded with every answer."""
    row = conn.execute("SELECT max(index_version) AS v FROM document_chunk").fetchone()
    return str(row["v"]) if row and row["v"] else "idx-none"
