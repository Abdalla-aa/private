# Load test (NFR-01)

Run at 2026-11-14T17:59:57+00:00 against https://localhost:8443 on a 2-CPU machine (the reference host has 8 cores).
The assistant used the mock model with a simulated 2.0 s generation time, so job times show queueing and the
pipeline around the model, not a language model's speed (D.3 estimates 8-15 s per answer on the lab GPU).

Sign-in (Argon2id), 20 sequential: p50 180 ms, p95 208 ms.

## Mixed workload: 14 dashboard, 4 forecast and 2 brief clients

600 s, 10488 requests, 0 technical failures (0.00%; target < 2%). Admission refusals (designed behaviour): none.

| Request class | n | p50 | p95 | p99 | max | p95 target |
| --- | --- | --- | --- | --- | --- | --- |
| dashboard | 9476 | 8 ms | 16 ms | 52 ms | 281 ms | < 2000 ms |
| forecast hit | 501 | 13 ms | 54 ms | 71 ms | 332 ms | < 3000 ms |
| forecast miss | 27 | 763 ms | 2871 ms | 2888 ms | 2888 ms | < 3000 ms |
| job status | 348 | 10 ms | 49 ms | 55 ms | 60 ms | < 2000 ms |
| submit ack | 116 | 20 ms | 69 ms | 140 ms | 168 ms | < 2000 ms |

Jobs finished: 116 ({'succeeded': 116}); end to end, including queue wait: p50 3.06 s, p95 3.15 s, max 5.24 s (target p95 < 30 s).

## Brief burst: 6 brief users on separate accounts, back to back

183 s, 988 requests, 0 technical failures (0.00%; target < 2%). Admission refusals (designed behaviour): {'assistant_busy': 115}.

| Request class | n | p50 | p95 | p99 | max | p95 target |
| --- | --- | --- | --- | --- | --- | --- |
| job status | 687 | 10 ms | 33 ms | 53 ms | 71 ms | < 2000 ms |
| submit ack | 295 | 15 ms | 55 ms | 59 ms | 97 ms | < 2000 ms |

Jobs finished: 180 ({'succeeded': 180}); end to end, including queue wait: p50 4.06 s, p95 4.13 s, max 5.19 s (target p95 < 30 s).

