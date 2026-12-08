"""One assistant job from claim to stored result (FR-06, C.4 sequence, H.1 deadline budget).

Steps: claim (SKIP LOCKED, via the definer function) -> re-check the user's unit assignment -> forecast (2.5 s,
fallback) -> embed + hybrid retrieval -> prompt within the token budget -> generate with a deadline-derived timeout
-> the 8 checks -> store result, generation time and audit. Every failure ends in a truthful job state.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from rfa.ai.embed import Embedder
from rfa.ai.llm import ChatModel, Generation, LLMTimeout, LLMUnavailable
from rfa.ai.prompt import EvidenceItem, InputTooLong, PromptBundle, build_prompt
from rfa.ai.retrieval import Retrieval, retrieve
from rfa.ai.validator import ShownEvidence, ValidationResult, validate
from rfa.config import Settings
from rfa.db import Database
from rfa.errors import ProblemError
from rfa.metrics import GENERATION, JOB_END_TO_END, JOBS_FINISHED, RETRIEVAL_DEGRADED, VALIDATOR
from rfa.repositories import data as data_repo
from rfa.repositories import evidence as evidence_repo
from rfa.repositories import jobs as job_repo
from rfa.repositories import ops
from rfa.repositories import users as user_repo
from rfa.services.forecasting import ForecastingService, ForecastResult

log = logging.getLogger(__name__)

INSUFFICIENT = {
    "en": "There is not enough verified evidence to answer this. A number in the draft did not match the evidence, "
    "so the draft was withheld.",
    "ar": "لا توجد أدلة موثقة كافية للإجابة. لم يطابق رقم في المسودة الأدلة، لذلك حُجبت المسودة.",
}


class JobFailed(Exception):
    """A job ended for a known reason; ``code`` becomes the job's public error code."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code


@dataclass
class _Run:
    """Per-job state shared by the processing steps."""

    job_id: str
    user_id: str
    unit_id: str
    deadline: datetime
    started: float = field(default_factory=time.perf_counter)
    timing: dict[str, int] = field(default_factory=dict)
    snapshot_version: str | None = None
    index_version: str | None = None

    def left(self) -> float:
        """Seconds until the job's deadline."""
        return (self.deadline - datetime.now(UTC)).total_seconds()

    def stamp(self, name: str, since: float) -> None:
        """Record how long a step took, in milliseconds."""
        self.timing[name] = round((time.perf_counter() - since) * 1000)


class JobProcessor:
    """Runs claimed assistant jobs through forecast, retrieval, generation and the output checks."""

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
        """Process one claimed job to a stored result or a truthful failure; returns the final status code."""
        run = _Run(str(claimed["job_id"]), str(claimed["user_id"]), claimed["unit_id"], claimed["deadline_at"])
        try:
            job = self._load_job(run)
            language, question, horizon = job["language"], job["question"], job["horizon_months"]
            forecast = self._forecast(run)
            found = self._retrieve(run, language, question)
            bundle = self._prompt(forecast, found, language, question, horizon)
            generation = self._generate(run, bundle)
            verdict = self._check(run, bundle, generation, language)
            if verdict.outcome == "rejected":
                self._reject(run, generation, verdict)
            output = self._output(run, generation, verdict, language)
            self._store(run, bundle, found, forecast, generation, verdict, output, horizon)
            JOBS_FINISHED.labels("succeeded", "").inc()
            JOB_END_TO_END.observe(run.timing["total"] / 1000)
            return "succeeded"
        except JobFailed as failure:
            self._fail(run.job_id, run.unit_id, failure.code, run.snapshot_version, run.index_version)
            log.info("job failed", extra={"job_id": run.job_id, "code": failure.code})
            return failure.code
        except Exception:
            log.exception("job crashed", extra={"job_id": run.job_id})
            self._fail(run.job_id, run.unit_id, "worker_interrupted", run.snapshot_version, run.index_version)
            return "worker_interrupted"

    # --- steps -----------------------------------------------------------------------------------

    def _load_job(self, run: _Run) -> dict[str, Any]:
        """Re-check that the user may still see the unit, and record the time the job spent queued."""
        with self.db.tx([run.unit_id]) as conn:
            job = job_repo.get_job(conn, run.job_id)
            user = user_repo.get_by_id(conn, run.user_id)
            assigned = run.unit_id in user_repo.units_for(conn, run.user_id)
        if job is None or user is None or not user["is_active"] or not assigned:
            raise JobFailed("forbidden", "unit assignment revoked after submission")
        started = job["started_at"] or datetime.now(UTC)
        run.timing["queue"] = max(0, round((started - job["created_at"]).total_seconds() * 1000))
        return job

    def _forecast(self, run: _Run) -> ForecastResult:
        """The unit's forecast, within the forecast budget and leaving 20 s for the rest of the job."""
        t = time.perf_counter()
        try:
            timeout = min(self.settings.forecast_timeout_s, max(0.5, run.left() - 20))
            forecast = self.forecasting.get(self.db, [run.unit_id], run.unit_id, timeout_s=timeout)
        except ProblemError as exc:
            raise JobFailed("invalid_output", f"forecast unavailable: {exc.detail}") from exc
        run.stamp("forecast", t)
        return forecast

    def _retrieve(self, run: _Run, language: str, question: str) -> Retrieval:
        """Hybrid retrieval of the job's evidence, recording the snapshot and index versions it used."""
        t = time.perf_counter()
        with self.db.tx([run.unit_id]) as conn:
            snapshot = data_repo.current_snapshot(conn)
            assert snapshot is not None
            run.snapshot_version = snapshot["snapshot_version"]
            run.index_version = evidence_repo.index_version(conn)
            found = retrieve(
                conn,
                self.embedder,
                unit_id=run.unit_id,
                snapshot=run.snapshot_version,
                language=language,
                question=question,
                seconds_left=run.left(),
            )
        run.stamp("retrieval", t)
        if found.degraded:
            RETRIEVAL_DEGRADED.inc()
        return found

    def _prompt(self, forecast: ForecastResult, found: Retrieval, language: str, question: str, horizon: int) -> PromptBundle:
        """Build the prompt within its token budget; an over-budget prompt fails the job instead of being cut."""
        fc_item = EvidenceItem(
            forecast.card_id, forecast.unit_id, "forecast", "forecast", forecast.card(language), forecast.as_of
        )
        try:
            bundle = build_prompt(
                language, question, fc_item, found.items, forecast.values(), version=self.settings.prompt_version
            )
        except InputTooLong as exc:
            raise JobFailed("invalid_output", str(exc)) from exc
        if hasattr(self.llm, "horizon"):
            self.llm.horizon = horizon  # the mock answers for the job's horizon
        return bundle

    def _generate(self, run: _Run, bundle: PromptBundle) -> Generation:
        """Call the model with the time left before the deadline, and keep the circuit breaker up to date."""
        budget = min(40.0, run.left() - 1.5)
        if budget < 1.0:
            raise JobFailed("deadline_exceeded", "no time left for generation")
        with self.db.tx([run.unit_id]) as conn:
            job_repo.heartbeat(conn, run.job_id)
        t = time.perf_counter()
        try:
            generation = self.llm.generate(bundle, timeout_s=budget)
        except LLMTimeout as exc:
            raise JobFailed("deadline_exceeded", str(exc)) from exc
        except LLMUnavailable as exc:
            if self._record_model_call(success=False):
                log.error("llm circuit breaker opened", extra={"job_id": run.job_id})
            raise JobFailed("llm_unavailable", str(exc)) from exc
        run.stamp("generation", t)
        GENERATION.labels(generation.model).observe(run.timing["generation"] / 1000)
        self._record_model_call(success=True, generation_ms=generation.duration_ms)
        return generation

    def _record_model_call(self, *, success: bool, generation_ms: int | None = None) -> bool:
        """Update the breaker (and, on success, the generation-time sample); True when the breaker just opened."""
        with self.db.tx() as conn:
            opened = ops.breaker_record(
                conn,
                success=success,
                failures_to_open=self.settings.breaker_failures,
                open_s=self.settings.breaker_open_s,
            )
            if success and generation_ms is not None:
                job_repo.insert_generation_sample(conn, generation_ms)
        return bool(opened)

    def _check(self, run: _Run, bundle: PromptBundle, generation: Generation, language: str) -> ValidationResult:
        """Run the eight output checks against exactly the evidence this prompt showed."""
        t = time.perf_counter()
        shown = [
            ShownEvidence(alias, item.evidence_id, item.unit_id if item.kind != "document" else None, item.body)
            for alias, item in bundle.aliases.items()
        ]
        verdict = validate(
            generation.raw, language=language, unit_id=run.unit_id, evidence=shown, forecast=bundle.forecast_values
        )
        run.stamp("validation", t)
        VALIDATOR.labels(verdict.outcome, verdict.code).inc()
        return verdict

    def _reject(self, run: _Run, generation: Generation, verdict: ValidationResult) -> None:
        """Keep the raw output of a rejected answer for diagnosis, audit an unauthorised citation, and fail."""
        with self.db.tx([run.unit_id]) as conn:
            job_repo.insert_raw(
                conn, job_id=run.job_id, unit_id=run.unit_id, raw_text=generation.raw, failure_code=verdict.code
            )
            if verdict.code == "unauthorised_citation":
                self._audit(conn, run, "security.unauthorised_citation")
        raise JobFailed("invalid_output", verdict.code)

    def _output(self, run: _Run, generation: Generation, verdict: ValidationResult, language: str) -> dict[str, Any]:
        """The answer to store: the checked output, or the fixed insufficient-evidence answer."""
        if verdict.outcome == "insufficient_evidence":
            with self.db.tx([run.unit_id]) as conn:
                job_repo.insert_raw(
                    conn, job_id=run.job_id, unit_id=run.unit_id, raw_text=generation.raw, failure_code=verdict.code
                )
            return {
                "schema_version": "rfa.answer.v3",
                "language": language,
                "status": "insufficient_evidence",
                "summary": INSUFFICIENT[language],
                "claims": [],
            }
        assert verdict.output is not None
        return verdict.output.model_dump()

    def _store(
        self,
        run: _Run,
        bundle: PromptBundle,
        found: Retrieval,
        forecast: ForecastResult,
        generation: Generation,
        verdict: ValidationResult,
        output: dict[str, Any],
        horizon: int,
    ) -> None:
        """Store the result and close the job in one transaction; a reaped job keeps its failure."""
        alias_map = {alias: item.evidence_id for alias, item in bundle.aliases.items()}
        checks = {
            "passed": verdict.passed,
            "failed_check": None if verdict.ok else verdict.code,
            "prompt": bundle.report,
            "prompt_tokens_reported": generation.prompt_tokens,
            "output_tokens_reported": generation.output_tokens,
            "retrieval_legs": found.legs,
        }
        run.timing.update({f"retrieval_{k}": v for k, v in found.timings_ms.items()})
        run.timing["total"] = round((time.perf_counter() - run.started) * 1000) + run.timing.get("queue", 0)
        with self.db.tx([run.unit_id]) as conn:
            job_repo.insert_result(
                conn,
                job_id=run.job_id,
                unit_id=run.unit_id,
                output=output,
                alias_map=alias_map,
                evidence_ids=list(alias_map.values()),
                checks=checks,
                timing=run.timing,
                forecast=self._forecast_summary(forecast, horizon),
                model=generation.model,
                retrieval_degraded=found.degraded,
            )
            closed = job_repo.finish_job(
                conn,
                run.job_id,
                status="succeeded",
                error_code=None,
                generation_ms=generation.duration_ms,
                snapshot_version=run.snapshot_version,
                index_version=run.index_version,
            )
            if not closed:  # reaped while we were working: drop our result, the job already failed
                raise RuntimeError("job no longer running")
            details = {
                "status": output["status"],
                "checks_passed": verdict.passed,
                "model": generation.model,
                "degraded": found.degraded,
            }
            self._audit(conn, run, "assistant.complete", details)

    def _forecast_summary(self, forecast: ForecastResult, horizon: int) -> dict[str, Any]:
        """The forecast facts stored with the result, at the job's horizon."""
        return {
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

    def _audit(self, conn: Any, run: _Run, action: str, details: dict[str, Any] | None = None) -> None:
        """Write a worker audit entry for this job."""
        ops.audit(
            conn,
            actor_ref="system:worker",
            action=action,
            object_type="assistant_job",
            object_id=run.job_id,
            unit_id=run.unit_id,
            request_id=run.job_id[:16],
            manifest_id=self.settings.manifest_id,
            **({"details": details} if details is not None else {}),
        )

    def _fail(self, job_id: str, unit_id: str, code: str, snapshot: str | None, index: str | None) -> None:
        """Mark the job failed with ``code``; never raises, so a crashed step still leaves a truthful state."""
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
