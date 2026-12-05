#!/bin/sh
# Backup: ONE archive containing the database dump, the uploaded-file store and the secrets (keys).
# THE ARCHIVE CONTAINS THE ENCRYPTION AND SIGNING KEYS. Store it somewhere private.
#
#   Inside the `backup` compose service:   sh /deploy/backup.sh --loop     (nightly, keeps 7 days)
#   On the host, one archive right now:    sh deploy/backup.sh              (writes to ./var/backups/)
set -eu
# Git Bash on Windows would otherwise rewrite container paths such as /deploy
export MSYS_NO_PATHCONV=1

BACKUP_DIR="${BACKUP_DIR:-/backups}"
SECRETS_DIR="${SECRETS_DIR:-/run/secrets-app}"
OBJECT_DIR="${OBJECT_STORE_DIR:-/var/lib/objects}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-7}"
PGHOST="${PGHOST:-db}"
PGUSER="${PGUSER:-owner}"
PGDATABASE="${PGDATABASE:-app}"
export PGHOST PGUSER PGDATABASE

do_backup() {
  umask 077
  mkdir -p "$BACKUP_DIR"
  stamp=$(date -u +%Y%m%d-%H%M%S)
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  mkdir "$work/payload"
  pg_dump --format=custom --no-owner --file="$work/payload/db.dump"
  if [ -d "$OBJECT_DIR" ]; then tar -C "$OBJECT_DIR" -cf "$work/payload/objects.tar" .; else tar -cf "$work/payload/objects.tar" -T /dev/null; fi
  mkdir "$work/payload/secrets"
  cp -a "$SECRETS_DIR"/. "$work/payload/secrets/"
  echo "format=1 created_utc=$stamp" > "$work/payload/MANIFEST"
  tar -C "$work/payload" -czf "$work/out.tar.gz" .
  mv "$work/out.tar.gz" "$BACKUP_DIR/backup-$stamp.tar.gz"
  trap - EXIT; rm -rf "$work"
  find "$BACKUP_DIR" -name 'backup-*.tar.gz' -mtime "+$RETENTION_DAYS" -delete
  echo "Backup written: $BACKUP_DIR/backup-$stamp.tar.gz"
}

case "${1:-host}" in
  --once) do_backup ;;
  --loop)
    while true; do
      do_backup || echo "Backup FAILED; will retry in an hour." >&2
      sleep 86400
    done ;;
  host)
    command -v docker >/dev/null 2>&1 || { echo "Docker is not installed or not on PATH."; exit 1; }
    mkdir -p var/backups
    docker compose run --rm --no-deps -v "$(pwd)/var/backups:/backups" backup sh /deploy/backup.sh --once
    echo "Archive is in ./var/backups/. It contains your keys: keep it private." ;;
  *) echo "usage: backup.sh [--once|--loop]"; exit 2 ;;
esac
