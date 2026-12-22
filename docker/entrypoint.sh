#!/bin/sh
# Container entrypoint: on the first start of an empty data volume, restore the
# SQLite database shipped with the deployment bundle (mounted at /app/seed).
# An existing database is never overwritten.
set -eu

DB_PATH="${PACKFLOW_DB_PATH:-/app/data/packflow.db}"
SEED_DB="${PACKFLOW_SEED_DB:-/app/seed/packflow.db}"

if [ ! -s "$DB_PATH" ] && [ -s "$SEED_DB" ]; then
    echo "[entrypoint] No database at $DB_PATH; restoring $SEED_DB"
    mkdir -p "$(dirname "$DB_PATH")"
    cp "$SEED_DB" "$DB_PATH.restoring"
    mv "$DB_PATH.restoring" "$DB_PATH"
elif [ -s "$DB_PATH" ]; then
    echo "[entrypoint] Using existing database at $DB_PATH"
else
    echo "[entrypoint] No database and no seed found; starting with a new database"
fi

exec "$@"
