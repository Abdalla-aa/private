# Changelog

All notable changes to RFA. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
versions follow [Semantic Versioning](https://semver.org/). The requirement IDs are those of the proposal; their
status and evidence are in [docs/traceability.md](docs/traceability.md).

## [Unreleased]

## [1.1.0] - 2026-12-08

The validation deliverable: [VALIDATION.md](VALIDATION.md), with the evidence the instructor's feedback asked for.

### Added

- `VALIDATION.md`: acceptance criteria and a traceability matrix (requirement, criterion, tests, result, status),
  functional, AI and non-functional test results, limitations and reproduction steps.
- `eval/PREREGISTRATION.md`: criteria for the held-out retrieval test, the real-model run and the recovery drill,
  committed before each first ran.
- Held-out retrieval test (`eval/heldout/`, `make eval-heldout`): 116 new cases on units, wording and gold items the
  tuning set does not use, scored for policy r2 and three single-leg baselines; run once per embedder.
- Validation tooling (`make validate`, `validate-stack`, `validate-recovery`, `validate-load`): JUnit XML and coverage
  for every suite, security checks, a recovery drill and a load test with CPU and memory sampling; raw results in
  `eval/results/validation/`.
- `make verify-mac` also runs the held-out test, with the hashing stand-in in phase A and bge-m3 in phase B (once
  per embedder: a committed result is reported, not re-run), waits for the new snapshot's calibration and pre-warm
  before the real-model questions, and finishes with a labelled exploratory run of prompt v5.
- Prompt v5 (`RFA_PROMPT_VERSION=v5`, worker only): v4's rules plus the answer format and the meaning of each status,
  for the exploratory run. v4 stays the default and the validated prompt.
- `eval/rescore.py` (scores a finished run again after a scoring fix, without new model calls) and
  `eval/ollama_latency.py` (model-side time per request from Ollama's log). Real-model runs in `eval/results/mac/`.

### Fixed

- `dompurify` 3.4.17 -> 3.5.1 (GHSA-hrxw-jjj6-2g2j, GHSA-qm7q-q8h9-jg8q) and `filelock` 4.2.10 -> 4.3.3 (dev
  only), found by the validation security checks.
- The README listed output checks that the validator does not run; it now names the eight it does.
- One BLAS/OpenMP thread per process in every service: under the forecast service's 2-CPU quota, OpenBLAS's
  thread per visible CPU slowed calibration and pre-warm up to 5.4 times on an 8-CPU Docker VM.
- Evaluation harness: recall@5 compares evidence ids without the version suffix, and unit codes such as U20 are no
  longer read as numbers.
- Output check 4 counts every letter, whatever its script: Arabic answers from the real model that switched to
  Chinese passed it, because only Arabic and Latin letters were counted.
- `make verify-mac` loads the chat model with the worker's context size, so the first timed question no longer
  waits for Ollama to reload it.
- `make verify-mac` exports every real-model answer from the first job on; the export began one job late and left
  out the smoke test's English job.
- Documentation brought up to date with the validation: test counts, load-test figures, the real-model results and
  CI on GitHub (README, `docs/traceability.md`, `docs/testing.md`, `docs/architecture.md`, `docs/demo-script.md`).

## [1.0.0] - 2026-11-19

The implementation deliverable: the proposal's functional requirements except the FR-08 stretch goal, on the
architecture of document v1.2, with the deviations listed in the traceability matrix.

### Added

- Sign-in with analyst, leader, admin and probe roles, unit assignments and forced change of administrator-set
  passwords (FR-01).
- Daily, idempotent ingestion of the four synthetic sources with validation, quarantine and a quality report
  (FR-02), and a reproducible synthetic data generator.
- Current and historical readiness per permitted unit (FR-03); 3-, 6- and 12-month forecasts with a calibrated
  80 % interval and provenance from a separate forecast service (`auto-cv-v2`: ETS or seasonal naive, chosen by
  rolling-origin validation) (FR-04); threshold flags computed at read time (FR-05).
- The assistant: asynchronous English and Arabic questions answered only from authorised evidence, or "insufficient
  evidence", with admission control, hybrid retrieval, a versioned prompt, a JSON answer schema and eight
  automatic checks before anything is shown; queued jobs can be cancelled (FR-06).
- Briefs with revisions, optimistic concurrency, and second-analyst approval for AI-assisted briefs (FR-07).
- Wrong-answer reports and their triage into sanitised regression cases (FR-09); administration of accounts, unit
  permissions, thresholds and the assistant kill switch, with audit metadata (FR-10); deletion of one's own
  questions and results that survives a restore (FR-11).
- Web app in English and Arabic with right-to-left layout, built with React and TypeScript.
- Docker Compose deployment: TLS edge, internal-only networks, per-service database roles, forced row-level
  security, health checks, optional GPU and monitoring profiles, backup and restore drill.
- Tests and evaluation: unit, integration, failure-injection, browser end-to-end and load tests; forecast
  validation replay and a run-once final test; assistant evaluation; results in `eval/results/`.
- Documentation: README, architecture, generated API reference, traceability matrix, testing evidence, runbooks,
  demonstration script, AI-usage and contribution declaration, contributing guide.
- Engineering practice: CI for lint, types, tests, audit, shell scripts and the full stack; pre-commit hooks;
  Dependabot; CI actions pinned to commit SHAs; docstring rules enforced by ruff; no `type: ignore` left.
- `make verify-mac` (`scripts/verify_on_mac.sh`): on a Mac with Docker Desktop and Ollama, builds from the official
  base images, runs every stack check, then evaluates Qwen2.5-7B and bge-m3, and packs the results after a secret
  check. `make reembed` re-embeds the current snapshot on demand.

### Fixed

- Switching the embedding model (the hashing stand-in to `bge-m3`) did not re-embed anything: card versions and
  the document index version depended on the text only, so `rfa ingest --force` kept the old vectors and question
  vectors were compared with another model's. Every vector now records its model (migration 0003); a model
  change gives cards a new version and the documents a new index version, at the scheduler's start-up or the next
  ingestion, and until then retrieval skips the other model's vectors and flags the answer as degraded.
- `make install` no longer runs `uv sync --frozen` in `contracts/`, which has no lockfile of its own and failed on
  a fresh clone; the shared package is installed by each service, and it now declares a pydantic version range
  instead of an exact pin, so the services' lockfiles decide the version.
- `make eval` ran the forecast evaluation in the backend environment and the assistant evaluation with secrets
  paths relative to the wrong directory; both now run as documented.
- Ingestion runs could overlap (nightly, start-up and `rfa ingest`) and share the staging table; an advisory lock
  now admits one at a time.
- The accessibility test needed the web app's `node_modules`; it now fetches axe-core at the lockfile's version
  and checks its integrity hash, so CI's stack job and the verification script run it without Node.
- A failing browser test printed the demo passwords in its report; passwords are now hidden in every report.
- The assistant kill switch (`RFA_ASSISTANT_ENABLED`) was not passed into the containers, so switching it off in
  `.env` did nothing; Compose now passes it, and a test checks every setting in `.env.example`.

### Known limitations

- The default model is a labelled mock (`MockChat`, `HashingEmbedder`): answers are templates filled from the
  retrieved evidence, and the web app says so. The Ollama adapters for Qwen2.5-7B-Instruct and bge-m3 are
  implemented and tested against a simulated Ollama HTTP API, but have not been evaluated on GPU hardware for
  this release.
- FR-08 (budget sensitivity) is not implemented; it was a stretch goal.
- The availability measurement (NFR-02), the beta usability study (NFR-08), the host firewall rules (NFR-11) and
  alert delivery to a real mail relay (NFR-12) need the lab host and its users.

[Unreleased]: ../../compare/v1.1.0...HEAD
[1.1.0]: ../../compare/v1.0.0...v1.1.0
[1.0.0]: ../../releases/tag/v1.0.0
