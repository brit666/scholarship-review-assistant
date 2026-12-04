#!/bin/sh
# Runs INSIDE the backup container (called by restore.sh). Not meant to be run by hand.
set -eu
SECRETS_DIR="${SECRETS_DIR:-/run/secrets-app}"
OBJECT_DIR="${OBJECT_STORE_DIR:-/var/lib/objects}"
export PGHOST="${PGHOST:-db}" PGUSER="${PGUSER:-owner}"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tar -C "$work" -xzf /restore/archive.tar.gz
[ -f "$work/db.dump" ] && [ -f "$work/MANIFEST" ] || { echo "This does not look like a backup made by this tool."; exit 1; }

# fresh database, then load. The app roles are created by migrations on the next start, so dump has no owners/privileges.
psql -d postgres -v ON_ERROR_STOP=1 -q -c "DROP DATABASE IF EXISTS app WITH (FORCE)" -c "CREATE DATABASE app"
# the runtime role is cluster-wide and normally created by migration 0001; a brand-new cluster lacks it, and the
# dump's grants (and RLS policies) reference it. Same definition as the migration: no superuser, no BYPASSRLS.
psql -d postgres -v ON_ERROR_STOP=1 -q -c "DO \$\$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='app') THEN CREATE ROLE app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE; END IF; END \$\$"
pg_restore --no-owner --exit-on-error -d app "$work/db.dump"

# objects and keys: replace contents (mounted read-write only for this one-off run)
find "$SECRETS_DIR" -mindepth 1 -delete 2>/dev/null || true
cp -a "$work/secrets"/. "$SECRETS_DIR"/
if [ -d "$OBJECT_DIR" ]; then
  find "$OBJECT_DIR" -mindepth 1 -delete 2>/dev/null || true
  tar -C "$OBJECT_DIR" -xf "$work/objects.tar"
fi
# the app runs as uid 10001; files copied here as root would otherwise be unreadable to it
chown -R 10001:10001 "$SECRETS_DIR" "$OBJECT_DIR" 2>/dev/null || true
chmod 600 "$SECRETS_DIR"/* 2>/dev/null || true
echo "Database, files and keys restored."
