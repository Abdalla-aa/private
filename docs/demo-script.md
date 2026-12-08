# Demonstration script (about 8 minutes)

Set-up before recording: `make up seed demo-users PORT=8443`, two browser windows (analyst.a, analyst.b), a
terminal in the repository, and `secrets/demo-accounts.txt` open off-screen. The stack runs the labelled mock
model; say so at the start. A captioned screen recording of this flow, without narration, is in the submission
(`rfa-demo.mp4`, 6 min 20 s, made with `scripts/demo/record.py` and `compose.py`); record the narration over it or
present live.

| Time | Show | Say |
| --- | --- | --- |
| 0:00 | Title slide or README | RFA forecasts asset readiness for each unit and helps analysts write reviewed briefs. All data is synthetic; without a GPU the assistant uses a labelled mock model. |
| 0:30 | Terminal: `make ps`, then `docker compose ps` | Six long-running containers (plus the one-shot migrate) on internal networks; only the edge is reachable, over TLS. |
| 1:00 | Sign in as analyst.a | Sessions are server-side cookies with CSRF; wrong passwords and unknown users get the same answer. |
| 1:20 | Unit 01: chart, horizon 3/6/12, provenance | Two years of actual readiness, the forecast median and its 80% interval, the threshold. The model was chosen per unit by cross-validation; final test on held-out months: MAE 3.98, coverage 84%. |
| 2:10 | Unit 35 after `rfa admin set-threshold --unit U35 --value 90` | Flags are computed on every read: raising the threshold flags the interval at once. |
| 2:40 | Switch to Arabic | Full right-to-left layout: rail on the right, time runs right to left, Arabic plural forms, Latin digits. |
| 3:10 | Ask the assistant (English), watch the queue | Jobs are admitted only if they can finish inside 45 s; this one waits, then runs. |
| 3:40 | The answer: label, citations, checks | Every statement cites evidence; numbers must appear in the cited card; eight checks run before display. The label says this is the mock model. |
| 4:10 | Click a citation; ask an unanswerable question | The evidence drawer; "who is to blame" gets "not enough evidence" instead of a guess. |
| 4:40 | Start a brief from the answer | Evidence is frozen into the brief. The author cannot approve it. |
| 5:10 | analyst.b approves; leader sees the approved revision | Four-eyes is enforced in the service and by a database trigger; leaders never see drafts. |
| 5:50 | Report a problem; terminal `rfa admin feedback`, `triage` | Feedback becomes a sanitised regression case. |
| 6:20 | Delete my questions and answers | Deletion is immediate and is re-applied after any backup restore (show `eval/results/restore-drill.txt`). |
| 6:50 | Admin data-quality page | Four sources, six injected defects quarantined with reasons, distribution check with PSI as a diagnostic. |
| 7:20 | Terminal: `make smoke`, test counts, `eval/results` | 346 tests pass: 218 backend, 23 forecast, 64 web and 18 browser tests and 23 smoke checks; load test with zero failures; what the mock does and does not prove; with the real model on my Mac, 4 of 5 answer gates in English and 3 in Arabic. |
| 7:50 | Close | Limitations: with the validated prompt the real model refuses most answerable questions, and a revised prompt needs its own pre-registered test; host hardening is scripted but not exercised here. |

## Questions to prepare for the defence

- **Why a mock model, and what does it invalidate?** No GPU or model registry in the build environment. The mock
  shares the whole pipeline except generation, so retrieval, checks, admission, briefs and access control are
  real; answer quality, refusal judgement and model latency must be measured with Ollama. They were, on the
  author's Mac in December 2026: 4 of 5 answer gates in English and 3 in Arabic, p95 3.9 s and 5.1 s per checked
  answer (`VALIDATION.md`, section 3.4).
- **How do you know the forecast is good?** Protocol fixed in advance, final test run once on months 49-60, five
  gates all pass; the code reproduces the design-time validation exactly.
- **Where could a user see another unit's data?** Nowhere: services check scope and answer 404, and forced RLS
  filters every query underneath; 25 access cases and the RLS tests prove it.
- **What happens when the model or forecast service is down?** The breaker refuses jobs with a clear message;
  forecasts fall back to labelled seasonal naive; template briefs need neither.
- **What did evaluation change?** Retrieval recall@5 of the current month's evidence went from 8%/0% to 96%/75% after
  adding a recency leg and any-word full text; the restore rehearsal found an ownership bug in the restore procedure.
- **What would you do next?** Pre-register a revised prompt and test it with the real model on new cases, add human
  ratings, deploy to the lab host with backups and host rules, then the beta.
