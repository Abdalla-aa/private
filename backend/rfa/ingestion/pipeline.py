"""Daily ingestion (FR-02): receive -> validate -> match -> stage and embed -> publish in one transaction.

Nothing is published unless every changed card has been embedded first; the previous snapshot stays live (with a
stale label in the UI) until a new one is complete. After a publish the scheduler computes the snapshot's forecast
calibration and pre-warms one forecast per unit.
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any

import numpy as np
from pgvector.psycopg import register_vector

from rfa.ai.cards import Card, render_cards
from rfa.ai.embed import Embedder, EmbeddingUnavailable
from rfa.ai.prompt import estimate_tokens
from rfa.config import Settings
from rfa.db import Conn, Database
from rfa.ingestion.generator import SOURCES, month_date
from rfa.ingestion.validation import ValidationOutcome, validate_rows
from rfa.repositories import ops

log = logging.getLogger(__name__)
MAX_QUARANTINE_RATE = 0.05
PROBE_UNIT = "U99"


@dataclass
class IngestReport:
    """What an ingestion run did: status, snapshot, row counts per source, cards and timings."""

    status: str
    snapshot_version: str | None = None
    rows: dict[str, dict[str, int]] = field(default_factory=dict)
    cards_new: int = 0
    cards_total: int = 0
    message: str = ""
    timings_s: dict[str, float] = field(default_factory=dict)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _psi(reference: list[float], current: list[float], bins: int = 10) -> float:
    """Population stability index of ``current`` against ``reference`` (shown in the weekly report; no alert)."""
    if len(reference) < bins or not current:
        return 0.0
    edges = np.unique(np.quantile(np.asarray(reference), np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:
        return 0.0
    ref_hist = np.histogram(reference, bins=edges)[0] / len(reference)
    cur_hist = np.histogram(np.clip(current, edges[0], edges[-1]), bins=edges)[0] / len(current)
    ref_hist, cur_hist = np.clip(ref_hist, 1e-4, None), np.clip(cur_hist, 1e-4, None)
    return round(float(np.sum((cur_hist - ref_hist) * np.log(cur_hist / ref_hist))), 4)


def card_version(previous: tuple[int, str, str] | None, content_sha256: str, embed_model: str) -> tuple[int, bool]:
    """The version a card gets, and whether it must be embedded.

    ``previous`` is the newest stored (version, content hash, embedding model) of the same card. Unchanged text with
    vectors from the model in use keeps its version; new text, or vectors from another model, get the next version, so
    every stored version pairs one text with one model's vectors and older snapshots keep theirs.
    """
    if previous is None:
        return 1, True
    version, sha, model = previous
    if sha == content_sha256 and model == embed_model:
        return version, False
    return version + 1, True


def document_index_version(document_shas: list[str], embed_model: str) -> str:
    """The document index version: it changes when any document or the embedding model changes."""
    return "idx-" + hashlib.sha256("\n".join([embed_model, *document_shas]).encode()).hexdigest()[:8]


class IngestionPipeline:
    """Validates, quarantines, versions and publishes the four exports as snapshots (FR-02)."""

    def __init__(self, settings: Settings, db: Database, embedder: Embedder) -> None:
        self.settings = settings
        self.db = db
        self.embedder = embedder
        self.raw_dir = settings.artifacts_dir / "raw"

    # ------------------------------------------------------------------ receive
    def discover(self) -> dict[str, Path]:
        """The newest export per source (by drop-folder name)."""
        latest: dict[str, Path] = {}
        for source in SOURCES:
            folders = sorted(p for p in (self.raw_dir / source).glob("*") if p.is_dir())
            for folder in reversed(folders):
                csvs = sorted(folder.glob("*.csv"))
                if csvs:
                    latest[source] = csvs[-1]
                    break
        return latest

    def _already_ingested(self, conn: Conn, source: str, sha: str) -> bool:
        row = conn.execute(
            "SELECT 1 FROM ingestion_run WHERE source = %s AND file_sha256 = %s AND status = 'published'", (source, sha)
        ).fetchone()
        return row is not None

    def _current_cards_from_another_model(self, conn: Conn) -> bool:
        """True when cards of the current snapshot carry vectors from another embedding model than the one in use."""
        row = conn.execute(
            """SELECT EXISTS (SELECT 1 FROM data_snapshot d
                                JOIN snapshot_evidence s ON s.snapshot_version = d.snapshot_version
                                JOIN evidence_item e ON e.evidence_id = s.evidence_id
                               WHERE d.is_current AND e.embed_model <> %s) AS stale""",
            (self.embedder.name,),
        ).fetchone()
        return bool(row and row["stale"])

    # ------------------------------------------------------------------ the whole run
    def run(self, *, request_id: str = "scheduler", force: bool = False) -> IngestReport:
        """Validate, stage and publish the four source exports as one new snapshot.

        Idempotent per file: exports whose SHA-256 is already published are skipped unless ``force`` is set, or the
        current snapshot's cards were embedded by another model than the one in use (then they are embedded again).
        Nothing is published when a source's quarantine rate exceeds 5% or the embedding model is unavailable.
        """
        timings: dict[str, float] = {}
        t0 = time.perf_counter()
        files_by_source = self.discover()
        if set(files_by_source) != set(SOURCES):
            missing = sorted(set(SOURCES) - set(files_by_source))
            return IngestReport(status="skipped", message=f"no export yet for: {', '.join(missing)}")
        shas = {s: _sha256_file(p) for s, p in files_by_source.items()}
        with self.db.tx() as conn:
            unchanged = all(self._already_ingested(conn, s, shas[s]) for s in SOURCES)
            if unchanged and not force:
                if not self._current_cards_from_another_model(conn):
                    return IngestReport(status="skipped", message="no new exports")
                log.info("embedding model changed: embedding the current exports again", extra={"model": self.embedder.name})
            aliases = self._aliases(conn)

        outcomes, run_ids = self._validate_and_quarantine(files_by_source, shas, aliases)
        timings["validate"] = round(time.perf_counter() - t0, 2)
        rows_report = {
            s: {"total": o.total, "accepted": len(o.accepted), "quarantined": len(o.quarantined)} for s, o in outcomes.items()
        }
        too_dirty = [s for s, o in outcomes.items() if o.quarantine_rate > MAX_QUARANTINE_RATE]
        if too_dirty:
            self._mark_runs(run_ids, "failed", f"quarantine rate above 5% in {', '.join(too_dirty)}")
            return IngestReport(
                status="failed",
                rows=rows_report,
                message=f"critical-field failures in {', '.join(too_dirty)}; nothing published",
            )

        t1 = time.perf_counter()
        card_ids, new_cards = self._version_cards(self._render_cards(outcomes))
        try:
            self._stage(new_cards)
        except EmbeddingUnavailable as exc:
            self._mark_runs(run_ids, "failed", f"embedding unavailable: {exc}")
            return IngestReport(
                status="failed", rows=rows_report, message="embedding model unavailable; previous snapshot stays live"
            )
        timings["cards_and_embeddings"] = round(time.perf_counter() - t1, 2)

        t2 = time.perf_counter()
        version_label = self._publish(outcomes, shas, card_ids, run_ids, request_id, cards_new=len(new_cards))
        timings["publish"] = round(time.perf_counter() - t2, 2)
        log.info("snapshot published", extra={"snapshot": version_label, "cards_new": len(new_cards)})
        return IngestReport(
            status="published",
            snapshot_version=version_label,
            rows=rows_report,
            cards_new=len(new_cards),
            cards_total=len(card_ids),
            timings_s=timings,
        )

    # ------------------------------------------------------------------ run steps
    def _aliases(self, conn: Conn) -> dict[str, dict[str, str]]:
        """Source-specific unit aliases, by source then alias."""
        aliases: dict[str, dict[str, str]] = defaultdict(dict)
        for r in conn.execute("SELECT source, alias, unit_id FROM unit_alias").fetchall():
            aliases[r["source"]][r["alias"]] = r["unit_id"]
        return aliases

    def _validate_and_quarantine(
        self, files_by_source: dict[str, Path], shas: dict[str, str], aliases: dict[str, dict[str, str]]
    ) -> tuple[dict[str, ValidationOutcome], dict[str, str]]:
        """Validate each export, record its ingestion run and quarantine the rejected rows with their reason codes."""
        outcomes: dict[str, ValidationOutcome] = {}
        run_ids: dict[str, str] = {}
        with self.db.tx() as conn:
            for source, path in files_by_source.items():
                outcome = validate_rows(source, _read_csv(path), aliases[source])
                outcomes[source] = outcome
                row = conn.execute(
                    """INSERT INTO ingestion_run (source, file_name, file_sha256, rows_total, rows_accepted,
                                                  rows_quarantined, status)
                       VALUES (%s, %s, %s, %s, %s, %s, 'running')
                       ON CONFLICT (source, file_sha256) DO UPDATE SET started_at = now(), status = 'running',
                           rows_total = EXCLUDED.rows_total, rows_accepted = EXCLUDED.rows_accepted,
                           rows_quarantined = EXCLUDED.rows_quarantined
                       RETURNING id""",
                    (source, path.name, shas[source], outcome.total, len(outcome.accepted), len(outcome.quarantined)),
                ).fetchone()
                assert row is not None
                run_ids[source] = str(row["id"])
                conn.execute("DELETE FROM quarantine_record WHERE ingestion_run_id = %s", (run_ids[source],))
                with conn.cursor().copy(
                    "COPY quarantine_record (ingestion_run_id, row_number, reason_code, raw_row) FROM STDIN"
                ) as copy:
                    for number, reason, raw in outcome.quarantined:
                        copy.write_row((run_ids[source], number, reason, json.dumps(raw)))
        return outcomes, run_ids

    def _render_cards(self, outcomes: dict[str, ValidationOutcome]) -> list[Card]:
        """Bilingual evidence cards for every unit, source and month, in month order."""
        cards: list[Card] = []
        by_unit: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
        for source, outcome in outcomes.items():
            for row in outcome.accepted:
                by_unit[row["unit_id"]][source].append(row)
        for unit_id, sources in by_unit.items():
            for source, rows in sources.items():
                rows.sort(key=lambda r: r["month"])
                cards.extend(render_cards(unit_id, source, rows))
        return cards

    def _version_cards(self, cards: list[Card]) -> tuple[list[tuple[str, Card]], list[tuple[str, int, Card]]]:
        """Give each card a versioned id (see ``card_version``).

        Returns every card's id for the new snapshot, and the cards that are new, changed or embedded by another
        model, which must be embedded now.
        """
        with self.db.tx() as conn:
            existing = {
                r["base"]: (r["version"], r["content_sha256"], r["embed_model"])
                for r in conn.execute(
                    """SELECT DISTINCT ON (split_part(evidence_id, '@', 1)) split_part(evidence_id, '@', 1) AS base,
                              version, content_sha256, embed_model
                         FROM evidence_item ORDER BY split_part(evidence_id, '@', 1), version DESC"""
                ).fetchall()
            }
        card_ids: list[tuple[str, Card]] = []
        new_cards: list[tuple[str, int, Card]] = []
        for card in cards:
            version, must_embed = card_version(existing.get(card.base_id), card.content_sha256, self.embedder.name)
            card_id = f"{card.base_id}@v{version}"
            card_ids.append((card_id, card))
            if must_embed:
                new_cards.append((card_id, version, card))
        return card_ids, new_cards

    def _publish(
        self,
        outcomes: dict[str, ValidationOutcome],
        shas: dict[str, str],
        card_ids: list[tuple[str, Card]],
        run_ids: dict[str, str],
        request_id: str,
        *,
        cards_new: int,
    ) -> str:
        """Publish the snapshot, its monthly data and its evidence in one transaction; returns the snapshot label."""
        readiness_months = [r["month"] for r in outcomes["readiness"].accepted if r["unit_id"] != PROBE_UNIT]
        as_of = max(readiness_months)
        quality = self._quality(outcomes, as_of)
        with self.db.tx() as conn:
            count = conn.execute("SELECT count(*) AS n FROM data_snapshot").fetchone()
            version_label = f"synth-v{int(count['n']) + 1 if count else 1}"
            dataset_sha = hashlib.sha256("".join(shas[s] for s in SOURCES).encode()).hexdigest()
            conn.execute(
                """INSERT INTO data_snapshot (snapshot_version, as_of, generator_seed, dataset_sha256, quality)
                   VALUES (%s, %s, %s, %s, %s)""",
                (version_label, month_date(as_of), self.settings.generator_seed, dataset_sha, json.dumps(quality)),
            )
            self._copy_monthly(conn, outcomes, version_label)
            conn.execute(
                """INSERT INTO evidence_item (evidence_id, unit_id, source, reporting_month, version, content_sha256,
                                              body_en, body_ar, emb_en, emb_ar, embed_model)
                   SELECT evidence_id, unit_id, source, reporting_month, version, content_sha256, body_en, body_ar,
                          emb_en, emb_ar, embed_model FROM evidence_item_staging
                   ON CONFLICT (evidence_id) DO NOTHING"""
            )
            with conn.cursor().copy("COPY snapshot_evidence (snapshot_version, evidence_id, unit_id) FROM STDIN") as cp:
                for evidence_id, card in card_ids:
                    cp.write_row((version_label, evidence_id, card.unit_id))
            conn.execute("UPDATE data_snapshot SET is_current = false WHERE is_current")
            conn.execute(
                "UPDATE data_snapshot SET is_current = true, published_at = now() WHERE snapshot_version = %s", (version_label,)
            )
            conn.execute("DELETE FROM evidence_item_staging")
            conn.execute(
                "UPDATE ingestion_run SET status = 'published', snapshot_version = %s, finished_at = now() "
                "WHERE id = ANY(%s::uuid[])",
                (version_label, list(run_ids.values())),
            )
            ops.audit(
                conn,
                actor_ref="system:scheduler",
                action="snapshot.publish",
                object_type="data_snapshot",
                object_id=version_label,
                request_id=request_id,
                manifest_id=self.settings.manifest_id,
                details={"cards_new": cards_new, "cards_total": len(card_ids), "as_of": as_of},
            )
        return version_label

    # ------------------------------------------------------------------ helpers
    def _mark_runs(self, run_ids: dict[str, str], status: str, message: str) -> None:
        with self.db.tx() as conn:
            conn.execute(
                "UPDATE ingestion_run SET status = %s, message = %s, finished_at = now() WHERE id = ANY(%s::uuid[])",
                (status, message, list(run_ids.values())),
            )

    def _stage(self, new_cards: list[tuple[str, int, Card]]) -> None:
        """Embed new or changed cards (both languages) and stage them with the model's name; raises before any publish."""
        with self.db.tx() as conn:
            conn.execute("DELETE FROM evidence_item_staging")
        batch = 256
        for start in range(0, len(new_cards), batch):
            chunk = new_cards[start : start + batch]
            texts = [c.body_en for _, _, c in chunk] + [c.body_ar for _, _, c in chunk]
            vectors = self.embedder.embed(texts, timeout_s=max(30.0, self.settings.embed_timeout_s * 10))
            en, ar = vectors[: len(chunk)], vectors[len(chunk) :]
            with self.db.tx() as conn:
                register_vector(conn)
                with (
                    conn.cursor() as cur,
                    cur.copy(
                        """COPY evidence_item_staging (evidence_id, unit_id, source, reporting_month, version,
                                                   content_sha256, body_en, body_ar, emb_en, emb_ar, embed_model)
                       FROM STDIN WITH (FORMAT BINARY)"""
                    ) as copy,
                ):
                    copy.set_types(["text", "text", "text", "date", "int4", "text", "text", "text", "vector", "vector", "text"])
                    for (evidence_id, version, card), v_en, v_ar in zip(chunk, en, ar, strict=True):
                        copy.write_row(
                            (
                                evidence_id,
                                card.unit_id,
                                card.source,
                                month_date(card.month),
                                version,
                                card.content_sha256,
                                card.body_en,
                                card.body_ar,
                                np.asarray(v_en, dtype=np.float32),
                                np.asarray(v_ar, dtype=np.float32),
                                self.embedder.name,
                            )
                        )

    @staticmethod
    def _copy_monthly(conn: Conn, outcomes: dict[str, ValidationOutcome], version: str) -> None:
        specs = {
            "readiness": ("readiness_monthly", ["ready_assets", "assigned_assets", "readiness_pct"]),
            "budget": ("budget_monthly", ["planned_aed", "actual_aed"]),
            "maintenance": ("maintenance_monthly", ["open_work_orders", "closed_work_orders", "backlog_days"]),
            "personnel": ("personnel_monthly", ["authorised", "assigned", "trained"]),
        }
        for source, (table, cols) in specs.items():
            column_list = ", ".join(["unit_id", "reporting_month", *cols, "source_record_id", "snapshot_version"])
            with conn.cursor().copy(f"COPY {table} ({column_list}) FROM STDIN") as copy:
                for row in outcomes[source].accepted:
                    values = dict(row)
                    if source == "readiness":
                        values["readiness_pct"] = round(100.0 * row["ready_assets"] / row["assigned_assets"], 3)
                    copy.write_row(
                        (row["unit_id"], month_date(row["month"]), *[values[c] for c in cols], row["record_id"], version)
                    )

    def _quality(self, outcomes: dict[str, ValidationOutcome], as_of: str) -> dict[str, Any]:
        as_of_date = month_date(as_of)
        today = datetime.now(UTC).date()
        month_end = date(as_of_date.year + (as_of_date.month == 12), as_of_date.month % 12 + 1, 1)
        freshness = max(0, (today - month_end).days)
        units = {r["unit_id"] for r in outcomes["readiness"].accepted}
        months = sorted({r["month"] for r in outcomes["readiness"].accepted})
        expected = max(1, len([u for u in units if u != PROBE_UNIT]) * len(months))
        sources: dict[str, Any] = {}
        for source, outcome in outcomes.items():
            accepted = [r for r in outcome.accepted if r["unit_id"] != PROBE_UNIT]
            sources[source] = {
                "completeness": round(min(1.0, len(accepted) / expected), 4),
                "freshness_days": freshness,
                "quarantined_rows": len(outcome.quarantined),
                "total_rows": outcome.total,
            }

        def metric(source: str, fn: Any) -> tuple[list[float], list[float]]:
            ref, cur = [], []
            ref_months, cur_months = set(months[:24]), set(months[-12:])
            for r in outcomes[source].accepted:
                if r["unit_id"] == PROBE_UNIT:
                    continue
                value = fn(r)
                if r["month"] in ref_months:
                    ref.append(value)
                if r["month"] in cur_months:
                    cur.append(value)
            return ref, cur

        definitions = {
            "readiness_pct": ("readiness", lambda r: 100.0 * r["ready_assets"] / r["assigned_assets"]),
            "budget_execution_pct": ("budget", lambda r: 100.0 * r["actual_aed"] / max(r["planned_aed"], 1.0)),
            "open_work_orders": ("maintenance", lambda r: float(r["open_work_orders"])),
            "staffing_pct": ("personnel", lambda r: 100.0 * r["assigned"] / r["authorised"]),
        }
        distribution: dict[str, Any] = {}
        for name, (source, fn) in definitions.items():
            ref, cur = metric(source, fn)
            distribution[name] = {
                "reference_window": f"{months[0]}..{months[min(23, len(months) - 1)]}",
                "current_window": f"{months[max(0, len(months) - 12)]}..{months[-1]}",
                "reference_mean": round(float(np.mean(ref)), 2) if ref else 0.0,
                "current_mean": round(float(np.mean(cur)), 2) if cur else 0.0,
                "psi": _psi(ref, cur),
            }
        return {"sources": sources, "distribution": distribution, "as_of": as_of}


# ------------------------------------------------------------------ public planning documents
_FRONT = re.compile(r"^---\n(.*?)\n---\n", re.S)


def _documents_dir(settings: Settings) -> Path:
    if settings.documents_dir:
        return settings.documents_dir
    return Path(str(files("rfa").joinpath("data/documents")))


def chunk_document(doc_id: str, text: str, target: int = 300, maximum: int = 350) -> list[tuple[str, str]]:
    """Heading-aware chunks: one per '##' section, split further when a section exceeds ``maximum`` tokens."""
    sections: list[tuple[str, str]] = []
    heading, buf = "", list[str]()
    for line in text.splitlines():
        if line.startswith("## "):
            if buf:
                sections.append((heading, " ".join(buf).strip()))
            heading, buf = line[3:].strip(), []
        elif line.startswith("# "):
            continue
        elif line.strip():
            buf.append(line.strip())
    if buf:
        sections.append((heading, " ".join(buf).strip()))
    chunks: list[tuple[str, str]] = []
    for head, body in sections:
        if estimate_tokens(body) <= maximum:
            chunks.append((head, body))
            continue
        sentences = re.split(r"(?<=[.!?؟])\s+", body)
        current = ""
        for sentence in sentences:
            candidate = f"{current} {sentence}".strip()
            if current and estimate_tokens(candidate) > target:
                chunks.append((head, current))
                current = sentence
            else:
                current = candidate
        if current:
            chunks.append((head, current))
    return chunks


def index_documents(settings: Settings, db: Database, embedder: Embedder) -> dict[str, Any]:
    """(Re)build the document index when the document set or the embedding model changed; returns a small report."""
    folder = _documents_dir(settings)
    docs = []
    for path in sorted(folder.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        meta_match = _FRONT.match(text)
        if not meta_match:
            raise ValueError(f"{path.name}: missing front matter")
        meta = dict(line.split(": ", 1) for line in meta_match.group(1).splitlines() if ": " in line)
        docs.append((meta, text[meta_match.end() :], hashlib.sha256(text.encode()).hexdigest()))
    index_version = document_index_version([d[2] for d in docs], embedder.name)
    with db.tx() as conn:
        row = conn.execute("SELECT max(index_version) AS v, count(*) AS n FROM document_chunk").fetchone()
        if row and row["v"] == index_version:
            return {"status": "unchanged", "index_version": index_version, "chunks": int(row["n"])}
    rows = []
    for meta, body, sha in docs:
        for ordinal, (heading, chunk) in enumerate(chunk_document(meta["id"], body), start=1):
            rows.append((meta, sha, ordinal, heading, chunk))
    vectors = embedder.embed([f"{h}. {c}" for _, _, _, h, c in rows], timeout_s=60.0)
    with db.tx() as conn:
        register_vector(conn)
        conn.execute("DELETE FROM document_chunk")
        for meta, _, sha in docs:
            conn.execute(
                """INSERT INTO document (doc_id, title, language, sha256, licence) VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (doc_id) DO UPDATE SET title = EXCLUDED.title, sha256 = EXCLUDED.sha256,
                       licence = EXCLUDED.licence, is_active = true""",
                (meta["id"], meta["title"], meta["language"], sha, meta["licence"]),
            )
        for (meta, _, ordinal, heading, chunk), vec in zip(rows, vectors, strict=True):
            conn.execute(
                """INSERT INTO document_chunk (chunk_id, doc_id, ordinal, heading, body, language, index_version,
                                               embedding, embed_model)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    f"{meta['id']}#c{ordinal}@v1",
                    meta["id"],
                    ordinal,
                    heading,
                    chunk,
                    meta["language"],
                    index_version,
                    np.asarray(vec, dtype=np.float32),
                    embedder.name,
                ),
            )
    return {"status": "indexed", "index_version": index_version, "chunks": len(rows), "documents": len(docs)}
