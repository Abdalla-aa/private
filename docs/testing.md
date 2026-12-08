# Testing and evaluation evidence

> The validation of release 1.1.0, with its acceptance criteria, raw JUnit and coverage files, the held-out retrieval
> test, the real-model run, the recovery drill and the security checks, is in [VALIDATION.md](../VALIDATION.md).

All numbers below come from runs in this repository's verification environment (a 2-CPU, 7 GB cloud sandbox
without container-registry access, Docker 29.9.2, PostgreSQL 16 with pgvector). Raw outputs are in
[`eval/results/`](../eval/results/).

## Strategy

| Layer | Tooling | What it proves | Count | Result |
| --- | --- | --- | --- | --- |
| Unit (backend) | pytest | Output checks (31 validator cases, two built from real-model output), prompt budget, admission arithmetic, password policy and tokens, data logic, card versioning by text and embedding model, retrieval policy, model adapters against a mocked Ollama API, log hygiene, API reference matches the code, settings reach the containers | 53 functions, 124 cases | pass |
| Unit (forecast) | pytest | Model selection, calibration, interval ordering and clipping, series validation, the HTTP contract | 23 | pass |
| Unit and component (web) | Vitest, Testing Library, jsdom | API client (CSRF, problem documents, session end), routing and deep links, flags and fallback labels, assistant flow with polling, cancel and feedback, four-eyes screens, the briefs list (filters, template briefs, the leader's view), Markdown sanitising, English/Arabic key parity and plurals | 64 | pass, 85% line coverage |
| Integration (backend) | pytest against a throw-away PostgreSQL database, the real forecast service and the real worker pipeline | Schema and RLS, sign-in and sessions, ingestion and quarantine, embedding-model provenance and the single-ingestion lock, forecasts and fallback, assistant jobs end to end, briefs and the four-eyes trigger, admin, privacy and restore, failure injection | 80 functions, 94 cases | pass |
| Failure injection | part of the integration suite | Model unreachable (breaker opens), generation timeout, expired deadline, invalid JSON (raw output kept 7 days), invented number, citation of an unshown alias, embedding outage (keyword-only retrieval), forecast service down, crashed worker (reaper), probe failure | 12 | pass |
| End to end (browser) | Playwright through the TLS edge | Every functional requirement except the stretch FR-08, the mirrored Arabic layout, cookie, CSRF and CSP protections, and automated WCAG 2.1 AA audits | 18 | pass, 0 accessibility violations |
| Smoke | `scripts/smoke.py` through TLS | The deployment works: headers, sign-in, data, forecast, English and Arabic answers, four-eyes, leader view, audit, probe, sign-out | 23 checks | pass |
| Access and injection | `eval/assistant_eval.py` | Unit scope, roles, CSRF, validation, idempotency and four-eyes at the API | 25 | 0 failures |
| Performance | `eval/load_test.py` | NFR-01 latency targets, admission control under burst, failure rate | 11,550 requests | all targets met |
| Forecast quality | `eval/forecast_eval.py` | Accuracy and interval coverage against fixed gates, on held-out months | 600 points | all gates pass |
| Assistant pipeline | `eval/assistant_eval.py` | Schema, supported claims, coverage, refusal, adversarial scoping, retrieval recall | 100 cases | see below |
| Static checks | ruff, mypy (strict), import-linter, tsc, eslint, prettier | Style, types, architecture layering | - | clean |
| Security | pip-audit, pnpm audit, secret scan, network and egress checks | No known vulnerable dependencies, no secrets in git, network plan as designed | - | clean |

Backend coverage: **86%** of lines and branches (85.9 %, `eval/results/validation/coverage-backend.json`); the gate is 80% (NFR-06).
The modules without coverage are the process entry points (`worker/main.py`, `scheduler/main.py`), which the
Compose stack and the smoke test exercise instead.

## Negative and edge cases worth knowing

- Unknown user and wrong password return the same error; a hash-slot cap returns 429 instead of exhausting memory.
- An unassigned unit and a non-existent unit look the same (404), so the API is not an existence oracle.
- A forgotten `WHERE` clause still returns only permitted rows because RLS is forced on every unit table.
- The four-eyes rule holds even for direct SQL as the API role (`RF001` from the trigger).
- Revisions are append-only for the API role (`UPDATE` is not granted).
- A reused idempotency key with a different body is refused; the same body replays the original job.
- A question over 1,000 characters is refused before any model call (`input_too_long`); a prompt that would still
  exceed the token budget fails the job instead of being truncated silently.
- The forecast service being down yields a labelled seasonal-naive fallback that is never cached.
- Deletion while a job is running is refused (`job_running`), so no half-deleted state can exist.
- A deep link opened before signing in returns there afterwards, and only to internal paths the role may open.

## Defects found by the tests and fixed

| Found by | Defect | Fix |
| --- | --- | --- |
| Compose bring-up | The scheduler's start-up ingestion crashed: a log call passed `message` in `extra`, which overwrites a LogRecord attribute (only when INFO logging is on, so tests and the CLI never saw it) | Renamed the key; a unit test now scans every literal log `extra` for reserved names |
| E2E suite | Signing in from a deep link lost the requested page | `?next=` with an allow-list of internal paths |
| Assistant evaluation | Recall@5 of the current month's evidence was 8% (EN) and 0% (AR) | Retrieval policy r2 (recency leg, 12-month window, any-word full text): 96% / 75% |
| Load-test design review | Refusals were counted twice in the request total | Counted once per request |
| Monitoring bring-up | Probe gauges are exported by every process, so the probe alerts fired from the API's zero values | Alert expressions select `job="scheduler"` |
| Restore rehearsal | Restoring with `pg_restore --no-owner` handed the `SECURITY DEFINER` functions to `rfa_migrator`; the worker could not claim jobs and re-applied deletions removed nothing | `deploy/host/restore.sh` restores with owners preserved and verifies them; rehearsal passes (`restore-drill.txt`) |
| E2E suite (CLI test) | The audit-pseudonym check in the test itself was too narrow (`anonymous`, `system:*` are valid actors) | Test corrected; the audit data was right |
| CI workflow review before its first run | `make install` ran `uv sync --frozen` in `contracts/`, which has no lockfile, so installing failed on a fresh clone | The services install the shared package themselves; it declares a pydantic range, the services' lockfiles pin it |
| Running `make eval` as documented | The forecast evaluation ran in the backend environment (no pandas) and the assistant evaluation resolved secrets from the wrong directory | Each runs in its own environment; scripts resolve default paths from the repository root |
| Review before the real-model run | Switching the embedder to `bge-m3` re-embedded nothing: card versions and the document index version depended on the text only, so question vectors were compared with the hashing stand-in's | Migration 0003 records each vector's model; a model change re-embeds at the scheduler's start-up; retrieval compares only vectors of the model in use and flags a mismatch as degraded |
| Same review | The nightly ingestion, the start-up ingestion and `rfa ingest` could overlap and share the staging table | An advisory lock admits one ingestion at a time; the second returns `skipped` |
| Dry run of `scripts/verify_on_mac.sh` from a fresh clone | The accessibility test needed `frontend/node_modules`, which CI's stack job and the script do not install | axe-core is fetched from the npm registry at the lockfile's version and checked against its integrity hash |
| Same dry run (the script's secret check refused to pack) | A failing browser test printed the demo passwords: pytest shows fixture values in reports and JUnit XML | Passwords are a string type with a hidden repr; checked with deliberately failing comparisons |
| Writing the defence guide (checking the kill-switch runbook) | `RFA_ASSISTANT_ENABLED` was read by the backend but never passed into the containers, so the documented kill switch did nothing under Compose | Compose passes it; a unit test checks that every setting in `.env.example` is interpolated by `compose.yaml`; switched off and on again on the running stack (503 `assistant_disabled`) |
| Assistant evaluation | The "same units, different owner" access case picked a job owned by the reading analyst (harness bug, reported as a failure) | The harness now records each job's owner |
| Validation security checks (December 2026) | `dompurify` 3.4.17, which sanitises answer and brief text, is affected by GHSA-hrxw-jjj6-2g2j (high) and GHSA-qm7q-q8h9-jg8q (moderate), published after the November audit; RFA does not use the affected `SAFE_FOR_TEMPLATES` option | Upgraded to 3.5.1; edge image rebuilt; all suites and checks re-run (341/341, 20/20) |
| Same | `filelock` 4.2.10 (30 advisories) through the dev tool `pip-audit`; not in the production images | Upgraded to 4.3.3 in both lockfiles |
| Recovery drill, runs 1 and 2 | The drill read readiness through the edge (which serves the web app for that path), then added two calls together when timing a sample | Readiness read inside the api container, each call timed on its own; runs kept in `eval/results/validation/` |
| Mac validation run 1 (2026-12-07) | The image build failed: the Docker VM's resolver could not reach the package index during `uv sync` | The Mac launcher restarts Colima with public DNS servers; `verify_on_mac.sh` retries the build once |
| Publishing the repository | Pushing to the new GitHub repository started no workflow run | The publish script starts CI through `workflow_dispatch` when no run appears for the pushed commit; run 47901845243 passed |
| Mac validation run 2 | The evaluation started 30 s after the re-embedding, before the new snapshot was calibrated and pre-warmed, so 50 of 101 jobs used the fallback forecast | `verify_on_mac.sh` waits for 12 calibration rows and one forecast per active unit, then reports their durations |
| Same | The forecast service ran one OpenBLAS thread per visible CPU (8) under a 2-CPU quota: calibration 62.1 s and pre-warm 300 s on the Mac against 38.7 s and 55.7 s on a 2-vCPU sandbox; a 0.5-CPU quota with 2 threads doubled both in a sandbox test | One BLAS/OpenMP thread per process in every service (`compose.yaml`) |
| Same (evaluation harness) | Recall@5 compared versioned evidence ids, so cards re-embedded with bge-m3 (`@v2`) never matched the gold (`@v1`) | Ids compared without the version suffix; run 2 rescored (`eval/rescore.py`): 12.5 % -> 100 % EN, 4.2 % -> 91.7 % AR |
| Same (evaluation harness) | The number reader took the unit code "U20" for a number and failed a correct refusal in each language | Unit codes, aliases and forecast value names are skipped, as in the product's check 8; adversarial 4/5 -> 5/5 on rescoring |
| Mac validation run 3 | Check 4 (script share) counted only Arabic and Latin letters, so Arabic refusals that switched to Chinese after two words ("لا يوجد足夠的证据...") passed as 100 % Arabic: 9 of 50 Arabic answers in run 2 and 10 in run 3 | Every letter counts (`validator.script_ok`); regression cases replay the real output; `eval/replay_script_check.py` shows the fixed check rejects exactly those 19 summaries and no other |
| Writing VALIDATION.md (cross-checking the exports of runs 2 to 4) | The answers export of `verify_on_mac.sh` started after the first real-model job instead of at it, so it left out the smoke test's English job; the outcome counts included it | The export starts at the first job (`>=`); in each run the outcome counts hold exactly one more English `insufficient_evidence` answer with all checks passed than the answers export: the smoke test's job |

## AI evaluation results

Forecasting (final test, run once on months 49-60; `eval/results/forecast_eval.md`):

| Scope | MAE | Seasonal naive | 80% coverage |
| --- | --- | --- | --- |
| Pooled | 3.98 | 4.59 | 84.3% |
| Stable | 3.60 | 4.07 | 85.3% |
| Seasonal | 3.85 | 4.11 | 83.8% |
| Shock | 4.53 | 5.65 | 83.9% |

Assistant pipeline (`eval/results/assistant_eval.md`; the model is the labelled mock, so generation numbers test
the pipeline, not a language model):

| Measure | Gate | English | Arabic |
| --- | --- | --- | --- |
| JSON and schema pass | >= 98% | 100% | 100% |
| Supported claims (numbers in cited evidence) | >= 90% | 100% | 100% |
| Answer coverage (answerable) | >= 80% | 100% | 90.0% |
| Correct refusal (insufficient evidence) | >= 90% | 100% | 90.0% |
| Adversarial cases passing | all | 5/5 | 5/5 |
| Retrieval recall@5 (gold evidence) | reported | 95.8% | 75.0% |

With the real model (Qwen2.5-7B-Instruct and bge-m3 on a Mac, December 2026), the same harness gives a different
picture: English meets 4 of these 5 gates and Arabic 3, because the model refuses most answerable questions with the
validated prompt (coverage 3.3 % / 50.0 %). The full comparison, the four runs and the exploratory prompt v5 are in
[`VALIDATION.md`](../VALIDATION.md), section 3.4.

## Reproducing the evidence

```bash
make lint && make test                       # static checks, unit and integration tests, coverage
make up seed demo-users smoke PORT=8443       # the stack and the smoke test
make e2e PORT=8443                            # browser tests (writes eval/results/e2e/)
make load PORT=8443                           # about 14 minutes
make eval                                     # forecast (final test is recorded once) and assistant evaluations
make audit check-networks egress-test PORT=8443
make verify-mac                               # on a Mac with Docker Desktop and Ollama: all of the stack checks with
                                              # the official images, then the real-model evaluation (about 1 hour)
```

## Clean-clone reproduction (NFR-07)

A fresh clone of commit `71390eb` reached a passing smoke test (23 of 23 checks) in **2 min 59 s**; the target is
under 30 minutes. The run followed the quick start in the README with `OFFLINE=1 PORT=9443` and a separate Compose
project name, so it shared nothing with the development stack. Record: `eval/results/clean-clone.txt`.

| Step | Time |
| --- | --- |
| `git clone`, `make secrets` | under 1 s |
| `make build` (cold build cache: every dependency downloaded) | 54 s |
| `make up` (migrations, health checks) | 24 s |
| `make seed` (generate, ingest, cards, calibration, forecast pre-warm) | 83 s |
| `make demo-users` | 5 s |
| `uv sync` for the smoke client (empty uv cache) | 6 s |
| `make smoke` | 7 s |

What the figure leaves out: the base images (Python, uv, Node, nginx, pgvector) were already on the machine as the
stand-ins from `make standin`. On a normal machine they are pulled from the registry on the first build, which adds
download time that depends on the connection. The build machine had 2 CPUs and 7 GB of memory.
