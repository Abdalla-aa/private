"""Hybrid retrieval (D.2.3): exact vector scan over the unit's current cards, HNSW over public documents,
full text in the question's language plus identifiers, fused with Reciprocal Rank Fusion (k = 60).

Retrieval policy r2 came out of the assistant evaluation (eval/results/assistant_eval_r1.md: recall@5 8% in
English, 0% in Arabic). Monthly cards of one unit read almost alike, so similarity alone ranked them arbitrarily,
and full text required every word of the question. r2 changes three things:
* unless the question names a period (a year, a YYYY-MM month or a month name), the card legs search the last
  12 months only;
* a fourth leg ranks the unit's latest card per source by similarity to the question;
* full text matches any word of the question, ranked by ts_rank (see repositories/evidence.py)."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, NamedTuple

from rfa.ai.embed import Embedder, EmbeddingUnavailable
from rfa.ai.prompt import EvidenceItem
from rfa.db import Conn
from rfa.repositories import evidence as evidence_repo

RRF_K = 60
TOP_K = 5
POLICY = "r2-recency"
RECENT_MONTHS = 12
_PERIOD = re.compile(
    r"\b(?:19|20)\d{2}\b|\b\d{4}-\d{2}\b|\b(?:january|february|march|april|may|june|july|august|september|october|"
    r"november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|last year|years ago)\b|"
    r"يناير|فبراير|مارس|أبريل|ابريل|مايو|يونيو|يوليو|أغسطس|اغسطس|سبتمبر|أكتوبر|اكتوبر|نوفمبر|ديسمبر|العام الماضي|السنة الماضية",
    re.IGNORECASE,
)
_UNIT_OR_DOC = re.compile(r"\b(U\d{2}|DOC-[A-Z]{3}-\d{3}|MNT-\d+)\b", re.IGNORECASE)
_SOURCE_CODES = re.compile(r"\b(RDY|BDG|MNT|PER)\b")  # upper case only: "per" is an English word


@dataclass
class Retrieval:
    """The evidence chosen for a prompt, whether retrieval was degraded, and per-leg counts and timings."""

    items: list[EvidenceItem]
    degraded: bool
    legs: dict[str, int] = field(default_factory=dict)
    timings_ms: dict[str, int] = field(default_factory=dict)


def ids_query(question: str) -> str:
    """A full-text query for unit, document and source codes named in the question."""
    tokens = sorted({t.lower() for t in _UNIT_OR_DOC.findall(question) + _SOURCE_CODES.findall(question)})
    return " | ".join(re.sub(r"[^a-z0-9-]", "", t) for t in tokens if t)


def names_a_period(question: str) -> bool:
    """True when the question points at a specific time (then the full history is searched)."""
    return _PERIOD.search(question) is not None


def window_start(latest: date | None, months: int = RECENT_MONTHS) -> date | None:
    """The first month of the recent window that ends at ``latest``."""
    if latest is None:
        return None
    total = latest.year * 12 + latest.month - 1 - (months - 1)
    return date(total // 12, total % 12 + 1, 1)


def rrf(rankings: list[list[str]], k: int = RRF_K) -> list[str]:
    """Reciprocal Rank Fusion: score(d) = sum over lists of 1 / (k + rank)."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))


def _card_item(row: dict[str, Any], unit_id: str, language: str) -> EvidenceItem:
    month = row["reporting_month"]
    return EvidenceItem(
        evidence_id=row["evidence_id"],
        unit_id=unit_id,
        kind="record",
        source=row["source"],
        body=row["body_ar"] if language == "ar" else row["body_en"],
        reporting_month=f"{month.year:04d}-{month.month:02d}" if month else None,
    )


def _chunk_item(row: dict[str, Any]) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=row["chunk_id"], unit_id=None, kind="document", source="document", body=f"{row['heading']}: {row['body']}"
    )


class _Scope(NamedTuple):
    """The job's unit, snapshot and answer language, which filter every leg, and the question's embedding model."""

    unit_id: str
    snapshot: str
    language: str
    embed_model: str


def retrieve(
    conn: Conn, embedder: Embedder, *, unit_id: str, snapshot: str, language: str, question: str, seconds_left: float
) -> Retrieval:
    """Return up to five ranked items, at least one record card whenever any record leg found one.

    Policy r2 fuses four ranked lists by reciprocal-rank fusion: card vectors, document vectors, any-word full text
    and the latest card per source. All are filtered to the job's unit; a question that names no period searches the
    last 12 months. If embedding fails twice, retrieval continues on keywords alone and is flagged as degraded; the
    same flag is set when the unit's cards were embedded by another model than the question (before re-ingestion).
    """
    timings: dict[str, int] = {}
    t0 = time.perf_counter()
    vector, degraded = _embed_question(embedder, question, seconds_left)
    timings["embed"] = round((time.perf_counter() - t0) * 1000)

    t1 = time.perf_counter()
    items: dict[str, EvidenceItem] = {}
    since = None
    if not names_a_period(question):
        since = window_start(evidence_repo.latest_month(conn, unit_id=unit_id, snapshot=snapshot))
    where = _Scope(unit_id, snapshot, language, embedder.name)
    leg_a, leg_b = _vector_legs(conn, where, vector, since, items) if vector is not None else ([], [])
    leg_c = _text_leg(conn, where, question, since, items)
    leg_d: list[str] = []
    for row in evidence_repo.latest_cards_ranked(
        conn, unit_id=unit_id, snapshot=snapshot, language=language, vector=vector, embed_model=embedder.name
    ):
        items[row["evidence_id"]] = _card_item(row, unit_id, language)
        leg_d.append(row["evidence_id"])
    timings["search"] = round((time.perf_counter() - t1) * 1000)
    if vector is not None and leg_d and not leg_a:
        # The unit has cards, but none with vectors from this embedding model: the model was changed and the next
        # ingestion has not re-embedded them yet. Keywords and recency still work; say that retrieval was degraded.
        degraded = True

    top = _select_top(conn, rrf([leg_a, leg_b, leg_c, leg_d]), items, where)
    return Retrieval(
        items=top,
        degraded=degraded,
        legs={
            "vector_cards": len(leg_a),
            "vector_documents": len(leg_b),
            "text": len(leg_c),
            "latest_cards": len(leg_d),
            "window_months": 0 if since is None else RECENT_MONTHS,
        },
        timings_ms=timings,
    )


def _embed_question(embedder: Embedder, question: str, seconds_left: float) -> tuple[list[float] | None, bool]:
    """The question's embedding, retried once; (None, True) when the embedder is unavailable."""
    t0 = time.perf_counter()
    for attempt in (1, 2):
        try:
            return embedder.embed([question], timeout_s=min(3.0, max(0.5, seconds_left)))[0], False
        except EmbeddingUnavailable:
            if attempt == 2 or seconds_left - (time.perf_counter() - t0) < 10:
                break
    return None, True


def _vector_legs(
    conn: Conn, where: _Scope, vector: list[float], since: date | None, items: dict[str, EvidenceItem]
) -> tuple[list[str], list[str]]:
    """Legs A and B: the unit's cards and the documents nearest to the question vector."""
    leg_a: list[str] = []
    leg_b: list[str] = []
    for row in evidence_repo.cards_by_vector(
        conn,
        unit_id=where.unit_id,
        snapshot=where.snapshot,
        language=where.language,
        vector=vector,
        embed_model=where.embed_model,
        since=since,
    ):
        items[row["evidence_id"]] = _card_item(row, where.unit_id, where.language)
        leg_a.append(row["evidence_id"])
    for row in evidence_repo.chunks_by_vector(conn, vector=vector, embed_model=where.embed_model):
        if row["language"] == where.language:
            items[row["chunk_id"]] = _chunk_item(row)
            leg_b.append(row["chunk_id"])
    return leg_a, leg_b


def _text_leg(conn: Conn, where: _Scope, question: str, since: date | None, items: dict[str, EvidenceItem]) -> list[str]:
    """Leg C: any-word full-text matches over cards and documents, ranked by ts_rank."""
    ids = ids_query(question)
    text_rows: list[tuple[float, str]] = []
    for row in evidence_repo.cards_by_text(
        conn,
        unit_id=where.unit_id,
        snapshot=where.snapshot,
        language=where.language,
        query=question,
        ids_query=ids,
        since=since,
    ):
        items[row["evidence_id"]] = _card_item(row, where.unit_id, where.language)
        text_rows.append((float(row["rank"]), row["evidence_id"]))
    for row in evidence_repo.chunks_by_text(conn, language=where.language, query=question, ids_query=ids):
        if row["language"] == where.language:
            items[row["chunk_id"]] = _chunk_item(row)
            text_rows.append((float(row["rank"]), row["chunk_id"]))
    return [key for _, key in sorted(text_rows, key=lambda t: -t[0])]


def _select_top(conn: Conn, fused: list[str], items: dict[str, EvidenceItem], where: _Scope) -> list[EvidenceItem]:
    """The top five fused items, keeping at least one record card when any leg found one."""
    top = [items[key] for key in fused[:TOP_K]]
    record_hits = [items[key] for key in fused if items[key].kind == "record"]
    if record_hits and not any(it.kind == "record" for it in top):
        top = [*top[: TOP_K - 1], record_hits[0]]
    if not record_hits:
        # Keyword-only retrieval found no card: show the unit's latest card per source so the answer can still
        # cite current figures (the result is flagged as degraded when embeddings failed).
        latest = [
            _card_item(r, where.unit_id, where.language)
            for r in evidence_repo.latest_cards(conn, unit_id=where.unit_id, snapshot=where.snapshot)
        ]
        top = (latest + top)[:TOP_K]
    return top
