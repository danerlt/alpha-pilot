#!/bin/bash
set -e

if [ "${SKIP_AUTO_MIGRATE:-}" = "1" ]; then
    echo "SKIP_AUTO_MIGRATE=1, skipping automatic migrations..."
else
    echo "Running pending migrations..."
    python scripts/upgrade_db.py
fi

echo "Starting uvicorn..."
exec uvicorn src.app:app --host 0.0.0.0 --port 8000 --root-path "${ROOT_PATH:-}"
