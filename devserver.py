"""Kisan Mitra server: the static app plus the REST API backed by PostgreSQL.

Usage:
    python devserver.py                 # http://127.0.0.1:8800
    python devserver.py 3000            # custom port
    python devserver.py 8800 0.0.0.0    # expose on your LAN (e.g. to test on a phone)

Runs FastAPI on uvicorn. Needs PostgreSQL 16, Redis 7 and `pip install -r requirements.txt`; create the tables once with `alembic upgrade head`.
Periodic work (price alerts, contract expiry, cleanups) is done by `python -m server.scheduler` and `python -m server.worker`, not by this process.
Configuration is by environment variable:
    KM_DATABASE_URL      REQUIRED, e.g. postgresql+psycopg://user:password@localhost:5432/kisan_mitra
    KM_REDIS_URL         REQUIRED, e.g. redis://localhost:6379/0 (live events, rate limits, caches, the job queue)
    KM_SECRET            token-signing secret (default: generated once and kept in the database)
    KM_DEMO_MODE         1 (default) seeds the demo accounts; set 0 for a real deployment
    KM_ADMIN_KEY         lets scripts call /api/admin/* (X-Admin-Key header); people use scripts/make_admin.py
    KM_REGISTER_LIMIT    sign-ups per hour from one address (default 10)
    KM_CORS_ORIGIN       allow a browser app hosted elsewhere (e.g. https://user.github.io)
    DATA_GOV_IN_API_KEY  enables live mandi prices at /api/mandi
See docs/API.md for the endpoint reference.
"""
import sys

from server.app import serve

if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8800
    host = sys.argv[2] if len(sys.argv) > 2 else '127.0.0.1'
    serve(host, port)
