#!/usr/bin/env bash
# Validation runs for VALIDATION.md, with every raw result in eval/results/validation/.
#
#   scripts/validate.sh tests     forecast, backend (unit + integration) and web tests: JUnit XML and coverage
#                                 (integration tests need PostgreSQL 16 + pgvector, see backend/tests/conftest.py)
#   scripts/validate.sh stack     against the running stack: smoke test, browser end-to-end tests, security checks
#   scripts/validate.sh recovery  recovery drill RC-1..RC-3 on the running stack (a Linux Docker host)
#   scripts/validate.sh load      load test (NFR-01) with container CPU and memory sampled every 5 s
#   scripts/validate.sh summary   test-summary.md from the JUnit and coverage files
#
# PORT (default 443) and OFFLINE=1 work as in the Makefile; `make validate`, `make validate-stack` etc. call this.
# A failing test does not stop the run: every suite runs, and the summary reports what failed.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
OUT=eval/results/validation
PORT="${PORT:-443}"
BASE="https://localhost:$PORT"
ENV_FILES=""
[[ -f .env ]] && ENV_FILES+=" --env-file .env"
[[ -n "${OFFLINE:-}" ]] && ENV_FILES+=" --env-file .env.offline"
COMPOSE="docker compose$ENV_FILES"
PY=backend/.venv/bin/python
# The egress probe needs an image with curl: the official curl image, or the nginx stand-in when registries are
# unreachable (OFFLINE=1). A probe that cannot start counts as a failure, never as isolation.
if [[ -n "${OFFLINE:-}" ]]; then PROBE_DEFAULT=rfa-local/nginx:1.24.0-noble; else PROBE_DEFAULT=curlimages/curl:8.23.0; fi
PROBE_IMAGE="${EGRESS_PROBE_IMAGE:-$PROBE_DEFAULT}"
mkdir -p "$OUT"
status=0

tests() {
  (cd forecast && uv run --frozen pytest -q --junitxml="../$OUT/junit-forecast.xml" --cov --cov-report=term \
    --cov-report="xml:../$OUT/coverage-forecast.xml" --cov-report="json:../$OUT/coverage-forecast.json") \
    2>&1 | tee "$OUT/forecast-tests.txt" || status=1
  (cd backend && uv run --frozen pytest -q --junitxml="../$OUT/junit-backend.xml" --cov=rfa --cov-report=term \
    --cov-report="xml:../$OUT/coverage-backend.xml" --cov-report="json:../$OUT/coverage-backend.json") \
    2>&1 | tee "$OUT/backend-tests.txt" || status=1
  (cd frontend && pnpm exec vitest run --coverage --coverage.reportsDirectory="../$OUT/coverage-web" \
    --coverage.reporter=text-summary --coverage.reporter=json-summary --coverage.reporter=cobertura \
    --reporter=default --reporter=junit --outputFile.junit="../$OUT/junit-web.xml") \
    2>&1 | tee "$OUT/web-tests.txt" || status=1
}

stack() {
  $PY scripts/smoke.py --base-url "$BASE" --accounts secrets/demo-accounts.txt --ca secrets/certs/tls.crt \
    --junit "$OUT/junit-smoke.xml" 2>&1 | tee "$OUT/smoke.txt" || status=1
  (cd backend && uv run --frozen pytest ../e2e -q --base-url "$BASE" --junitxml="../$OUT/junit-e2e.xml" \
    --evidence-dir "../$OUT/e2e") 2>&1 | tee "$OUT/e2e.txt" || status=1
  $PY scripts/security_checks.py --base-url "$BASE" --compose "$COMPOSE" --probe-image "$PROBE_IMAGE" \
    --out "$OUT/security-checks.md" 2>&1 | tee "$OUT/security-checks.txt" || status=1
}

recovery() {
  $PY scripts/recovery_drill.py --base-url "$BASE" --compose "$COMPOSE" --out "$OUT/recovery-drill" || status=1
}

load() {
  # Expire the forecast cache so that misses are measured too, then sample docker stats every 5 s during the test.
  $COMPOSE exec -T db psql -U postgres -d rfa -qc "UPDATE forecast_run SET expires_at = now() - interval '1 second'"
  : >"$OUT/resources.csv"
  (while true; do
    docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}},{{.MemPerc}}' |
      sed "s/^/$(date +%s),/" >>"$OUT/resources.csv"
    sleep 5
  done) &
  sampler=$!
  $PY eval/load_test.py --base-url "$BASE" --accounts secrets/demo-accounts.txt --ca secrets/certs/tls.crt \
    --duration 600 --min-jobs 100 --burst-duration 180 --out "$OUT/load_test" 2>&1 | tee "$OUT/load-test.txt" || status=1
  kill "$sampler" 2>/dev/null
  python3 scripts/resource_summary.py "$OUT/resources.csv" >"$OUT/resources.md" || status=1
}

summary() {
  python3 scripts/test_summary.py "$OUT" >"$OUT/test-summary.md" && cat "$OUT/test-summary.md"
}

case "${1:-}" in
  tests | stack | recovery | load | summary) "$1" ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac
exit $status
