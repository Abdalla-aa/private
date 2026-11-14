"""Prometheus metrics shared by the API, worker and scheduler (H.4)."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "API request latency by route",
    ["method", "route", "status"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 10),
)
FORECAST_LATENCY = Histogram(
    "rfa_forecast_duration_seconds",
    "Forecast read latency (I3) by cache outcome",
    ["cache"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5),
)
LOGINS = Counter("rfa_login_total", "Sign-in attempts by outcome", ["outcome"])
JOBS_SUBMITTED = Counter("rfa_jobs_submitted_total", "Assistant submissions by admission outcome", ["outcome"])
JOBS_FINISHED = Counter("rfa_jobs_finished_total", "Finished assistant jobs by status and error", ["status", "error"])
JOB_END_TO_END = Histogram(
    "rfa_job_end_to_end_seconds",
    "Submit to finished, including queue wait",
    buckets=(1, 2, 5, 10, 15, 20, 30, 45, 60),
)
GENERATION = Histogram(
    "rfa_llm_generation_seconds",
    "LLM generation time per job",
    ["model"],
    buckets=(0.5, 1, 2, 5, 10, 15, 20, 30, 40),
)
VALIDATOR = Counter("rfa_validator_outcome_total", "Output check outcomes", ["outcome", "code"])
RETRIEVAL_DEGRADED = Counter("rfa_retrieval_degraded_total", "Jobs answered with keyword-only retrieval")
HASH_ACTIVE = Gauge("rfa_password_hashes_active", "Argon2 hashes running now")
INGEST_RUNS = Counter("rfa_ingestion_runs_total", "Ingestion runs by status", ["status"])
PROBE = Counter("rfa_probe_total", "Availability probe results", ["outcome"])
PROBE_SUCCESS = Gauge("rfa_probe_success", "1 if the last availability probe succeeded, else 0")
PROBE_LAST_RUN = Gauge("rfa_probe_last_run_timestamp", "Unix time of the last availability probe")
SNAPSHOT_AGE = Gauge("rfa_snapshot_age_seconds", "Seconds since the current snapshot was published")
