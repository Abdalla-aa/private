# Real-model runs on a Mac

Each run is one execution of `make verify-mac` (`scripts/verify_on_mac.sh`), started by the launcher
`Run validation on this Mac.command` in the submission folder. That launcher clones the repository into a path
without spaces, installs Ollama and uv with Homebrew if needed, pulls the models and copies the results back here.
The criteria for these runs were fixed before the first one ([../../PREREGISTRATION.md](../../PREREGISTRATION.md));
section 5 there records what each run found.

**Machine.** Apple M5 Pro (18 cores), 48 GB, macOS 27.0.1. Docker 29.5.2 in a Colima VM (8 CPUs, 16.7 GB, arm64).
Ollama 0.40.19 runs on the Mac itself and uses the GPU through Metal; the containers reach it through
`deploy/verify/compose.host-ollama.yaml`. Models: `qwen2.5:7b-instruct-q4_K_M` (4.7 GB) and `bge-m3` (1.2 GB).

| Folder | Commit tested | Outcome |
| --- | --- | --- |
| [2026-12-07-run1](2026-12-07-run1/) | `a84c284` | Stopped at the image build after 4 min: the VM's resolver failed during `uv sync` (`logs/build.log`). No test ran. |
| [2026-12-07-run2](2026-12-07-run2/) | `3538385` | Completed in 17 min. Phase A passed; held-out retrieval passed with bge-m3; assistant gates failed on answer coverage. Four defects found (forecast readiness, BLAS threads, two scoring defects). |
| [2026-12-08-run3](2026-12-08-run3/) | `8729bfd` | Completed in 14 min with the four defects fixed: no fallback forecasts, and calibration and pre-warm took 7.5 s and 2.7 s instead of 62.1 s and 300 s. Coverage still failed; an Arabic refusal that switched to Chinese exposed a fifth defect, in output check 4. Includes the exploratory prompt-v5 run. |
| [2026-12-08-run4](2026-12-08-run4/) | `4d0ae43` | Completed in 14 min with check 4 fixed. **The pre-registered result:** English 4 of 5 gates, Arabic 3 of 5 (coverage 3.3 % / 50.0 %; Arabic schema pass 80.0 % because the 10 refusals in Chinese are now stopped). Includes the exploratory prompt-v5 run and the claim breakdowns. |

In runs 2, 3 and 4 the step `smoke-real-model` is marked FAIL. It is the smoke test run again after the switch to the
real model: the model answered its English question with `insufficient_evidence` (all checks passed), and the smoke
test expects an answer, so it stopped at that check. This is the low answer coverage seen on one question; the
stack was working, and the evaluation ran on it straight after (VALIDATION.md, section 2.2).

What each run folder holds:

| File | Content |
| --- | --- |
| `summary.md`, `steps.tsv` | Every step with its result and duration |
| `environment.txt`, `images.txt` | Machine, Docker, Ollama and model versions; image digests and architectures |
| `logs/` | One log per step (build, seed, smoke, re-embedding, evaluation) |
| `container-logs.txt`, `compose-ps.txt` | The last 400 lines per container and the container states at the end |
| `junit-e2e.xml`, `e2e/` | Browser tests: JUnit report, screenshots and the accessibility report |
| `heldout/` | Held-out retrieval results (hashing stand-in and bge-m3) |
| `assistant_eval_qwen.json`, `.md` | The 100-case evaluation with the real model: every case's verdicts, evidence ids and timings |
| `real-model-answers.csv`, `real-model-outcomes.csv` | Every evaluation job's question, status, checks, summary, claims and raw rejected output, and the count of every real-model job by outcome, exported from the run's database (run 2 by `Collect real-model answers.command`, runs 3 and 4 by the script). The answers file of runs 2 to 4 leaves out the first real-model job, the smoke test's; the counts include it (VALIDATION.md, section 2.5) |
| `ollama-server.log.gz`, `ollama-latency.md` | Ollama's own server log and the time it spent per chat and embedding request (`eval/ollama_latency.py`) |
| `assistant_eval_qwen_v5_exploratory.json`, `.md` | Runs 3 and 4: the same 100 cases with the exploratory prompt v5 (no gate) |
| `claim-breakdown-v4.md`, `-v5.md` | Runs 3 and 4: why claims count as unsupported (`eval/claim_breakdown.py`) |
| `rescored.json`, `.md` | Run 2 scored again after the two scoring fixes, from the same answers (`eval/rescore.py`) |
| `run.log`, `commit.txt` | The launcher's terminal output and the commit it cloned |

The verification script checks every file it packs against the passwords and keys in `secrets/` before packing; the
files added afterwards (`run.log` and the Ollama log) were checked for the same patterns before they were
committed. Ollama's log begins with the public key Ollama generated for itself at its first start; that key was
replaced by a placeholder. Otherwise the files are as the runs wrote them.
