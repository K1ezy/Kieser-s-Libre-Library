#!/usr/bin/env bash
# ==============================================================================
# Daily Automated Backup Cron Script for Libre-Library on OCI
#
# Runs `tools/backup.py --backup` inside the running libre-library container
# (MongoDB collections, books, ChromaDB, private user_ids, uploads, SQLite WAL)
# and prunes backup folders older than RETENTION_DAYS (default: 7).
#
# Install via `crontab -e`:
#   30 2 * * * /opt/libre-library/deploy/oci_backup_cron.sh >> /var/log/libre-backup.log 2>&1
# ==============================================================================

set -euo pipefail

APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
RETENTION_DAYS="${RETENTION_DAYS:-7}"

cd "$APP_DIR"
echo "[$(date -u +"%Y-%m-%dT%H:%M:%SZ")] Starting Libre-Library backup..."

docker compose -f docker-compose.yml -f deploy/docker-compose.prod.yml \
  exec -T libre-library python tools/backup.py --backup

if [[ -d "${APP_DIR}/backups" ]]; then
  find "${APP_DIR}/backups" -maxdepth 1 -mindepth 1 -type d -name "backup_*" -mtime +"${RETENTION_DAYS}" -exec rm -rf {} +
fi

echo "[$(date -u +"%Y-%m-%dT%H:%M:%SZ")] Backup complete (retention: ${RETENTION_DAYS} days)."
