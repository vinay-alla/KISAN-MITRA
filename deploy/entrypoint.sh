#!/bin/sh
# Container start. KM_ROLE chooses what this container is (docker-compose.yml starts one of each):
#   server     (default) the web server; applies pending database migrations first unless KM_SKIP_MIGRATIONS=1
#   worker     runs background jobs from the queue
#   scheduler  queues the periodic jobs (one is enough; more are harmless)
#   migrate    applies the database migrations and exits
# KM_DATABASE_URL and KM_REDIS_URL must be set (docker-compose.yml and render.yaml do that).
set -e
if [ -z "$KM_DATABASE_URL" ]; then
  echo "KM_DATABASE_URL is not set. Example: postgresql+psycopg://user:password@db:5432/kisan_mitra" >&2
  exit 1
fi
role="${KM_ROLE:-server}"
case "$role" in
  server|worker|scheduler)
    if [ -z "$KM_REDIS_URL" ]; then
      echo "KM_REDIS_URL is not set. Example: redis://redis:6379/0" >&2
      exit 1
    fi ;;
esac
case "$role" in
  migrate)
    exec alembic upgrade head ;;
  server)
    if [ "$KM_SKIP_MIGRATIONS" != "1" ]; then alembic upgrade head; fi
    exec python devserver.py "${PORT:-8800}" 0.0.0.0 ;;
  worker)
    exec python -m server.worker ;;
  scheduler)
    exec python -m server.scheduler ;;
  *)
    echo "KM_ROLE must be server, worker, scheduler or migrate (got: $role)" >&2
    exit 1 ;;
esac
