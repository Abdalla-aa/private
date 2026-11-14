# Deploy, upgrade and roll back

**First deployment** (lab host, Docker Engine and Compose installed):

1. `git clone` the repository and check out the release tag.
2. `cp .env.example .env`; set `RFA_ENV=prod`, `RFA_MANIFEST_ID=<release>`, `RFA_HTTPS_BIND` to the lab interface.
3. `make secrets`, then replace `secrets/certs/tls.crt` and `tls.key` with the lab-CA certificate.
4. `make build && make up`; `docker compose ps` must show every service healthy.
5. `make seed` (or wait for the 02:00 ingestion once the export folder is populated).
6. Create real accounts with `rfa admin create-user`; never run `make demo-users` in production (it is refused
   when `RFA_ENV=prod`).
7. `make smoke` with a test account, `make check-networks`, `make egress-test`, then `sudo make host-setup RELAY_IP=...`.

**Upgrade:** `git pull` the new tag, `make build`, `make up`. `migrate` runs Alembic before `api`, `worker` and
`scheduler` start; migrations are additive (expand, then contract in a later release), so the previous release can
run against the new schema during a rollback.

**Roll back:** check out the previous tag and `make build && make up`. Do not run `alembic downgrade` in
production; restore from backup (`backup-restore.md`) only if a migration damaged data.

**Switch the assistant off** without a redeploy of the code: set `RFA_ASSISTANT_ENABLED=false` in `.env` and
`docker compose up -d api worker`. Dashboards, forecasts and template briefs keep working.
