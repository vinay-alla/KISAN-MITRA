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
3. When asked, enter `ANTHROPIC_API_KEY` (or leave it empty). `KM_SECRET`, `KM_ADMIN_KEY` and `KM_DATA_KEYS` are generated. Copy `KM_DATA_KEYS` somewhere safe, away from the database backups: without it PAN, GSTIN and authenticator keys cannot be read again.
4. To add live prices, add `DATA_GOV_IN_API_KEY` under the service's **Environment**.
5. Wait for the deploy, then open `https://<your-service>.onrender.com/api/health`. Check `features`.
6. Open the root URL and press **Try Demo Farmer Account**.

**Cost:** the blueprint asks for a paid web instance and a managed PostgreSQL database (`databases:` in
`render.yaml`, plan `basic-256mb`). Check the current plan names and prices on Render before confirming; the
blueprint has not been tried on Render yet. The web service gets the database address from the database
(`fromDatabase`), so no password is typed anywhere.

**Moving an existing SQLite database:** see "Copying an old SQLite database" below.

## B. Your own Linux server with Docker (real use)

You need: a server with [Docker and the Compose plugin](https://docs.docker.com/engine/install/) and `git`, a domain name
whose DNS record points at it, and ports 80 and 443 open. 2 GB of memory is a sensible start (not measured on a server).

```bash
git clone https://github.com/vinay-alla/KISAN-MITRA.git
cd KISAN-MITRA
bash deploy/setup.sh app.example.com      # your domain
```

The script writes `.env` with new random passwords (never over an existing one), with demo mode off and consent required,
builds and starts everything with HTTPS, waits until the server is ready and prints the settings check. **Copy `.env`
somewhere safe.** It refuses to start with demo mode or `KM_DEV_SMS` on, so do not copy a development `.env` here.

Then:

1. **Phone codes.** Nobody can sign up without them. With an MSG91 account and an approved (DLT) template:
   `bash deploy/setup.sh sms` asks for the key (not shown) and the template id. Sign yourself up with a real phone to
   check it: the MSG91 call has never been run against the real service.
2. **Live prices.** `bash deploy/setup.sh key DATA_GOV_IN_API_KEY`. The same command with `ANTHROPIC_API_KEY` turns the
   assistant on (it costs money per request).
3. **Admin.** Sign up in the app, then `docker compose exec kisan-mitra python scripts/make_admin.py <your phone>`.
4. **Backups.** `bash deploy/backup.sh` writes a checked dump into `backups/` and keeps 14. Run it daily from cron (the
   setup prints the line) and copy the files to another machine; a backup on the same disk is lost with the disk.
5. **Updates.** Run a backup, then `git pull && bash deploy/setup.sh up`.

If the server already has its own proxy (nginx), put `KM_TLS=0` before the command: the app then listens on
`127.0.0.1:8800` only, and your proxy must send `X-Forwarded-For` and `X-Forwarded-Proto`.

The rest of what a real launch needs is in [LAUNCH.md](LAUNCH.md).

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
| `KM_MAIL_PROVIDER=smtp`, `KM_SMTP_HOST`, `KM_SMTP_PORT`, `KM_SMTP_USER`, `KM_SMTP_PASSWORD`, `KM_MAIL_FROM` | your mail server; password in the secret store | optional: sign-in codes by email when a text does not arrive |
| `KM_COOKIE_SECURE` | `1` when served over HTTPS | the session cookie gets the `Secure` flag (it gets it anyway when the request arrives over HTTPS, or through a trusted proxy that sends `X-Forwarded-Proto: https`) |
| `DATA_GOV_IN_API_KEY` | your key, in the host's secret store | the scheduled price ingestion; without it a `KM_DEMO_MODE=0` server has no prices and says so |
| `KM_DEMO_RESET_HOURS` | `24` | clears what visitors did to the demo accounts (done by the scheduler) |
| `REDIS_PASSWORD` / `KM_REDIS_URL` | long random, URL-safe | Redis 7 is required: live events, rate limits and the job queue. docker compose builds the URL; elsewhere set `KM_REDIS_URL` |
| `KM_TRUST_PROXY` | `1` behind Render or Caddy, else `0` | rate limits see real client addresses |
| `KM_CLIENT_IP_HEADER` | `CF-Connecting-IP` on Render, unset with Caddy | where the proxy puts the caller's address |
| `KM_ADMIN_KEY` | long random value, or unset | lets scripts call `/api/admin/*`; leave unset if only people use the admin panel |
| `ANTHROPIC_API_KEY`, `KM_AI_PER_HOUR` | your key, `30` | the AI costs money per request; the quota is per user, so watch your usage |

## Start-up settings check

With demo mode off the server, worker and scheduler look over their settings before they start and refuse unsafe ones, listing every error (a `*` CORS origin, an admin key under 24 characters, a secret under 32, a half-set-up S3, Razorpay, push or SMS, live payments without a webhook secret, a service address that is not http or https).
Softer problems (proxy settings, a missing data.gov.in key, plain-http service addresses) are printed as warnings. Run `python -m server.settings_check` with your environment loaded to see the same list without starting anything. Details in [SECURITY.md](SECURITY.md).

The page is served under a strict content-security policy: scripts, styles and fonts only from the app itself, plus Razorpay's checkout when online payment is on. If you add a new outside service the browser must reach (analytics, maps), add its address to `page_policy` in `server/web.py`, or the browser will block it.
Styles are built ahead of time: after adding or changing Tailwind classes run `npm run build:css` and commit `css/tailwind.css` (a test fails if it is out of date).

## Making someone an admin

Have them register in the app, then run this where the database is (a shell on the server):

```bash
python scripts/make_admin.py <their phone number>
```

It uses `KM_DATABASE_URL`, like the server. `--revoke` takes the role away. The **Admin** page appears in their
menu after the app next syncs. The first time they open it they set up two-step sign-in with an authenticator app (such as Google
Authenticator or Aegis) and are shown ten recovery codes to write down. If they lose both the phone and the codes, run the script
with `--reset-2fa` and they set it up again.

## Copying an old SQLite database

Only needed if you ran the server before the move to PostgreSQL and want to keep what is in `data/kisanmitra.db`.

```bash
export KM_DATABASE_URL=postgresql+psycopg://user:password@host:5432/dbname
alembic upgrade head                                   # empty tables
python scripts/legacy/sqlite_to_postgres.py --from data/kisanmitra.db --to "$KM_DATABASE_URL" --report copy-report.json
```

The SQLite file is only read. Every table's row count is compared and printed. A row that cannot be copied is never
dropped quietly: it is listed in the report and, unless you add `--accept-set-aside`, nothing is committed so you can look
first. Keep the SQLite file until you are happy with the result.

## Picture storage (S3)

Without these settings, photos stay in the database as before. With `KM_S3_BUCKET`, `KM_S3_ACCESS_KEY` and `KM_S3_SECRET_KEY` (and `KM_S3_ENDPOINT` for a service other than Amazon S3, such as Cloudflare R2 or a self-hosted one),
new photos and KYC documents go to the bucket, and `/api/health` reports `features.storage`. Make the bucket **private**: the app never needs it public, because pictures are served through
`/api/files/...` with a short-lived signed address, and KYC documents only to their owner and to admins. Give the key pair read, write and delete on that one bucket and nothing else.

Photos already in the database are moved by the worker's `migrate_files` job (hourly); a row is changed only after its object is stored, and one that cannot be read is counted and left as it was. To run it once by hand:
`python -m server.files --migrate` (and `--clean` for the sweep of unused files). Back up the bucket as well as the database: a document lives in only one of them.

**Not verified:** the storage code has been run only against a local stand-in for S3 (moto), not against a real bucket or a real provider.

## Advance payments (Razorpay, test mode)

With `KM_RAZORPAY_KEY_ID` and `KM_RAZORPAY_KEY_SECRET` set (test keys, `rzp_test_...`), an accepted bid asks the buyer for an advance (`KM_ADVANCE_PERCENT`, default 10 % of the amount) and the farmer's "Picked Up" step waits until it is paid.
Add a webhook in the Razorpay dashboard pointing at `https://<your host>/api/payments/razorpay/webhook`, for the events `payment.captured`, `order.paid` and `payment.failed`, and put its secret in `KM_RAZORPAY_WEBHOOK_SECRET`.
Money is recorded only after a signature is checked (the one Checkout gives the page, or the webhook's), and the worker's `reconcile_payments` job asks Razorpay about payments whose webhook never arrived.

What this does **not** do: refunds, payouts to farmers, or holding money (it never touches it: Razorpay does). A second charge for an order that is already paid is marked for a manual refund in the Razorpay dashboard, not refunded.

**Before real money:** live keys are ignored unless `KM_RAZORPAY_LIVE=1`, and that switch should wait for a legal check. Taking payments on behalf of others can need a payment-aggregator licence or an agreement with a licensed one in India,
and the terms, refund and grievance flows have to say what happens to the money. That check has not been done and is not something this project can settle by itself.
**Not verified:** the Razorpay calls follow Razorpay's public documentation and have only been run against a local stand-in, never against Razorpay itself.

## Price alerts and push notifications

Alerts need prices: set `DATA_GOV_IN_API_KEY` (the worker's `price_check` job then ingests them, see [DATA.md](DATA.md); check `GET /api/admin/ingestion` after the first run), or load them through `POST /api/admin/mandi-prices`. For
notifications while the app is closed, run `python scripts/make_vapid_keys.py` once and add the three
`KM_VAPID_*` values to the service (the Docker image already includes the one package push needs). Messages go through a delivery queue (the `outbox` table: one row per phone, written in the same transaction as the notification, retried with growing waits, set aside after `KM_OUTBOX_MAX_ATTEMPTS` tries; `GET /api/admin/outbox` shows what is stuck). The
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
- Back up the database: `python scripts/backup.py --out /backups` (needs `pg_dump` / `pg_restore`, or `--container <db container>`), at least daily. Prove a backup restores: `python scripts/restore_check.py /backups/<file>.dump` (loads it into a scratch database, compares it with the live one, removes the scratch copy). Backups hold everyone's data: keep them encrypted and delete old ones. The full procedure, with what to watch and what to do when it breaks, is in [RUNBOOK.md](RUNBOOK.md).
- Privacy: the image starts with `KM_REQUIRE_CONSENT=1` and `KM_LOG_FORMAT=json`. The privacy notice and terms (`js/pages/legal.js`) are **drafts that no lawyer has read**: have them reviewed, then raise `KM_POLICY_VERSION` so that everybody is asked to accept them. What the server keeps, exports and erases is in [PRIVACY.md](PRIVACY.md).
- Read pilot feedback: `curl -H "X-Admin-Key: $KM_ADMIN_KEY" https://<host>/api/admin/feedback`.
