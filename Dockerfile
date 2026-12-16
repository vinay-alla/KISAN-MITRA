# Kisan Mitra: one container, the static app and the REST API. The database is a separate PostgreSQL 16
# (docker-compose.yml starts one; on Render it is a managed database, see render.yaml).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1     KM_DEMO_MODE=0     KM_TRUST_PROXY=0     KM_REQUIRE_CONSENT=1     KM_LOG_FORMAT=json

RUN useradd --system --uid 10001 --home /app kisan
WORKDIR /app
# SQLAlchemy, Alembic, the PostgreSQL driver, and Web Push encryption.
COPY requirements.txt requirements-push.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt -r /tmp/requirements-push.txt
COPY --chown=kisan . /app
USER kisan
EXPOSE 8800

HEALTHCHECK --interval=30s --timeout=4s --start-period=20s   CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT', '8800'), timeout=3).status == 200 else 1)"

# Applies pending database migrations, then starts the server on all interfaces
# (put TLS in front: Caddy, nginx or your platform). KM_DATABASE_URL is required.
CMD ["sh", "deploy/entrypoint.sh"]
