# Runbook

For whoever keeps Kisan Mitra running. Each section says what to look at, what it means, and what to do. Everything here was written from the code; the parts that have been **tried** are marked *(tried)*, the rest *(not tried)*. Nothing has run in front of real users yet.

## What runs

| Part | What it does | If it is down |
|---|---|---|
| **server** (`KM_ROLE=server`) | the web pages and the API; two or more copies can run behind one proxy | nobody can use the app; `/healthz` fails |
| **PostgreSQL 16** | all data | the server answers `503` on `/readyz`; nothing is saved |
| **Redis 7** | live updates between server copies, rate limits, the job queue | live updates and some limits stop; `/readyz` fails |
| **worker** (`KM_ROLE=worker`) | runs queued jobs: price check, forecasts, push delivery, cleaning, payment reconciliation | prices and notifications go stale; nothing is lost, jobs wait in Redis |
| **scheduler** (`KM_ROLE=scheduler`) | queues the periodic jobs | no new jobs are queued; one is enough |
| **object storage** (optional) | pictures and KYC documents | uploads fail with `503`; text still works |

`GET /healthz` says the process is alive. `GET /readyz` says PostgreSQL and Redis answer (`503` and a short reason if not). `GET /api/health` says which features are on.

## Looking at it

**Logs.** Set `KM_LOG_FORMAT=json` and every request is one line on standard error:
`{"ts":"…","level":"info","event":"request","request_id":"3f9a…","method":"POST","route":"create_offer","status":201,"ms":42}`.
The same `request_id` is sent to the caller in the `X-Request-Id` header, so a person can quote it and you can find the line. Errors are `"event":"unhandled_exception"` with the type and traceback and the same id.
Lines hold no phone number, name, address, query string or body. Payment webhooks, SMS and storage failures are logged as events without the message text.

**Metrics.** Set `KM_METRICS_TOKEN` to a long random value and `GET /metrics` with `Authorization: Bearer <token>` returns Prometheus text: `km_requests_total{method,route,status}`, `km_request_seconds` (histogram), `km_server_errors_total`, `km_jobs_total{job,outcome}`, `km_uptime_seconds`, and counts read from the database at that moment (`km_outbox_pending`, `km_outbox_dead`, `km_payments_unpaid_advances`, `km_users`). Without the token the endpoint answers `404`. Request counts are per process: with two servers, scrape both. Jobs run in the **worker**, which has no HTTP port, so `km_jobs_total` only moves when jobs run inside the server (`KM_JOBS_INLINE=1`); for a separate worker use its log lines: `{"event":"job","job":"price_check","ok":true,"seconds":1.2}` (and `"ok":false` with the error type).
Suggested alerts (starting points, not measured against real traffic): `km_server_errors_total` rising for 5 minutes; `/readyz` failing for 2 minutes; `km_outbox_dead` above 0; `km_outbox_pending` above 100 for 15 minutes; no `price_check` job line with `"ok":true` for 2 hours.

**Admin pages.** The admin screen lists data health (when prices last arrived), the outbox (pending, sent, dead) and recent audit entries.

## Backups

*(tried: a backup was written, loaded into a scratch database, and compared; see docs/PROGRESS.md P9)*

Make one:

```
python scripts/backup.py --out /backups --keep 14
python scripts/backup.py --container <name of the postgres container> --out /backups
```

Schedule it at least daily (cron, a Render cron job, or Task Scheduler on Windows). Each file is read back with `pg_restore --list` before it is kept. **A backup holds every person's data**: store it encrypted, readable only by the operator, and delete old ones (`--keep`). Backups are not covered by an account deletion until they age out: the privacy notice says so.

**Check that a backup works** (do this after the first backup, after every migration, and at least monthly):

```
python scripts/restore_check.py /backups/kisanmitra-<stamp>.dump
```

It restores the file into a scratch database next to the live one, compares tables, migration version, constraints, indexes and row counts, prints `RESULT: PASS` or the differences, and removes the scratch database. A backup nobody has restored is not a backup.

**Restore for real** (the live database is lost or damaged):

1. Stop the server, worker and scheduler.
2. Make an empty database: `createdb kisan_mitra` (or a new managed database).
3. `pg_restore --no-owner -d "postgresql://user@host/kisan_mitra" kisanmitra-<stamp>.dump` — do **not** run `alembic upgrade` first; the dump holds the tables and the migration version.
4. Point `KM_DATABASE_URL` at it, run `alembic current` (it should print the latest revision), start the server.
5. Everything written after the backup is gone. Tell people who traded in that time.

Pictures and documents in object storage are **not** in the database dump: turn on versioning in the bucket, and copy it as your provider describes. The `files` table says which object belongs to whom.

## Common problems

| What you see | Likely cause | What to do |
|---|---|---|
| `/readyz` is `503`, reason mentions the database | PostgreSQL down, full, or the password changed | check the database host and disk; the server reconnects by itself |
| API answers `503 database_unavailable` or `503 timeout` (`Retry-After: 5`) | the database cannot be reached, or is not answering (a stopped, frozen or cut-off database); `/healthz` stays `200` | same checks as above; no restart of the server is needed once the database is back (measured in [CHAOS.md](CHAOS.md)); if it is only slow, raise `KM_REQUEST_TIMEOUT` |
| `/readyz` is `503`, reason mentions Redis | Redis down or its password changed | restart Redis; queued jobs are kept if append-only is on (it is in `docker-compose.yml`) |
| Server will not start and prints `settings:` errors | an unsafe setting (see docs/SECURITY.md) | fix what it lists; `python -m server.settings_check` shows the same without starting |
| Prices are old | the price job is failing or the data.gov.in key is missing/expired | admin → data health; job lines with `"ok":false` for `price_check`; check `DATA_GOV_IN_API_KEY` |
| Nobody receives phone codes | SMS provider error or no credit | logs show `otp: could not send a code` (never the number); check the MSG91 balance and DLT template |
| Push notifications stop | VAPID keys changed, or messages are dead | admin → outbox: `dead` rows keep the last error; fix the cause, then they can be requeued from the admin screen |
| A buyer paid but the order says unpaid | the Razorpay webhook did not arrive | the reconcile job asks Razorpay every 10 minutes; look for its job lines and check the webhook secret |
| Pictures do not show | storage unreachable or signed links expired (they last minutes by design) | check the bucket and `KM_S3_*`; reload the page |
| A person says they were charged but there is no advance | possible failed webhook | find the payment by reference in the admin screen; this software does **not** refund: use the Razorpay dashboard |
| Database is large | notifications, audit log, chat of deleted users | the cleaning jobs run daily; see "Retention" below |

## Retention

The scheduler queues `clean_notifications` and `apply_retention` daily and `clean_sessions` every 6 hours. `apply_retention` deletes:

- audit-log lines older than `KM_AUDIT_KEEP_DAYS` (default 365);
- chat messages written by an account that was deleted more than `KM_DELETED_CHAT_KEEP_DAYS` (default 365) ago (kept while an open report covers that chat).

Notifications go after `KM_NOTIFICATION_KEEP_DAYS` (90). Sessions and phone codes go a day after they expire. Nothing here was measured on a database of realistic size. A deleted account's name, number, password, documents and alerts are removed immediately, not by a job.

## Deploying a change

1. `git pull`, run the tests ([CLAUDE.md](../CLAUDE.md) lists the commands), run `bash scripts/clean_copy_check.sh` when you can wait ~30 minutes.
2. Build the image; the container start applies pending migrations (`alembic upgrade head`) before the server starts. A migration that fails stops the container: the old one keeps running only if you start the new one beside it first.
3. Check `/readyz`, then one sign-in and one page.
4. To go back: redeploy the old image. Migrations are written to be undone (`alembic downgrade -1`) but a restore from backup is the only safe way to undo data changes.

## Who to tell

Write down here, before launch: who is on call, how to reach them, who may restart services, who decides to restore from a backup, and the e-mail address people use for privacy requests. *(not filled in: this project has no operator yet)*
