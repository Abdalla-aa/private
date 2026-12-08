# Contribution and AI-usage declaration

**Project:** RFA, AI-Enabled Strategic Readiness Forecasting and Planning Assistant (individual project).\
**Author:** Abdalla Alhammadi.\
**Version:** 1.1, 8 December 2026. It adds the validation deliverable; version 1.0 accompanied the implementation
report of 19 November 2026.\
**AI assistance:** Claude (Anthropic), used through the Claude app with its coding and file tools, for the
architecture deliverable, the implementation phase and the validation deliverable (VALIDATION.md).

This declaration is written to be precise about who did what. Items marked *(author to confirm)* are things only
the author can attest to and must be checked before submission.

## How the work was divided

| Area | Author | AI assistant |
| --- | --- | --- |
| Problem, scope and requirements | Wrote the proposal (6 Oct 2026) and set the requirements, quality gates and constraints that the architecture fixed | Restated them as testable requirements in the architecture document |
| Architecture | Commissioned the architecture deliverable, reviewed its red-team findings and asked for the fixes | Drafted the architecture (v1.0-v1.2), ran the validation experiments V1-V5 |
| Implementation | Directed the implementation phase from the brief; decides what is submitted | Wrote the code in this repository: backend, forecast service, web app, edge, Compose stack, scripts |
| Testing | *(author to confirm: which tests were run personally)* | Wrote and ran the unit, integration, E2E, smoke, load and access tests and the evaluations |
| Real-model evaluation | Not run in this phase; run on own hardware in the validation phase (below) | Wrote `scripts/verify_on_mac.sh` and dry-ran its first phase from a fresh clone |
| Documentation and report | Reviews, edits and owns the final text *(author to confirm)* | Drafted the README, the docs in `docs/`, the evaluation guide and the implementation report |
| Demonstration and defence | Records the narration and presents the system *(author to confirm)* | Prepared the demonstration script and a captioned screen recording without narration (`rfa-demo.mp4`) |

## What the AI assistant produced

- All source code in `backend/`, `forecast/`, `contracts/`, `frontend/`, `edge/`, `deploy/`, `scripts/`, `e2e/` and
  `eval/`, and the Compose, Makefile and CI configuration.
- The synthetic-data generator and the eight synthetic planning documents (all data is invented).
- Test suites: 218 backend (124 unit, 94 integration), 23 forecast-service, 64 web-app and 18 browser tests; the
  23-check smoke test; the load test; the forecast and assistant evaluation harnesses and the frozen 100-case
  assistant set (213 backend tests at version 1.0).
- Documentation, diagrams, the implementation report draft (exported to Word and PDF) and the demonstration
  recording.

## How AI-generated work was checked

- **Executed, not assumed.** Every number in the report comes from a script run in this repository; the outputs
  are committed under `eval/results/`. Nothing was estimated and presented as measured.
- **Tests and static checks** on every change: ruff, strict mypy, import-linter layer rules, tsc, eslint, and the
  test suites above. The backend coverage gate is 80% (measured 86%).
- **Protocols fixed in advance.** The forecast gates and the final-test window were fixed in the architecture
  before implementation; the final test ran once, on a recorded commit, and the script refuses a silent rerun.
- **Defects found and fixed during verification** are listed in `docs/testing.md`, including one the AI
  introduced (a reserved logging key that crashed the scheduler) and one design weakness the evaluation exposed
  (retrieval recall), with before-and-after results kept.
- **A review round asked for by the author.** After the first complete version, the author asked for a strict
  evaluation against the rubric and then for the gaps to be closed. That round re-ran everything from fresh clones
  and found seven defects that the earlier checks had missed (listed in `docs/testing.md`), among them an install
  step that failed on a fresh clone, an embedding-model switch that silently kept the old vectors, and browser-test
  reports that printed demo passwords, and a kill switch that never reached the containers. Each fix has a test or a
  re-run as evidence.
- **Honest labelling of simulated parts.** No GPU or model registry was available, so the assistant runs on a
  deterministic mock model that every screen, answer and brief labels as "no AI". The report and README say which
  results depend on it.

## The validation deliverable (December 2026)

The instructor's feedback on the implementation asked for the complete package, a run with the real language model
and embedder, a held-out test of the retrieval policy, CI on a pushed repository, and an author who can explain and
modify every component. The work was divided as follows.

| Area | Author | AI assistant |
| --- | --- | --- |
| Direction | Asked for every feedback point to be resolved and for the validation deliverable to be prepared | Planned the work against the feedback and the rubric |
| Criteria | Reviews and owns them | Wrote the pre-registration (`eval/PREREGISTRATION.md`): held-out criteria HO-1 to HO-3, the real-model plan and the recovery criteria RC-1 to RC-3, each committed before its first run |
| Held-out retrieval test | - | Wrote the case generator, the 116 cases and the harness; ran it with the hashing stand-in |
| Test and validation runs | - | Wrote the validation tooling (`scripts/validate.sh` and the scripts it calls); ran every suite, the security checks, the recovery drill and the load test; fixed the two dependency advisories the checks found |
| Real-model runs on the author's Mac | Started `Run validation on this Mac.command` on own hardware for each of the four runs (7 and 8 December 2026; `eval/results/mac/`) | Wrote the script that installs what is missing and runs `make verify-mac`; read the results back |
| Publication and CI | Created the GitHub repository, chose what the commits show and ran `Publish to GitHub.command` | Wrote `Publish to GitHub.command`; read the CI result |
| Diagnosis of the real-model runs | Ran `Collect real-model answers.command` to export the answers of run 2 | Read every answer, found that the model refused answerable questions by its own choice, traced it to prompt v4, rescored run 2 after two scoring fixes and added the labelled exploratory prompt v5 |
| VALIDATION.md and the updated report | Reviews, edits and owns the text *(author to confirm)* | Drafted them from the raw results |

Where the AI was wrong in this phase, each found by a run or by checking a run's results, and recorded in
`docs/testing.md` and `VALIDATION.md`:

- Its first recovery-drill script read the API's readiness through the edge, which serves the web app for that
  path, and then summed two calls when timing a sample. Both runs are kept in `eval/results/validation/` with
  notes, and the criteria did not change.
- Its Mac script started the real-model evaluation before the re-embedded snapshot's forecasts were calibrated, so
  half the answers used the fallback forecast; and the Compose file it wrote let OpenBLAS start a thread per visible
  CPU under a 2-CPU quota, which made the forecast service up to 5.4 times slower on the Mac.
- Its evaluation harness compared versioned evidence ids, which hid every re-embedded card from recall@5, and read
  the unit code "U20" as a number, which failed two correct refusals. Run 2 was rescored from the same answers, and
  both scores are reported (`eval/PREREGISTRATION.md`, section 5).
- Prompt v4, which it wrote in November, never names the `answered` status; with the real model this is the most
  likely cause of the low answer coverage. The pre-registration forbids changing the prompt after a result, so the
  fix (prompt v5) is only an exploratory run.
- Output check 4, which it wrote in November, counted only Arabic and Latin letters, so Arabic answers from the real
  model that switched to Chinese passed it (19 in runs 2 and 3). Found by reading the answers of run 3, fixed with
  regression cases built from the real output, and confirmed by run 4.
- The export of the real-model answers in its Mac script started one job late, so the smoke test's English job is
  missing from the answers files of runs 2 to 4 (the outcome counts include it). Found while cross-checking the
  exports for VALIDATION.md and fixed.

## Data and privacy

- No real personal, unit or organisational data was used or sent to the AI assistant. All data is generated by
  `rfa generate` (seed 20261006).
- Secrets are generated locally (`make secrets`) and are not in the repository; `scripts/secret_scan.py` checks.

## Third-party components

Open-source libraries pinned in `backend/uv.lock`, `forecast/uv.lock` and `frontend/pnpm-lock.yaml`, among them
FastAPI (MIT), psycopg (LGPL-3.0), statsmodels (BSD-3-Clause), NumPy and pandas (BSD-3-Clause), pgvector
(PostgreSQL License), React (MIT), TanStack Query (MIT), Recharts (MIT), i18next (MIT), DOMPurify (Apache-2.0 or
MPL-2.0), marked (MIT) and axe-core (MPL-2.0, test only). Runtime images: PostgreSQL (PostgreSQL License), nginx
(BSD-2-Clause), Ollama (MIT). Fonts: IBM Plex Sans and IBM Plex Sans Arabic (SIL Open Font License 1.1), bundled
locally. Models for the `gpu` profile: Qwen2.5-7B-Instruct (Apache-2.0) and bge-m3 (MIT). No code was copied from
other projects beyond the normal use of these libraries.

## Author's confirmation before submission

- [ ] I have read the code and the report and can explain every component in the defence.
- [ ] I ran `make up seed demo-users smoke` myself and saw it pass.
- [ ] I recorded (or approved) the demonstration video narration.
- [ ] I ran the real-model validation on my Mac (`Run validation on this Mac.command`, which runs
      `make verify-mac`), and its results are the ones in `eval/results/mac/`.
- [ ] I published the repository with `Publish to GitHub.command` and saw CI pass on GitHub for the submitted
      commit.
- [ ] I have read VALIDATION.md and can explain each acceptance criterion, its test and its result, including the
      ones that are partial or failed.
- [ ] I am responsible for the submitted work, including the parts the AI assistant wrote.

Signed: ____________________   Date: ____________
