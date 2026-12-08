# RFA: AI-Enabled Strategic Readiness Forecasting and Planning Assistant

RFA helps planning analysts see where asset readiness is heading and turn that into a reviewed brief. For each unit
an analyst is assigned, it shows five years of readiness history, a 3-, 6- or 12-month forecast with an 80%
prediction interval and its provenance, and an in-app flag when the interval falls below the unit's threshold.
Analysts can ask questions in English or Arabic; answers cite the unit's evidence and are checked before anyone
sees them, or the assistant says the evidence is not enough. An answer can become a brief that a second analyst
must approve before a leader sees it.

![Unit page: readiness history, forecast interval and threshold](docs/images/unit-page.png)

> **All data is synthetic.** A deterministic generator produces 50 units x 60 months of readiness, budget,
> maintenance and personnel exports (`rfa generate`). No real unit, person or organisation is represented.
>
> **The assistant runs on a labelled mock model unless a GPU is present.** Without Ollama, answers come from a
> deterministic template that fills in the retrieved evidence. Every such answer, brief and screen says so
> ("Template answer from the mock model (no AI)"). With the `gpu` profile the same pipeline calls
> `qwen2.5:7b-instruct-q4_K_M` through Ollama. See [What is real and what is simulated](#what-is-real-and-what-is-simulated).

> **Validation.** [VALIDATION.md](VALIDATION.md) sets out the acceptance criteria and traces every requirement to its
> tests and raw results, including the real-model run and the held-out retrieval test.

## Contents

- [Quick start](#quick-start)
- [What is real and what is simulated](#what-is-real-and-what-is-simulated)
- [Using the system](#using-the-system)
- [Configuration](#configuration)
- [Tests and evaluation](#tests-and-evaluation)
- [Development without Docker](#development-without-docker)
- [Troubleshooting](#troubleshooting)
- [Repository layout](#repository-layout)
- [Documentation](#documentation)

## Quick start

Requirements: Docker Engine 24+ with Compose v2, GNU make, OpenSSL, and [uv](https://docs.astral.sh/uv/) 0.11+
for the smoke test. About 4 GB of free memory and 6 GB of disk.

```bash
git clone <repository-url> rfa && cd rfa
make secrets        # random passwords and tokens in ./secrets, plus a self-signed TLS certificate
make build          # builds rfa-backend, rfa-forecast and rfa-edge (about 5 minutes the first time)
make up             # db -> migrate -> api, worker, scheduler, forecast -> edge; waits until all are healthy
make seed           # generates the synthetic exports, ingests them, creates the availability-probe account
make demo-users     # creates demo accounts; their passwords are written to secrets/demo-accounts.txt
cd backend && uv sync --frozen && cd ..   # once, for the smoke test's HTTP client
make smoke          # 23 checks through TLS: sign-in, forecast, English and Arabic answers, four-eyes, audit
```

Open <https://localhost> (accept the self-signed certificate) and sign in with an account from
`secrets/demo-accounts.txt`:

| Account | Role | Units | Use it to |
| --- | --- | --- | --- |
| `analyst.a`, `analyst.b` | Analyst | U01, U02, U03, U12, U35 | Read forecasts, ask questions, write and approve each other's briefs |
| `analyst.c` | Analyst | U20 | See that other units are invisible |
| `leader` | Leader | U01, U02, U03, U12, U35 | Read approved briefs only |
| `admin` | Administrator | none | Data-quality page; everything else through `rfa admin` |

Port 443 busy? Use `make up PORT=8443` (and the same `PORT=` on `seed`, `smoke` and `e2e`).

**No access to a container registry?** `sudo make standin` builds local stand-ins for the public base images from
Ubuntu packages (see [deploy/offline](deploy/offline/build-standin-images.sh)); then add `OFFLINE=1` to every make
command. This is how the stack was verified in a sandbox without registry access. The stand-ins use nginx 1.24 and
pgvector 0.6.0 from Ubuntu instead of nginx 1.30 and pgvector 0.8; nothing in RFA depends on the difference.

**With an NVIDIA GPU:** set `RFA_LLM_MODE=ollama` and `RFA_EMBED_MODE=ollama` in `.env`, then
`docker compose --profile gpu up -d` and `make pull-models`. Embeddings change from the hashing stand-in to
`bge-m3`. Every stored vector records its model, so the scheduler re-embeds the cards and documents when it
starts with a new model (a few minutes; until then answers use keyword and recency retrieval and are flagged as
degraded). `make reembed` does the same on demand.

## What is real and what is simulated

| Part | In this repository | Notes |
| --- | --- | --- |
| Data | **Synthetic** (generator `gen-2.0`, seed 20261006) | Readiness is identical, draw for draw, to the design-time dataset, so evaluation results are comparable. Six invalid rows are injected on purpose to exercise quarantine. |
| Forecasting | **Real** (statsmodels ETS + seasonal naive, policy `auto-cv-v2`) | Final test run once on the held-out months 49-60: MAE 3.98 vs 4.59 for seasonal naive, 80% coverage 84.3%; all gates pass ([results](eval/results/forecast_eval.md)). |
| Retrieval | **Real**, with a stand-in embedder by default | Hybrid retrieval (vector + English/Arabic full text + ids, reciprocal-rank fusion). Without a GPU, embeddings come from a deterministic hashing embedder (`hashing-1024 (mock)`) instead of `bge-m3`. With `bge-m3` on the author's Mac, held-out recall@5 is 97.6 % (English) and 95.2 % (Arabic) ([VALIDATION.md](VALIDATION.md), section 3.3). |
| Language model | **Mock by default; real with the `gpu` profile** | `MockChat` builds a schema-valid answer from the retrieved evidence by keyword rules. It is labelled everywhere. `OllamaChat` (JSON-schema output, seed, deadlines) is the production adapter, tested against a mocked Ollama API and run with Qwen2.5-7B-Instruct on the author's Mac: 4 of the 5 answer gates in English and 3 in Arabic, because the model refuses most answerable questions with the validated prompt ([VALIDATION.md](VALIDATION.md), section 3.4). |
| Output checks | **Real** | Eight checks (JSON, schema, language, script ratio, citations only of evidence shown, evidence from the job's unit only, forecast values, numbers grounded in the cited evidence) run on every answer, mock or not ([validator](backend/rfa/ai/validator.py)). |
| Security controls | **Real** | Argon2id with a concurrency cap, opaque sessions, CSRF, PostgreSQL row-level security, four-eyes trigger, TLS 1.3, strict CSP, internal networks. |
| Monitoring | **Real configuration, verified with stand-in images** | Prometheus scrapes all seven targets and evaluates the alert rules; Alertmanager's SMTP relay is a placeholder (`deploy/monitoring/alertmanager.yml`). |
| Host hardening | **Scripts provided, not exercised** | Disk encryption, the host egress firewall (`deploy/host/egress-rules.sh`) and backups to the lab NAS belong to the lab host and could not be run in the verification sandbox. |

## Using the system

**Analyst.** Pick a unit in the left rail. The chart shows 24 months of actual readiness, the forecast median and
its 80% interval, and the threshold. Switch the horizon between 3, 6 and 12 months; *How this forecast was made*
lists the model, policy, snapshot, release and the forecast's evidence id. Under *Ask the assistant*, choose the
unit, answer language and horizon, and ask. A job waits in a queue of at most four; you can cancel it while it
waits. The answer shows its label, each statement with its citations (click one to read the evidence) and the
check result. *Start a brief from this answer* creates a draft with the evidence frozen into it; a second analyst
who wrote none of its revisions approves or rejects it. *Report a problem* sends feedback to the administrator.
*Delete my questions and answers* removes them now and after any backup restore.

**Leader.** Sees the same unit pages and the approved revision of each brief, read-only.

**Administrator.** The web app shows the data-quality report. Accounts, unit assignments, thresholds, feedback
triage and the audit log are managed with the command-line client over the admin API:

```bash
export RFA_API_URL=https://localhost RFA_API_VERIFY_TLS=false RFA_ADMIN_USER=admin
cd backend
uv run rfa admin users
uv run rfa admin create-user --username j.smith --role analyst --units U01,U02   # prompts for an initial password
uv run rfa admin set-threshold --unit U12 --value 70
uv run rfa admin feedback
uv run rfa admin triage --feedback-id <id> --status regression_case --note "citation month mismatch"
uv run rfa admin audit
```

The full API reference, with every endpoint and error code, is [docs/api.md](docs/api.md); the OpenAPI document is
[docs/api/openapi.json](docs/api/openapi.json), and both are generated from the code (`make api-docs`, checked by a
test). A running stack also serves it at `/api/docs` when `RFA_ENV` is not `prod`. Example:

```bash
curl -sk -c jar -H 'Content-Type: application/json' \
  -d '{"username":"analyst.a","password":"<from secrets/demo-accounts.txt>"}' https://localhost/api/v1/auth/login
curl -sk -b jar 'https://localhost/api/v1/units/U01/forecast?horizon=6'
```

## Configuration

Non-secret settings live in `.env` (copy [.env.example](.env.example)); every backend setting is an `RFA_*`
variable ([backend/rfa/config.py](backend/rfa/config.py)). The most useful:

| Variable | Default | Meaning |
| --- | --- | --- |
| `RFA_HTTPS_PORT` | 443 | Published port of the edge |
| `RFA_LLM_MODE` / `RFA_EMBED_MODE` | `mock` / `hashing` | `ollama` for both with the `gpu` profile |
| `RFA_MOCK_LLM_DELAY_S` | 0.8 | Simulated generation time of the mock model |
| `RFA_JOB_MAX_ACTIVE` / `RFA_JOB_MAX_WAITING` | 2 / 2 | Assistant queue size (admission control) |
| `RFA_JOB_DEADLINE_S` | 45 | Hard deadline per assistant job |
| `RFA_ASSISTANT_ENABLED` | `true` | Kill switch: `false` hides the assistant; forecasts and briefs keep working |
| `RFA_ENV` | `dev` | `prod` disables demo accounts and the API docs |

Secrets are files in `./secrets` (created by `make secrets`, never committed): one password per database role
(`db_superuser_password`, `db_migrator_password`, `db_api_password`, `db_worker_password`, `db_ingest_password`,
`db_retention_password`, `db_scheduler_password`), `hmac_pepper` (audit pseudonyms), `internal_token` (forecast
service), `probe_password` (availability probe) and `certs/tls.crt|tls.key`.

## Tests and evaluation

| Command | What runs | Latest result |
| --- | --- | --- |
| `make test-backend` | 218 backend unit and integration tests (needs PostgreSQL 16 + pgvector; integration tests skip without it) | all pass, 86% coverage |
| `make test-forecast` | 23 forecast-service tests | all pass |
| `make test-web` | 64 web-app tests (Vitest, Testing Library) | all pass, 85% line coverage |
| `make lint` | ruff (including docstring rules), mypy (strict, no `type: ignore`), import-linter layer rules, tsc, eslint, prettier; CI adds shellcheck | clean |
| `make e2e` | 18 browser tests through the edge (Playwright), incl. axe-core WCAG 2.1 AA audits | all pass, 0 accessibility violations |
| `make smoke` | 23 end-to-end checks through TLS | pass |
| `make load` | NFR-01d mixed workload (20 clients, >= 10 min, >= 100 jobs) and a brief burst | see [load results](eval/results/load_test.md) |
| `make eval` | forecast evaluation (final test, run once) and the 100-case assistant evaluation | see [eval/README.md](eval/README.md) |
| `make audit` | pip-audit for both Python services, pnpm audit, secret scan | no known vulnerabilities, no secrets |
| Clean clone (NFR-07) | the quick start above, timed on a fresh clone | 2 min 59 s to a passing smoke test ([record](eval/results/clean-clone.txt)) |
| `scripts/demo/record.py` | records the captioned demonstration against a running stack (`compose.py` renders it) | `rfa-demo.mp4`, 6 min 20 s |
| `make verify-mac` | on a Mac with Docker and Ollama: everything above that needs a stack, then the held-out retrieval test with bge-m3 and the real-model evaluation | see below |
| `make validate`, `validate-stack`, `validate-recovery`, `validate-load` | the validation runs behind [VALIDATION.md](VALIDATION.md): JUnit XML, coverage, browser and smoke tests, security checks, recovery drill, load test with resource sampling | [eval/results/validation/](eval/results/validation/) |
| `make eval-heldout` | the pre-registered held-out retrieval test ([eval/PREREGISTRATION.md](eval/PREREGISTRATION.md)), once per embedder | [eval/results/heldout/](eval/results/heldout/) |

**Verifying on your own machine.** `make verify-mac` ([scripts/verify_on_mac.sh](scripts/verify_on_mac.sh)) builds the
images from the official base images and runs the quick start, smoke, network, egress and browser tests with the mock
model, as CI does. It then switches the stack to `qwen2.5:7b-instruct-q4_K_M` and `bge-m3` served by Ollama on the Mac
itself (Docker Desktop cannot give containers the GPU; [the override](deploy/verify/compose.host-ollama.yaml) explains
the one network relaxation this needs), waits until the scheduler has re-embedded the evidence and calibrated the
forecasts, then runs the held-out retrieval test with bge-m3, the smoke test and the 100-case assistant evaluation
against the real model, and the same cases with the exploratory prompt v5. It takes about 15 minutes once the models
and base images are local (14 minutes in the final run on an Apple M5 Pro), longer the first time while they
download, and needs about 20 GB of disk and 8 GB of memory for Docker. The results, without any secret (checked before packing), go to `.dev/verify/rfa-verify-<time>.tar.gz`.
Options: `--skip-model`, `--skip-e2e`, `--skip-exploratory`, `--yes`; `PORT=9443 make verify-mac` for another port.

Integration tests create a throw-away database. Point them at a PostgreSQL superuser with `RFA_TEST_PGHOST`,
`RFA_TEST_PGPORT`, `RFA_TEST_PGUSER` and `RFA_TEST_PGPASSWORD` (defaults `127.0.0.1`, `5432`, `postgres`, empty).

## Development without Docker

```bash
make install        # uv sync for forecast and backend (each installs the shared contracts package); pnpm install for the web app
make dev-up         # needs a local PostgreSQL 16 superuser with pgvector; starts forecast, api, worker and Vite
```

The web app runs at <http://127.0.0.1:5173> with hot reload and proxies `/api` to the API on port 8000. State
(generated secrets, demo passwords, logs) lives in `.dev/`. `make dev-down` stops everything.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `make build` fails pulling `python`, `node` or `nginx` | No registry access. Build the stand-ins (`sudo make standin`) and add `OFFLINE=1`. Behind a TLS-intercepting proxy, set `BUILD_CA_FILE` to the proxy's CA bundle inside the project folder. |
| The browser warns about the certificate | Expected with the self-signed certificate from `make secrets`. Replace `secrets/certs/tls.crt` and `tls.key` with a certificate from your CA. |
| `bind: address already in use` on 443 | Use another port: `make up PORT=8443`. |
| Sign-in answers "Too many failed attempts" | Account throttling after repeated wrong passwords (it lifts after 30 s), or the edge's limit of 60 sign-ins per minute per address. |
| "The assistant queue is full" | Admission control: two jobs run and two wait at most. Retry after the time shown. |
| A forecast says "seasonal-naive fallback" | The forecast service did not answer within 2.5 s. Check `make ps`; the fallback is labelled and never cached. |
| The unit list is empty for a new account | The account has no unit assignments: `rfa admin assign --user-id <id> --units U01`. |
| You lost the demo passwords | Run `make demo-users` again; it resets the demo accounts' passwords. |
| `db` keeps old passwords after `make secrets` was re-run | The database was initialised with the first set. `make clean` deletes the volumes (and all data); then `make up seed demo-users`. |
| Integration tests are skipped | No PostgreSQL reachable; set the `RFA_TEST_PG*` variables. |

## Repository layout

```
backend/     FastAPI API, worker, scheduler, CLI, SQL schema and migrations, tests   (package rfa)
forecast/    stateless forecast service (statsmodels), tests                         (package rfa_forecast)
contracts/   request/response models shared by the backend and the forecast service (package rfa_contracts)
frontend/    React + TypeScript single-page app (English/Arabic), Vitest tests
edge/        nginx configuration and image (TLS, CSP, SPA, reverse proxy)
deploy/      database bootstrap, monitoring configs, host scripts, offline base images
e2e/         Playwright browser tests
eval/        forecast and assistant evaluations, load test, results and evidence
scripts/     secrets, smoke test, network and egress checks, secret scan, native dev stack
docs/        architecture of the implemented system, traceability, runbooks, AI-usage declaration
.github/     CI workflow, Dependabot configuration, pull request template
```

## Documentation

- [Implemented architecture and diagram](docs/architecture.md)
- [API reference](docs/api.md) (generated from the code)
- [Validation: acceptance criteria, traceability, test and evaluation results](VALIDATION.md) and the [pre-registration](eval/PREREGISTRATION.md)
- [Proposal-to-implementation traceability matrix](docs/traceability.md)
- [Testing and evaluation evidence](docs/testing.md) and [evaluation guide](eval/README.md)
- [Operations runbooks](docs/runbooks/)
- [Contribution and AI-usage declaration](docs/ai-usage-and-contributions.md)
- [Demonstration script](docs/demo-script.md)
- [Contributing guide](CONTRIBUTING.md): workflow, checks, code conventions, dependency updates, AI-assisted changes
- [Changelog](CHANGELOG.md)

Author: Abdalla Alhammadi. Source code is released for assessment; all data is synthetic.
