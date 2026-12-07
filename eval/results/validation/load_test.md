# Load test (NFR-01)

Run at 2026-12-07T18:08:09+00:00 against https://localhost:8443 on a 2-CPU machine (the reference host has 8 cores).
The assistant used the mock model with a simulated 2.0 s generation time, so job times show queueing and the
pipeline around the model, not a language model's speed (D.3 estimates 8-15 s per answer on the lab GPU).

Sign-in (Argon2id), 20 sequential: p50 191 ms, p95 211 ms.

## Mixed workload: 14 dashboard, 4 forecast and 2 brief clients

602 s, 10364 requests, 0 technical failures (0.00%; target < 2%). Admission refusals (designed behaviour): none.

| Request class | n | p50 | p95 | p99 | max | p95 target |
| --- | --- | --- | --- | --- | --- | --- |
| dashboard | 9368 | 9 ms | 52 ms | 58 ms | 394 ms | < 2000 ms |
| forecast hit | 493 | 12 ms | 53 ms | 58 ms | 76 ms | < 3000 ms |
| forecast miss | 31 | 849 ms | 2673 ms | 2909 ms | 2909 ms | < 3000 ms |
| job status | 339 | 9 ms | 30 ms | 53 ms | 59 ms | < 2000 ms |
| submit ack | 113 | 20 ms | 64 ms | 214 ms | 215 ms | < 2000 ms |

Jobs finished: 113 ({'succeeded': 113}); end to end, including queue wait: p50 3.05 s, p95 3.1 s, max 5.32 s (target p95 < 30 s).

## Brief burst: 6 brief users on separate accounts, back to back

183 s, 1001 requests, 0 technical failures (0.00%; target < 2%). Admission refusals (designed behaviour): {'assistant_busy': 109}.

| Request class | n | p50 | p95 | p99 | max | p95 target |
| --- | --- | --- | --- | --- | --- | --- |
| job status | 706 | 9 ms | 16 ms | 51 ms | 60 ms | < 2000 ms |
| submit ack | 289 | 13 ms | 55 ms | 57 ms | 60 ms | < 2000 ms |

Jobs finished: 180 ({'succeeded': 180}); end to end, including queue wait: p50 4.06 s, p95 4.11 s, max 5.17 s (target p95 < 30 s).

