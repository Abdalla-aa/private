# Recovery drill (2026-12-07T18:01:27+00:00, https://localhost:8443)

> **Run 1, kept as recorded; superseded by run 2 (`recovery-drill.md`).** RC-2 failed here because the drill asked
> for readiness through the edge, which does not publish the API's health endpoints and answers `/health/ready` with
> the web app (HTTP 200). That was a defect in the drill, not in the system: `/units` did answer 503 throughout.
> The drill now asks the API inside its container, as Docker's health check does, and all three drills were repeated.

| Criterion | Failure injected | Observed | Result |
| --- | --- | --- | --- |
| RC-1 | worker process killed during a job | worker healthy s: 6.421049596000103; interrupted job: failed (worker_interrupted); interrupted job final s: 78.2; next job: succeeded | pass |
| RC-2 | database stopped for 20 s | during outage: ['/units 503, /health/ready 200']; slowest answer during outage s: 5.01; recovered s: 8.1; job after: succeeded | **fail** |
| RC-3 | forecast service stopped | while down: HTTP 200, fallback True, 0.03 s; after restart: HTTP 200, fallback False, 0.7 s | pass |

```
    0.2s  RC-1: submit a job, kill the worker process while the job runs
    0.5s    killed worker pid 29663 while the job was 'running'
    7.0s    worker healthy again after 6.4 s (restart count 1)
   85.2s    interrupted job final state: failed / worker_interrupted (78.2 s after the restart)
   87.3s    next job: succeeded in 2.1 s
   87.3s  RC-2: stop the database for 20 s
  108.7s    during the outage: /units ['503'], /health/ready ['200'], slowest 5.01 s
  117.1s    readiness, sign-in and a forecast work again 8.1 s after the database restarted
  121.8s    job after the outage: succeeded in 4.6 s
  121.8s  RC-3: stop the forecast service; read a forecast on a cache miss
  122.7s    service down: HTTP 200 in 0.03 s, fallback=True, cache=miss
  134.2s    service back: HTTP 200 in 0.70 s, fallback=False, cache=miss
```
