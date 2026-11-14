"""Evidence lookups and the three retrieval legs (D.2.3).

Record cards are unit data (row-level security); public planning-document chunks are not.
Vectors are passed as pgvector text literals.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from rfa.db import Conn

Row = dict[str, Any]


def vector_literal(vec: Sequence[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def get_cards(conn: Conn, evidence_ids: list[str]) -> list[Row]:
    if not evidence_ids:
        return []
    return conn.execute(
        """SELECT evidence_id, unit_id, source, reporting_month, body_en, body_ar FROM evidence_item
            WHERE evidence_id = ANY(%s)""",
        (evidence_ids,),
    ).fetchall()


def get_chunks(conn: Conn, chunk_ids: list[str]) -> list[Row]:
    if not chunk_ids:
        return []
    return conn.execute(
        "SELECT chunk_id, doc_id, heading, body, language FROM document_chunk WHERE chunk_id = ANY(%s)",
        (chunk_ids,),
    ).fetchall()


def get_card(conn: Conn, evidence_id: str) -> Row | None:
    rows = get_cards(conn, [evidence_id])
    return rows[0] if rows else None


# ------------------------------------------------------------------ leg A: exact cosine over the unit's current cards
def cards_by_vector(conn: Conn, *, unit_id: str, snapshot: str, language: str, vector: Sequence[float],
                    limit: int = 20) -> list[Row]:
    column = "emb_ar" if language == "ar" else "emb_en"
    return conn.execute(
        f"""SELECT e.evidence_id, e.source, e.reporting_month, e.body_en, e.body_ar,
                   e.{column} <=> %(v)s::vector AS distance
              FROM snapshot_evidence s JOIN evidence_item e ON e.evidence_id = s.evidence_id
             WHERE s.snapshot_version = %(snap)s AND s.unit_id = %(unit)s
             ORDER BY e.{column} <=> %(v)s::vector LIMIT %(lim)s""",
        {"v": vector_literal(vector), "snap": snapshot, "unit": unit_id, "lim": limit},
    ).fetchall()


# ------------------------------------------------------------------ leg B: HNSW over public document chunks
def chunks_by_vector(conn: Conn, *, vector: Sequence[float], limit: int = 20) -> list[Row]:
    conn.execute("SET LOCAL hnsw.ef_search = 100")
    return conn.execute(
        """SELECT chunk_id, doc_id, heading, body, language, embedding <=> %(v)s::vector AS distance
             FROM document_chunk ORDER BY embedding <=> %(v)s::vector LIMIT %(lim)s""",
        {"v": vector_literal(vector), "lim": limit},
    ).fetchall()


# ------------------------------------------------------------------ leg C: full text (language config + identifiers)
def cards_by_text(conn: Conn, *, unit_id: str, snapshot: str, language: str, query: str, ids_query: str,
                  limit: int = 20) -> list[Row]:
    cfg, column = ("arabic", "tsv_ar") if language == "ar" else ("english", "tsv_en")
    return conn.execute(
        f"""SELECT e.evidence_id, e.source, e.reporting_month, e.body_en, e.body_ar,
                   ts_rank(e.{column}, websearch_to_tsquery('{cfg}', %(q)s))
                   + ts_rank(e.tsv_ids, to_tsquery('simple', %(ids)s)) AS rank
              FROM snapshot_evidence s JOIN evidence_item e ON e.evidence_id = s.evidence_id
             WHERE s.snapshot_version = %(snap)s AND s.unit_id = %(unit)s
               AND (e.{column} @@ websearch_to_tsquery('{cfg}', %(q)s)
                    OR (%(ids)s <> '' AND e.tsv_ids @@ to_tsquery('simple', %(ids)s)))
             ORDER BY rank DESC, e.reporting_month DESC LIMIT %(lim)s""",
        {"q": query, "ids": ids_query, "snap": snapshot, "unit": unit_id, "lim": limit},
    ).fetchall()


def chunks_by_text(conn: Conn, *, language: str, query: str, ids_query: str, limit: int = 20) -> list[Row]:
    cfg = "arabic" if language == "ar" else "english"
    return conn.execute(
        f"""SELECT chunk_id, doc_id, heading, body, language,
                   ts_rank(tsv, websearch_to_tsquery('{cfg}', %(q)s)) AS rank
              FROM document_chunk
             WHERE tsv @@ websearch_to_tsquery('{cfg}', %(q)s)
                OR (%(ids)s <> '' AND tsv_ids @@ to_tsquery('simple', %(ids)s))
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


def index_version(conn: Conn) -> str:
    row = conn.execute("SELECT max(index_version) AS v FROM document_chunk").fetchone()
    return str(row["v"]) if row and row["v"] else "idx-none"
