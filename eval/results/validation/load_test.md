# Load test (NFR-01)

Run at 2026-12-08T03:13:50+00:00 against https://localhost:8443 on a 2-CPU machine (the reference host has 8 cores).
The assistant used the mock model with a simulated 2.0 s generation time, so job times show queueing and the
pipeline around the model, not a language model's speed (D.3 estimates 8-15 s per answer on the lab GPU).

Sign-in (Argon2id), 20 sequential: p50 106 ms, p95 135 ms.

## Mixed workload: 14 dashboard, 4 forecast and 2 brief clients

601 s, 10542 requests, 0 technical failures (0.00%; target < 2%). Admission refusals (designed behaviour): none.

| Request class | n | p50 | p95 | p99 | max | p95 target |
| --- | --- | --- | --- | --- | --- | --- |
| dashboard | 9548 | 5 ms | 10 ms | 48 ms | 291 ms | < 2000 ms |
| forecast hit | 501 | 8 ms | 49 ms | 52 ms | 59 ms | < 3000 ms |
| forecast miss | 24 | 360 ms | 1415 ms | 1466 ms | 1466 ms | < 3000 ms |
| job status | 335 | 5 ms | 45 ms | 49 ms | 53 ms | < 2000 ms |
| submit ack | 114 | 12 ms | 54 ms | 92 ms | 121 ms | < 2000 ms |

Jobs finished: 114 ({'succeeded': 114}); end to end, including queue wait: p50 3.03 s, p95 3.08 s, max 4.2 s (target p95 < 30 s).

## Brief burst: 6 brief users on separate accounts, back to back

183 s, 1008 requests, 0 technical failures (0.00%; target < 2%). Admission refusals (designed behaviour): {'assistant_busy': 133}.

| Request class | n | p50 | p95 | p99 | max | p95 target |
| --- | --- | --- | --- | --- | --- | --- |
| job status | 689 | 6 ms | 46 ms | 49 ms | 54 ms | < 2000 ms |
| submit ack | 313 | 8 ms | 51 ms | 55 ms | 60 ms | < 2000 ms |

Jobs finished: 180 ({'succeeded': 180}); end to end, including queue wait: p50 4.04 s, p95 4.12 s, max 5.12 s (target p95 < 30 s).

