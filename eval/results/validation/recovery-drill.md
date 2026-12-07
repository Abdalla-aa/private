# Recovery drill (2026-12-07T18:07:57+00:00, https://localhost:8443)

| Criterion | Failure injected | Observed | Result |
| --- | --- | --- | --- |
| RC-1 | worker process killed during a job | worker healthy s: 6.4; interrupted job: failed (worker_interrupted); interrupted job final s: 83.3; next job: succeeded | pass |
| RC-2 | database stopped for 20 s | during outage: ['/units 503, /health/ready 503']; slowest call during outage s: 5.03; recovered s: 3.6; job after: succeeded | pass |
| RC-3 | forecast service stopped | while down: HTTP 200, fallback True, 0.04 s; after restart: HTTP 200, fallback False, 0.64 s | pass |

```
    0.2s  RC-1: submit a job, kill the worker process while the job runs
    0.5s    killed worker pid 5913 while the job was 'running'
    6.9s    worker healthy again after 6.4 s (restart count 3)
   90.3s    interrupted job final state: failed / worker_interrupted (83.3 s after the restart)
   92.9s    next job: succeeded in 2.6 s
   92.9s  RC-2: stop the database for 20 s
  118.2s    during the outage (2 samples): /units ['503'], /health/ready ['503'], slowest single call 5.03 s
  122.1s    readiness, sign-in and a forecast work again 3.6 s after the database restarted
  126.9s    job after the outage: succeeded in 4.6 s
  126.9s  RC-3: stop the forecast service; read a forecast on a cache miss
  127.7s    service down: HTTP 200 in 0.04 s, fallback=True, cache=miss
  139.1s    service back: HTTP 200 in 0.64 s, fallback=False, cache=miss
```
