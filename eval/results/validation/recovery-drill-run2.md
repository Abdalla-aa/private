# Recovery drill (2026-12-07T18:04:29+00:00, https://localhost:8443)

> **Run 2, kept as recorded; superseded by run 3 (`recovery-drill.md`).** Readiness was now read correctly (503
> during the outage). RC-2 failed on its timing because the drill added up two calls per sample: `/units` and
> `/health/ready` each wait for the pool's 5 s connection timeout, so a sample took 10.6 s although no single
> call did. The criterion is per call; the drill now times each call on its own, the readiness call inside the
> api container so that `docker exec` overhead is not counted, and all three drills were repeated.

| Criterion | Failure injected | Observed | Result |
| --- | --- | --- | --- |
| RC-1 | worker process killed during a job | worker healthy s: 6.4; interrupted job: failed (worker_interrupted); interrupted job final s: 55.8; next job: succeeded | pass |
| RC-2 | database stopped for 20 s | during outage: ['/units 503, /health/ready 503']; slowest answer during outage s: 10.64; recovered s: 7.3; job after: succeeded | **fail** |
| RC-3 | forecast service stopped | while down: HTTP 200, fallback True, 0.02 s; after restart: HTTP 200, fallback False, 0.43 s | pass |

```
    0.2s  RC-1: submit a job, kill the worker process while the job runs
    0.5s    killed worker pid 2650 while the job was 'running'
    7.0s    worker healthy again after 6.4 s (restart count 2)
   62.8s    interrupted job final state: failed / worker_interrupted (55.8 s after the restart)
   65.0s    next job: succeeded in 2.1 s
   65.0s  RC-2: stop the database for 20 s
   90.4s    during the outage: /units ['503'], /health/ready ['503'], slowest 10.64 s
   98.1s    readiness, sign-in and a forecast work again 7.3 s after the database restarted
  100.7s    job after the outage: succeeded in 2.6 s
  100.7s  RC-3: stop the forecast service; read a forecast on a cache miss
  101.7s    service down: HTTP 200 in 0.02 s, fallback=True, cache=miss
  114.1s    service back: HTTP 200 in 0.43 s, fallback=False, cache=miss
```
