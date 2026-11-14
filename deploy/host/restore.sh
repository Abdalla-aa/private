#!/usr/bin/env bash
# Restore the database from a pg_dump custom-format file, then re-apply the deletion log (FR-11, NFR-10).
#   deploy/host/restore.sh /path/to/rfa.dump        (decrypt an .age backup first: age -d -i key file > rfa.dump)
#
# Ownership matters: the SECURITY DEFINER functions (job claim, deletion, four-eyes, reaper) must stay owned by
# rfa_definer, which bypasses row-level security. Restoring with --no-owner hands them to the restoring role and
# silently breaks the worker and deletions - the restore rehearsal found exactly that - so this script restores
# as the superuser with owners preserved and checks the result before starting the services again.
set -euo pipefail
DUMP="${1:?usage: restore.sh <dump file>}"
DC="${COMPOSE:-docker compose}"
$DC stop api worker scheduler
$DC exec -T db dropdb -U postgres --if-exists rfa
$DC exec -T db createdb -U postgres -O rfa_migrator rfa
$DC exec -T db pg_restore -U postgres -d rfa --exit-on-error <"$DUMP"
bad=$($DC exec -T db psql -U postgres -d rfa -Atc "SELECT string_agg(proname, ', ') FROM pg_proc
       WHERE proname IN ('rfa_claim_job', 'rfa_delete_user_jobs', 'rfa_four_eyes', 'rfa_mark_ai_sourced',
                         'rfa_queue_state', 'rfa_reap_jobs') AND proowner <> 'rfa_definer'::regrole")
if [[ -n "$bad" ]]; then
  echo "restore check failed: not owned by rfa_definer: $bad" >&2
  exit 1
fi
$DC --profile tools run --rm tools rfa restore-deletions
$DC up -d --wait api worker scheduler
echo "restore complete; run make smoke"
