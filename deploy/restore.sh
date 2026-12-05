#!/bin/sh
# Restore a backup archive into this install (a fresh install is the normal case), then re-run the
# invariant and signature checks. THIS REPLACES the database, uploaded files and keys of this install.
#
#   sh deploy/restore.sh var/backups/backup-YYYYmmdd-HHMMSS.tar.gz [--yes]
set -eu
# Git Bash on Windows would otherwise rewrite container paths such as /deploy
export MSYS_NO_PATHCONV=1

archive="${1:-}"
[ -n "$archive" ] && [ -f "$archive" ] || { echo "usage: sh deploy/restore.sh <backup-archive.tar.gz> [--yes]"; exit 2; }
command -v docker >/dev/null 2>&1 || { echo "Docker is not installed or not on PATH."; exit 1; }
[ -f .env ] || { echo "No .env file. Create it first (see README), then restore."; exit 1; }

if [ "${2:-}" != "--yes" ]; then
  printf "This REPLACES all data and keys in this install with the archive's contents. Type 'restore' to continue: "
  read -r answer
  [ "$answer" = "restore" ] || { echo "Cancelled."; exit 1; }
fi

abs=$(cd "$(dirname "$archive")" && pwd)/$(basename "$archive")

echo "1/5 Stopping the application (database stays up)..."
docker compose down --remove-orphans >/dev/null 2>&1 || true
docker compose up -d db
echo "    waiting for the database..."
i=0
until docker compose exec -T db pg_isready -U owner -d postgres >/dev/null 2>&1; do
  i=$((i + 1)); [ "$i" -lt 60 ] || { echo "The database did not start. Check: docker compose logs db"; exit 1; }
  sleep 2
done

echo "2/5 Restoring database, files and keys from the archive..."
# Runs in the postgres image: it has pg_restore, and mounts the same volumes the app uses.
docker compose --profile tools run --rm --no-deps -v "$abs:/restore/archive.tar.gz:ro" restore

echo "3/5 Starting the application (runs migrations; an existing admin is never overwritten)..."
docker compose up -d --build

echo "4/5 Checking invariants and signatures..."
docker compose run --rm --no-deps init python scripts/verify_restore.py

echo "5/5 Restore finished. Check https://<API_DOMAIN>/healthz and log in."
