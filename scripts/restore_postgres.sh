#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
if [[ $# -ne 1 || ! -f "$1" ]]; then echo "Usage: CONFIRM_RESTORE=YES $0 path/to/backup.dump" >&2; exit 2; fi
if [[ "${CONFIRM_RESTORE:-}" != "YES" ]]; then echo "Refusing destructive restore; set CONFIRM_RESTORE=YES after verifying the backup." >&2; exit 2; fi
COMPOSE_FILE="${COMPOSE_FILE:-deployment/docker-compose.prod.yml}"
ENV_FILE="${ENV_FILE:-.env}"
docker compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" exec -T db sh -ec 'pg_restore --exit-on-error --clean --if-exists --no-owner --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"' < "$1"
echo "Restore completed from $1"
