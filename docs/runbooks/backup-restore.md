# Backup and restore

**What to keep:** the database (`pgdata`), the deletion log (`backups` volume: `/srv/backups/deletion-log.jsonl`)
and `./secrets`. Generated exports in the `artifacts` volume can be regenerated.

**Nightly backup** (01:30, systemd timer on the lab host; the architecture's `age` recipient is the operator's key):

```bash
ts=$(date +%F)
docker compose exec -T db pg_dump -U postgres -Fc rfa | age -r "$(cat /srv/rfa/prod/backup_age_recipient)" \
  > /srv/backups/rfa-$ts.dump.age
docker compose cp scheduler:/srv/backups/deletion-log.jsonl /srv/backups/deletion-log-$ts.jsonl
find /srv/backups -name 'rfa-*.dump.age' -mtime +14 -delete    # 14 days (NFR-10)
```

**Restore:**

```bash
age -d -i operator.key /srv/backups/rfa-<date>.dump.age > /tmp/rfa.dump
deploy/host/restore.sh /tmp/rfa.dump      # stops writers, restores, checks ownership, re-applies deletions, restarts
make smoke
shred -u /tmp/rfa.dump
```

`deploy/host/restore.sh` restores as the PostgreSQL superuser **with owners preserved**. Do not add
`--no-owner`: the `SECURITY DEFINER` functions (job claim, deletion, reaper, four-eyes) must stay owned by
`rfa_definer`, which bypasses row-level security. The first restore rehearsal used `--no-owner`; the functions
then belonged to `rfa_migrator`, the worker could no longer claim jobs and re-applied deletions removed nothing. The
script now refuses to start the services if any of those functions has the wrong owner.

`rfa restore-deletions` (run by the script) is required after every restore: a backup taken before a user's
deletion request still holds their questions, and the deletion log, kept outside the database, removes them again.

**Rehearsal:** `scripts/restore_drill.sh` (or `make restore-drill`) takes a backup, lets `analyst.c` delete their
questions, restores the earlier backup and checks that the questions stay deleted and the smoke test passes. The
latest run is in `eval/results/restore-drill.txt`; the integration test `test_restore_reapplies_the_deletion_log`
covers the same path in CI.
