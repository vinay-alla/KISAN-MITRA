# Progress

The steps are described in [PRODUCTION_PLAN.md](PRODUCTION_PLAN.md), section 8. One step at a time, on the
`production` branch.

| Step | State |
|---|---|
| P1 Audit and contract tests | Done (`7da02cd`) |
| P2 PostgreSQL | **Done on this machine** (commit "PostgreSQL 16 for the whole server (P2)"). CI and Docker image not yet run, see below |
| P3 FastAPI | **Done on this machine** (commit "FastAPI on uvicorn with the same API contract (P3)") |
| P4 Redis, worker, scheduler | **Done on this machine** (commit "Redis for events, limits and jobs; worker and scheduler (P4)"). CI and Render not yet run |
| P5 to P10 | Not started |

## P4: Redis, a worker and a scheduler (9 December 2026)

Details of the design: [REDIS.md](REDIS.md).

### What was done

- `server/bus.py`: live events in a Redis Stream (any process publishes, every web server delivers to its own connections),
  the rate limiter and the caches in Redis, and a circuit breaker so a dead Redis costs requests nothing after the first failure.
  `/api/stream` events carry an `id:`; a reconnecting client sends `&last=<id>` and is sent what it missed (`js/remote.js`).
- Per-account stream limit (5) and the online count are kept in Redis, so they hold over all servers.
- The mandi proxy cache and the price-trend cache are in Redis with time limits (the in-process dictionaries are gone).
- `server/queueing.py`, `jobs.py`, `worker.py`, `scheduler.py`: RQ queue; jobs `price_check`, `contract_sweep`, `clean_sessions`,
  `clean_notifications`, `reset_demo` (demo mode only) and `send_push` (one job per subscription, retried after 30 s / 2 min / 10 min).
  The scheduler claims each time slot with `SET NX`, so a job is queued once however many schedulers run.
- The three background threads in `App.__init__` and the push thread are gone. `App(role='worker')` does not seed or create the secret.
- Signing secret: with no `KM_SECRET`, servers that start together now agree on one (before, the last to start overwrote the others).
- `docker-compose.yml`: `redis` (password, append-only file), `migrate` (one-off), `kisan-mitra`, `worker`, `scheduler`.
  `deploy/entrypoint.sh` chooses the role with `KM_ROLE`. `render.yaml`, CI, `.env.example` and the docs follow.

### API contract: what changed

Nothing in the request/response shapes (contract snapshots unchanged). Additions: every SSE event has an `id:` line and
`/api/stream` accepts `last`; `/readyz` also checks Redis. New required setting: `KM_REDIS_URL`.

### Verified, and how (this machine; PostgreSQL 16 and Redis 7 in Docker)

| Check | Result |
|---|---|
| Server tests | 377 OK, 6 skipped (was 328) |
| New: `test_bus.py` (21) | limiter window/sharing/expiry, cache TTL, stream ids, hub routing by user and role, slow-client `resync`, replay limit, made-up resume id, sixth stream refused, online count, Redis unreachable, breaker |
| New: `test_jobs.py` (19) | each job, retention, push retry/removal, scheduler once per slot with two schedulers, next slot, switched-off jobs, worker runs what was queued, two workers never repeat a job |
| New: `test_two_instances.py` (9) | two servers, one database, one Redis: an event made through one reaches a stream on the other, only its user, replay after reconnect, login limit shared, stream limit shared, online count shared, a closed stream frees its slot, shared secret (fails on the old behaviour) |
| Contract tests | 153 + 153 OK |
| Front end | 286 OK (3 new for the resume parameter), typecheck clean |
| Browser (Playwright) | 11 pass |
| Real containers (`docker compose`) | migrate, server, worker (Linux fork worker) and scheduler ran; the four periodic jobs ran once each; a second server container: a bid through one server arrived as an event on a stream held by the other (with its id), online count seen from the other, 5 wrong logins split over both servers then the right password refused on both |
| Redis stopped under running servers | both kept answering (`/api/health` 200), `/readyz` 503, first login 3.3 s then 50 ms, recovered by itself |
| Load test (server in own process, with Redis) | 308.4 requests per second, bid p50 164.7 ms, p95 194.3 ms; bid to farmer's screen p50 170.1 ms; 300 of 300 notified, 0 errors, 0 broken rules |

### Not verified, carried over

- CI (nothing pushed), Render (the Key Value and worker fields in `render.yaml` are from the documentation, not tried), Python 3.10, a TLS proxy in front.
- Windows runs jobs with RQ's simple worker (tests); the forking worker was only run in Linux containers.
- Redis persistence after a crash and the append-only file were not tested beyond starting it.
- The plan said "stream + pub/sub"; only the stream is used (it covers delivery and replay).
- Pool closing and trip departure are not scheduled: those records are the built-in sample catalogue, which P5 deals with.
- The clean-copy check (fresh worktree) is done once for P3 to P5 together at the end of P5, not after each commit.

## P3: FastAPI, same API contract (9 December 2026)

Asked for P3, P4 and P5 together (9 December); done one after the other, each with its own commit and full test run.
Packages approved and installed in `.venv`: `fastapi`, `uvicorn[standard]`, `pydantic`, `redis`, `rq`, `httpx`; images
`redis:7` and `python:3.12-slim`.

### What was done

- `server/web.py`: the FastAPI application, built from the routes the route modules already register with `@route`
  (`ROUTER` stays the source of truth: the admin-access and fuzz tests still read it). One `APIRouter` per `routes_*.py` module.
  The route functions (`fn(ctx)`) are unchanged and still validate their own input, so the rules behind the contract did not move.
- `Edge` middleware: request id, security headers, CORS, `OPTIONS`, body-size (`413`), content-type (`415`) and chunked (`411`)
  checks, the access-log line, and routing on the path as written (not percent-decoded, trailing slash removed).
- A catch-all route gives `404` / `405` (with `Allow`) in the old JSON shape and serves the static app; `/docs`, `/redoc` and
  `/openapi.json` are switched off.
- `/api/stream` is an async SSE response; the event hub now feeds asyncio queues from worker threads.
- `/healthz` (alive) and `/readyz` (database answers, else `503`) are new.
- `server/protocol.py`: uvicorn's parser refuses a malformed `Content-Length` before the app runs; this puts the old
  `400 invalid_content_length` JSON back into that answer.
- `server/app.py`: `App` keeps the state (database, signer, limiter, hub) and authentication; `create_server` returns a handle
  with the interface the tests already used (`serve_forever`, `shutdown`, `server_address`). Uvicorn runs it, with proxy-header
  rewriting off (the app does its own client-address logic) and open streams told to end on shutdown.
- Route functions run on a worker thread (limit = 3 x the database pool). The access check and the route share one thread and one
  database connection per request (a first version with separate dependencies took two and was slower).
- The old stdlib HTTP server code is gone. `requirements.txt` pins `fastapi` and `uvicorn` to one minor version each, because
  `protocol.py` uses a uvicorn internal.
- `server/loadtest.py` now starts the server in its own process by default (`--in-process` for the old way) and records which.

### API contract: what changed

The contract tests (153 cases, two passes) match `snapshots.json` without re-recording. Differences:

1. New: `GET /healthz`, `GET /readyz`.
2. Streamed responses (`/api/stream`) use HTTP/1.1 chunked transfer encoding. Before, the body was written raw and the connection
   closed. Every HTTP client decodes it; only the raw-socket contract test needed a decoder.
3. Header names go out lowercase (`retry-after`), as uvicorn writes them. HTTP treats names as case-insensitive. The test client
   now returns a case-insensitive header object.
4. A response's `Server` header is `KisanMitra/2.0` (was `KisanMitra/1.0 Python/x`).
5. A request the HTTP parser itself refuses other than for `Content-Length` (for example a garbled request line) now gets
   `400 bad_request` JSON; before, Python's HTML error page.

### Verified, and how (this machine; PostgreSQL 16.16 and Redis 7 in Docker)

| Check | Result |
|---|---|
| Server tests | 328 tests OK, 6 skipped (push encryption needs `cryptography`) |
| New `test_web.py` (15) | health and readiness (including `503`), `404`/`405` shapes, docs off, trailing slash, percent-encoded ids, headers, static files, `HEAD`, CORS, no connection kept after 192 requests on 24 threads, a stream does not block requests or hold a connection, the sixth stream is refused, shutdown with a stream open takes under 1.5 s |
| Contract tests | 153 + 153 OK, 10 skipped per pass |
| Browser (Playwright) | 11 pass, including live bids, chat and suspension over the new stream |
| Real Docker image | built from `python:3.12-slim`; container migrated an empty database, `/api/health`, `/healthz`, `/readyz`, forecast and static pages answered, server code gave `404`, Docker reported it healthy (this was not verified in P2) |
| Load test, server in its own process | 290.9 requests per second, bid p50 175.5 ms, p95 195.5 ms, 300 of 300 notified, 0 errors, 0 broken rules (`docs/PERFORMANCE.md`) |

### Performance

The same test with the server in the load generator's process: 254 requests per second, bid p50 199 ms. Before P3 (stdlib
server, same PostgreSQL, in-process): 344 requests per second, bid p50 150 ms. So one process is slower by roughly 0.6 ms of FastAPI
overhead per request. FastAPI lets several worker processes share the work, but that needs P4 (shared events and limits).

### Not verified, carried over

- CI (nothing pushed), Python 3.10/3.12 and Linux, Render, a backup restore: as in P2.
- Strict request models: not added. The brief says "exactly the same API contract", and models that reject what the old
  server accepted would break it. Validation stays in the route functions.
- uvicorn's pure-Python (`h11`) fallback in `protocol.py` is untested; `httptools` is installed by `uvicorn[standard]`.

## P2: PostgreSQL 16 (9 December 2026)

Plan approved with these choices: PostgreSQL only (no SQLite option once switched), existing queries stay as SQL
run through SQLAlchemy, outside packages allowed. Details of the design: [DATABASE.md](DATABASE.md).

### What was done

- **Schema and migration:** `server/schema.py` (41 tables: `NUMERIC(12,2)` money, `NUMERIC(12,3)` quantities,
  `TIMESTAMPTZ`, `DATE`, foreign keys, checks, indexes, four new partial unique indexes), `server/migrations/`
  (`alembic upgrade head`, and the tests run downgrade and upgrade again).
- **The server runs on PostgreSQL** through `server/db.py` (SQLAlchemy pool, psycopg 3). `KM_DATABASE_URL` is now
  required; `KM_DB_PATH` is gone. Responses keep their old shapes: money is still a number, times are still
  milliseconds in rows and ISO text where they were.
- **Row locks** on every check-then-save (see the table in DATABASE.md), and unique indexes where a lock is not enough.
- **Soft delete** (`deleted_at` on users, lots, orders). Deleting an account removes personal data and keeps the
  trade records, so a buyer no longer loses an order when a farmer leaves (this fixes audit defect 3).
- **Copy script** `scripts/sqlite_to_postgres.py`: read-only on the SQLite file, per-table row-count check
  (copied + set aside must equal the SQLite count, or it rolls back), reports every link it cleared or row it set aside,
  refuses a non-empty target, commits nothing if rows were set aside unless `--accept-set-aside`.
- **Tests:** `server/tests/test_postgres_rules.py` (17), `test_concurrency.py` (9, including 20 simultaneous bid
  acceptances and 19 other races), `test_copy.py` (7), `testdb.py` (a private schema per test class).
- **CI:** PostgreSQL 16 service in the backend, contract and browser jobs, and in the Pages workflow; the Docker job
  starts a database container and checks the image migrates it. A new `contract` job runs `tests/contract/run_local.py`.
- **Scripts and deployment files:** `scripts/backup.py` (now `pg_dump`), `scripts/make_admin.py`, `scripts/prepare_schema.py`
  (browser tests), `deploy/entrypoint.sh` (migrates, then starts), `Dockerfile`, `docker-compose.yml` (adds a `db`
  service), `render.yaml` (managed database), `.env.example`, `docs/API.md`, `docs/DEPLOY.md`, `docs/DATABASE.md`.
- Shared-trip costs are now stored to the paise.
- Load test re-run on PostgreSQL; `docs/PERFORMANCE.md` and the README figures were regenerated by their scripts.

### API contract: what changed

Exactly these, and nothing else (the contract tests, 153 cases in two passes, still match `snapshots.json`):

1. `400 total_too_large` when a bid, a computed-option sale or a fixed-price contract total is ₹1,000 crore or more
   (commit `9956aaf`).
2. Errors that were a `500` and are now answered properly: a unique violation from a race is `409 conflict`, a
   foreign-key violation is `409 conflict`, a value PostgreSQL rejects is `400 invalid_input`, a deadlock or
   serialization failure is `503 busy` with `Retry-After: 1`.
3. Races that could produce two live orders, two pending bids and so on now give the loser the same `409` codes the
   code already used (`lot_closed`, `duplicate_offer`, ...).
4. Deleting an account no longer deletes orders, bids, contracts, ratings, chats or grievances of other people.
5. Shared-trip `perQtl` and `myCost` are rounded to the paise (2 decimals).
6. Any money value with more than 2 decimals is rounded to the paise when stored, and a quantity to 3 decimals.

### Verified, and how (all on this machine, Windows 10, Python 3.14, PostgreSQL 16.16 in Docker)

Every row below was run twice with the same results: in the working folder, and again from a fresh checkout of commit `a49daf4`
(server, contract, front end, type check, ML and browser suites; the clean checkout reused this machine's virtualenv and `node_modules`).

| Check | Result |
|---|---|
| Server tests (`unittest discover -s server/tests -t .`) | 313 tests, OK, 6 skipped (push encryption, needs `cryptography`) |
| Contract tests (`tests/contract/run_local.py`) | 153 tests in each of 2 passes, OK, 10 skipped per pass (push success shapes need `cryptography`, which is not installed here; the other skips were not itemised). The cases that move a delivery window in PostgreSQL ran |
| Front end (`node --test`) | 283 pass |
| Browser (Playwright, Edge) | 11 pass, against PostgreSQL; the private schema is dropped afterwards |
| Type check (`npm run typecheck`) | clean |
| ML tests | 36, OK, 2 skipped |
| 20 simultaneous bid acceptances | 1 order, 19 `409 lot_closed`, audit finds no broken rule. With the lot lock removed the tests fail (tried once, then restored) |
| Copy script on a populated SQLite file (50 users, 267 lots, 328 bids, 35 orders; made by the pre-P2 server at `9956aaf` and the simulator) | 2,567 rows in, 2,567 out, 0 set aside; reported rounding of 20 trip-cost values (it had stored unrounded numbers) |
| Migration | `alembic upgrade head` on an empty database, `downgrade` and `upgrade` again, models equal migration (tests) |
| `deploy/entrypoint.sh` | migrates an empty database from a `postgres://` URL and the server answers health; with no URL it exits with a clear message |
| `scripts/backup.py` | wrote a dump and read it back with `pg_restore --list` (through the Docker container) |
| `docker compose config` | valid |
| Load test (50 buyers, 10 farmers) | 300 of 300 bids, 300 of 300 notifications, 0 errors, 0 broken invariants |

**Performance is lower than on SQLite on this machine:** bid p50 150 ms against 84 ms before, 344 requests/second
against 630. Every statement crosses a loopback connection to a Docker container. No tuning was tried (see
[PERFORMANCE.md](PERFORMANCE.md)); the pool defaults are 10 connections plus 30 overflow.

### Not verified

- **CI.** Nothing is pushed, so the new workflows have never run. Python 3.10 and 3.12 and Linux have not run this code (3.14, Windows here).
  The new CI YAML was only read, not run through GitHub.
- **The Docker image build.** Verified later, in P3 (see above). `docker compose up` still not run.
- **Render.** `render.yaml` (managed database, `fromDatabase`) is untested and the database plan name `basic-256mb` must be checked
  against Render's current list.
- **A restore.** A dump is written and read back; restoring it into an empty database was not tried (this is in step P9).
- `pg_dump` on this machine: only through the container, since PostgreSQL client tools are not installed here.
- The copy script has run on 2,567 rows made by the simulator, not on a real production database. A real one may hold orphaned rows; the
  script reports those, but that path is only covered by unit tests with built data.
- Old-server behaviour noted, not fixed (it is gone with SQLite): the simulator's audit on the pre-P2 server found "order paid but its lot isn't
  closed" once in 30 farmers x 20 buyers. The same audit passes on PostgreSQL in the simulation and concurrency tests.

### Known gaps carried to later steps

- An order in progress stays open when one party deletes their account (P9 to decide). The display names copied into
  orders and bids (`buyer_name`, `farmer_name`) and chat messages remain until P9.
- A client-chosen id that two requests try to create at the same moment gives a generic `409 conflict`, not `id_taken`.
- Deleting a lot declines its pending bids without telling the buyers.
- A formula contract's total is not checked against the ₹1,000 crore limit (it comes from a market price).
- The server is no longer standard-library only: `requirements.txt` is needed to run it (SQLAlchemy, Alembic, psycopg).
- Not added, because each changes behaviour or needs new data: unique GSTIN, KYC history, `granted_by` and `verified_by`, FPO and company tables,
  a `CHECK` on crop names.
- The development database in `docker-compose.yml` and in this machine's container uses a password or `trust`: dev only.

### Next

P3: move the server to FastAPI with exactly the same API contract. Run `python tests/contract/run_local.py` before and after.

## Also done, outside the numbered steps

| What | Commit |
|---|---|
| Three audit defects fixed (request body length, suspended farmer's lot, address behind a proxy) | `02e8907` |
| Top menu redesign | `64f1b53` |
| Six languages | `8e3de55` |

Still not verified from that work: the translations (no native reviewer), voice input with real speech, and which
client address the server records on a live host.
