#!/bin/sh
# Run migrations, then serve. Ingest of SAMPLES_DIR starts in the background inside the app.
set -e

mkdir -p "${RESULTS_DIR:-/app/results}" "${UPLOADS_DIR:-/app/uploads}" "${CACHE_DIR:-/app/cache}"

echo "entrypoint: alembic upgrade head"
alembic upgrade head

if [ "$#" -gt 0 ]; then
  exec "$@"
fi

echo "entrypoint: starting API on :8000"
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
