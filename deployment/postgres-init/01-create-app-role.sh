#!/bin/sh
set -eu

: "${PULSERISK_APP_USER:?PULSERISK_APP_USER is required}"
: "${PULSERISK_APP_PASSWORD_FILE:?PULSERISK_APP_PASSWORD_FILE is required}"

case "$PULSERISK_APP_USER" in
  ""|*[!a-zA-Z0-9_]*|[0-9]*)
    echo "PULSERISK_APP_USER must be a simple PostgreSQL identifier." >&2
    exit 1
    ;;
esac
case "$POSTGRES_DB" in
  ""|*[!a-zA-Z0-9_]*|[0-9]*)
    echo "POSTGRES_DB must be a simple PostgreSQL identifier." >&2
    exit 1
    ;;
esac

APP_PASSWORD="$(cat "$PULSERISK_APP_PASSWORD_FILE")"
if [ -z "$APP_PASSWORD" ]; then
  echo "Application database password file is empty." >&2
  exit 1
fi

# Escape SQL single quotes without placing the secret in a child-process argument.
APP_PASSWORD_SQL="$(printf '%s' "$APP_PASSWORD" | sed "s/'/''/g")"
SQL_FILE="$(mktemp)"
chmod 600 "$SQL_FILE"
trap 'rm -f "$SQL_FILE"' EXIT HUP INT TERM

cat > "$SQL_FILE" <<SQL
CREATE ROLE "$PULSERISK_APP_USER" LOGIN PASSWORD '$APP_PASSWORD_SQL';
GRANT CONNECT ON DATABASE "$POSTGRES_DB" TO "$PULSERISK_APP_USER";
ALTER SCHEMA public OWNER TO "$PULSERISK_APP_USER";
GRANT ALL ON SCHEMA public TO "$PULSERISK_APP_USER";
SQL

psql --set=ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --file "$SQL_FILE"
