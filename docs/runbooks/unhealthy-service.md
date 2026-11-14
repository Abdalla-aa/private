# A service is unhealthy

Compose marks a container unhealthy but does not restart it on health alone. For each service:

| Service | Health check | First things to check |
| --- | --- | --- |
| `db` | `pg_isready` | Disk space (`df -h`), `docker compose logs db`; never delete the `pgdata` volume |
| `api` | `GET /health/ready` (503 only when the database is down) | `docker compose logs api`; database reachable; secrets present in `/run/secrets` |
| `worker` | heartbeat file younger than 60 s | Logs; the reaper fails jobs of a dead worker after 60 s, so users see `worker_interrupted`, not a hang |
| `scheduler` | tick file younger than 120 s | Logs; a failed ingestion leaves the previous snapshot in service |
| `forecast` | `GET /health` | Logs; while it is down, forecasts are served by the labelled seasonal-naive fallback |
| `edge` | `GET :8081/nginx-health` | `docker compose logs edge`; certificate files mounted; `nginx -t` inside the container |
| `llm` (gpu) | `ollama ps` | GPU visible (`nvidia-smi`), models pulled (`make pull-models`); the breaker refuses jobs while it is down |

Then `docker compose restart <service>` and watch `docker compose ps` until it is healthy again. If it fails
repeatedly after a release, roll back (`deploy.md`).
