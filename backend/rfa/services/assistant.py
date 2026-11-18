"""Assistant jobs (FR-06): admission, idempotent submission, status, cancel and result assembly.

Admission (H.1) keeps every admitted job inside the 45 s deadline: with O = 7.3 s of fixed steps, a job that takes a
free slot is admitted if G + O <= 45 s, and the k-th waiting job if ceil(k / slots) x G_max + G + O <= 45 s, where
G and G_max are the p95 and the maximum of the last 50 generation times (defaults until 10 samples exist).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg

from rfa.db import Conn
from rfa.errors import ErrorCode, ProblemError, not_found
from rfa.repositories import evidence as evidence_repo
from rfa.repositories import jobs as job_repo
from rfa.repositories import ops
from rfa.security.tokens import request_fingerprint
from rfa.services.context import AppContext, Principal
from rfa.services.readiness import require_role, require_unit

ADMISSION_LOCK = 4_242_001

LABELS = {
    ("en", False): "AI-generated draft - review required",
    ("ar", False): "مسودة مولدة بالذكاء الاصطناعي - تتطلب المراجعة",
    ("en", True): "Template answer from the mock model (no AI) - review required",
    ("ar", True): "إجابة قالبية من النموذج التجريبي (بدون ذكاء اصطناعي) - تتطلب المراجعة",
}


@dataclass(frozen=True)
class Admission:
    """The outcome of the admission rule for one submission."""

    admitted: bool
    code: ErrorCode | None = None
    queue_position: int | None = None
    retry_after_s: int | None = None


def decide_admission(
    *,
    breaker_open: bool,
    running: int,
    queued: int,
    mine: int,
    g_s: float,
    g_max_s: float,
    max_active: int,
    max_waiting: int,
    deadline_s: float,
    overhead_s: float,
    breaker_retry_s: int = 60,
) -> Admission:
    """Pure admission rule (unit-tested); the caller holds the admission advisory lock."""
    if breaker_open:
        return Admission(False, "assistant_unavailable", retry_after_s=breaker_retry_s)
    if mine >= 1:
        return Admission(False, "user_job_limit")
    if g_s + overhead_s > deadline_s:
        return Admission(False, "assistant_unavailable", retry_after_s=breaker_retry_s)
    free = max(0, max_active - running)
    position = running + queued + 1
    if queued < free:
        return Admission(True, queue_position=min(position, max_active + max_waiting))
    k = queued - free + 1
    if k > max_waiting or math.ceil(k / max_active) * g_max_s + g_s + overhead_s > deadline_s:
        return Admission(False, "assistant_busy", retry_after_s=max(1, math.ceil(g_max_s)))
    return Admission(True, queue_position=min(position, max_active + max_waiting))


def submit(
    ctx: AppContext, principal: Principal, payload: dict[str, Any], *, idempotency_key: str | None, request_id: str
) -> tuple[dict[str, Any], bool]:
    """I5: admit and queue a question; returns (JobAccepted body, replayed).

    A repeated Idempotency-Key with the same body replays the original response; with a different body it is refused.
    Admission runs under an advisory lock so that two submissions cannot both take the last slot.
    """
    require_role(principal, "analyst")
    require_unit(principal, payload["unit_id"])
    s = ctx.settings
    if not s.assistant_enabled:
        raise ProblemError(503, "assistant_disabled", "the assistant is switched off; forecasts and template briefs still work")
    fingerprint = request_fingerprint(json.dumps(payload, sort_keys=True).encode())
    with ctx.db.tx(principal.units) as conn:
        if idempotency_key and (replay := _replay(conn, principal, idempotency_key, fingerprint)) is not None:
            return replay, True
        decision = _admit(ctx, conn, principal)
        row = _insert_job(ctx, conn, principal, payload, decision)
        body = {
            "job_id": str(row["id"]),
            "status": "queued",
            "queue_position": row["queue_position"],
            "deadline_at": row["deadline_at"].isoformat(),
            "replayed": False,
        }
        if idempotency_key:
            ops.put_idempotency(conn, principal.user_id, idempotency_key, fingerprint, 202, body)
        ops.audit(
            conn,
            actor_ref=principal.actor_ref,
            action="assistant.submit",
            object_type="assistant_job",
            object_id=str(row["id"]),
            unit_id=payload["unit_id"],
            request_id=request_id,
            manifest_id=s.manifest_id,
            details={"language": payload["language"], "queue_position": row["queue_position"]},
        )
    return body, False


def _replay(conn: Conn, principal: Principal, key: str, fingerprint: str) -> dict[str, Any] | None:
    """The stored response for a reused Idempotency-Key with the same body; refuses a reuse with another body."""
    previous = ops.get_idempotency(conn, principal.user_id, key)
    if previous is None:
        return None
    if previous["request_sha256"] != fingerprint:
        raise ProblemError(422, "idempotency_key_reused", "this Idempotency-Key was used for another request")
    return {**previous["response"], "replayed": True}


def _admit(ctx: AppContext, conn: Conn, principal: Principal) -> Admission:
    """Apply the admission rule under the admission lock; raises 429 or 503 with a retry time when refused."""
    s = ctx.settings
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (ADMISSION_LOCK,))
    state = job_repo.queue_state(conn, principal.user_id)
    enough = (state["samples"] or 0) >= s.job_min_samples
    g_s = state["g_p95_ms"] / 1000 if enough and state["g_p95_ms"] else s.job_g_default_s
    g_max_s = state["g_max_ms"] / 1000 if enough and state["g_max_ms"] else s.job_g_max_default_s
    decision = decide_admission(
        breaker_open=ops.breaker_open(conn),
        running=state["running"],
        queued=state["queued"],
        mine=state["mine"],
        g_s=g_s,
        g_max_s=g_max_s,
        max_active=s.job_max_active,
        max_waiting=s.job_max_waiting,
        deadline_s=s.job_deadline_s,
        overhead_s=s.job_fixed_overhead_s,
        breaker_retry_s=s.breaker_open_s,
    )
    if not decision.admitted:
        code: ErrorCode = decision.code or "assistant_busy"
        status = 429 if code == "user_job_limit" else 503
        detail = {
            "user_job_limit": "you already have a question in progress",
            "assistant_busy": "the assistant is busy; retry shortly",
            "assistant_unavailable": "the assistant is unavailable; dashboards and forecasts still work",
        }[code]
        raise ProblemError(status, code, detail, retry_after_s=decision.retry_after_s)
    return decision


def _insert_job(
    ctx: AppContext, conn: Conn, principal: Principal, payload: dict[str, Any], decision: Admission
) -> dict[str, Any]:
    """Queue the admitted job with its deadline; a concurrent submission by the same user is refused."""
    s = ctx.settings
    try:
        return job_repo.insert_job(
            conn,
            user_id=principal.user_id,
            unit_id=payload["unit_id"],
            kind=payload.get("kind", "answer"),
            language=payload["language"],
            question=payload["question"],
            horizon_months=payload.get("horizon_months", 6),
            deadline_at=datetime.now(UTC) + timedelta(seconds=s.job_deadline_s),
            queue_position=decision.queue_position or 1,
            manifest_id=s.manifest_id,
        )
    except psycopg.errors.UniqueViolation as exc:  # a concurrent submit of the same user won the race
        raise ProblemError(429, "user_job_limit", "you already have a question in progress") from exc


def _ym(d: Any) -> str | None:
    return f"{d.year:04d}-{d.month:02d}" if d else None


def get_job(ctx: AppContext, principal: Principal, job_id: str) -> dict[str, Any]:
    """I6: the caller's own job, with the checked answer mapped back to full evidence ids."""
    with ctx.db.tx(principal.units) as conn:
        job = job_repo.get_job(conn, job_id)
        if job is None or str(job["user_id"]) != principal.user_id:
            raise not_found("job_not_found", "job")
        result = job_repo.get_result(conn, job_id) if job["status"] == "succeeded" else None
        cards: dict[str, dict[str, Any]] = {}
        chunks: dict[str, dict[str, Any]] = {}
        if result:
            ids = list(result["evidence_ids"])
            cards = {r["evidence_id"]: r for r in evidence_repo.get_cards(conn, [i for i in ids if i.startswith("EV-")])}
            chunks = {r["chunk_id"]: r for r in evidence_repo.get_chunks(conn, [i for i in ids if i.startswith("DOC-")])}
    out: dict[str, Any] = {
        "job_id": str(job["id"]),
        "unit_id": job["unit_id"],
        "language": job["language"],
        "status": job["status"],
        "question": job["question"],
        "created_at": job["created_at"],
        "error_code": job["error_code"],
        "snapshot_version": job["snapshot_version"],
        "index_version": job["index_version"],
        "release_manifest_id": job["manifest_id"],
    }
    if result:
        out.update(_result_view(job["language"], result, cards, chunks))
    return out


def _result_view(
    lang: str, result: dict[str, Any], cards: dict[str, dict[str, Any]], chunks: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """The labelled answer, its claims with full evidence ids, the shown evidence and the check results."""
    alias_map: dict[str, str] = result["alias_map"]
    output = result["output"]
    forecast = result["forecast"] or {}
    claims = [
        {
            "text": c["text"],
            "refs": c["refs"],
            "evidence_ids": [alias_map[a] for a in c["refs"] if a in alias_map],
            "forecast_values": c.get("forecast_values", []),
        }
        for c in output.get("claims", [])
    ]
    evidence = [
        item
        for alias, evidence_id in alias_map.items()
        if (item := _evidence_item(lang, alias, evidence_id, forecast, cards, chunks)) is not None
    ]
    checks = result["checks"]
    return {
        "result": {
            "schema_version": output["schema_version"],
            "language": output["language"],
            "label": LABELS[(lang, result["model"].startswith("mock"))],
            "status": output["status"],
            "summary": output["summary"],
            "claims": claims,
        },
        "forecast": {
            k: forecast[k]
            for k in ("horizon", "p10", "p50", "p90", "threshold", "flags", "fallback", "policy", "forecast_card_id")
            if k in forecast
        }
        or None,
        "evidence": evidence,
        "checks": {
            "passed": checks.get("passed", 0),
            "failed_check": checks.get("failed_check"),
            "retrieval_degraded": result["retrieval_degraded"],
        },
        "model": result["model"],
        "timing_ms": result["timing"],
    }


def _evidence_item(
    lang: str,
    alias: str,
    evidence_id: str,
    forecast: dict[str, Any],
    cards: dict[str, dict[str, Any]],
    chunks: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """One piece of shown evidence in the answer's language: the forecast card, a data card or a document chunk."""
    if alias == "FC":
        body = forecast.get("card_en" if lang == "en" else "card_ar", "")
        return {
            "evidence_id": evidence_id,
            "alias": "FC",
            "source": "forecast",
            "reporting_month": forecast.get("as_of"),
            "body": body,
        }
    if evidence_id in cards:
        card = cards[evidence_id]
        return {
            "evidence_id": evidence_id,
            "alias": alias,
            "source": card["source"],
            "reporting_month": _ym(card["reporting_month"]),
            "body": card["body_ar"] if lang == "ar" else card["body_en"],
        }
    if evidence_id in chunks:
        chunk = chunks[evidence_id]
        return {
            "evidence_id": evidence_id,
            "alias": alias,
            "source": "document",
            "reporting_month": None,
            "body": f"{chunk['heading']}: {chunk['body']}",
        }
    return None


def list_jobs(ctx: AppContext, principal: Principal) -> list[dict[str, Any]]:
    """The caller's recent jobs, newest first."""
    with ctx.db.tx(principal.units) as conn:
        rows = job_repo.list_jobs_for_user(conn, principal.user_id)
    return [
        {
            "job_id": str(r["id"]),
            "unit_id": r["unit_id"],
            "language": r["language"],
            "status": r["status"],
            "question": r["question"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]


def cancel(ctx: AppContext, principal: Principal, job_id: str, request_id: str) -> dict[str, Any]:
    """I21: only a queued job can be cancelled; cancelling twice returns the same result."""
    with ctx.db.tx(principal.units) as conn:
        status = job_repo.cancel_job(conn, job_id, principal.user_id)
        if status is None:
            raise not_found("job_not_found", "job")
        if status == "running":
            raise ProblemError(409, "job_running", "the job is already running and will finish within its deadline")
        if status in ("succeeded", "failed"):
            raise ProblemError(409, "job_finished", "the job has already finished")
        ops.audit(
            conn,
            actor_ref=principal.actor_ref,
            action="assistant.cancel",
            object_type="assistant_job",
            object_id=job_id,
            request_id=request_id,
        )
    return {"job_id": job_id, "status": "cancelled"}
