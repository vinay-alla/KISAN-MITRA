# Deploying Kisan Mitra

One container serves the app and the API; the data lives in PostgreSQL 16 (a managed database on Render, a
`db` container in docker-compose). The container applies pending database migrations (`alembic upgrade head`)
when it starts. The steps below need your own accounts; nothing here can be done without your sign-in.

## What you need

| Item | Needed for | Where |
|---|---|---|
| A [Render](https://render.com) account (or any Docker host) | the live full-stack link | render.com |
| `ANTHROPIC_API_KEY` | the assistant and photo grading (optional) | [console.anthropic.com](https://console.anthropic.com) |
| `DATA_GOV_IN_API_KEY` | live prices and fresh forecasts (optional) | [data.gov.in](https://www.data.gov.in/) |

Without the keys the app still works: the assistant answers from built-in rules, grading is a labelled demo
estimate, prices are labelled samples and old forecasts are shown as out of date.

## A. Render (blueprint)

1. Push the repository to GitHub.
2. In Render: **New → Blueprint**, choose the repository. Render reads [`render.yaml`](../render.yaml).
3. When asked, enter `ANTHROPIC_API_KEY` (or leave it empty). `KM_SECRET` and `KM_ADMIN_KEY` are generated.
4. To add live prices, add `DATA_GOV_IN_API_KEY` under the service's **Environment**.
5. Wait for the deploy, then open `https://<your-service>.onrender.com/api/health`. Check `features`.
6. Open the root URL and press **Try Demo Farmer Account**.

**Cost:** the blueprint asks for a paid web instance and a managed PostgreSQL database (`databases:` in
`render.yaml`, plan `basic-256mb`). Check the current plan names and prices on Render before confirming; the
blueprint has not been tried on Render yet. The web service gets the database address from the database
(`fromDatabase`), so no password is typed anywhere.

**Moving an existing SQLite database:** see "Copying an old SQLite database" below.

## B. Any Linux server with Docker

```bash
git clone https://github.com/vinay-alla/KISAN-MITRA.git && cd KISAN-MITRA
cp .env.example .env          # edit: keys, KM_ADMIN_KEY, DOMAIN, KM_TRUST_PROXY=1, KM_BIND=127.0.0.1
docker compose --profile tls up -d --build      # Caddy obtains HTTPS certificates for $DOMAIN
```

Point your domain's DNS at the server first. Without a domain, `docker compose up -d --build` serves port 8800;
leave `KM_TRUST_PROXY=0` and `KM_BIND` unset in that case.

## What runs

`docker compose up -d --build` starts six containers from one image: PostgreSQL 16 (`db`), Redis 7 (`redis`), a one-off
`migrate` (applies the database migrations, then exits), the web server (`kisan-mitra`), a `worker` (runs background jobs)
and a `scheduler` (queues the periodic jobs). More than one web server can run behind a proxy: they share state only
through PostgreSQL and Redis. If Redis is down the web servers keep answering requests (live updates pause, rate limits
fall back to each server's own counts) and `/readyz` reports `503` until it is back. Jobs queued meanwhile are not lost
(Redis writes an append-only file). Without a worker, jobs wait in the queue.

## Environment variables

See the table in [API.md](API.md#configuration). The ones that matter for a public deployment:

| Variable | Suggested | Why |
|---|---|---|
| `KM_DEMO_MODE` | `1` for a portfolio demo, `0` for real users | `1` seeds locked demo accounts, the sample catalogue and the grievance simulator. `0` shows only real data: no sample prices, listings, providers, pools or trips, and "no recent data" instead (see [DATA.md](DATA.md)) |
| `KM_SMS_PROVIDER`, `MSG91_AUTH_KEY`, `MSG91_TEMPLATE_ID` | `msg91`, your key and template id, in the host's secret store | the phone code. With `KM_DEMO_MODE=0` sign-up needs one, so without a sender nobody can register (`503 otp_unavailable`). You need an MSG91 account and, in India, a DLT-registered sender and an approved OTP template; each code is an SMS you pay for, and the limits (`KM_OTP_PER_PHONE_HOUR`, `KM_OTP_PER_IP_HOUR`) are what keep the bill bounded. **The MSG91 call has not been run against the real service**: send yourself a code first. `console`, `file` and `memory` are for development and are refused with demo mode off unless `KM_DEV_SMS=1` |
| `KM_COOKIE_SECURE` | `1` when served over HTTPS | the session cookie gets the `Secure` flag (it gets it anyway when the request arrives over HTTPS, or through a trusted proxy that sends `X-Forwarded-Proto: https`) |
| `DATA_GOV_IN_API_KEY` | your key, in the host's secret store | the scheduled price ingestion; without it a `KM_DEMO_MODE=0` server has no prices and says so |
| `KM_DEMO_RESET_HOURS` | `24` | clears what visitors did to the demo accounts (done by the scheduler) |
| `REDIS_PASSWORD` / `KM_REDIS_URL` | long random, URL-safe | Redis 7 is required: live events, rate limits and the job queue. docker compose builds the URL; elsewhere set `KM_REDIS_URL` |
| `KM_TRUST_PROXY` | `1` behind Render or Caddy, else `0` | rate limits see real client addresses |
| `KM_CLIENT_IP_HEADER` | `CF-Connecting-IP` on Render, unset with Caddy | where the proxy puts the caller's address |
| `KM_ADMIN_KEY` | long random value, or unset | lets scripts call `/api/admin/*`; leave unset if only people use the admin panel |
| `ANTHROPIC_API_KEY`, `KM_AI_PER_HOUR` | your key, `30` | the AI costs money per request; the quota is per user, so watch your usage |

## Making someone an admin

Have them register in the app, then run this where the database is (a shell on the server):

```bash
python scripts/make_admin.py <their phone number>
```

It uses `KM_DATABASE_URL`, like the server. `--revoke` takes the role away. The **Admin** page appears in their
menu after the app next syncs.

## Copying an old SQLite database

Only needed if you ran the server before the move to PostgreSQL and want to keep what is in `data/kisanmitra.db`.

```bash
export KM_DATABASE_URL=postgresql+psycopg://user:password@host:5432/dbname
alembic upgrade head                                   # empty tables
python scripts/sqlite_to_postgres.py --from data/kisanmitra.db --to "$KM_DATABASE_URL" --report copy-report.json
```

The SQLite file is only read. Every table's row count is compared and printed. A row that cannot be copied is never
dropped quietly: it is listed in the report and, unless you add `--accept-set-aside`, nothing is committed so you can look
first. Keep the SQLite file until you are happy with the result.

## Price alerts and push notifications

Alerts need prices: set `DATA_GOV_IN_API_KEY` (the worker's `price_check` job then ingests them, see [DATA.md](DATA.md); check `GET /api/admin/ingestion` after the first run), or load them through `POST /api/admin/mandi-prices`. For
notifications while the app is closed, run `python scripts/make_vapid_keys.py` once and add the three
`KM_VAPID_*` values to the service (the Docker image already includes the one package push needs). The
check runs in the worker, queued by the scheduler (`docker compose up -d` starts both), so it keeps running whatever the web servers do; a host that puts the worker to sleep will check late.

## Keeping forecasts fresh

Forecasts older than seven days are shown as out of date. With a data.gov.in key:

1. GitHub → repository **Settings → Secrets and variables → Actions** → new secret `DATA_GOV_IN_API_KEY`.
2. **Actions → Refresh forecasts → Run workflow** (it also runs weekly). It fetches, trains, evaluates and
   commits `server/forecasts.json` and the results; Render redeploys on the commit.

Before committing, `scripts/check_refresh.py` refuses a refresh that lost crops, lost most of the series, or
whose data is more than 14 days old, so a bad API day cannot overwrite good forecasts. Without the secret the
run is green but shows a warning and changes nothing.

This workflow has not been run yet: the historical API's fields are only tested against a mock until a key
exists, so check the first run by hand. The same key, set on the web service, also switches the market page's
price cards and 7-day chart from labelled sample data to live prices.

## GitHub Pages (static demo)

**Settings → Pages → Build and deployment → Source: GitHub Actions**, then re-run the "Deploy to GitHub Pages"
workflow. Pages has no backend, so the app runs in its browser-only mode.

## After deploying

- Put the live URL at the top of the README (`<!-- TODO(owner): live link -->`).
- Back up the database: `python scripts/backup.py --out /backups` (needs `pg_dump` / `pg_restore`, or `--container <db container>`). A restore that has been tried end to end is step P9.
- Read pilot feedback: `curl -H "X-Admin-Key: $KM_ADMIN_KEY" https://<host>/api/admin/feedback`.
