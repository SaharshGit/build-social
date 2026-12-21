#!/usr/bin/env bash
# Nightly database backup: dumps Postgres and uploads it to gs://$BUILDSOCIAL_BACKUP_BUCKET/backups/.
# Run from the repo folder on the server, where .env.production is.
#
#   deploy/backup.sh               # dump and upload to the bucket
#   deploy/backup.sh ./backups     # dump into a local folder instead (for trying it on a laptop)
#
# Every night, by cron on the server (crontab -e; the server's clock is UTC, so 03:15 = 08:45 IST):
#   15 3 * * * cd /opt/buildsocial && deploy/backup.sh >> /var/log/buildsocial-backup.log 2>&1
#
# Keeping 14 days: the bucket deletes old dumps itself. Apply the rule once (it only touches backups/):
#   gcloud storage buckets update gs://BUCKET --lifecycle-file=deploy/backup-lifecycle.json
#
# Restoring a dump (this REPLACES what is in the database):
#   gcloud storage cp gs://BUCKET/backups/buildsocial-<time>.dump restore.dump
#   docker compose -f docker-compose.prod.yml --env-file .env.production stop api worker
#   docker compose -f docker-compose.prod.yml --env-file .env.production exec -T postgres \
#       pg_restore -U buildsocial -d buildsocial --clean --if-exists < restore.dump
#   docker compose -f docker-compose.prod.yml --env-file .env.production start api worker
set -euo pipefail

compose=(docker compose -f docker-compose.prod.yml --env-file .env.production)
stamp="$(date -u +%Y-%m-%dT%H%M%SZ)"
name="buildsocial-${stamp}.dump"
local_dir="${1:-}"

# Only this one setting is read from .env.production (the file isn't run as a script).
bucket="$(grep -E '^BUILDSOCIAL_BACKUP_BUCKET=' .env.production | tail -n1 | cut -d= -f2- | tr -d '"'"'"' ')"
if [[ -z "$local_dir" && -z "$bucket" ]]; then
  echo "$(date -u +%FT%TZ) backup FAILED: set BUILDSOCIAL_BACKUP_BUCKET in .env.production" >&2
  exit 1
fi

tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT

# -Fc: Postgres's compressed format, restored with pg_restore.
"${compose[@]}" exec -T postgres pg_dump -U buildsocial -d buildsocial -Fc > "$tmp"
# Never upload a broken dump: it must be non-empty and readable by pg_restore.
if [[ ! -s "$tmp" ]] || ! "${compose[@]}" exec -T postgres pg_restore --list < "$tmp" > /dev/null; then
  echo "$(date -u +%FT%TZ) backup FAILED: the dump is empty or unreadable" >&2
  exit 1
fi

if [[ -n "$local_dir" ]]; then
  mkdir -p "$local_dir"
  cp "$tmp" "$local_dir/$name"
  where="$local_dir/$name"
else
  gcloud storage cp --quiet "$tmp" "gs://${bucket}/backups/${name}"
  where="gs://${bucket}/backups/${name}"
fi
echo "$(date -u +%FT%TZ) backup ok: $where ($(du -h "$tmp" | cut -f1))"
