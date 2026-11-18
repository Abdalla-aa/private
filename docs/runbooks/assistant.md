# The assistant refuses or fails jobs

| What users see | Code | Meaning and action |
| --- | --- | --- |
| "The assistant queue is full" | `assistant_busy` (503) | Admission control: two jobs run, two wait. Normal under load. If constant, generation time (G) has grown: check `rfa_llm_generation_seconds`. |
| "The assistant is paused after repeated model failures" | `assistant_unavailable` (503) | The breaker opened after 3 model failures and retries after 60 s. Check `llm` (`docker compose --profile gpu ps`, `ollama ps`). |
| "The assistant is switched off" | `assistant_disabled` (503) | `RFA_ASSISTANT_ENABLED=false`. Turn it back on in `.env` and `docker compose up -d api worker`. |
| "The answer was not ready within 45 seconds" | `deadline_exceeded` | The model was too slow for the deadline. Look at GPU load and `OLLAMA_NUM_PARALLEL`. |
| "The model's answer failed the checks twice" | `invalid_output` | The raw output is kept 7 days in `assistant_result_raw` for diagnosis; add the case to the regression set. |
| "The worker restarted while answering" | `worker_interrupted` | The reaper failed a job whose worker stopped heart-beating; see `unhealthy-service.md`. |

**Mock or real model?** `GET /api/v1/auth/me` returns `llm_mode`. In `mock` mode every answer is labelled
"Template answer from the mock model (no AI)". To use Ollama: set `RFA_LLM_MODE=ollama` and
`RFA_EMBED_MODE=ollama`, start the `gpu` profile and `make pull-models`. When the scheduler restarts with the new
model it re-embeds the current snapshot (every vector records its embedding model, and vectors of another model
are never compared with the question's); `make reembed` does the same on demand.
