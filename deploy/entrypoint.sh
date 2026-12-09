#!/bin/sh
# Container start: bring the database up to date, then run the server. Used by the Dockerfile.
# KM_DATABASE_URL must be set (docker-compose.yml and render.yaml do that).
set -e
if [ -z "$KM_DATABASE_URL" ]; then
  echo "KM_DATABASE_URL is not set. Example: postgresql+psycopg://user:password@db:5432/kisan_mitra" >&2
  exit 1
fi
alembic upgrade head
exec python devserver.py "${PORT:-8800}" 0.0.0.0
