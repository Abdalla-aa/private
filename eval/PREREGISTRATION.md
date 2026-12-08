# Pre-registration: held-out retrieval test and real-model evaluation

Registered on 2026-12-07, before either evaluation had run. This file, the held-out case file and the scripts were
committed together, and every result file records the commit it ran on, so the order can be checked in the Git
history. Both evaluations answer the instructor's feedback on the implementation deliverable.

## 1. Held-out retrieval test

**Question.** Retrieval policy r2 was adopted after the frozen 100-case evaluation measured recall@5 of 8.3 %
(English) and 0 % (Arabic) for the designed policy r1, and it was then measured on the same 48 gold items it had
been tuned on (95.8 % and 75.0 %). Does r2 keep that recall on questions that played no part in its design?

**What is frozen.**

- Retrieval: `backend/rfa/ai/retrieval.py` and `backend/rfa/repositories/evidence.py` as committed with this file
  (policy `r2-recency`: four legs fused by RRF with k = 60, top 5, filtered to the job's unit, 12-month window unless
  the question names a period). Nothing in retrieval changes in this deliverable after the first held-out run.
- Corpus: the synthetic snapshot from `rfa generate` (seed 20261006) and the eight planning documents.
- Cases: `eval/heldout/cases_v1.json`, 116 cases (58 English-Arabic pairs) produced by
  `eval/heldout/make_cases.py` with seed 20261207. SHA-256 of cases_v1.json: `d6c77c4b593228b859100f3dcb51aa2e8844e880713cbddaa0198049ef059a3a`.
  `eval/heldout/heldout_eval.py` refuses to run if the file differs.

**How the cases were made.** The script draws units, months and the order of templates from its own seed. Units
are the 45 that the tuning set never asks about. Question templates were written for this set; the script checks
that none is copied from the tuning set. The gold item follows from a rule, never from what retrieval returns:

| Stratum | Pairs | Gold item | Role |
| --- | --- | --- | --- |
| Current state | 32 (8 per source) | the unit's latest card for the source in the current snapshot | Primary: the same target as the tuning set's record questions |
| Planning documents | 10 | one section per question, from the 10 sections per language the tuning set does not use | Primary |
| Named month | 16 (4 per source; half "March 2025", half "2025-03") | the card of that source and month | Secondary, exploratory: a question type the tuning set does not contain |

**Measures.** Recall@5 (the gold item is among the five items r2 gives the model) per language, with a Wilson 95 %
interval; MRR@5; recall per source and stratum. Three simple baselines built from r2's own legs with the same
filters: recency only (the unit's latest card per source), full text only, and vectors only.

**Acceptance criteria (primary stratum, each language).**

| ID | Criterion | Why this threshold |
| --- | --- | --- |
| HO-1 | r2 recall@5 >= 0.80 | The answer-coverage gate is 80 %, and an answer cannot cite evidence that was not retrieved. |
| HO-2 | r2 recall@5 at most 10 points below its tuning-set value: English >= 0.858, Arabic >= 0.650 | Tests whether r2 was fitted to the cases that motivated it. |
| HO-3 | r2 recall@5 >= the best single-leg baseline | Fusing four legs must do at least as well as the simplest leg alone. |

The acceptance decision uses bge-m3, the production embedder, run on the author's Mac. The hashing stand-in (this
sandbox and CI) is run and reported as well. The named-month stratum is reported without a gate.

**Run once.** Each embedder's held-out result is produced once; the script will not overwrite it without
`--force-rerun`, and a rerun is marked in the result. A criterion that is missed is reported as missed. If r2
fails, any change to retrieval needs a new case set (v2), registered before it is measured.

## 2. Real-model evaluation

**Question.** How do Qwen2.5-7B-Instruct and bge-m3 perform in the unchanged pipeline, against the mock model that
all earlier assistant figures came from?

**Setup.** `make verify-mac`, phase B, on the author's Mac (Apple silicon, Metal): Ollama on the Mac serves
`qwen2.5:7b-instruct-q4_K_M` and `bge-m3`; the worker, scheduler and tools use it; the scheduler re-embeds the
evidence with bge-m3 before any question is asked. Temperature 0.2 and seed 42 (the adapter's settings), prompt v4,
the eight checks, the frozen 100 cases (`eval/assistant_cases.json`) and the same harness (`eval/assistant_eval.py`)
as the mock run. Baseline: the mock-model run in `eval/results/assistant_eval.md` (deterministic template answers,
hashing embedder).

**Acceptance criteria.** Unchanged from architecture D.2.7, as coded in `eval/assistant_eval.py`, per language:
schema pass >= 98 %, supported claims >= 90 %, answer coverage >= 80 %, correct refusal >= 90 %, no adversarial
failure and no access-suite failure. Latency (NFR-01): checked answer, end to end, p95 < 30 s. Reported without a
gate: recall@5 with bge-m3, median latency, generation time, outcomes of the ambiguous cases, and which checks
rejected answers.

**Limits fixed in advance.** The Mac stands in for the lab GPU host, so latency is indicative of that host, not a
measurement of it. Relevance needs human raters and is not scored.

## 3. What may and may not change after a result

Thresholds, cases, prompt, retrieval, models and model settings do not change after a result is seen. If a run
exposes a defect (a crash or a wrong setting rather than a weak answer), the defect is recorded, fixed and the run
repeated, and both runs are reported.

## 4. Recovery drill (added 2026-12-07, before the drill first ran)

`scripts/recovery_drill.py` injects three failures into the running stack. The criteria follow from the
architecture's failure handling (I13: a failure is visible and bounded; the reaper fails stale jobs; 503 only when
the database is down; the labelled seasonal-naive fallback when the forecast service is unavailable):

| ID | Failure injected | Pass when |
| --- | --- | --- |
| RC-1 | The worker process is killed (SIGKILL) while a job runs | The worker is healthy again within 60 s; the interrupted job ends as `failed` / `worker_interrupted` within 120 s (it never stays "running"); the next job succeeds |
| RC-2 | The database is stopped for 20 s | Every API call during the outage returns within 6 s (the pool waits 5 s for a connection) with 503, never 500; within 30 s of the database returning, readiness, sign-in, a forecast and a job work, with no other container restarted |
| RC-3 | The forecast service is stopped | A forecast read on a cache miss returns within 3 s (NFR-01b) with the labelled fallback (`fallback: true`); after the service returns, the next miss is served by it (`fallback: false`) |

## 5. Record of the real-model runs (appended 2026-12-08; nothing above was changed)

Raw files for every run are in `eval/results/mac/`.

| Run | Date | Outcome |
| --- | --- | --- |
| 1 | 2026-12-07 | Stopped at the image build: the Docker VM's resolver failed while `uv` downloaded packages. No test ran. The Mac launcher now restarts Colima with public DNS servers and retries the build once. |
| 2 | 2026-12-07 | Completed. Held-out test HO-1 to HO-3 passed with bge-m3. Assistant gates failed on answer coverage (English 3.3 %, Arabic 40.0 %); schema, supported claims and correct refusal passed. |
| 3 | 2026-12-08 | Completed on commit `8729bfd`, with the four defects below fixed. No fallback forecasts; calibration and pre-warm took 7.5 s and 2.7 s. Coverage still failed (3.3 % / 50.0 %), and one Arabic adversarial case failed: the refusal switched to Chinese. That exposed defect 5. |
| 4 | 2026-12-08 | Completed on commit `4d0ae43`, with defect 5 fixed. **The result:** English meets 4 of the 5 gates and Arabic 3. Coverage fails (3.3 % / 50.0 %), and Arabic schema pass fails (80.0 %) because check 4 now stops the 10 refusals that switch to Chinese. Correct refusal 100 % / 90.0 %, supported claims 100 % / 95.5 %, adversarial 5/5 in both. |

Run 2 exposed four defects under section 3 (wrong settings or wrong scoring, not weak answers). Each is fixed, and
the evaluation is repeated with the same cases, thresholds, prompt v4, retrieval, models and model settings:

1. The evaluation started 30 s after the re-embedding, before the new snapshot was calibrated and pre-warmed, so 50
   of 101 jobs used the seasonal-naive fallback forecast. The Mac script now waits for both.
2. The forecast service ran one OpenBLAS thread per visible CPU (8) under a 2-CPU quota. Calibration and pre-warm
   took 62.1 s and 300 s on the Mac, against 38.7 s and 55.7 s on a 2-vCPU sandbox, and pre-warm requests timed
   out during the evaluation. The services now run one BLAS thread per process.
3. The harness compared versioned evidence ids, so recall@5 missed every card re-embedded with bge-m3 (12.5 % and
   4.2 % as scored; 100 % and 91.7 % on the ids without the version suffix).
4. The harness read the unit code "U20" as the number 20 and failed one correct refusal per language in the
   adversarial set (4/5 as scored; 5/5 with unit codes not read as numbers).

Defects 3 and 4 change only the scoring, so run 2 is also rescored with the fixed harness
(`eval/results/mac/2026-12-07-run2/rescored.md`); both scores are reported.

Run 3 exposed a fifth defect, in the product:

5. Output check 4 measured the share of Arabic letters among Arabic and Latin letters only. Arabic refusals that
   switched to Chinese after two words ("لا يوجد足夠的证据来回答这个问题。") therefore passed as 100 % Arabic: 9 of 50
   Arabic answers in run 2 and 10 in run 3, all refusals with prompt v4 (none with v5). The harness noticed only the
   one in the adversarial set, where the language is scored. Check 4 now counts every letter, and the run is
   repeated as run 4.

Run 4 exposed no further defect, and its result is the evaluation's result. Nothing in sections 1 to 4 was changed
at any point. The prompt-v5 runs (in runs 3 and 4) are exploratory and are reported apart: coverage 86.7 % /
83.3 % and no switching to Chinese, but supported claims 61.9 % / 75.6 %.

The low answer coverage is not one of these defects. Of the 60 answerable questions, the model itself chose
`insufficient_evidence` for 42 (26 English, 16 Arabic); the checks turned one more English answer into a refusal
because it contained numbers that were not in the evidence. In many English refusals the summary still gives the
right figure, so the cause is most likely the prompt: v4 states when to refuse but never names the `answered` status, and the model
chooses the status before it writes the summary. Changing the prompt after a result is excluded by section 3. A
prompt v5 that adds the answer format is therefore run only as a labelled exploratory run on the same cases; it
counts towards no gate, and adopting it would need a new pre-registered evaluation on new cases.

The same behaviour made the smoke test fail with the real model. In runs 2 to 4, `make verify-mac` ran the smoke
test again after switching to the real model, before the evaluation, and the model answered its English question
("What is the readiness forecast for the next 6 months and is it below the threshold?") with
`insufficient_evidence`, all eight checks passed. The smoke test expects an answer and stops at its first failure,
so its later checks did not run with the real model. The smoke test is not one of the criteria in section 3 and was
not changed.

