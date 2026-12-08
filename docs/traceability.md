# Proposal-to-implementation traceability

Status key: **Done** = implemented and verified; **Done, changed** = implemented differently from the plan, with
the reason; **Partial** = some of it is implemented; **Not done** = planned but not built here; **Stretch** = was
optional in the proposal and remains so. Evidence points to code, tests and results in this repository.

> Updated for release 1.1.0 (8 December 2026). The validation traceability matrix, with each acceptance criterion,
> its tests and the measured result, is section 1.2 of [VALIDATION.md](../VALIDATION.md).

## 1. Proposal items (6 October 2026)

| Proposal item | Status | Where it is | Evidence |
| --- | --- | --- | --- |
| Web interface: dashboard, forecast, assistant, briefs | Done | `frontend/` (React 19, TypeScript 6, Vite 8), served by `edge` | 64 Vitest tests; 18 Playwright tests (`e2e/test_web.py`); screenshots in `eval/results/e2e/` |
| Arabic interface with right-to-left layout | Done | `frontend/src/i18n/` (English and Arabic, Arabic plural forms), mirrored chart axis | `test_nfr08_arabic_layout_is_mirrored`; `i18n.test.ts` (key parity, script check) |
| Backend API with roles; opaque sessions instead of the proposal's JWT | Done, changed (as in architecture ADR-07) | `backend/rfa/api`, `services/auth.py`, `security/` | `test_api_auth.py` (13 tests); E2E cookie and CSRF checks |
| PostgreSQL with a vector index and row-level security | Done | `backend/rfa/sql/0001_schema.sql` (36 tables, forced RLS, HNSW) | `test_schema.py`, `test_rls_admin_privacy.py` |
| Bounded database-backed job queue; scheduler separate from the worker | Done | `rfa_claim_job`, `services/assistant.py` (admission), `worker/`, `scheduler/` | `test_api_assistant.py` (queue, cancel, idempotency, breaker); load test burst (133 refusals, 0 failures; `eval/results/validation/load_test.md`) |
| Univariate forecasting: ETS and seasonal naive under `auto-cv-v2`, calibrated 80% interval | Done | `forecast/rfa_forecast/models.py`, `app.py`; calibration in `services/calibration.py` | 23 forecast tests; validation replay reproduces the design result exactly |
| Foundation-model forecaster (Chronos) | Stretch | Not built (architecture kept it as stretch until it beats `auto-cv-v2`) | - |
| Forecast gates: MAE <= 5 and <= seasonal naive, coverage 70-90%, per-regime MAE <= 6 and coverage >= 70% | Done | `eval/forecast_eval.py` | Final test, run once: MAE 3.98 (seasonal naive 4.59), coverage 84.3%, every regime passes (`eval/results/forecast_eval.md`) |
| Complete checked answer, p95 < 30 s including queue time | Done | Job deadline 45 s with a time budget per step (`worker/processor.py`) | Load test: p95 3.1 s mixed, 4.1 s burst with the mock's 2 s generation; real model on the author's Mac: p95 3.9 s (English) and 5.1 s (Arabic) (VALIDATION.md, section 4.1); the lab GPU host is not measured |
| Local LLM Qwen2.5-7B-Instruct on Ollama with JSON-schema output | Partial | Adapter `ai/llm.py::OllamaChat` (schema, seed, timeouts, breaker); `gpu` profile in `compose.yaml`; `make verify-mac` runs it through Ollama on a Mac | Adapter tests against a mocked Ollama API; the 100-case evaluation with the real model on the author's Mac (four runs, `eval/results/mac/`): 4 of 5 answer gates in English and 3 in Arabic, answer coverage failing with the validated prompt (VALIDATION.md, section 3.4); without a GPU the default is the labelled mock (`MockChat`) |
| bge-m3 embeddings, bilingual evidence cards | Done | `ai/embed.py::OllamaEmbedder`; cards in English and Arabic (`ai/cards.py`) | Card and embedding tests; held-out retrieval with bge-m3 on the author's Mac: recall@5 97.6 % / 95.2 % (`eval/results/heldout/`); without a GPU the default embedder is the labelled hashing stand-in |
| Permission-filtered hybrid retrieval | Done, changed | `ai/retrieval.py` (policy r2: recency leg, 12-month window, any-word full text) | Recall@5 96% EN / 75% AR on the frozen cases (r1 design: 8% / 0%); 97.6 % / 95.2 % with bge-m3 on the pre-registered held-out set |
| Response checks before display, including numeric grounding | Done | `ai/validator.py` (8 checks) | `test_validator.py` (31 cases, two built from real-model output); `test_failures.py` (invented number, unshown alias, invalid JSON) |
| Budget sensitivity (FR-08) | Stretch | Not built | - |
| Data owner without an app role reviews the quality report | Done | Administrator's data-quality page and `rfa admin quality` | `test_fr02_admin_sees_the_quality_and_distribution_report` |
| Persistent storage, nightly encrypted backups, restore rehearsal | Partial | Volumes in `compose.yaml`; deletion log outside the database; `deploy/host/restore.sh`, `rfa restore-deletions`, `scripts/restore_drill.sh`; procedure in `docs/runbooks/backup-restore.md` | Rehearsal on the running stack passes (`eval/results/restore-drill.txt`); `test_restore_reapplies_the_deletion_log`; the nightly timer, `age` encryption and NAS copy need the lab host |
| Docker Compose for development, test and production | Done | `compose.yaml` (default, `gpu`, `monitoring`, `tools` profiles), `Makefile`, `scripts/dev-stack.sh` | Stack built and run end to end; `make smoke` 23/23 |
| CI/CD on GitHub Actions | Partial | `.github/workflows/ci.yml` (lint and unit, integration, audit, stack + E2E), actions pinned to commit SHAs, Dependabot, pre-commit hooks | actionlint and shellcheck clean; runs on every push to the GitHub repository, all four jobs passing (run 47901845243, `eval/results/ci/`); deployment, staging, GPU evaluation and signed releases need the lab host |
| Monitoring: probes, metrics, logs, quality and distribution reports, alerts | Done | Probe in `scheduler/jobs.py`; metrics; `deploy/monitoring/` | 7/7 targets up, 11 rules evaluating (`eval/results/monitoring-*.txt`) |
| Release manifest recorded with every output | Done | `release_manifest` table; `release_manifest_id` on forecasts, job results and revisions | `test_api_assistant.py` (manifest and versions on results) |
| Cloud fallback within the cost envelope | Not done | Documented in the architecture; not needed for this build | - |

## 2. Functional requirements

| ID | Requirement (architecture A.2) | Status | Implementation | Evidence |
| --- | --- | --- | --- | --- |
| FR-01 | Sign in; analyst, leader, admin and probe roles; unit assignments; forced change of admin-set passwords | Done | `services/auth.py`, `api/deps.py`, `PasswordChangePage.tsx` | `test_api_auth.py`; E2E `test_fr01_*` (3); access suite (25) |
| FR-02 | Daily idempotent ingestion of four sources; validation; quality and distribution report | Done | `ingestion/` (generator, 11 reason codes, quarantine, publish), `scheduler/` | `test_ingestion.py` (7); E2E `test_fr02_*` |
| FR-03 | Current and historical readiness for permitted units | Done | `services/readiness.py`, `UnitPage.tsx` | `test_readiness_series_and_quality`; E2E `test_fr03_fr04_*` |
| FR-04 | 3-, 6- and 12-month forecasts with a labelled 80% interval and provenance | Done | `forecast/`, `services/forecasting.py`, `ForecastChart.tsx` | forecast tests; `test_forecast_view_from_prewarmed_cache`; final test results |
| FR-05 | In-app flag when the lower bound, or the whole interval, is below the threshold | Done | `forecasting/client.py::compute_flags` (read time), `UnitPage.tsx` | `test_flags_follow_the_current_threshold`; E2E `test_fr05_*` |
| FR-06 | English and Arabic answers from authorised evidence, or insufficient evidence; cancel a queued job | Done with the mock model; partial with the real model (VALIDATION.md, section 3.4) | `services/assistant.py`, `worker/`, `ai/`, `AssistantPage.tsx` | `test_api_assistant.py` (16); E2E `test_fr06_*` (4); `eval/results/assistant_eval.md` |
| FR-07 | Briefs: create, edit, approve or reject; second-analyst approval for AI-assisted briefs; leaders see approved revisions only | Done | `services/briefs.py`, trigger `rfa_four_eyes`, `BriefPage.tsx` | `test_api_briefs.py` (11); E2E `test_fr07_*` (2) |
| FR-08 | Budget sensitivity against the base forecast | Stretch | - | - |
| FR-09 | Report a wrong answer; admin triages it into a sanitised regression case | Done | `/feedback`, `/admin/feedback`, `rfa admin triage` | `test_feedback_submit_and_triage`; E2E `test_fr09_*` |
| FR-10 | Administer accounts, unit permissions and thresholds; inspect audit metadata | Done | admin API and `rfa admin` CLI | `test_rls_admin_privacy.py`; E2E `test_fr10_*` (runs the CLI) |
| FR-11 | Delete my questions and results; keep them deleted after a restore | Done | `rfa_delete_user_jobs`, deletion log, `rfa restore-deletions`, account menu | `test_deletion_*`, `test_restore_reapplies_the_deletion_log`; E2E `test_fr11_*` |

## 3. Non-functional requirements

| ID | Target | Status | Result | Evidence |
| --- | --- | --- | --- | --- |
| NFR-01a | Conventional API p95 < 2 s | Met | Dashboard 10 ms, job status 45 ms, submit 54 ms, sign-in 135 ms (p95, 2 CPUs) | `eval/results/validation/load_test.md` |
| NFR-01b | Forecast p95 < 3 s, hit and miss separately | Met | Hit 49 ms, miss 1,415 ms | `eval/results/validation/load_test.md` |
| NFR-01c | Checked answer p95 < 30 s | Met | 3.1 s (mixed), 4.1 s (burst) with the mock model; 3.9 s (English) and 5.1 s (Arabic) with the real model on the author's Mac | `eval/results/validation/load_test.md`, `eval/results/mac/2026-12-08-run4/` |
| NFR-01d | 20 clients >= 10 min and >= 100 jobs; brief burst; < 2% technical failures | Met | 601 s, 114 jobs, 0 failures; burst 180 jobs, 133 admission refusals, 0 failures | `eval/results/validation/load_test.json` |
| NFR-02 | Availability > 99%, measured through the edge | Mechanism done | Probe through TLS every 60 s, stored in `probe_result`, exported as metrics, alert rules | `test_probe_*`; `monitoring-rules-state.txt`; the beta measurement needs the lab host |
| NFR-03 | Argon2id (<= 4 at once), forced change, opaque sessions 30 min / 8 h, server checks plus RLS, no unresolved critical findings | Met | All controls implemented; pip-audit and pnpm audit clean; secret scan clean | `test_security.py`, `test_api_auth.py`, `security-checks.md` |
| NFR-04 | No raw accounts, questions or answers outside the lab | Met in design | Synthetic data only; CI keeps only test reports; logs carry pseudonyms, never question text | `logs.py`, `test_audit_log_has_no_free_text`, `ci.yml` |
| NFR-05 | Every forecast, result and approved revision stores manifest, snapshot and evidence versions | Met | `NOT NULL` columns; frozen evidence per revision | `test_schema.py`, `test_api_briefs.py` |
| NFR-06 | All mandatory tests pass; >= 80% backend coverage | Met | 346 of 346: 218 backend tests (85.9 % coverage), 23 forecast, 64 web, 18 E2E, 23 smoke checks; 4 of 4 CI jobs on GitHub | `eval/results/validation/test-summary.md` |
| NFR-07 | Clean clone to passing smoke test in < 30 min | Met | 2 min 59 s from a fresh clone to 23/23 smoke checks, cold build cache, base images already present | `eval/results/clean-clone.txt`, `docs/testing.md` |
| NFR-08 | >= 80% beta task success; full RTL rendering | RTL met; beta not run | Mirrored layout and chart, Arabic plurals, 0 axe violations in Arabic | E2E `test_nfr08_*`, `axe-report.json` |
| NFR-09 | Memory within the 32 GB host plan | Met | Compose memory limits of the default profile sum to 6.5 GB (6.0 GB without the one-shot migrate) | `compose.yaml` |
| NFR-10 | Retention: raw interactions 90 days, failed raw output 7 days, deletion applied at once and after restore | Met | Nightly purge as `rfa_retention`; deletion log | `test_purge_applies_retention`, `test_restore_reapplies_the_deletion_log` |
| NFR-11 | Only declared container pairs share a network; no egress except edge inbound and the SMTP relay | Met in the stack; host rules not exercised | Network check passes; every internal-network container fails to reach the internet | `scripts/check_networks.py`, `eval/results/egress-test.txt` |
| NFR-12 | Critical alerts reach the operator within 5 min | Partial | Rules and routing configured and validated; the lab mail relay is a placeholder | `deploy/monitoring/alertmanager.yml` (amtool check) |
