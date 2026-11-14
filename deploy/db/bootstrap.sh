#!/usr/bin/env bash
# Run the database bootstrap with passwords read from files (Docker secrets or ./secrets).
# Usage: bootstrap.sh            (inside the db container's docker-entrypoint-initdb.d)
#        PGHOST=... PGUSER=postgres SECRETS_DIR=./secrets RFA_DB_NAME=rfa deploy/db/bootstrap.sh
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
secrets="${SECRETS_DIR:-/run/secrets}"
db="${RFA_DB_NAME:-${POSTGRES_DB:-rfa}}"
read_secret() { tr -d '\n' < "${secrets}/$1"; }
sql="${here}/bootstrap.sql"
[ -f "$sql" ] || sql="/opt/rfa/bootstrap.sql"
psql -v ON_ERROR_STOP=1 --dbname "$db" \
  -v dbname="$db" \
  -v migrator_pw="$(read_secret db_migrator_password)" \
  -v api_pw="$(read_secret db_api_password)" \
  -v worker_pw="$(read_secret db_worker_password)" \
  -v ingest_pw="$(read_secret db_ingest_password)" \
  -v retention_pw="$(read_secret db_retention_password)" \
  -v scheduler_pw="$(read_secret db_scheduler_password)" \
  -f "$sql"
echo "rfa bootstrap: roles and extensions ready in database ${db}"
