#!/usr/bin/env bash
# Restore rehearsal (architecture H.2, IT-RESTORE on the running stack): take a backup, let a user delete their
# questions, restore the backup, and check that the deletion is re-applied and the stack still works.
#   PORT=8443 scripts/restore_drill.sh          (needs the demo accounts; writes eval/results/restore-drill.txt)
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${PORT:-443}"
export RFA_HTTPS_PORT="$PORT"
ENV_FILES=""
[[ -f .env ]] && ENV_FILES+=" --env-file .env"
[[ -n "${OFFLINE:-}" ]] && ENV_FILES+=" --env-file .env.offline"
export COMPOSE="docker compose$ENV_FILES"
PY="${PY:-backend/.venv/bin/python}"
BASE="https://localhost:$PORT"
OUT=eval/results/restore-drill.txt
DUMP="$(mktemp)"
trap 'rm -f "$DUMP"' EXIT
log() { echo "$(date -u +%H:%M:%S) $*" | tee -a "$OUT"; }
: >"$OUT"
count() { $COMPOSE exec -T db psql -U postgres -d rfa -Atc "SELECT count(*) FROM assistant_job WHERE id = '$1'"; }

log "1. analyst.c asks a question"
JOB=$(BASE="$BASE" $PY - <<'PY'
import os, time, httpx
acc = {p[0]: p[2] for p in (l.split() for l in open("secrets/demo-accounts.txt")) if len(p) >= 3}
c = httpx.Client(base_url=os.environ["BASE"] + "/api/v1", verify=False)
csrf = c.post("/auth/login", json={"username": "analyst.c", "password": acc["analyst.c"]}).json()["csrf_token"]
body = {"unit_id": "U20", "language": "en", "question": "Readiness forecast for the restore drill"}
job = c.post("/assistant/jobs", json=body, headers={"X-CSRF-Token": csrf}).json()["job_id"]
while c.get(f"/assistant/jobs/{job}").json()["status"] in ("queued", "running"):
    time.sleep(0.5)
print(job)
PY
)
log "   job $JOB is stored: rows = $(count "$JOB")"
log "2. backup: pg_dump -Fc"
$COMPOSE exec -T db pg_dump -U postgres -Fc rfa >"$DUMP"
log "   $(du -h "$DUMP" | cut -f1) dump"
log "3. analyst.c deletes their questions and answers"
BASE="$BASE" $PY - <<'PY' | tee -a "$OUT"
import os, httpx
acc = {p[0]: p[2] for p in (l.split() for l in open("secrets/demo-accounts.txt")) if len(p) >= 3}
c = httpx.Client(base_url=os.environ["BASE"] + "/api/v1", verify=False)
csrf = c.post("/auth/login", json={"username": "analyst.c", "password": acc["analyst.c"]}).json()["csrf_token"]
r = c.post("/me/deletion-requests", json={"scope": "my_questions_and_results"}, headers={"X-CSRF-Token": csrf})
print("   deletion request", r.status_code, r.json()["deleted"])
PY
log "   rows after the deletion = $(count "$JOB")"
log "4. restore the backup taken before the deletion (deploy/host/restore.sh)"
deploy/host/restore.sh "$DUMP" 2>&1 | grep -E "re-applied|restore" | tee -a "$OUT"
log "   rows after restore + restore-deletions = $(count "$JOB") (expected 0)"
log "5. smoke test after the restore"
$PY scripts/smoke.py --base-url "$BASE" --accounts secrets/demo-accounts.txt --ca secrets/certs/tls.crt | tail -1 | tee -a "$OUT"
