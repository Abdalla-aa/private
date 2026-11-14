#!/usr/bin/env bash
# Run RFA natively for development and for the end-to-end suite, without Docker.
#
#   scripts/dev-stack.sh up      create the database (first run), migrate, ingest, seed demo accounts, start services
#   scripts/dev-stack.sh down    stop the services started by `up`
#   scripts/dev-stack.sh reset   drop the dev database and local state, then `up`
#
# Needs: PostgreSQL 16 with pgvector reachable as a superuser (PGHOST/PGPORT/PGUSER/PGPASSWORD, default
# 127.0.0.1:5432 postgres), uv, and Node with pnpm for the web app. The assistant uses the labelled mock model
# (RFA_LLM_MODE=mock) unless RFA_LLM_MODE=ollama and RFA_LLM_URL point at a running Ollama.
#
# Everything local lives in .dev/ (git-ignored): generated secrets, demo passwords, artifacts, logs and pids.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEV="$ROOT/.dev"
DB_NAME="${RFA_DEV_DB:-rfa_dev}"
export PGHOST="${PGHOST:-127.0.0.1}" PGPORT="${PGPORT:-5432}" PGUSER="${PGUSER:-postgres}"
API_PORT="${RFA_DEV_API_PORT:-8000}"
FORECAST_PORT="${RFA_DEV_FORECAST_PORT:-8100}"
WEB_PORT="${RFA_DEV_WEB_PORT:-5173}"

env_vars() {
  export RFA_ENV=dev RFA_MANIFEST_ID="${RFA_MANIFEST_ID:-rm-dev}" RFA_DB_HOST="$PGHOST" RFA_DB_PORT="$PGPORT" \
    RFA_DB_NAME="$DB_NAME" RFA_SECRETS_DIR="$DEV/secrets" RFA_ARTIFACTS_DIR="$DEV/artifacts" \
    RFA_DELETION_LOG="$DEV/backups/deletion-log.jsonl" RFA_COOKIE_SECURE=false \
    RFA_FORECAST_URL="http://127.0.0.1:$FORECAST_PORT" RFA_LLM_MODE="${RFA_LLM_MODE:-mock}" \
    RFA_EMBED_MODE="${RFA_EMBED_MODE:-hashing}" RFA_INTERNAL_TOKEN_FILE="$DEV/secrets/internal_token" \
    RFA_API_WORKERS=1 RFA_FORECAST_WORKERS=1 RFA_ALEMBIC_INI="$ROOT/backend/alembic.ini"
}

secrets() {
  mkdir -p "$DEV/secrets" "$DEV/artifacts" "$DEV/backups" "$DEV/logs" "$DEV/run"
  chmod 700 "$DEV/secrets"
  for name in db_migrator_password db_api_password db_worker_password db_ingest_password db_retention_password \
    db_scheduler_password hmac_pepper internal_token probe_password; do
    [[ -s "$DEV/secrets/$name" ]] || python3 -c 'import secrets; print(secrets.token_urlsafe(24))' >"$DEV/secrets/$name"
  done
  chmod 600 "$DEV/secrets"/*
}

wait_http() { # url, seconds
  for _ in $(seq 1 "$2"); do
    curl -fsS -o /dev/null "$1" 2>/dev/null && return 0
    sleep 1
  done
  echo "timed out waiting for $1" >&2
  return 1
}

start() { # name, command...
  local name="$1"
  shift
  if [[ -f "$DEV/run/$name.pid" ]] && kill -0 "$(cat "$DEV/run/$name.pid")" 2>/dev/null; then
    echo "$name already running"
    return 0
  fi
  nohup "$@" >"$DEV/logs/$name.log" 2>&1 &
  echo $! >"$DEV/run/$name.pid"
  echo "started $name (pid $!, log .dev/logs/$name.log)"
}

up() {
  secrets
  env_vars
  if ! psql -Atc "SELECT 1 FROM pg_database WHERE datname = '$DB_NAME'" postgres | grep -q 1; then
    psql -qc "CREATE DATABASE \"$DB_NAME\"" postgres
    SECRETS_DIR="$DEV/secrets" RFA_DB_NAME="$DB_NAME" bash "$ROOT/deploy/db/bootstrap.sh"
    echo "created database $DB_NAME"
  fi
  (cd "$ROOT/backend" && uv run --frozen rfa migrate)

  start forecast env RFA_INTERNAL_TOKEN_FILE="$DEV/secrets/internal_token" PORT="$FORECAST_PORT" \
    bash -c "cd '$ROOT/forecast' && exec uv run --frozen uvicorn rfa_forecast.app:create_app --factory --host 127.0.0.1 --port $FORECAST_PORT"
  wait_http "http://127.0.0.1:$FORECAST_PORT/health" 60

  if [[ ! -f "$DEV/run/ingested" ]]; then
    (cd "$ROOT/backend" && uv run --frozen rfa generate --out "$DEV/artifacts/raw" --date "$(date +%F)" >/dev/null)
    (cd "$ROOT/backend" && uv run --frozen rfa ingest)
    (cd "$ROOT/backend" && uv run --frozen rfa seed-demo --out "$DEV/secrets/demo-accounts.txt")
    touch "$DEV/run/ingested"
  fi

  start api bash -c "cd '$ROOT/backend' && exec uv run --frozen rfa api --host 127.0.0.1 --port $API_PORT"
  start worker bash -c "cd '$ROOT/backend' && exec uv run --frozen rfa worker"
  wait_http "http://127.0.0.1:$API_PORT/health/live" 60
  if [[ "${RFA_DEV_WEB:-1}" == "1" ]]; then
    start web bash -c "cd '$ROOT/frontend' && RFA_API_URL=http://127.0.0.1:$API_PORT exec pnpm exec vite --host 127.0.0.1 --port $WEB_PORT --strictPort"
    wait_http "http://127.0.0.1:$WEB_PORT/" 60
    echo "web app: http://127.0.0.1:$WEB_PORT  (demo accounts: .dev/secrets/demo-accounts.txt)"
  fi
}

down() {
  for name in web worker api forecast; do
    if [[ -f "$DEV/run/$name.pid" ]]; then
      kill "$(cat "$DEV/run/$name.pid")" 2>/dev/null || true
      rm -f "$DEV/run/$name.pid"
      echo "stopped $name"
    fi
  done
  pkill -f "rfa_forecast.app:create_app.*--port $FORECAST_PORT" 2>/dev/null || true
  pkill -f "rfa api --host 127.0.0.1 --port $API_PORT" 2>/dev/null || true
  pkill -f "uvicorn.*rfa.api.app:create_app" 2>/dev/null || true
  pkill -f "rfa worker" 2>/dev/null || true
  pkill -f "vite --host 127.0.0.1 --port $WEB_PORT" 2>/dev/null || true
}

reset() {
  down
  psql -qc "DROP DATABASE IF EXISTS \"$DB_NAME\" WITH (FORCE)" postgres
  rm -rf "$DEV"
  up
}

case "${1:-up}" in
  up) up ;;
  down) down ;;
  reset) reset ;;
  *) echo "usage: $0 up|down|reset" >&2; exit 2 ;;
esac
