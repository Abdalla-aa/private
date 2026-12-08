# Implemented architecture

This describes the system as built in this repository. It follows the *Technical Architecture* deliverable (v1.2)
closely; the differences are listed at the end with their reasons.

![Containers and networks of the implemented system](images/implemented-architecture.png)

*Figure 1. Containers and Docker networks (source: `docs/diagrams/architecture_svg.py`, generated from the same
membership that `scripts/check_networks.py` enforces).*

## Style

A **modular monolith** (`rfa-backend`: API, worker, scheduler, CLI) next to a **stateless forecast service**, with
**PostgreSQL as the system of record and the job queue**, behind an **nginx edge** that is the only way in. One
image serves four roles so that a change ships everywhere at once; the forecast service is separate because it has
a different dependency set (statsmodels) and a CPU budget of its own. The language model runs in Ollama in the
`gpu` profile; without a GPU the worker uses an in-process, clearly labelled mock.

## Containers

| Container | Code | Responsibility | Main tests |
| --- | --- | --- | --- |
| `edge` | `edge/`, `frontend/` | TLS 1.3, strict CSP and HSTS, the single-page app, reverse proxy, 60 sign-ins/min/IP, 64 KB body limit, maintenance page | `e2e/` (headers, CSP-clean pages), smoke |
| `api` | `backend/rfa/api`, `services`, `repositories` | Sessions and CSRF, roles and unit scope, readiness, forecasts and read-time flags, job admission, briefs and four-eyes, feedback, admin API, deletion requests | `tests/integration/test_api_*.py`, `test_rls_admin_privacy.py` |
| `worker` | `backend/rfa/worker`, `ai/` | Claims jobs (`FOR UPDATE SKIP LOCKED`), builds the forecast card, hybrid retrieval, prompt v4, model call within the remaining time budget, eight output checks, result storage | `test_api_assistant.py`, `test_failures.py`, `tests/unit/test_validator.py`, `test_prompt.py` |
| `scheduler` | `backend/rfa/scheduler`, `ingestion/` | Nightly ingestion (02:00, retries 02:30 and 03:00), calibration and cache pre-warm after publish, purge (03:30), job reaper (30 s), availability probe through the edge (60 s) | `test_ingestion.py`, `test_failures.py` |
| `forecast` | `forecast/rfa_forecast` | ETS and seasonal naive under policy `auto-cv-v2`, calibrated 80% interval, calibration endpoint; stateless, token-protected | `forecast/tests/` (23), contract models in `contracts/` |
| `db` | `backend/rfa/sql`, `deploy/db` | PostgreSQL 16 + pgvector: 36 tables, forced row-level security, `SECURITY DEFINER` functions, the four-eyes trigger | `test_schema.py`, `test_rls_admin_privacy.py` |
| `migrate` | `backend/migrations` | Alembic migrations (raw SQL) and release-manifest registration, then exits | every integration test run |
| `tools` | `backend/rfa/cli.py` | One-off CLI: generate, ingest, accounts, demo users, `restore-deletions` | `e2e/test_web.py::test_fr10_*` |
| `llm` (gpu) | Ollama | `qwen2.5:7b-instruct-q4_K_M` chat with JSON-schema output, `bge-m3` embeddings | adapter tests against a mocked Ollama API |
| monitoring | `deploy/monitoring` | Prometheus (seven targets, 11 alert rules), Alertmanager, three exporters | `eval/results/monitoring-*.txt` |

Inside the backend, the layers are enforced by import-linter (`backend/pyproject.toml`): `api` may import
`services`, `services` may import `repositories`, never the reverse; `ai`, `forecasting` and `ingestion` never
import the API or FastAPI, so the worker and scheduler run without the web stack.

## Data

36 tables in six groups: identity and access (`app_user`, `user_unit_assignment`, `session`, `login_throttle`);
data and quality (`data_snapshot`, `ingestion_run`, `quarantine_record`, four `*_monthly` source tables,
`threshold_config`); evidence and retrieval (`evidence_item` with English, Arabic and id full-text columns and two
1,024-dimension vectors, `document`, `document_chunk` with an HNSW index); forecasting (`forecast_run` cache,
`forecast_calibration`); the assistant (`assistant_job`, `assistant_result`, `assistant_result_raw` kept 7 days,
`generation_sample`, `idempotency_record`, `circuit_state`); briefs and governance (`brief`, `brief_revision`,
`brief_revision_evidence` frozen copies, `brief_transition`, `feedback`, `audit_event`, `deletion_request`,
`probe_result`, `release_manifest`). Every unit-scoped table has `FORCE ROW LEVEL SECURITY` keyed on
`rfa.unit_ids`, which the API sets per transaction from the signed-in user's assignments; a forgotten `WHERE`
clause therefore still returns only permitted rows (`test_forgotten_where_clause_returns_only_scoped_units`).
Each service signs in with its own role (`rfa_api`, `rfa_worker`, `rfa_scheduler`, `rfa_ingest`, `rfa_retention`,
`rfa_migrator`); only ingestion and retention bypass RLS, and their grants are narrow.

## Main flows

**Forecast read (FR-04, FR-05).** The API looks for a cached run for (unit, as-of month, snapshot, policy,
release). On a miss it sends the series and the snapshot's 12 calibration rows to the forecast service with a
2.5 s budget; the service selects ETS or seasonal naive by rolling-origin cross-validation and returns 12 months of
p10/p50/p90. If the service is down or slow, the API computes a seasonal-naive fallback in process, labels it
`fallback: true` and does not cache it. Flags (`lower_bound_below_threshold`, `interval_below_threshold`,
`large_movement`) are computed on every read from the current threshold, so a threshold change shows at once.

**Assistant job (FR-06).** Figure 2 shows the path. Admission takes an advisory lock and refuses with 503 and
`Retry-After` when a new job could not finish inside the 45 s deadline: with O = 7.3 s fixed overhead and G the
measured 95th-percentile generation time (15 s default, at most 20 s), the k-th waiting job needs
ceil(k / max_active) x G_max + G + O <= 45 s. One active job per user; idempotency keys make retries safe; a circuit
breaker opens for 60 s after three model failures. The worker gives the model only aliased evidence (`FC`, `E1`..),
asks for the `rfa.answer.v3` JSON schema, and runs eight checks on the result: schema, language, citation aliases,
evidence scope, numbers present in the cited evidence, forecast values, claim count and answerability. A failed
number check turns the answer into *insufficient evidence*; other failures fail the job with a stable code.

![Assistant job sequence](images/assistant-job.png)

*Figure 2. An assistant job from submission to a brief.*

**Briefs (FR-07).** A brief starts from a succeeded job (evidence frozen into revision 1) or from the deterministic
template (no AI). Edits create append-only revisions with optimistic locking (`If-Match`); autosave does not. An
assistant brief can only be approved by an analyst who wrote none of its revisions: the service explains the rule,
and the trigger `rfa_four_eyes` (SQLSTATE `RF001`) enforces it for any writer. Leaders read the last approved
revision only.

**Ingestion (FR-02).** The scheduler discovers new export files (idempotent by file hash), validates each row
against its source's rules (11 reason codes), quarantines invalid rows, fails the run if more than 5% of a source
is quarantined, loads accepted rows with binary `COPY` into staging, builds bilingual evidence cards with their
embeddings, and publishes the snapshot in one transaction. Calibration and cache pre-warm follow. The quality
report (completeness, freshness, quarantine reasons, distribution against a reference window with PSI as a
diagnostic) is shown to the administrator. One ingestion runs at a time (a PostgreSQL advisory lock shared by the
nightly runs, the start-up run and `rfa ingest`).

**Embedding provenance.** Every stored vector records the model that produced it (`embed_model`, migration 0003).
A card version pairs one text with one model's vectors, and the document index version covers the model, so a
change of `RFA_EMBED_MODE` or `RFA_EMBED_MODEL` re-embeds the current snapshot when the scheduler restarts.
Retrieval compares only vectors of the question's model; until the re-embedding is done it falls back to keywords
and recency and flags the answer's retrieval as degraded.

**Privacy (FR-11).** A deletion request removes the user's jobs, results and raw outputs through a
`SECURITY DEFINER` function and appends the request to a deletion log kept outside the database (on the backup
volume). After any restore, `rfa restore-deletions` re-applies the log (`test_restore_reapplies_the_deletion_log`).

## Security controls

| Threat | Control | Evidence |
| --- | --- | --- |
| Password guessing | Argon2id (at most 4 hashes at once, 2 s wait), per-account throttle, edge limit 60/min/IP, identical errors for unknown users | `test_api_auth.py`, `tests/unit/test_security.py` |
| Session theft or fixation | Opaque random token in an `HttpOnly; Secure; SameSite=Strict` cookie, digest stored server-side, 30 min idle / 8 h absolute, revocation on password or assignment change | `test_api_auth.py`, E2E cookie check |
| Cross-site request forgery | Per-session CSRF token on every state change (recoverable from `/auth/me`) plus SameSite=Strict | E2E `test_nfr03_*`, access suite |
| Seeing another unit's data | Unit checks in services, 404 for out-of-scope objects (no existence oracle), forced RLS underneath | access suite (24 cases), `test_rls_*` |
| Self-approval | Service rule plus the `rfa_four_eyes` trigger | `test_database_trigger_blocks_self_approval_even_through_sql` |
| Prompt injection, invented facts | Evidence aliases only, JSON schema, eight checks, numbers must appear in cited evidence | `test_validator.py` (31 cases), adversarial cases |
| Script injection in briefs | Markdown sanitised with DOMPurify; CSP `script-src 'self'` | `lib.test.ts`, E2E preview test |
| Lateral movement, exfiltration | Internal Docker networks, one network per scrape target, non-root read-only containers with all capabilities dropped | `check_networks.py`, `egress_test.sh` |
| Secrets in the repository | File secrets outside git; secret scan; no credentials in images | `scripts/secret_scan.py` |

## Observability

JSON logs with `request_id` and a pseudonymous `actor_ref` (HMAC of the user id), never question text or
usernames. Prometheus metrics: request latency by route, forecast latency by cache outcome, job submissions and
outcomes, end-to-end job time, generation time, validator outcomes, ingestion runs, probe success. Alert rules cover
probe failures, missing probes, targets down, API latency and errors, sign-in bursts, the breaker, deadline misses,
failed ingestion, missing backups and disk space.

## Differences from the architecture document

| Area | Architecture v1.2 | Implemented | Reason and effect |
| --- | --- | --- | --- |
| Model in the verification environment | Ollama with `qwen2.5:7b` on the lab GPU | Labelled mock model and hashing embedder by default; Ollama adapter ready (`gpu` profile) | No GPU and no model registry access in the build environment. Every mock answer is labelled; generation quality must be measured on GPU hardware (`eval/README.md`). |
| Administration | Admin screens cut; CLI over the admin API (A.5) | CLI as designed, plus one read-only data-quality page for the administrator | The report already existed in the API; showing it costs one screen and helps the FR-02 demonstration. |
| Kill switch | `assistant.enabled` in `config/ai_policy.yaml` | `RFA_ASSISTANT_ENABLED` environment variable | All settings are environment variables (`backend/rfa/config.py`); the effect is the same: the assistant disappears, forecasts and template briefs remain. |
| Logging library | structlog | Standard-library logging with a JSON formatter | Same JSON fields with one dependency less. |
| Row validation | Pandera | Hand-written per-source validators with 11 reason codes | Reason codes per row were easier to express directly; covered by unit and integration tests. |
| Load testing | k6 scripts | `eval/load_test.py` (asyncio + httpx), same two scenarios | k6 was not installable in the build environment; the scenarios and targets are unchanged. |
| Integration-test database | Testcontainers | Throw-away database per test session on a given PostgreSQL server | Works the same locally and in CI (service container). |
| Images | Pinned by digest in `compose.prod.yaml`; Trivy scans | Version tags in `compose.yaml`; pip-audit, pnpm audit and a secret scan | Registries were unreachable, so digests could not be resolved and Trivy could not fetch its database. |
| Base images during verification | python, node, nginx 1.30, pgvector 0.8 | Stand-ins from Ubuntu packages (nginx 1.24, pgvector 0.6.0) via `.env.offline` | Same reason. The Dockerfiles still default to the official images; CI builds those. |
| Delivery pipeline | Eight stages incl. GPU evaluation, staging and signed-tag deploys | GitHub Actions workflow with four jobs (lint/unit, integration, security, stack + E2E) | Staging, GPU runners and signed releases need the lab host; the four jobs run on GitHub on every push. |
| Host operations | Clevis disk unlock, systemd units, encrypted backups to the lab NAS, DOCKER-USER rules | Egress rules script and runbooks; the rest is documented, not automated | Needs the physical lab host. |
| One-off container | Not in F.2 | `tools` profile service for CLI tasks | Keeps setup commands off the long-running containers' networks and secrets. |
| Embedding provenance | Not specified | `embed_model` on every stored vector; re-embedding on a model change; retrieval filtered by model | Found while preparing the real-model run: without it, switching from the hashing stand-in to `bge-m3` kept the old vectors and compared two models' vector spaces. |
| Retrieval (D.2.3) | Three legs (card vectors, document vectors, full text) fused with RRF | Policy r2: the same three legs plus a recency leg (latest card per source), a 12-month window for questions that name no period, and any-word full text | The evaluation measured recall@5 of 8% (English) and 0% (Arabic) with the three design legs; r2 reaches 96% and 75% on the same frozen cases ([eval/README.md](../eval/README.md)). Measured on the set that motivated the change, so a fresh set should confirm it. |
