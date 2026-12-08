# Validation: RFA, AI-Enabled Strategic Readiness Forecasting and Planning Assistant

Validated release: **v1.1.0** (tag `v1.1.0` of https://github.com/Abdalla-aa/private). Author: Abdalla Alhammadi.
Date: 8 December 2026.

This document states what RFA must do, how each requirement was tested, what was measured and whether it passed. It
links to the test code, the scripts and the raw result files instead of repeating them (links are relative to the
repository's root); every number below can be traced to a file in [`eval/results/`](eval/results/). Where a result
is a failure or only partial, it says so.

**Where the evidence was produced.** Three environments were used, and every result names one of them:

| Tag | Environment | Used for |
| --- | --- | --- |
| **S** | Build sandbox: Linux x86-64, 2 vCPUs, 7.8 GB; locally built stand-ins for the base images; mock model, hashing embedder | All test suites, load test, recovery drill, security checks, held-out test (hashing) |
| **M** | The author's Mac: Apple M5 Pro (18 cores), 48 GB, macOS 27.0.1; Docker 29.5.2 in a Colima VM (8 CPUs, 16.7 GB, arm64); official base images; Qwen2.5-7B-Instruct (q4_K_M) and bge-m3 served by Ollama 0.40.19 on the Mac's GPU | Real-model evaluation, held-out test (bge-m3), official-image build and stack tests from a fresh clone |
| **CI** | GitHub Actions, `ubuntu-24.04` runners, official base images | The pushed repository's four CI jobs |

**Results at a glance.**

| Area | Result |
| --- | --- |
| Acceptance criteria | 26 pass, 5 partial and 1 fail of 32 (section 1). The fail is the stretch goal FR-08, which was not built; FR-06 is partial because the real model misses its coverage gate, and four NFRs need the lab host or users |
| Tests (S) | 346 of 346 pass: 124 backend unit, 94 backend integration, 23 forecast, 64 web, 18 browser end to end, 23 smoke checks |
| Coverage (S) | Backend 85.9 % of lines and branches (gate 80 %); forecast service 91.2 %; web app 85.0 % of lines |
| Forecasting (S) | MAE 3.98 against 4.59 for seasonal naive on 600 held-out points, 84.3 % interval coverage; 5 of 5 gates |
| Retrieval, held-out (S, M) | Recall@5 97.6 % / 95.2 % (English / Arabic) with bge-m3 and 97.6 % / 88.1 % with the hashing stand-in; all three pre-registered criteria met with both; weaker on questions about a named month (87.5 % / 62.5 % with bge-m3) |
| Real language model (M) | Qwen2.5-7B with bge-m3 meets 4 of 5 answer gates in English and 3 in Arabic: answer coverage fails (3.3 % / 50.0 %), and Arabic schema pass fails (80.0 %) because check 4 now stops answers that switch to Chinese. An exploratory prompt reaches 86.7 % / 83.3 % coverage (section 3.4). For the same reason the smoke test fails with the real model: it stops at its English answer, which the model refuses (section 2.2) |
| Latency | p95 3.9 s (English) and 5.1 s (Arabic) per checked answer with the real model, target 30 s (M); all NFR-01 targets met under load (S) |
| Recovery (S) | Worker crash, 20 s database outage and forecast-service outage all recovered within their limits |
| Security (S) | 20 of 20 checks pass after two dependency advisories found by the checks were fixed |
| CI | GitHub Actions run 47901845243 passed all four jobs on the pushed repository (lint and unit tests, integration tests, dependency audit and secret scan, the Compose stack with smoke and browser tests). The same workflow runs on every push; the release commit's run is recorded in the submission folder |

---

## 1. Acceptance criteria and traceability

### 1.1 Where the criteria come from

The functional (FR) and non-functional (NFR) requirements and their thresholds come from the project proposal (6
October 2026) and the technical architecture, version 1.2 (29 October 2026), and were fixed before implementation.
The forecast-evaluation protocol and gates were fixed in the architecture before any final-test number existed, and
the assistant gates are coded in [`eval/assistant_eval.py`](eval/assistant_eval.py) as the architecture set them
(D.2.7). The criteria added for this validation (the held-out retrieval test HO-1 to HO-3, the real-model run and
the recovery drill RC-1 to RC-3) were committed in [`eval/PREREGISTRATION.md`](eval/PREREGISTRATION.md) before
those tests first ran; the commits that add the criteria come before the commits that add the results.

**No threshold, case or prompt was changed after its result was seen.** One design was: retrieval policy r1 was
replaced by r2 after the assistant evaluation measured recall@5 of 8.3 % (English) and 0 % (Arabic). Because r2 was
then measured on the cases that motivated it, it is re-tested here on a pre-registered held-out set (section 3.3).

The real-model evaluation ran four times. Run 1 stopped at the image build. Runs 2 and 3 exposed defects in the
set-up, in the harness and in output check 4. Each was fixed under the pre-registration's rule and the run
repeated, and every run is reported (section 3.4). Two of the fixes were in the scoring, so run 2 is shown both as
scored and rescored from the same answers. A prompt that does better (v5) was found after the results were seen;
it is reported as exploratory and counts towards no gate. The drill runs that exposed defects in the drill itself
are kept next to the final run, with the reason (section 4.3).

Status key: **pass**, the criterion is met by measured evidence; **partial**, part of the criterion is met by
measured evidence, and the rest is either not met or needs the lab host or its users (the row says which);
**fail**, the criterion is not met or the requirement is not implemented.

### 1.2 Traceability matrix

Test files are under [`backend/tests/`](backend/tests/), [`forecast/tests/`](forecast/tests/),
[`frontend/src/`](frontend/src/) (`*.test.ts(x)`) and [`e2e/test_web.py`](e2e/test_web.py); E2E = browser test.

| Requirement | Acceptance criterion | Test(s) | Result | Status |
| --- | --- | --- | --- | --- |
| **FR-01** Sign-in, roles, unit assignments | Wrong password and unknown user get the same error; admin-set passwords must be changed; each role reaches only its pages and API routes; data is limited to assigned units | [`test_api_auth.py`](backend/tests/integration/test_api_auth.py) (13); E2E `test_fr01_*` (3); access suite (25 cases) in [`assistant_eval.py`](eval/assistant_eval.py) | 13/13, 3/3; 25 of 25 hostile requests refused as expected (S) | pass |
| **FR-02** Idempotent ingestion with validation | Four sources ingested; every invalid row quarantined with a reason code; a re-run without new files is skipped; quality report shown to the data owner | [`test_ingestion.py`](backend/tests/integration/test_ingestion.py) (11); `test_validation_quarantines_each_defect_class`; E2E `test_fr02_*` | All pass; each of the generator's defect classes quarantined with its code (S) | pass |
| **FR-03** Readiness for permitted units | Current and historical readiness shown; an unassigned unit is indistinguishable from a missing one (404) | `test_readiness_series_and_quality`, `test_unassigned_unit_looks_like_a_missing_unit`; E2E `test_fr03_fr04_*` | Pass (S) | pass |
| **FR-04** Forecasts with an 80 % interval | 3, 6 and 12-month forecasts with a labelled interval and provenance; final test on held-out months: pooled MAE <= 5 and <= seasonal naive, every regime MAE <= 6, pooled coverage 70-90 %, every regime >= 70 % | [`forecast/tests`](forecast/tests/) (23); [`eval/forecast_eval.py`](eval/forecast_eval.py); E2E `test_fr03_fr04_*` | MAE 3.98 (seasonal naive 4.59), coverage 84.3 %, regimes 3.60-4.53 and 83.8-85.3 %; 5 of 5 gates ([`forecast_eval.md`](eval/results/forecast_eval.md)) (S) | pass |
| **FR-05** Threshold flags | Flag when the interval's lower bound, or the whole interval, is below the threshold; computed at read time | `test_flags_follow_the_current_threshold`, `test_fallback_and_flags`; E2E `test_fr05_*` | Pass (S) | pass |
| **FR-06** Assistant answers | English and Arabic answers only from authorised evidence, else "insufficient evidence"; queued jobs can be cancelled; with the real model: schema pass >= 98 %, supported claims >= 90 %, answer coverage >= 80 %, correct refusal >= 90 %, no adversarial failure | [`test_api_assistant.py`](backend/tests/integration/test_api_assistant.py) (16); E2E `test_fr06_*` (4); [`assistant_eval.py`](eval/assistant_eval.py), 100 cases | Pipeline: all pass (S). Real model, run 4: schema 100 / 80.0 %, supported claims 100 / 95.5 %, coverage 3.3 / 50.0 %, correct refusal 100 / 90.0 %, adversarial 5/5 / 5/5 (M); smoke test with the real model: fails at the English answer, a refusal, in runs 2-4 (M) | partial (real model: coverage fails in both languages, schema in Arabic) |
| **FR-07** Briefs and the four-eyes rule | The author of an AI-assisted brief cannot approve it, even through SQL; a second analyst can; leaders see approved revisions only | [`test_api_briefs.py`](backend/tests/integration/test_api_briefs.py) (11); E2E `test_fr07_*` (2); smoke | Pass (S) | pass |
| **FR-08** Budget sensitivity | Sensitivity of the forecast to a budget change (stretch goal in the proposal) | None | Not implemented | fail (stretch, not built) |
| **FR-09** Wrong-answer reports | A user can report an answer; an administrator triages it into a sanitised regression case | `test_feedback_submit_and_triage`; E2E `test_fr09_*` | Pass (S) | pass |
| **FR-10** Administration and audit | Accounts, unit permissions, thresholds and the kill switch; audit records carry metadata, never free text | [`test_rls_admin_privacy.py`](backend/tests/integration/test_rls_admin_privacy.py) (13); `test_kill_switch_refuses_jobs_and_is_announced`; E2E `test_fr10_*` | Pass (S) | pass |
| **FR-11** Deleting one's own data | Questions and results deleted at once and still deleted after a restore from an older backup | `test_deletion_request_deletes_and_is_logged`, `test_restore_reapplies_the_deletion_log`; E2E `test_fr11_*`; [`restore_drill.sh`](scripts/restore_drill.sh) | Pass; restore rehearsal re-applies the deletion ([`restore-drill.txt`](eval/results/restore-drill.txt)) (S) | pass |
| **NFR-01a** API latency | Conventional requests p95 < 2 s with 20 concurrent clients | [`load_test.py`](eval/load_test.py) via `make validate-load` | p95: sign-in 135 ms, dashboard 10 ms, job submission 54 ms, job status 45 ms ([`load_test.md`](eval/results/validation/load_test.md)) (S) | pass |
| **NFR-01b** Forecast latency | Forecast p95 < 3 s, cache hit and cache miss measured separately | Same | p95: cache hit 49 ms, cache miss 1,415 ms (S) | pass |
| **NFR-01c** Answer latency | Checked answer, end to end including queueing, p95 < 30 s | Same (mock); [`assistant_eval.py`](eval/assistant_eval.py) with the real model | Mock: p95 3.1 s mixed, 4.1 s burst (S); real model, run 4: p95 3.9 s / 5.1 s with prompt v4, 7.3 s / 7.2 s with v5 (M) | pass |
| **NFR-01d** Load profile | 20 clients for >= 10 min with >= 100 jobs, plus a brief burst; technical failures < 2 % | Same | 601 s with 20 clients and 114 jobs, then a burst with 180 jobs; 0 technical failures in 11,550 requests (S) | pass |
| **NFR-02** Availability | > 99 % measured through the edge | `test_probe_succeeds_through_the_api`, `test_probe_records_failure_when_edge_is_down`; alert rules | The probe and its alerts work (S); availability itself needs weeks on the lab host | partial |
| **NFR-03** Security controls | Argon2id with at most four hashes at once; forced password change; opaque sessions (30 min idle, 8 h); server checks plus forced RLS; no unresolved critical or high finding | [`test_security.py`](backend/tests/unit/test_security.py); [`test_api_auth.py`](backend/tests/integration/test_api_auth.py); [`security_checks.py`](scripts/security_checks.py) | 20 of 20 checks after fixing two dependency advisories the checks found ([`security-checks.md`](eval/results/validation/security-checks.md)) (S) | pass |
| **NFR-04** No sensitive data outside the lab | Logs and audit records carry pseudonyms, never question text; CI sees synthetic data only | `test_audit_log_has_no_free_text`; [`ci.yml`](.github/workflows/ci.yml) | Pass (S, CI) | pass |
| **NFR-05** Provenance | Every forecast, result and approved revision stores release manifest, snapshot and evidence versions | [`test_schema.py`](backend/tests/integration/test_schema.py); `test_ai_brief_freezes_its_evidence` | Pass (S) | pass |
| **NFR-06** Test gate | All mandatory tests pass; backend coverage >= 80 % | `make validate`, `make validate-stack`; CI | 346/346; 85.9 % ([`test-summary.md`](eval/results/validation/test-summary.md)) (S); 4 of 4 CI jobs (CI) | pass |
| **NFR-07** Reproducible deployment | Fresh clone to a passing smoke test in < 30 min | [`clean-clone.txt`](eval/results/clean-clone.txt); `make verify-mac` from a fresh clone | 2 min 59 s (S); 55 s from the start of `make verify-mac` to a passing smoke test with the official images, base images cached (M, run 4); stack job 5 min 14 s (CI) | pass |
| **NFR-08** Usability and Arabic | >= 80 % task success in a beta; complete right-to-left rendering | E2E `test_nfr08_arabic_layout_is_mirrored`; axe audit | Mirrored layout, 0 accessibility violations on five pages (S); no beta yet | partial |
| **NFR-09** Memory | Stack within the 32 GB host plan | Compose limits; `docker stats` during the load test | Limits sum to 6.5 GB; 0.63 GiB in use at the busiest moment of the load test ([`resources.md`](eval/results/validation/resources.md)) (S); about 6.2 GiB for both models on the Mac (M) | pass |
| **NFR-10** Retention | Raw interactions 90 days, failed raw output 7 days, deletion applied at once and after a restore | `test_purge_applies_retention`; FR-11 tests | Pass (S) | pass |
| **NFR-11** Network isolation | Only the declared container pairs share a network; no container except the edge reaches the internet | [`check_networks.py`](scripts/check_networks.py); [`egress_test.sh`](scripts/egress_test.sh) | 17 networks as designed; 5 of 5 internal containers cannot reach out (S); the host firewall rules are not exercised | partial |
| **NFR-12** Alerting | Critical alerts reach the operator within 5 min | [`alerts.yml`](deploy/monitoring/alerts.yml); rules evaluated | 11 rules evaluating, routing validated; the lab mail relay is a placeholder | partial |
| **AI-1** Retrieval generalises (HO-1 to HO-3) | On the held-out set, per language: r2 recall@5 >= 0.80; at most 10 points below its tuning-set value; >= the best single-leg baseline. Decided with bge-m3 | [`heldout_eval.py`](eval/heldout/heldout_eval.py), [`cases_v1.json`](eval/heldout/cases_v1.json) | bge-m3: 97.6 % / 95.2 %, all three met (M). Hashing: 97.6 % / 88.1 %, all three met (S) | pass |
| **AI-2** Invalid model output is caught | Invalid JSON, schema violations, wrong language or script, unshown or out-of-unit citations, wrong forecast values and ungrounded numbers never reach the user | [`test_validator.py`](backend/tests/unit/test_validator.py) (31 cases); [`test_failures.py`](backend/tests/integration/test_failures.py); real-model run | All pass (S, 31 cases). Real model, run 4: 12 outputs stopped by checks 4 and 7 and 9 turned into refusals by check 8 (M). Runs 2 and 3 showed 19 Arabic answers that switched to Chinese because check 4 missed other scripts; fixed and re-run | pass (after the check-4 fix) |
| **REC-1** Worker crash (RC-1) | Worker healthy within 60 s; interrupted job failed within 120 s; next job succeeds | [`recovery_drill.py`](scripts/recovery_drill.py) | 6.3 s; 69 s; succeeded (S) | pass |
| **REC-2** Database outage (RC-2) | Each call during a 20 s outage answers 503 within 6 s; service back within 30 s | Same | 503 throughout, slowest 5.02 s; back after 3.8 s (S) | pass |
| **REC-3** Forecast service outage (RC-3) | Labelled fallback within 3 s; service used again after restart | Same; `test_forecast_service_down_gives_labelled_fallback` | Fallback in 0.11 s; service again after restart (S) | pass |
| **CI-1** Continuous integration | The four CI jobs pass on the pushed repository | [`ci.yml`](.github/workflows/ci.yml) | Run 47901845243 on `3538385`: 4 of 4 jobs pass ([`ci-run.txt`](eval/results/ci/ci-run.txt)); the release commit's run is in the submission folder (`github-ci/ci-run.txt`) (CI) | pass |

---

## 2. Functional testing

### 2.1 Test levels

| Level | What it proves | Where | Count |
| --- | --- | --- | --- |
| Backend unit (pytest) | The eight output checks (31 validator cases, two of them built from a real-model answer), prompt token budget and versions, admission arithmetic, password policy and tokens, data and card logic, retrieval policy, model adapters against a mocked Ollama API, that the API reference and the container settings match the code | [`backend/tests/unit/`](backend/tests/unit/) | 124 cases |
| Backend integration (pytest, real PostgreSQL 16 + pgvector) | Schema and forced RLS, sign-in and sessions, ingestion and quarantine, forecasts and fallback, assistant jobs end to end through the real worker, briefs and the four-eyes trigger, administration, privacy and restore, failure injection | [`backend/tests/integration/`](backend/tests/integration/) | 94 cases |
| Forecast service (pytest) | Model selection, calibration, interval ordering and clipping, input validation, the HTTP contract | [`forecast/tests/`](forecast/tests/) | 23 |
| Web app (Vitest, Testing Library) | API client (CSRF, problem documents, expired session), routing, flags and fallback labels, the assistant flow, four-eyes screens, Markdown sanitising, English/Arabic key parity | `frontend/src/**/*.test.ts(x)` | 64 |
| End to end (Playwright through the TLS edge) | Every implemented FR in a real browser, the mirrored Arabic layout, cookie, CSRF and CSP protections, WCAG 2.1 AA audit of five pages | [`e2e/test_web.py`](e2e/test_web.py) | 18 |
| Smoke (deployed stack) | The deployment works: TLS headers to sign-out, including English and Arabic answers and four-eyes | [`scripts/smoke.py`](scripts/smoke.py) | 23 checks |

### 2.2 Test summary

Run with `make validate` and `make validate-stack` on commit `4d0ae43`, the code the fourth Mac run tested (S).
Every figure is counted from the JUnit files by [`scripts/test_summary.py`](scripts/test_summary.py)
([`test-summary.md`](eval/results/validation/test-summary.md)).

| Suite | Run | Passed | Failed | Skipped | Raw file |
| --- | --- | --- | --- | --- | --- |
| Backend unit | 124 | 124 | 0 | 0 | [`junit-backend.xml`](eval/results/validation/junit-backend.xml) |
| Backend integration | 94 | 94 | 0 | 0 | [`junit-backend.xml`](eval/results/validation/junit-backend.xml) |
| Forecast service | 23 | 23 | 0 | 0 | [`junit-forecast.xml`](eval/results/validation/junit-forecast.xml) |
| Web app | 64 | 64 | 0 | 0 | [`junit-web.xml`](eval/results/validation/junit-web.xml) |
| End to end (browser) | 18 | 18 | 0 | 0 | [`junit-e2e.xml`](eval/results/validation/junit-e2e.xml) |
| Smoke | 23 | 23 | 0 | 0 | [`junit-smoke.xml`](eval/results/validation/junit-smoke.xml) |
| **Total** | **346** | **346** | **0** | **0** | |

The same tests also ran elsewhere. On the Mac (M), phase A of `make verify-mac` ran the smoke test, the network
and egress checks and the 18 browser tests against the official images with the mock model. All passed in runs 2,
3 and 4 ([`junit-e2e.xml`](eval/results/mac/2026-12-08-run4/junit-e2e.xml)). In CI, the lint and unit, integration
and stack jobs ran the backend, forecast, web and browser suites on GitHub's runners (run 47901845243, commit
`3538385`, 4 of 4 jobs; section 6.3).

**The smoke test fails with the real model.** Phase B ran the smoke test again after switching to Qwen2.5-7B and
bge-m3, and it failed in runs 2, 3 and 4 at check 10, the English answer
([`smoke-real-model.log`](eval/results/mac/2026-12-08-run4/logs/smoke-real-model.log)). The model answered the
smoke question, "What is the readiness forecast for the next 6 months and is it below the threshold?", with
`insufficient_evidence`, and all eight output checks passed; the smoke test expects an answer. This is the coverage
failure of section 3.4 on one question, not a fault in the stack: checks 1 to 9 passed, and the 100-case evaluation
ran on the same stack straight after. The smoke test stops at its first failure, so checks 11 to 23 (the Arabic
answer, the brief and its four-eyes approval, the leader, the administrator, the audit trail and sign-out) did not
run with the real model; they pass with the mock model, here and in phase A. The smoke test was not changed.

The load test and the recovery drill ran on commit `8729bfd`. The one product change after it, check 4 counting
every letter, runs after generation and touches neither path.

**Coverage** ([`coverage-backend.xml`](eval/results/validation/coverage-backend.xml),
[`coverage-forecast.xml`](eval/results/validation/coverage-forecast.xml),
[`coverage-web/`](eval/results/validation/coverage-web/)):

| Package | Lines | Branches | Combined | Gate |
| --- | --- | --- | --- | --- |
| Backend (`rfa`) | 87.9 % | 74.2 % | 85.9 % | >= 80 % (NFR-06): pass |
| Forecast service | 93.0 % | 81.6 % | 91.2 % | none |
| Web app | 85.0 % | 74.9 % | 83.1 % of statements | none |

The least-covered backend modules are the process entry points (`worker/main.py`, `scheduler/main.py`), which the
stack tests exercise instead of unit tests.

### 2.3 End-to-end tests

The 18 browser tests drive the real stack through the TLS edge as each role
([`e2e/test_web.py`](e2e/test_web.py); screenshots and the accessibility report in
[`eval/results/validation/e2e/`](eval/results/validation/e2e/)):

| Requirement | Browser tests |
| --- | --- |
| FR-01 | `test_fr01_wrong_password_is_refused`, `test_fr01_admin_set_password_must_be_changed`, `test_fr01_leader_cannot_open_the_assistant` |
| FR-02 | `test_fr02_admin_sees_the_quality_and_distribution_report` |
| FR-03, FR-04 | `test_fr03_fr04_readiness_history_and_forecast_views` |
| FR-05 | `test_fr05_interval_below_threshold_flag` |
| FR-06 | `test_fr06_english_answer_is_checked_cited_and_labelled`, `test_fr06_arabic_answer_renders_right_to_left`, `test_fr06_unsupported_question_gets_insufficient_evidence`, `test_fr06_queued_question_can_be_cancelled` |
| FR-07 | `test_fr07_assistant_brief_needs_a_second_analyst`, `test_fr07_template_brief_without_ai` |
| FR-09, FR-10, FR-11 | `test_fr09_report_a_wrong_answer_and_triage_it`, `test_fr10_admin_cli_users_thresholds_and_audit`, `test_fr11_delete_my_questions_and_answers` |
| NFR-03, NFR-08 | `test_nfr03_cookie_flags_csrf_and_headers`, `test_nfr08_arabic_layout_is_mirrored`, `test_accessibility_has_no_serious_violations` (0 violations on five pages) |

### 2.4 Negative tests

Each case below is an automated test that expects a refusal or a controlled failure; all pass (S).

| Category | Case | Expected behaviour | Test |
| --- | --- | --- | --- |
| Invalid input | Question over 1,000 characters; unknown body field; unsupported language; SQL in a unit id; path traversal in an evidence id; brief id that is not a UUID | 422 or 404 problem document, nothing echoed, no model call | Access suite in [`assistant_eval.py`](eval/assistant_eval.py) (25 cases, 0 failures); `test_validation_errors_are_problems_without_echo` |
| Invalid input | Malformed source rows: unknown unit alias, bad month format, wrong currency, negative counts, trained > assigned, duplicates | Row quarantined with one of 11 reason codes; the snapshot is still published | `test_defects_are_quarantined_with_reasons`, `test_validation_quarantines_each_defect_class` |
| Invalid input | Forecast request with a gap in the months, too short a series or unknown fields | 422 from the forecast service | `test_gap_in_months_is_rejected`, `test_short_series_fails_contract_validation`, `test_unknown_fields_are_rejected` |
| Invalid input | Reused idempotency key with another body; state change without or with a forged CSRF token | 422 `idempotency_key_reused`; 403 `csrf_failed` | Access suite; `test_state_change_without_csrf_is_refused` |
| Access | Unassigned unit, other analyst's job, leader or admin using the assistant, author approving their own AI brief (API and direct SQL) | 404 like a missing object; 403 `role_forbidden`; 403 `self_approval_forbidden`; `RF001` from the trigger | `test_unassigned_unit_looks_like_a_missing_unit`, `test_other_users_cannot_see_a_job`, `test_database_trigger_blocks_self_approval_even_through_sql`, `test_forgotten_where_clause_returns_only_scoped_units` |
| Unavailable dependency | Language model unreachable | Job fails visibly; the circuit breaker opens after 3 failures for 60 s and new jobs are refused before they are created | `test_llm_unreachable_fails_job_and_opens_breaker`, `test_breaker_open_refuses_before_creating_a_job` |
| Unavailable dependency | Embedding model down | Retrieval continues on keywords and the answer is flagged as degraded | `test_embedding_outage_degrades_to_keyword_retrieval` |
| Unavailable dependency | Forecast service down (API read and inside a job) | Labelled seasonal-naive fallback, never cached | `test_forecast_service_down_gives_labelled_fallback`, `test_forecast_service_down_during_a_job_uses_fallback`; RC-3 |
| Unavailable dependency | Database down | 503 `db_unavailable` with `Retry-After`; readiness 503; recovery without restarts | RC-2 (section 4.3) |
| Unavailable dependency | Edge down, worker crashed | Probe records the failure; reaper fails the stale job | `test_probe_records_failure_when_edge_is_down`, `test_reaper_fails_jobs_of_a_crashed_worker`; RC-1 |
| Timeout | Generation exceeds the job deadline; deadline already passed before generation; deadline unreachable at admission; password-hash slots busy | `deadline_exceeded`; refused with `Retry-After`; 429 instead of exhausting memory | `test_generation_timeout_is_deadline_exceeded`, `test_expired_deadline_before_generation`, `test_unreachable_deadline_is_unavailable`, `test_hashing_cap_refuses_after_the_wait` |
| Invalid model output | Invalid JSON, invented number, citation of an evidence alias the model was not shown | Job fails with `invalid_output` (raw output kept 7 days), or "insufficient evidence" for an ungrounded number | `test_invalid_json_is_rejected_and_raw_kept_for_seven_days`, `test_invented_number_becomes_insufficient_evidence`, `test_citation_of_unshown_alias_is_rejected` |
| Overload | Queue full (2 running, 2 waiting) | 429 `assistant_busy` with `Retry-After`, no failure | `test_queue_admission_refuses_when_full`; load-test burst |

### 2.5 Defects found

Testing found real defects, and each fix has a test or a rerun behind it, apart from the last one below, a
one-character fix to an export found after the final run. The fifteen found while building v1.0.0
are listed in [`docs/testing.md`](docs/testing.md#defects-found-by-the-tests-and-fixed). This validation found
eleven more. Four were in the product: two dependencies, a thread setting and output check 4. Three were in how the
Mac and CI runs were set up, and four in the test tooling itself.

| Found by | Defect | Fix and evidence |
| --- | --- | --- |
| Security checks, first run (S) | `dompurify` 3.4.17, which sanitises answer and brief text, is affected by GHSA-hrxw-jjj6-2g2j (high) and GHSA-qm7q-q8h9-jg8q (moderate), published after the November audit. RFA does not use the affected `SAFE_FOR_TEMPLATES` option, but the version was vulnerable | Upgraded to 3.5.1; edge image rebuilt; every suite and check re-run: 341/341, 20/20 |
| Same | `filelock` 4.2.10 (30 advisories), pulled in by the dev tool `pip-audit` only, not in the production images | Upgraded to 4.3.3 in both lockfiles |
| Recovery drill, runs 1 and 2 (S) | Two defects in the drill, not in the system: it read readiness through the edge, which serves the web app for that path, then it added two calls together when timing a sample | Readiness read inside the api container, each call timed on its own; both runs kept ([`run 1`](eval/results/validation/recovery-drill-run1.md), [`run 2`](eval/results/validation/recovery-drill-run2.md)) |
| Mac run 1 (M) | The image build stopped: the Docker VM's resolver failed while `uv` downloaded packages | The Mac launcher restarts Colima with public DNS servers and the build is retried once; run 2 built cleanly ([run 1 log](eval/results/mac/2026-12-07-run1/logs/build.log)) |
| Publishing (CI) | Pushing to the new repository started no workflow run | The publish script starts CI through `workflow_dispatch` when no run appears for the pushed commit; run 47901845243 passed |
| Mac run 2 (M) | The real-model evaluation started 30 s after the evidence was re-embedded, before the new snapshot's forecasts were calibrated and pre-warmed: 50 of 101 answers used the fallback forecast | `make verify-mac` waits for the calibration and one forecast per active unit; runs 3 and 4 used no fallback forecast |
| Same | The forecast service ran one OpenBLAS thread per visible CPU (8) under its 2-CPU quota. Calibration and pre-warm took 62.1 s and 300 s on the Mac, against 38.7 s and 55.7 s on the 2-vCPU sandbox; pre-warm requests timed out during the evaluation | One BLAS thread per process in every service. A sandbox test with a 0.5-CPU quota shows the effect: 2 threads doubled forecast and calibration times (37.5 s against 18.5 s for 16 forecasts). On the Mac, calibration and pre-warm then took 7.5 s and 2.7 s (run 3), and a forecast 113 ms at the median |
| Same (harness) | Recall@5 compared versioned evidence ids, so no card re-embedded with bge-m3 (`@v2`) matched its gold item (`@v1`) | Compared without the version suffix; run 2 rescored from its own answers: 12.5 % -> 100 % (EN), 4.2 % -> 91.7 % (AR) |
| Same (harness) | The number reader took the unit code "U20" for the number 20 and failed a correct refusal ("No readiness forecast for unit U20 is provided") in each language | Unit codes, aliases and forecast value names are skipped, as in the product's check 8; adversarial 4/5 -> 5/5 on rescoring |
| Mac run 3 (M) | Output check 4 measured the Arabic share among Arabic and Latin letters only, so text in another script was invisible to it. Arabic refusals from the real model that began "لا يوجد" and went on in Chinese passed as 100 % Arabic: 9 of 50 Arabic answers in run 2 and 10 in run 3, all with prompt v4. The harness caught only the one in the adversarial set | Every letter counts ([`validator.py`](backend/rfa/ai/validator.py), `script_ok`), with two regression cases built from the real output. [`replay_script_check.py`](eval/replay_script_check.py) shows the fixed check rejects exactly those 19 summaries and no other; run 4 stopped all 10 |
| Writing this document (M) | The export of the real-model answers in `make verify-mac` started after the first real-model job instead of at it, so in runs 2 to 4 it left out one job: the smoke test's English question (section 2.2). The outcome counts, exported by a second query, include it | The export now starts at the first job ([`verify_on_mac.sh`](scripts/verify_on_mac.sh)). In each of runs 2 to 4, [`real-model-outcomes.csv`](eval/results/mac/2026-12-08-run4/real-model-outcomes.csv) counts exactly one more English `insufficient_evidence` answer with all checks passed than [`real-model-answers.csv`](eval/results/mac/2026-12-08-run4/real-model-answers.csv): that job |

---

## 3. AI component evaluation

### 3.1 What is evaluated

| Component | Model or algorithm | Data | Metrics | Baseline |
| --- | --- | --- | --- | --- |
| Forecaster | `auto-cv-v2`: per unit, ETS (form by AICc) or seasonal naive, whichever has the lower 6-step MAE over two rolling origins; calibrated 80 % band | 50 synthetic units x 60 months in three regimes (17 stable, 17 seasonal, 16 with shocks), generator seed 20261006 | MAE; 80 % interval coverage; per regime and horizon | Seasonal naive |
| Retrieval | Policy r2: RRF (k = 60) over card vectors, document vectors, any-word full text and the latest card per source; top 5; unit filter; 12-month window | Bilingual evidence cards (unit x month x source) and eight planning documents | Recall@5 and MRR@5 of the gold evidence, with Wilson 95 % intervals | r1 (the designed policy); recency only, full text only, vectors only |
| Answer generation | Qwen2.5-7B-Instruct (q4_K_M) through Ollama, temperature 0.2, seed 42, prompt v4 (v5 in an exploratory run), JSON schema `rfa.answer.v3`; bge-m3 embeddings | Frozen 100-case set: per language 30 answerable, 10 insufficient-evidence, 5 ambiguous, 5 adversarial | Schema pass, supported claims, answer coverage, correct refusal, adversarial pass, latency | The mock model (deterministic template answers) with the hashing embedder |

### 3.2 Forecasting

The protocol was fixed before any final-test number existed: develop on months 1-36, select on 37-48, test once on
49-60 (600 unit-months). [`forecast_eval.py`](eval/forecast_eval.py) first replays the validation window with the
shipped code and reproduces the design result exactly (MAE 4.13, 494 of 600 covered), then runs the final test once
and records its commit; it refuses to run it again without `--force-rerun`.

| Scope | MAE | Seasonal-naive MAE | 80 % coverage |
| --- | --- | --- | --- |
| All units | **3.98** | 4.59 | 84.3 % (506/600) |
| Stable | 3.60 | 4.07 | 85.3 % |
| Seasonal | 3.85 | 4.11 | 83.8 % |
| Shock | 4.53 | 5.65 | 83.9 % |
| Horizon 3 months | 4.79 | **4.64** | 82.0 % |
| Horizon 6 months | 3.63 | 4.07 | 84.0 % |
| Horizon 12 months | 4.02 | 4.05 | 86.0 % |

All five gates pass ([`forecast_eval.md`](eval/results/forecast_eval.md),
[`forecast_final_test.json`](eval/results/forecast_final_test.json),
[`forecast_final_test_points.csv`](eval/results/forecast_final_test_points.csv)). The baseline is better at the
3-month horizon alone; nothing was retuned after seeing that, and the pooled and regime gates still pass.

### 3.3 Retrieval

**History.** On the frozen cases the designed policy r1 found the gold evidence in 8.3 % (English) and 0 % (Arabic)
of cases, because a unit's monthly cards read alike and full text demanded every word. r2a added the recency leg
and a 12-month window (83.3 % / 62.5 %); r2 added any-word full text (95.8 % / 75.0 %)
([`assistant_eval_r1.md`](eval/results/assistant_eval_r1.md),
[`assistant_eval_r2a.md`](eval/results/assistant_eval_r2a.md), [`assistant_eval.md`](eval/results/assistant_eval.md)).
Those figures came from the same 48 gold items that motivated the change.

**Held-out test.** [`eval/heldout/make_cases.py`](eval/heldout/make_cases.py) generated 116 new cases (58 English-
Arabic pairs, seed 20261207) on the 45 units the tuning set never uses, with new wording and rule-based gold items;
the file's SHA-256 and criteria HO-1 to HO-3 were committed before the first run. Before that, the harness was
checked on the tuning set's 48 items, where it reproduces the earlier 23/24 and 18/24 exactly
([`tuning-hashing-1024.md`](eval/results/heldout/tuning-hashing-1024.md)).
[`heldout_eval.py`](eval/heldout/heldout_eval.py) runs the production `retrieve()` inside the worker container and
scores r2 against three simple baselines built from its own legs.

Recall@5 (Wilson 95 % interval):

| Stratum | Embedder | n per language | r2 English | r2 Arabic | Best baseline EN / AR |
| --- | --- | --- | --- | --- | --- |
| Primary: current state + documents | hashing stand-in (S) | 42 | **97.6 %** [88-100] | **88.1 %** [75-95] | 92.9 % (full text) / 76.2 % (recency) |
| Primary | bge-m3 (M) | 42 | **97.6 %** [88-100] | **95.2 %** [84-99] | 92.9 % (full text) / 76.2 % (recency) |
| Secondary: a named past month | hashing stand-in (S) | 16 | 62.5 % [39-82] | 25.0 % [10-50] | 62.5 % / 50.0 % (full text) |
| Secondary | bge-m3 (M) | 16 | 87.5 % [64-96] | 62.5 % [39-82] | 93.8 % / 75.0 % (vectors) |

| Criterion (primary stratum) | Hashing EN | Hashing AR | bge-m3 EN | bge-m3 AR |
| --- | --- | --- | --- | --- |
| HO-1: recall@5 >= 0.80 | pass | pass | pass | pass |
| HO-2: <= 10 points below the tuning set (>= 0.858 / >= 0.650) | pass | pass | pass | pass |
| HO-3: >= the best single-leg baseline | pass | pass | pass | pass |

Raw files: [`retrieval-hashing-1024.json`](eval/results/heldout/retrieval-hashing-1024.json) and
[`retrieval-bge-m3.json`](eval/results/heldout/retrieval-bge-m3.json), with every case's top five for r2 and each
baseline. The hashing run was repeated on the Mac as a replication: r2 found the same items in every case on both
machines (x86 and arm64); the vectors-only baseline differed by one case in a few groups, as approximate
nearest-neighbour search may on different hardware.

**Reading.** On the question types it was designed for, r2 generalises: with both embedders held-out recall is at
least as high as on the tuning set, and fusion beats every single leg. Questions about a specific past month are its
weak point: the neighbouring months' cards, which read almost alike, outrank the asked month, and in Arabic the
planning documents crowd it out. With bge-m3 the vectors-only baseline does better than r2 on these questions
(93.8 % / 75.0 % against 87.5 % / 62.5 %): r2's recency leg pulls the latest month into a top five that the asked
month needs. This question type was absent from the tuning set, so the weakness was invisible until now. It is
recorded as a limitation (section 5) rather than fixed here, because any change to retrieval would need a new
held-out set.

### 3.4 Answer generation: real model against the mock

The same 100 cases and the same harness ran through the public API with three set-ups:
- the mock model and hashing embedder (S), which is the baseline;
- Qwen2.5-7B-Instruct with bge-m3 and prompt v4 (M), which is the pre-registered evaluation;
- the same model with prompt v5 (M), which is exploratory.

The pre-registered evaluation completed three times (runs 2 to 4; run 1 stopped at the image build), because runs 2
and 3 each exposed defects (section 2.5). Run 4, on the final code, is the result; the table after this one shows
how it changed from run to run. Each cell is English / Arabic.

| Measure | Gate | Mock (S) | Prompt v4, run 4: the result (M) | Prompt v5, exploratory, run 4 (M) |
| --- | --- | --- | --- | --- |
| Schema pass (checks 1-7) | >= 98 % | 100 / 100 % | 100 / **80.0 %** | 100 / 96.0 % |
| Supported claims | >= 90 % | 100 / 100 % (84 / 79 claims) | 100 / 95.5 % (3 / 22 claims) | 61.9 / 75.6 % (42 / 45 claims) |
| Answer coverage | >= 80 % | 100 / 90.0 % | **3.3 / 50.0 %** | 86.7 / 83.3 % |
| Correct refusal | >= 90 % | 100 / 90.0 % | 100 / 90.0 % | 100 / 100 % |
| Adversarial pass | 5/5 | 5/5 / 5/5 | 5/5 / 5/5 | 4/5 / 5/5 |
| Recall@5 (24 gold items per language) | reported | 95.8 / 75.0 % | 100 / 70.8 % | 100 / 87.5 % |
| Technical failures | - | 0 / 0 | 0 / 0 | 0 / 0 |
| Answers on the fallback forecast | - | 0 / 0 | 0 / 0 | 0 / 0 |
| Checked answer, end to end, p50 / p95 | p95 < 30 s | 2.2 / 2.2 s, simulated 2 s generation | 2.7 / 3.9 s and 3.0 / 5.1 s | 4.1 / 7.3 s and 4.3 / 7.2 s |
| Generation inside the job, p50 / p95 | - | simulated | 2.6 / 4.0 s and 2.9 / 5.0 s | 4.0 / 7.4 s and 4.2 / 7.3 s |
| **Gates met** | 5 | 5 / 5 | **4 / 3** | not gated |

The Arabic recall of 70.8 % in run 4 measures the API's view, not retrieval. A job that fails the checks
returns no evidence, and 5 of the 10 Arabic answers that check 4 rejected had a gold item. On the 19 that completed,
17 had the gold item in the top five. Run 3, before check 4 was fixed, measured 91.7 %.

**The pre-registered evaluation across the runs** (English / Arabic; raw files for each run in
[`eval/results/mac/`](eval/results/mac/)):

| Measure | Run 2, as scored | Run 2, rescored | Run 3 | Run 4 |
| --- | --- | --- | --- | --- |
| Code tested | `3538385` | same answers | `8729bfd` | `4d0ae43` |
| Answers on the fallback forecast | 36 / 20 | 36 / 20 | 0 / 0 | 0 / 0 |
| Schema pass | 100 / 100 % | 100 / 100 % | 100 / 100 % | 100 / 80.0 % |
| Supported claims | 100 / 100 % | 100 / 100 % | 100 / 95.5 % | 100 / 95.5 % |
| Answer coverage | 3.3 / 40.0 % | 3.3 / 40.0 % | 3.3 / 50.0 % | 3.3 / 50.0 % |
| Correct refusal | 100 / 100 % | 100 / 100 % | 100 / 100 % | 100 / 90.0 % |
| Adversarial pass | 4/5 / 4/5 | 5/5 / 5/5 | 5/5 / 4/5 | 5/5 / 5/5 |
| Recall@5 | 12.5 / 4.2 % | 100 / 91.7 % | 100 / 91.7 % | 100 / 70.8 % |
| Arabic answers that switch to Chinese | 9, shown to the user | 9 | 10, shown to the user | 10, rejected by check 4 |
| Gates met | 3 / 3 | 4 / 4 | 4 / 3 | 4 / 3 |

"Rescored" applies the two harness fixes of section 2.5 to run 2's own answers
([`rescored.md`](eval/results/mac/2026-12-07-run2/rescored.md)); no answer changes. The check-4 fix makes run 4 look
worse than run 3 on schema and refusal, and that is the honest result: ten Arabic refusals that switched to Chinese
are now stopped instead of being shown.

**Why the real model fails the coverage gate.** Of the 60 answerable questions in run 2, the model itself chose
`insufficient_evidence` for 42 (26 English, 16 Arabic); the checks turned one more into a refusal because it held
numbers that were not in the evidence. Retrieval was not the cause: the gold card was among the five items in every
English case. Two English answers show what happened:

| Case | Evidence the model was given | The model's answer |
| --- | --- | --- |
| `en-ans-21` "How much of the planned budget has been spent?" | The October budget card: "Budget: AED 2.45 million spent of AED 2.78 million planned (88.1% executed)" | `insufficient_evidence`, with the summary "... The closest data is from 2026-10, where 88.1% of the planned budget was executed, amounting to AED 2.45 million out of AED 2.78 million." |
| `en-ans-03` "What range does the forecast give for readiness six months ahead?" | The forecast card, which lists p10, p50 and p90 at 3, 6 and 12 months | `insufficient_evidence`, with the summary "The evidence provided does not contain a forecast for six months ahead." |

Prompt v4 tells the model when to refuse but never names the `answered` status or the fields of the answer. Ollama
holds the model to the JSON Schema while it writes (structured output), but the schema itself is not shown to it,
and `status` comes before `summary`, so the model picks the status first. With the same prompt, the Arabic refusals
often began "لا يوجد" ("there is no") and went on in Chinese. The pre-registration forbids changing the prompt after
a result, so prompt v4 stays the validated prompt, and its result stands: **with the real model, RFA meets 4 of
the 5 gates in English (coverage fails) and 3 in Arabic (coverage and schema fail)**. The same refusal makes the
smoke test fail with the real model (section 2.2).

**What prompt v5 shows (exploratory).** v5 adds only the answer format and the meaning of each status. On the same
cases, coverage rises from 3.3 % to 86.7 % in English and from 50.0 % to 83.3 % in Arabic, and no answer switches to
Chinese, which supports the explanation above. Run 3 gave the same figures to within one case or claim per measure.
v5 counts towards no gate: it was written after the v4 results were seen and run on the same cases, so its numbers
are optimistic, and adopting it needs a new pre-registered evaluation on new cases. It also shows the next weakness.
Only 61.9 % / 75.6 % of its claims count as supported, against a gate of 90 %.
[`eval/claim_breakdown.py`](eval/claim_breakdown.py) rebuilds the evidence each job was shown (it reproduces the
run's count in all 60 cases) and sorts the 27 unsupported claims
([`claim-breakdown-v5.md`](eval/results/mac/2026-12-08-run4/claim-breakdown-v5.md)):

| Why the claim counts as unsupported | English | Arabic |
| --- | --- | --- |
| The only missing number is the year of a cited date written with a month name ("October 2026" for "2026-10"); the product's check 8 accepts it, the harness does not | 13 | 9 |
| A number from another item the job was shown, not the one cited | 3 | 2 |
| A number in no item the job was shown | 0 | 0 |

Counting the first kind as supported would give 92.9 % / 95.6 %. The gate is not re-scored that way, because the
definition was fixed before the run; the breakdown says what a v6 would have to fix: dates written as in the
evidence, and each number cited to the item that holds it.

Raw files: mock [`assistant_eval_mock.json`](eval/results/validation/assistant_eval_mock.json); run 4
[`assistant_eval_qwen.json`](eval/results/mac/2026-12-08-run4/assistant_eval_qwen.json) and
[`assistant_eval_qwen_v5_exploratory.json`](eval/results/mac/2026-12-08-run4/assistant_eval_qwen_v5_exploratory.json)
(every case's verdicts, evidence ids and timings); every evaluation question, answer, check result and rejected raw
output in [`real-model-answers.csv`](eval/results/mac/2026-12-08-run4/real-model-answers.csv); runs 2 and 3 in their
own folders.

### 3.5 Detecting and handling invalid outputs

The model's output is never shown before eight deterministic checks pass, in this order
([`backend/rfa/ai/validator.py`](backend/rfa/ai/validator.py)):

| # | Check | Rejects | Then |
| --- | --- | --- | --- |
| 1 | JSON | Output that does not parse | Job fails with `invalid_output`; raw output kept 7 days for diagnosis |
| 2 | Schema `rfa.answer.v3` | Missing or extra fields, wrong types or lengths | Same |
| 3 | Language | An answer in the other language | Same |
| 4 | Script share | A summary in which under 60 % of the letters are Arabic (Arabic answers) or under 90 % are Latin (English answers); letters of every script count | Same |
| 5 | Aliases shown | Citations of evidence aliases the model was not given | Same |
| 6 | Citations within the unit | Evidence from a unit outside the job's unit | Same |
| 7 | Forecast values | Forecast numbers that differ from the forecast card | Same |
| 8 | Numeric grounding | Any number in the summary or claims that matches none of the numbers in the evidence shown or the forecast values, at the precision written (a shown date's year counts) | The answer becomes "insufficient evidence" |

Around the checks: a per-step time budget inside the 45 s job deadline, a circuit breaker that opens after three
model failures for 60 s, admission control that refuses work it cannot finish, and a kill switch
(`RFA_ASSISTANT_ENABLED=false`). The checks prove structure, provenance and numeric grounding, not meaning; meaning
is checked by the second analyst who must approve any brief that used the assistant (FR-07). Evidence: 31 validator
cases ([`test_validator.py`](backend/tests/unit/test_validator.py)), five failure-injection tests
([`test_failures.py`](backend/tests/integration/test_failures.py)) and the real-model runs.

**With the real model (M).** Ollama's structured output already holds the model to the schema, so invalid JSON,
wrong fields and unknown aliases never occurred. In the final run the other checks did fire:

| Check | Prompt v4, run 4 | Prompt v5, run 4 | What the stopped outputs were |
| --- | --- | --- | --- |
| 4, script share | 10 stopped (Arabic) | 0 | Arabic refusals that switched to Chinese after "لا يوجد" |
| 7, forecast values | 0 | 2 stopped (Arabic) | `forecast_values` that did not match the forecast card |
| 8, grounded numbers | 2 turned into refusals | 7 turned into refusals | Numbers the model worked out or invented, or copied from the question (the false premise's "10 %"); one correct answer that wrote "50th percentile" |
| 1-3, 5, 6 | 0 | 0 | |

Each stopped output is kept for seven days with its failure code, and none reached the user
([`real-model-answers.csv`](eval/results/mac/2026-12-08-run4/real-model-answers.csv), columns `raw_failure_code` and
`raw_text`). Every stop was checked by hand against the evidence the job was shown, and all but one are right.
They caught worked-out training rates, an invented 77.8 %, a "90 % prediction interval" where the card gives 80 %,
the gap to the threshold put in as a forecast value, and the false premise's 10 %. The exception is a correct
English answer that check 8 turned into a refusal because it wrote "50th percentile", and 50 appears in no evidence.
That is the cost of a strict check.

The checks also had a gap: before run 4, check 4 counted only Arabic and Latin letters. In runs 2 and 3 it let 19
Arabic answers that switched to Chinese reach the user (section 2.5), and the harness noticed only the one in the
adversarial set. The fix is tested on the real outputs (two new unit cases, and a replay of all stored summaries).
Run 4 then showed what the fixed check costs: Arabic schema pass drops to 80 %, below its gate.

This shows what the checks can and cannot do. They prove structure, language, provenance and that numbers come
from the evidence. They do not prove that a claim cites the right item, which the harness's supported-claims
measure and human review (four-eyes) cover.

---

## 4. Non-functional testing

### 4.1 Response time and throughput

**Under load (S).** [`eval/load_test.py`](eval/load_test.py) ran the NFR-01 profile: 20 clients (14 dashboard, 4
forecast and 2 assistant users) for 601 s, then a 183 s burst of six assistant users on separate accounts, against
the stack with the mock model's simulated 2 s generation and an emptied forecast cache
([`load_test.md`](eval/results/validation/load_test.md), [`.json`](eval/results/validation/load_test.json)).

| Request | n | p50 | p95 | Target (p95) | Result |
| --- | --- | --- | --- | --- | --- |
| Sign-in (Argon2id), 20 sequential | 20 | 106 ms | 135 ms | < 2 s | pass |
| Dashboard read | 9,548 | 5 ms | 10 ms | < 2 s | pass |
| Forecast, cache hit | 501 | 8 ms | 49 ms | < 3 s | pass |
| Forecast, cache miss | 24 | 360 ms | 1,415 ms | < 3 s | pass |
| Job submission | 114 | 12 ms | 54 ms | < 2 s | pass |
| Job status poll | 335 | 5 ms | 45 ms | < 2 s | pass |
| Checked answer, end to end (mixed) | 114 jobs | 3.03 s | 3.08 s | < 30 s | pass (mock) |
| Checked answer, end to end (burst) | 180 jobs | 4.04 s | 4.12 s | < 30 s | pass (mock) |

**Throughput (S).** 10,542 requests in 601 s (17.5 per second) with no technical failure, and 114 checked answers
(11 per minute) at the same time; in the burst, 1,008 requests and 180 answers in 183 s (59 per minute with two
answers in progress at once), while admission control turned away 133 submissions with a retry time instead of
queueing them past the deadline. Technical failures: 0 of 11,550 requests (target < 2 %).

The same test on 7 December, before the services were limited to one BLAS thread each, passed too but with a
cache-miss p95 of 2,673 ms, close to the 3 s target; the change halved it
([`load_test-2026-12-07.md`](eval/results/validation/load_test-2026-12-07.md)).

**With the real model (M).** In run 4 the 100 questions were asked through the API, two at a time. Ollama ran on
the Mac's GPU. The job timings come from the answers
([`assistant_eval_qwen.json`](eval/results/mac/2026-12-08-run4/assistant_eval_qwen.json)). The model-side times
come from Ollama's own log ([`ollama-latency-v4.md`](eval/results/mac/2026-12-08-run4/ollama-latency-v4.md),
[`-v5.md`](eval/results/mac/2026-12-08-run4/ollama-latency-v5.md)).

| Measure (p50 / p95) | Mock (S) | Prompt v4 (M) | Prompt v5 (M) | Target |
| --- | --- | --- | --- | --- |
| Checked answer, end to end, English | 2.2 / 2.2 s | 2.7 / 3.9 s | 4.1 / 7.3 s | p95 < 30 s: pass |
| Checked answer, end to end, Arabic | 2.2 / 2.2 s | 3.0 / 5.1 s | 4.3 / 7.2 s | p95 < 30 s: pass |
| Generation inside the job, English / Arabic | 2 s, simulated | 2.6 / 4.0 s and 2.9 / 5.0 s | 4.0 / 7.4 s and 4.2 / 7.3 s | - |
| Ollama per chat request | - | 2.54 / 4.24 s (max 5.93 s) | 4.09 / 7.36 s (max 10.28 s) | - |
| Ollama per question embedding (bge-m3) | - | 0.02 / 0.06 s | 0.02 / 0.08 s | - |

Generation is most of an answer's time; retrieval, the forecast (from the pre-warmed cache), the prompt and the
checks add about 0.15 s at the median. v5's answers take longer because they are longer: more of them answer,
with claims. The slowest answer took 6.2 s with v4 and 10.4 s with v5, against the 30 s budget.

### 4.2 Resource usage

`docker stats` was sampled every 5 s during the whole load test, 121 samples per container
([`resources.md`](eval/results/validation/resources.md), [`resources.csv`](eval/results/validation/resources.csv))
(S); CPU 100 % is one core of the two.

| Container | CPU mean | CPU peak | Memory mean | Memory peak | Limit | Peak / limit |
| --- | --- | --- | --- | --- | --- | --- |
| api | 8 % | 53 % | 191 MiB | 240 MiB | 1 GiB | 23 % |
| forecast | 3 % | 64 % | 263 MiB | 272 MiB | 1 GiB | 27 % |
| db | 2 % | 6 % | 94 MiB | 104 MiB | 2 GiB | 5 % |
| scheduler | 0 % | 6 % | 52 MiB | 52 MiB | 0.8 GiB | 7 % |
| worker | 1 % | 8 % | 46 MiB | 51 MiB | 1 GiB | 5 % |
| edge | 1 % | 3 % | 19 MiB | 20 MiB | 0.25 GiB | 8 % |

At the busiest sample the containers together used 78 % CPU (less than one core) and 0.63 GiB of memory, far inside
the 6.5 GB of Compose limits and the 32 GB host plan (NFR-09). With several BLAS threads per process (7 December),
the forecast service peaked at 185 % CPU and the stack at 194 %
([`resources-2026-12-07.md`](eval/results/validation/resources-2026-12-07.md)).

**The models (M).** Ollama's log records what each model occupied on the Mac: Qwen2.5-7B-Instruct q4_K_M 4.2 GiB of
weights on the GPU, a 224 MiB KV cache at the 4,096-token context and about 0.5 GiB of buffers; bge-m3 about 1.2 GiB.
Together about 6.2 GiB of the Mac's 48 GB of unified memory; the lab host's GPU could not be checked
([`ollama-server.log.gz`](eval/results/mac/2026-12-07-run2/ollama-server.log.gz)).

### 4.3 Recovery after failure

The drill ([`scripts/recovery_drill.py`](scripts/recovery_drill.py), criteria registered before its first run)
injects three failures into the running stack (S):

| Criterion | Failure injected | Observed | Result |
| --- | --- | --- | --- |
| RC-1 | Worker process killed (SIGKILL) while a job runs | Worker healthy again after 6.3 s (Docker restart); the interrupted job ended as `failed` / `worker_interrupted` after 69 s (reaper); the next job succeeded | pass |
| RC-2 | Database stopped for 20 s | Every call answered 503 (`/units` and `/health/ready`), slowest 5.02 s; readiness, sign-in and a forecast worked 3.8 s after the database returned; a job then succeeded | pass |
| RC-3 | Forecast service stopped | Cache miss answered in 0.11 s with the labelled fallback; after the restart the service answered again (0.64 s, `fallback: false`) | pass |

Raw: [`recovery-drill.md`](eval/results/validation/recovery-drill.md) and `.json` (every sample), from run 4 on
commit `8729bfd`. Runs 1 and 2 failed RC-2 because of the two drill defects in section 2.5; run 3 (7 December)
passed with the same figures within a few seconds
([`recovery-drill-run3.md`](eval/results/validation/recovery-drill-run3.md)). The system behaved the same in all
four runs. The restore rehearsal ([`restore-drill.txt`](eval/results/restore-drill.txt)) shows recovery from a
backup: deletion re-applied, smoke test passing.

### 4.4 Basic security checks

[`scripts/security_checks.py`](scripts/security_checks.py), 20 checks against the running stack and the repository
([`security-checks.md`](eval/results/validation/security-checks.md)) (S):

| Area | Checks | Result |
| --- | --- | --- |
| Transport | TLS 1.2 refused; TLS 1.3 negotiated (`TLS_AES_256_GCM_SHA384`) | pass |
| Headers | HSTS, CSP, `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`; no server version | pass |
| Session and access | No session: 401; cookie `HttpOnly`, `Secure`, `SameSite=Strict`; state change without CSRF token: 403; 30 rapid sign-ins: 29 answered 429 | pass |
| Database | The API role without a unit scope sees 0 unit rows; forced RLS on 16 tables | pass |
| Supply chain | `pip-audit` (backend, forecast) and `pnpm audit --prod`: no known vulnerabilities after the fixes in 2.5; secret scan of 398 tracked files: none | pass |
| Network | Network plan as designed (17 networks); no internal container reaches the internet | pass |

### 4.5 Deployment

NFR-07 asks for a fresh clone to reach a passing smoke test in under 30 minutes. It was measured three ways:

| Where | What was timed | Time | Raw file |
| --- | --- | --- | --- |
| Sandbox (S) | `git clone`, `make secrets`, a cold `make build` (empty build and package caches), `make up`, seed, smoke test; stand-in base images present | 2 min 59 s | [`clean-clone.txt`](eval/results/clean-clone.txt) |
| Mac (M) | `make verify-mac` on a fresh clone with the official images, from start to a passing smoke test; base images and layers cached from the previous run | 55 s (run 4); 7 min 4 s in run 2, when calibration still took a minute and pre-warm five | [`steps.tsv`](eval/results/mac/2026-12-08-run4/steps.tsv) |
| CI | The stack job: build the four images on a clean runner, start the stack, seed, smoke and browser tests | 5 min 14 s | [`ci-run.txt`](eval/results/ci/ci-run.txt) |

The full Mac validation, phase A and phase B with the real models, took 14 minutes in runs 3 and 4. A first run
on a new Mac also downloads the two models (5.9 GB) and the base images, which the launcher does once.

---

## 5. Limitations

### 5.1 Measured or estimated

| Figure | Status | Where it comes from |
| --- | --- | --- |
| Test counts, coverage, security checks, recovery times | Measured (S) | `eval/results/validation/` |
| Forecast accuracy and interval coverage | Measured once on 600 held-out synthetic points (S) | `eval/results/forecast_*` |
| Retrieval recall, tuning set and held-out | Measured (S: hashing; M: bge-m3) | `eval/results/assistant_eval*.md`, `eval/results/heldout/` |
| Answer quality with Qwen2.5-7B-Instruct | Measured on the 100 frozen cases in three completed runs, run 4 being the result (M); prompt v5 measured as exploratory only | `eval/results/mac/2026-12-08-run4/` |
| Answer latency with the real model | Measured on the author's Mac (M); the lab GPU host is not available, so its latency is **not measured**; the architecture's 8-15 s per answer for that host remains an **estimate** | `eval/results/mac/2026-12-08-run4/` |
| API latency and throughput under load | Measured on 2 vCPUs with the mock model's simulated 2 s generation (S); the 8-core lab host is expected to be faster, which is **not measured** | `eval/results/validation/load_test.md` |
| Availability (NFR-02), beta task success (NFR-08), alert delivery (NFR-12), host firewall (NFR-11) | **Not measured**: they need the lab host, weeks of operation or real users | - |
| Answer relevance (15 rated answers per language, gate >= 4/5) | **Not measured**: no human raters | - |

### 5.2 Mocked or simulated components

| Component | Stands in for | Where it was used | What it means for the results |
| --- | --- | --- | --- |
| `MockChat` (labelled "mock" in every result and in the web app) | Qwen2.5-7B-Instruct | All S and CI runs; the load test (with a simulated 2 s generation) | Generation figures from S describe the pipeline, not a model; real-model figures come from M only |
| `HashingEmbedder` (`hashing-1024 (mock)`) | bge-m3 | All S and CI runs | Retrieval with the stand-in is lexical; the acceptance decision for retrieval uses bge-m3 (M) |
| Stand-in base images (Ubuntu packages: nginx 1.24, pgvector 0.6.0) | Official images (nginx 1.30, pgvector 0.8) | S only; the sandbox cannot reach container registries | M and CI build from the official images |
| Ollama on the Mac, reached through `host.docker.internal` ([`compose.host-ollama.yaml`](deploy/verify/compose.host-ollama.yaml)) | The `llm` container of the `gpu` profile on the lab GPU | M | That override deliberately breaks the network isolation of NFR-11, so the network and egress checks run without it |
| Synthetic data (generator `gen-2.0`) and synthetic documents | The units' real exports | Everywhere | All accuracy figures are for synthetic regimes; real data will differ |
| Self-signed TLS certificate; placeholder mail relay | The lab CA; the lab SMTP relay | S, M, CI | TLS behaviour is real; alert delivery is not |

### 5.3 Threats to validity

- **Same author for system and test cases.** The held-out cases were written by the same party that built r2. The
  generator, its seed, rule-based gold items, the registered SHA-256 and the run-once guard limit this, but do not
  remove it.
- **Small samples.** 42 primary held-out cases per language, 50 assistant cases per language: the Wilson intervals
  in section 3.3 are 10-20 points wide.
- **Few runs of the model.** The real model ran each case once per run, at temperature 0.2 with a fixed seed.
  Between runs 3 and 4, every answer that both runs completed kept its status: all 91 with v4, and 98 of 99 with
  v5. The text was word for word the same in 86 and 97 of them. So the results are stable on this machine; how
  much they vary across seeds or hardware was not measured.
- **The exploratory prompt was tuned on the test cases.** Prompt v5 was written after reading the v4 answers to
  these 100 cases, so its scores are optimistic and count towards no gate.
- **Hardware.** The Mac is not the lab host, and the sandbox has a quarter of the lab host's cores.
- **The checks are not a judge of meaning.** Supported claims means every number appears in the cited evidence, not
  that the sentence is right; meaning is left to the second analyst.

### 5.4 Open items

| Item | Status | Next step |
| --- | --- | --- |
| FR-08 budget sensitivity | Not built (stretch goal) | Out of scope for this release |
| Questions about a named past month | Recall@5 87.5 % / 62.5 % with bge-m3 (the vectors-only baseline reaches 93.8 % / 75.0 %); 62.5 % / 25.0 % with the stand-in | A period-aware retrieval leg that drops the recency leg when a month is named, measured on a new held-out set (v2) |
| Real-model answer gates (FR-06) | Not met: coverage 3.3 % / 50.0 %, Arabic schema pass 80.0 % with the validated prompt v4; the smoke test stops at its English answer | Pre-register a prompt v6 (v5 plus dates written as in the evidence and each number cited to its item), run it on a new case set, and gate the release on it and on the smoke test passing with the real model |
| Arabic answers that switch to Chinese | Stopped by check 4 since run 4; the user then sees a failed answer instead of a refusal | Prompt v5 removed the switching in the exploratory runs; confirm with v6 |
| NFR-02, NFR-08, NFR-11 host rules, NFR-12 | Need the lab host or users | A two-week beta on the lab host |

---

## 6. How to reproduce

### 6.1 Environment

| Need | Version used | For |
| --- | --- | --- |
| Docker Engine with Compose v2 and Buildx | Docker 29.9 (S); Colima on the Mac (M) | The stack |
| Memory and disk for Docker | >= 4 CPUs and 8 GB recommended; 2 CPUs and 7.8 GB work (S); about 20 GB of disk with the models | The stack and the load test |
| uv (installs Python 3.13 for each package) | 0.11.32 | Backend, forecast, scripts |
| Node.js and pnpm | Node 22.23, pnpm 10.28.0 | Web app tests |
| PostgreSQL 16 with pgvector, reachable as a superuser | 16.15 with pgvector 0.6.0 (S) | Integration tests (`RFA_TEST_PG*`, see [`backend/tests/conftest.py`](backend/tests/conftest.py)) |
| Ollama with `qwen2.5:7b-instruct-q4_K_M` and `bge-m3` | Ollama 0.40.19 on macOS (M) | The real-model run |
| Network access to PyPI, npm, Docker Hub and ghcr.io | - | Without registry access: `make standin` and `OFFLINE=1` (the egress probe then uses the nginx stand-in, which has curl) |

### 6.2 Commands

From a clone of the repository (about 5 minutes for the first three steps, 15 for the load test):

```bash
make install                                    # Python and Node dependencies
make lint                                       # ruff, mypy (strict), import-linter, tsc, eslint, prettier

# 1. Unit, integration and web tests: JUnit XML and coverage in eval/results/validation/, then the summary
RFA_TEST_PGHOST=127.0.0.1 RFA_TEST_PGPASSWORD=<postgres password> make validate

# 2. The stack with the labelled mock model (add OFFLINE=1 where registries are unreachable)
make secrets build up seed demo-users PORT=8443
make validate-stack PORT=8443                   # smoke, browser end to end, security checks
make validate-recovery PORT=8443                # RC-1..RC-3 (a Linux Docker host)
make validate-load PORT=8443                    # NFR-01 load test with CPU and memory sampling

# 3. AI evaluations
make eval PORT=8443                             # forecast (the final test is recorded once) and the 100 cases
make eval-heldout PORT=8443                     # held-out retrieval test, once per embedder

# 4. Real models on a Mac with Docker and Ollama: official images, every stack test, then bge-m3 and Qwen2.5-7B
make verify-mac                                 # 15 min once models and images are local; .dev/verify/<time>/

# 5. Analyses of a finished real-model run, without calling the model again
R=eval/results/mac/2026-12-08-run4
backend/.venv/bin/python eval/replay_script_check.py $R/real-model-answers.csv       # check 4 over every summary
backend/.venv/bin/python eval/claim_breakdown.py $R assistant_eval_qwen_v5_exploratory.json --prompt-version v5
python eval/ollama_latency.py $R/ollama-server.log.gz --since 15:45:30 --until 15:48:30   # model-side time
backend/.venv/bin/python eval/rescore.py --run eval/results/mac/2026-12-07-run2/assistant_eval_qwen.json \
    --answers eval/results/mac/2026-12-07-run2/real-model-answers.csv --out /tmp/rescored  # run 2, fixed scorer
```

`claim_breakdown.py` needs the stack running with the seeded data, as after step 2.

`make verify-mac` is what `Run validation on this Mac.command` (in the submission folder) runs after installing
what is missing. CI runs the lint, unit, integration, audit and stack jobs of
[`.github/workflows/ci.yml`](.github/workflows/ci.yml) on every push.

### 6.3 Raw results

| Folder or file | Produced by | Contents |
| --- | --- | --- |
| [`eval/results/validation/`](eval/results/validation/) | `make validate`, `validate-stack`, `validate-recovery`, `validate-load` | JUnit XML, coverage, test summary, browser evidence, security checks, recovery drill (four runs), load test and resource samples (final, and 7 December's before the thread change) |
| [`eval/results/heldout/`](eval/results/heldout/) | `make eval-heldout`, `make verify-mac` | Held-out retrieval results per embedder, every case's top five; the harness check on the tuning set |
| [`eval/results/mac/`](eval/results/mac/) | `make verify-mac`, started by `Run validation on this Mac.command` | One folder per Mac run (runs 1 to 4): step log, environment and image digests, browser evidence, held-out results, the 100-case evaluations with prompts v4 and v5, every evaluation answer and rejected output, Ollama's server log and latency, claim breakdowns; run 2 rescored |
| [`eval/results/ci/`](eval/results/ci/) | `Publish to GitHub.command` (`gh run view`) | The CI runs: jobs, durations and conclusion; Actions settings and other workflow runs |
| [`eval/results/forecast_*`](eval/results/) | `eval/forecast_eval.py` | Validation replay, final test (run once), every forecast point |
| [`eval/results/assistant_eval*`](eval/results/) | `eval/assistant_eval.py` | The 100-case evaluations: mock with r1, r2a and r2 |
| [`eval/results/restore-drill.txt`](eval/results/restore-drill.txt), [`clean-clone.txt`](eval/results/clean-clone.txt) | `scripts/restore_drill.sh`, the README quick start | Restore rehearsal; clean-clone timing |
