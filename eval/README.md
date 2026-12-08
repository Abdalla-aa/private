# Evaluation

Everything here runs against the synthetic dataset (generator `gen-2.0`, seed 20261006). Results are committed in
[`results/`](results/) so they can be checked without re-running anything.

| What | Script | Result files | Headline |
| --- | --- | --- | --- |
| Forecast accuracy and intervals (EVAL-FC) | `forecast_eval.py` | `forecast_eval.md`, `forecast_final_test.json`, `forecast_final_test_points.csv`, `forecast_validation_replay.json` | Final test (run once): MAE 3.98 vs 4.59 seasonal naive, coverage 84.3%, all five gates pass |
| Assistant pipeline (EVAL-AST) | `assistant_eval.py` with `assistant_cases.json` | `assistant_eval.md` / `.json` (current), `assistant_eval_r1.*`, `assistant_eval_r2a.*` (earlier retrieval policies) | Access suite 25/25; recall@5 96% EN / 75% AR; generation gates measured with the mock model only |
| Load and latency (NFR-01) | `load_test.py` | `load_test.md` / `.json` | 0 technical failures in 11,476 requests; all p95 targets met on 2 CPUs |
| Browser end to end (E2E-FR01..11, NFR-08) | `../e2e/test_web.py` | `e2e/` (run log, JUnit XML, screenshots, axe report) | 18/18 pass, 0 WCAG 2.1 AA violations |
| Security checks | `make audit`, `scripts/check_networks.py`, `scripts/egress_test.sh` | `security-checks.md`, `egress-test.txt` | No known vulnerabilities, no secrets, network plan as designed |
| Restore rehearsal (FR-11 after restore) | `../scripts/restore_drill.sh` | `restore-drill.txt` | Deletion re-applied after restoring a pre-deletion backup; smoke test passes afterwards |
| Monitoring | Prometheus with stand-in images | `monitoring-targets.txt`, `monitoring-rules-state.txt` | 7/7 targets up, 11 rules evaluating |
| Coverage | `make test-backend` | `coverage-backend.json` | 86% backend (lines and branches) |
| Clean-clone reproduction (NFR-07) | the README quick start on a fresh clone | `clean-clone.txt`, `clean-clone-smoke.txt` | 2 min 59 s from `git clone` to 23/23 smoke checks, cold build cache |

The files above are the implementation-phase results (November 2026). The validation of release 1.1.0 added
[`results/validation/`](results/validation/) (every suite with JUnit XML and coverage, security checks, recovery
drill, final load test), [`results/heldout/`](results/heldout/) (the pre-registered held-out retrieval test),
[`results/mac/`](results/mac/) (the real-model runs) and [`results/ci/`](results/ci/) (GitHub Actions); see
[`../VALIDATION.md`](../VALIDATION.md) and [`PREREGISTRATION.md`](PREREGISTRATION.md).

## Forecast evaluation

The protocol was fixed in the architecture before any final-test number existed: develop on months 1-36, select
on origin 36 (months 37-48), then test **once** on origin 48 (months 49-60). The script first replays the
validation window with the production code; it reproduces the design-time result exactly (MAE 4.13, 494/600
covered), which shows the shipped service is the validated method. It then runs the final test and records the
commit it ran on. The script refuses to run the final test again unless `--force-rerun` is given, and a rerun
would be recorded in the output.

```bash
cd forecast && uv run python ../eval/forecast_eval.py
```

One result is worse than the baseline: at h = 3 seasonal naive has the lower MAE (4.64 vs 4.79). The pooled gate
and every regime gate still pass; nothing was retuned after seeing it.

## Assistant evaluation

`assistant_cases.json` is the frozen set of 100 cases from architecture D.2.7: per language 30 answerable, 10
insufficient-evidence, 5 mixed or ambiguous and 5 adversarial, plus 24 gold evidence ids per language for retrieval recall. The
harness submits every case through the public API as two analysts, scores the answers independently of the
built-in checks, and runs a 25-case access and injection suite.

```bash
backend/.venv/bin/python eval/assistant_eval.py --base-url https://localhost:8443   # or: make eval PORT=8443
```

**Read the generation numbers with care.** The stack used for these results runs the mock model, a deterministic
template that turns retrieved evidence into an answer by keyword rules. Schema validity, supported claims, answer
coverage and refusal therefore describe the pipeline and the harness, not a language model. What *is* measured
for real: retrieval recall@5 (real hybrid retrieval, with the hashing stand-in embedder), the scoping of evidence
in adversarial cases, the eight output checks, and every access rule.

**Retrieval was changed because of this evaluation.** The first run (`assistant_eval_r1.md`) found recall@5 of
8.3% in English and 0% in Arabic: the current month's card was almost never among the five items, because a unit's
monthly cards read almost alike and the full-text leg required every word of the question. Two changes followed,
each measured on the same frozen cases:

| Retrieval policy | Change | Recall@5 EN | Recall@5 AR | Coverage EN | Coverage AR |
| --- | --- | --- | --- | --- | --- |
| r1 (architecture D.2.3) | card vectors + document vectors + all-words full text, RRF | 8.3% | 0.0% | 93.3% | 76.7% |
| r2a | + recency leg (latest card per source), 12-month window unless the question names a period | 83.3% | 62.5% | 96.7% | 86.7% |
| r2 (current) | + any-word full text ranked by `ts_rank` | 95.8% | 75.0% | 100% | 90.0% |

Because the cases that exposed the problem also measured the fix, the improvement should be confirmed on a fresh
case set. The remaining misses are near neighbours (for example the *Forecast flags* section instead of
*Escalation*) and mostly Arabic, where PostgreSQL's Arabic stemmer and the hashing embedder are weakest; both should
be re-measured with `bge-m3`.

**Running the model evaluation.** `make verify-mac` (scripts/verify_on_mac.sh) does it on a Mac with Ollama:
it switches the stack to `qwen2.5:7b-instruct-q4_K_M` and `bge-m3`, waits until the scheduler has re-embedded the
evidence and has calibrated and pre-warmed the forecasts of the new snapshot, and runs this harness with
`--out assistant_eval_qwen`. On a GPU host, start the stack with `RFA_LLM_MODE=ollama` and `RFA_EMBED_MODE=ollama`
and run the same command. Human relevance ratings (15 answers per language, gate >= 4/5) are recorded separately;
the harness does not score relevance. The criteria were fixed before the first real-model run
(`eval/PREREGISTRATION.md`); the runs and their raw files are in `eval/results/mac/`.

**Exploratory prompt v5.** After the pre-registered evaluation, the Mac script runs the same 100 cases again with
`RFA_PROMPT_VERSION=v5` set on the worker only (`--out assistant_eval_qwen_v5_exploratory`, skip it with
`--skip-exploratory`). v5 adds to v4's rules the answer format and the meaning of each status; v4 states only when
to refuse, and the model sees the JSON Schema only through Ollama's constrained decoding. The v5 numbers were made
after the v4 results were seen, on the same cases, so they are reported apart and count towards no gate. v4 stays
the default.

**Rescoring and model-side latency.** `rescore.py` re-applies a fixed scorer to a finished run without calling the
model again (the run's report plus the answers exported from its database); `ollama_latency.py` reads the time
Ollama itself spent per chat and embedding request from its server log, so model time and pipeline time can be told
apart:

```bash
python eval/rescore.py --run eval/results/mac/2026-12-07-run2/assistant_eval_qwen.json \
    --answers eval/results/mac/2026-12-07-run2/real-model-answers.csv --out eval/results/mac/2026-12-07-run2/rescored
python eval/ollama_latency.py eval/results/mac/2026-12-07-run2/ollama-server.log.gz --since 23:51:40 --until 23:55:00
backend/.venv/bin/python eval/replay_script_check.py eval/results/mac/2026-12-08-run3/real-model-answers.csv
```

`replay_script_check.py` runs the product's current script check (check 4) over a run's stored summaries; it
showed which real-model answers the fixed check rejects (section 5 of the pre-registration).

## Load test

```bash
backend/.venv/bin/python eval/load_test.py --base-url https://localhost:8443 --duration 600 --min-jobs 100 --burst-duration 180
```

The script creates its own load-test analysts through the admin API (random passwords, changed at first sign-in)
and deactivates them afterwards. The forecast cache was emptied before the run so that misses were measured too.
Results come from a 2-CPU sandbox, a quarter of the reference host; job times include the mock model's simulated
2 s generation, not a real model's 8-15 s.
