#!/bin/sh
# Start the AutoIntel API: bring the database schema up to date, then serve.
# Used by the Dockerfile and by Render's startCommand.
set -e
cd "$(dirname "$0")"
alembic upgrade head
exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
