# Recovery drill (2026-12-08T03:13:50+00:00, https://localhost:8443)

| Criterion | Failure injected | Observed | Result |
| --- | --- | --- | --- |
| RC-1 | worker process killed during a job | worker healthy s: 6.3; interrupted job: failed (worker_interrupted); interrupted job final s: 68.7; next job: succeeded | pass |
| RC-2 | database stopped for 20 s | during outage: ['/units 503, /health/ready 503']; slowest call during outage s: 5.02; recovered s: 3.8; job after: succeeded | pass |
| RC-3 | forecast service stopped | while down: HTTP 200, fallback True, 0.11 s; after restart: HTTP 200, fallback False, 0.64 s | pass |

```
    0.1s  RC-1: submit a job, kill the worker process while the job runs
    0.4s    killed worker pid 8001 while the job was 'running'
    6.7s    worker healthy again after 6.3 s (restart count 1)
   75.5s    interrupted job final state: failed / worker_interrupted (68.7 s after the restart)
   77.6s    next job: succeeded in 2.1 s
   77.6s  RC-2: stop the database for 20 s
  102.5s    during the outage (2 samples): /units ['503'], /health/ready ['503'], slowest single call 5.02 s
  106.5s    readiness, sign-in and a forecast work again 3.8 s after the database restarted
  108.6s    job after the outage: succeeded in 2.1 s
  108.6s  RC-3: stop the forecast service; read a forecast on a cache miss
  109.8s    service down: HTTP 200 in 0.11 s, fallback=True, cache=miss
  122.1s    service back: HTTP 200 in 0.64 s, fallback=False, cache=miss
```
