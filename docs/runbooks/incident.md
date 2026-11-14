# Incident: the site or the probe fails

Alerts: `ProbeFailed` (two consecutive failed probes), `ProbeMissing` (no probe for 3 minutes), `TargetDown`.

1. **Scope it.** `docker compose ps`. Is one service unhealthy, or all? Open `https://<host>/` from the lab network.
2. **Read the probe's own answer.** `docker compose exec -T db psql -U postgres -d rfa -c "SELECT at,
   success, step_failed, detail FROM probe_result ORDER BY at DESC LIMIT 5"`. The failed step (`login`,
   `readiness`, `logout`, `config`) says where to look.
3. **By step:**
   - `login` fails with a TLS or connection error: the edge is down or the certificate expired (`docker compose
     logs edge`; check `secrets/certs/tls.crt` dates with `openssl x509 -enddate -noout -in ...`).
   - `login` returns 401: the probe account's password differs from `secrets/probe_password`; run
     `docker compose --profile tools run --rm tools rfa create-probe-user`.
   - `login` returns 503 or 502: the API is down; see `unhealthy-service.md`.
   - `readiness` fails: the database or the current snapshot is missing (`/health/ready`, ingestion runs).
4. **Restore service first, then find the cause.** `docker compose up -d <service>` restarts a stopped service;
   `docker compose restart <service>` an unhealthy one.
5. **Record it.** Downtime counts against NFR-02; note start, end and cause in the beta log.
