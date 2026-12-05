# Runbook

For whoever operates the backend. Commands run from the repository folder on the host.

## Backup

- Automatic: the `backup` service writes `backup-<UTC time>.tar.gz` nightly into the `backups` volume and keeps 7 days.
- On demand: `sh deploy/backup.sh` writes to `./var/backups/`. Copy it off the machine regularly.
- The archive holds three things: a PostgreSQL dump, the uploaded-file store, and the **secrets (encryption and signing keys)**. Treat it as the most sensitive file you own. Data without the keys cannot be read; the keys must not leak.

## Restore (also the restore drill)

1. Prepare a host with Docker and a filled `.env` (a new host: see README, "Moving the backend").
2. `sh deploy/restore.sh <archive>` (type `restore` to confirm, or add `--yes`). It stops the stack, replaces the database, files and keys with the archive's, starts everything (migrations are idempotent, an existing admin is never overwritten) and runs `scripts/verify_restore.py`.
3. `verify_restore.py` checks: row-level security forced on every tenant table; the `app` role cannot bypass it; the conflict and budget trigger functions exist; approved awards do not exceed any scholarship budget; every stored decision and review signature verifies with the restored key; every stored document file exists. Exit code 0 means all passed.
4. Log in and spot-check an application.

Drill record (2026-12-05, local Docker Desktop, test project, `API_DOMAIN=localhost`): backed up a stack holding an admin and one applicant, deleted all of that project's volumes, restored the archive into the empty install. Both accounts could log in, the signing public key was byte-identical, `init` generated no new keys, RLS was still forced, and `verify_restore.py` passed. That drill held no signed decisions; the automated test `tests/integration/test_backup_restore.py` covers a dump and restore with signed decisions and reviews, and shows that a restore with an altered row or the wrong key fails. **A drill on a real host with a real hostname has not been done.**

## Rollback

- **Bad release (code):** images are tagged with the commit SHA in GHCR. Set the tag you want in `docker-compose.yml` (`image: ghcr.io/<owner>/scholarship-review-assistant:<sha>`) and run `docker compose up -d`. Migrations only move forward: if a release added a migration, roll back by restoring a backup taken before the upgrade, not by running an older image on a newer schema.
- **Bad data change:** restore the last good backup (above). Anything after that backup is lost.
- Always run `sh deploy/backup.sh` before upgrading.

## Upgrade

`git pull`, `sh deploy/backup.sh`, `docker compose up -d --build`. The `init` service runs migrations first; if it fails nothing else starts and `docker compose logs init` says why.

## Key rotation

Two separate keys live in the `secrets` volume. Neither can be rotated by editing a file; both need a controlled procedure, and neither is automated yet.

- **Signing key (`signing_private.pem`):** existing decisions record `signer_key_id` and are verified with the key that signed them. Replacing the key would make old signatures fail verification. Selecting a verification key by id is **not implemented**. Until it is, do not replace this key. If it is compromised, treat signatures made after the compromise as untrusted, export the data, and start a new install.
- **Data-encryption key (`data_encryption.key`):** every encrypted field and file is sealed with it. Rotation means decrypting everything with the old key and re-encrypting with the new one in a maintenance window. **No re-encryption tool exists yet.** Keep the key backed up with the data.
- If a backup archive leaks, assume the keys leaked with it.

## Routine checks

- `docker compose ps` (all `healthy` or `Up`); `https://<API_DOMAIN>/healthz` and `/readyz`.
- `docker compose logs --tail 100 backup` shows the last backup line; the newest archive should be under 36 hours old.
- Free disk space for the Docker volumes (database, uploads, backups).

## Certificates

Caddy renews them automatically and keeps them in the `caddy_data` volume. If the hostname or IP changes, update DNS first; do not delete the volume.
