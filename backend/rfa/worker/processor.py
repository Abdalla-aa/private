"""One assistant job from claim to stored result (FR-06, C.4 sequence, H.1 deadline budget).

Steps: claim (SKIP LOCKED, via the definer function) -> re-check the user's unit assignment -> forecast (2.5 s,
fallback) -> embed + hybrid retrieval -> prompt within the token budget -> generate with a deadline-derived timeout
-> the 8 checks -> store result, generation time and audit. Every failure ends in a truthful job state.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

from rfa.ai.embed import Embedder
from rfa.ai.llm import ChatModel, LLMTimeout, LLMUnavailable
from rfa.ai.prompt import EvidenceItem, InputTooLong, build_prompt
from rfa.ai.retrieval import retrieve
from rfa.ai.validator import ShownEvidence, validate
from rfa.config import Settings
from rfa.db import Database
from rfa.errors import ProblemError
from rfa.metrics import GENERATION, JOB_END_TO_END, JOBS_FINISHED, RETRIEVAL_DEGRADED, VALIDATOR
from rfa.repositories import data as data_repo
from rfa.repositories import evidence as evidence_repo
from rfa.repositories import jobs as job_repo
from rfa.repositories import ops
from rfa.repositories import users as user_repo
from rfa.services.forecasting import ForecastingService

log = logging.getLogger(__name__)

INSUFFICIENT = {
    "en": "There is not enough verified evidence to answer this. A number in the draft did not match the evidence, "
    "so the draft was withheld.",
    "ar": "لا توجد أدلة موثقة كافية للإجابة. لم يطابق رقم في المسودة الأدلة، لذلك حُجبت المسودة.",
}


class JobFailed(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


class JobProcessor:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        forecasting: ForecastingService,
        embedder: Embedder,
        llm: ChatModel,
        worker_id: str,
    ) -> None:
        self.settings = settings
        self.db = db
        self.forecasting = forecasting
        self.embedder = embedder
        self.llm = llm
        self.worker_id = worker_id

    def run_once(self) -> bool:
        """Claim and process one queued job. Returns False when the queue was empty."""
        with self.db.tx() as conn:
            claimed = job_repo.claim(conn, self.worker_id)
        if claimed is None:
            return False
        self.process(claimed)
        return True

    def process(self, claimed: dict[str, Any]) -> str:
        job_id, user_id, unit_id = str(claimed["job_id"]), str(claimed["user_id"]), claimed["unit_id"]
        deadline: datetime = claimed["deadline_at"]
        timing: dict[str, int] = {}
        t_start = time.perf_counter()

        def left() -> float:
            return (deadline - datetime.now(UTC)).total_seconds()

        snapshot_version = index_version = None
        try:
            with self.db.tx([unit_id]) as conn:
                job = job_repo.get_job(conn, job_id)
                user = user_repo.get_by_id(conn, user_id)
                assigned = unit_id in user_repo.units_for(conn, user_id)
            if job is None or user is None or not user["is_active"] or not assigned:
                raise JobFailed("forbidden", "unit assignment revoked after submission")
            started = job["started_at"] or datetime.now(UTC)
            timing["queue"] = max(0, round((started - job["created_at"]).total_seconds() * 1000))
            language, question, horizon = job["language"], job["question"], job["horizon_months"]

            t = time.perf_counter()
            try:
                forecast = self.forecasting.get(
                    self.db, [unit_id], unit_id, timeout_s=min(self.settings.forecast_timeout_s, max(0.5, left() - 20))
                )
            except ProblemError as exc:
                raise JobFailed("invalid_output", f"forecast unavailable: {exc.detail}") from exc
            timing["forecast"] = round((time.perf_counter() - t) * 1000)

            t = time.perf_counter()
            with self.db.tx([unit_id]) as conn:
                snapshot = data_repo.current_snapshot(conn)
                assert snapshot is not None
                snapshot_version = snapshot["snapshot_version"]
                index_version = evidence_repo.index_version(conn)
                found = retrieve(
                    conn,
                    self.embedder,
                    unit_id=unit_id,
                    snapshot=snapshot_version,
                    language=language,
                    question=question,
                    seconds_left=left(),
                )
            timing["retrieval"] = round((time.perf_counter() - t) * 1000)
            if found.degraded:
                RETRIEVAL_DEGRADED.inc()

            fc_item = EvidenceItem(forecast.card_id, unit_id, "forecast", "forecast", forecast.card(language), forecast.as_of)
            try:
                bundle = build_prompt(language, question, fc_item, found.items, forecast.values())
            except InputTooLong as exc:
                raise JobFailed("invalid_output", str(exc)) from exc
            if hasattr(self.llm, "horizon"):
                self.llm.horizon = horizon  # the mock answers for the job's horizon

            budget = min(40.0, left() - 1.5)
            if budget < 1.0:
                raise JobFailed("deadline_exceeded", "no time left for generation")
            with self.db.tx([unit_id]) as conn:
                job_repo.heartbeat(conn, job_id)
            t = time.perf_counter()
            try:
                generation = self.llm.generate(bundle, timeout_s=budget)
            except LLMTimeout as exc:
                raise JobFailed("deadline_exceeded", str(exc)) from exc
            except LLMUnavailable as exc:
                with self.db.tx() as conn:
                    opened = ops.breaker_record(
                        conn,
                        success=False,
                        failures_to_open=self.settings.breaker_failures,
                        open_s=self.settings.breaker_open_s,
                    )
                if opened:
                    log.error("llm circuit breaker opened", extra={"job_id": job_id})
                raise JobFailed("llm_unavailable", str(exc)) from exc
            timing["generation"] = round((time.perf_counter() - t) * 1000)
            GENERATION.labels(generation.model).observe(timing["generation"] / 1000)
            with self.db.tx() as conn:
                ops.breaker_record(
                    conn, success=True, failures_to_open=self.settings.breaker_failures, open_s=self.settings.breaker_open_s
                )
                job_repo.insert_generation_sample(conn, generation.duration_ms)

            t = time.perf_counter()
            shown = [
                ShownEvidence(alias, item.evidence_id, item.unit_id if item.kind != "document" else None, item.body)
                for alias, item in bundle.aliases.items()
            ]
            verdict = validate(
                generation.raw, language=language, unit_id=unit_id, evidence=shown, forecast=bundle.forecast_values
            )
            timing["validation"] = round((time.perf_counter() - t) * 1000)
            VALIDATOR.labels(verdict.outcome, verdict.code).inc()
            alias_map = {alias: item.evidence_id for alias, item in bundle.aliases.items()}
            forecast_summary = {
                "horizon": horizon,
                "p10": round(forecast.quantiles["p10"][horizon - 1], 2),
                "p50": round(forecast.quantiles["p50"][horizon - 1], 2),
                "p90": round(forecast.quantiles["p90"][horizon - 1], 2),
                "threshold": forecast.threshold,
                "flags": forecast.flags(horizon, self.settings.large_movement_points),
                "fallback": forecast.fallback,
                "policy": forecast.policy,
                "forecast_card_id": forecast.card_id,
                "as_of": forecast.as_of,
                "card_en": forecast.card("en"),
                "card_ar": forecast.card("ar"),
            }
            if verdict.outcome == "rejected":
                with self.db.tx([unit_id]) as conn:
                    job_repo.insert_raw(
                        conn, job_id=job_id, unit_id=unit_id, raw_text=generation.raw, failure_code=verdict.code
                    )
                    if verdict.code == "unauthorised_citation":
                        ops.audit(
                            conn,
                            actor_ref="system:worker",
                            action="security.unauthorised_citation",
                            object_type="assistant_job",
                            object_id=job_id,
                            unit_id=unit_id,
                            request_id=job_id[:16],
                            manifest_id=self.settings.manifest_id,
                        )
                raise JobFailed("invalid_output", verdict.code)
            if verdict.outcome == "insufficient_evidence":
                output: dict[str, Any] = {
                    "schema_version": "rfa.answer.v3",
                    "language": language,
                    "status": "insufficient_evidence",
                    "summary": INSUFFICIENT[language],
                    "claims": [],
                }
                with self.db.tx([unit_id]) as conn:
                    job_repo.insert_raw(
                        conn, job_id=job_id, unit_id=unit_id, raw_text=generation.raw, failure_code=verdict.code
                    )
            else:
                assert verdict.output is not None
                output = verdict.output.model_dump()
            checks = {
                "passed": verdict.passed,
                "failed_check": None if verdict.ok else verdict.code,
                "prompt": bundle.report,
                "prompt_tokens_reported": generation.prompt_tokens,
                "output_tokens_reported": generation.output_tokens,
                "retrieval_legs": found.legs,
            }
            timing.update({f"retrieval_{k}": v for k, v in found.timings_ms.items()})
            timing["total"] = round((time.perf_counter() - t_start) * 1000) + timing.get("queue", 0)
            with self.db.tx([unit_id]) as conn:
                job_repo.insert_result(
                    conn,
                    job_id=job_id,
                    unit_id=unit_id,
                    output=output,
                    alias_map=alias_map,
                    evidence_ids=list(alias_map.values()),
                    checks=checks,
                    timing=timing,
                    forecast=forecast_summary,
                    model=generation.model,
                    retrieval_degraded=found.degraded,
                )
                closed = job_repo.finish_job(
                    conn,
                    job_id,
                    status="succeeded",
                    error_code=None,
                    generation_ms=generation.duration_ms,
                    snapshot_version=snapshot_version,
                    index_version=index_version,
                )
                if not closed:  # reaped while we were working: drop our result, the job already failed
                    raise RuntimeError("job no longer running")
                ops.audit(
                    conn,
                    actor_ref="system:worker",
                    action="assistant.complete",
                    object_type="assistant_job",
                    object_id=job_id,
                    unit_id=unit_id,
                    request_id=job_id[:16],
                    manifest_id=self.settings.manifest_id,
                    details={
                        "status": output["status"],
                        "checks_passed": verdict.passed,
                        "model": generation.model,
                        "degraded": found.degraded,
                    },
                )
            JOBS_FINISHED.labels("succeeded", "").inc()
            JOB_END_TO_END.observe(timing["total"] / 1000)
            return "succeeded"
        except JobFailed as failure:
            self._fail(job_id, unit_id, failure.code, snapshot_version, index_version)
            log.info("job failed", extra={"job_id": job_id, "code": failure.code})
            return failure.code
        except Exception:
            log.exception("job crashed", extra={"job_id": job_id})
            self._fail(job_id, unit_id, "worker_interrupted", snapshot_version, index_version)
            return "worker_interrupted"

    def _fail(self, job_id: str, unit_id: str, code: str, snapshot: str | None, index: str | None) -> None:
        try:
            with self.db.tx([unit_id]) as conn:
                job_repo.finish_job(
                    conn,
                    job_id,
                    status="failed",
                    error_code=code,
                    generation_ms=None,
                    snapshot_version=snapshot,
                    index_version=index,
                )
                if code == "forbidden":
                    ops.audit(
                        conn,
                        actor_ref="system:worker",
                        action="security.access_denied",
                        object_type="assistant_job",
                        object_id=job_id,
                        unit_id=unit_id,
                        request_id=job_id[:16],
                        manifest_id=self.settings.manifest_id,
                    )
        except Exception:
            log.exception("could not mark job failed", extra={"job_id": job_id})
        JOBS_FINISHED.labels("failed", code).inc()
