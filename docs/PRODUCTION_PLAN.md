# Kisan Mitra: production readiness audit and migration plan

Audit date: 8 December 2026, of commit `4d48c18`. No application code was changed to write it.

> **This file lists unfixed security defects** (section 0). The app serves `docs/` to the web (`STATIC_ROOTS` in
> `server/app.py`) and the repository is on GitHub. Before pushing or deploying, either fix them or move this
> file somewhere that is not published.

Contents: [0 Fix first](#0-fix-first) · [1 Tables](#1-database-tables) · [2 Routes](#2-api-routes) ·
[3 Sample and demo data](#3-sample-data-demo-mode-and-estimates) · [4 In-process state](#4-in-process-state) ·
[5 Jobs](#5-background-and-periodic-jobs) · [6 External services](#6-external-services) ·
[7 Target architecture](#7-target-architecture) · [8 Migration order](#8-migration-order-and-risks)

---

## 0. Fix first

Each of 1–5 was reproduced on a throwaway local server. **1, 4 and 5 were fixed after the audit**, on 8 December
2026, with tests in `server/tests/test_http.py` and `test_admin.py`. The rest still exist.

| # | Defect | Where | Fix, and the step that should carry it |
|---|---|---|---|
| 1 | ~~A negative `Content-Length` skips the 2 MB body limit~~ **Fixed.** Anything but a plain number is refused, as are chunked bodies, and an unread body closes the connection | `server/app.py`, `_body_length` | FastAPI/uvicorn must behave the same in P3 |
| 2 | With demo mode **off**, a real buyer can bid on a built-in sample listing (a bid on `LOT-2242` returned `201`) | `create_offer` | Accept only real lots outside demo (P5). **Fixed in P5**: `404 sample_listing` |
| 3 | ~~A farmer deleting their account erases the buyer's order history (buyer's orders went 1 → 0)~~ **Fixed.** Accounts are anonymised, not removed (P2); the P9 flow also refuses the deletion while an order or contract is unfinished and erases what is only about the person ([PRIVACY.md](PRIVACY.md)) | `orders.farmer_id`, `orders.lot_id` cascade | Keep the tests in `server/tests/test_privacy.py` |
| 4 | ~~A suspended farmer's lot is still readable by id~~ **Fixed.** Only the owner could read it, and a suspended owner cannot sign in | `get_lot` | Keep the filter in P3 |
| 5 | ~~Changing `X-Forwarded-For` avoids the login limit~~ **Fixed.** The entry the proxy added is used (`KM_PROXY_HOPS`), or a header it overwrites (`KM_CLIENT_IP_HEADER`, set for Render) | `_client_ip` | **Check on the live host** which address is recorded; keep the rule in P3 |

Found by reading the code, **not** reproduced:

- `accept_option` without `offerId` records whatever buyer name and rate the client sends as an order.
- `cancel_accept` deletes the order row, which also deletes its events, ratings and sale record.
- A grievance's `ref` order id is not checked to belong to the person raising it.
- Any signed-in user can read any user's reputation by counting through ids.
- Registration says whether a phone number is already registered (`409 phone_taken`).
- PAN, GSTIN and registration numbers are stored unencrypted.
- Admin accounts have no second factor.
- The mandi proxy cache and the rate limiter grow without bound; the proxy needs no sign-in.
- No socket timeout, so a slow client holds a thread.

---

## 1. Database tables

`server/db.py` defines **41 tables** in SQLite (WAL). Facts that apply to all of them:

- The schema is `CREATE TABLE IF NOT EXISTS` with `SCHEMA_VERSION = 1`. **There are no migrations**: a changed
  column never reaches an existing database.
- Money and quantity are `REAL` (floating point). Times are integer milliseconds; dates are text.
- No soft delete. Many tables have no `created_at` or `updated_at`.
- Foreign keys are enforced (`PRAGMA foreign_keys = ON`).

"UC" = unique constraint, "idx" = index, "→" = foreign key (C = cascade on delete, N = set null).

### Accounts and sessions

| Table | Purpose and columns | Relations, existing constraints | Missing |
|---|---|---|---|
| `users` | Accounts: id, phone, phone_display, role, full_name, name, password_hash, location, company, fpo, language, profile_json, is_demo, created_at, last_login_at | UC phone; CHECK role in farmer, buyer, fpo_operator | CHECK language; FPO and company are free text, not references; updated_at, deleted_at |
| `sessions` | Server-side sessions: id, user_id, created_at, expires_at, revoked, ip, user_agent | → users C; idx user_id | idx expires_at (nothing deletes expired rows) |
| `admins` | Who holds the admin role: user_id, granted_at | PK → users C | granted_by |
| `suspensions` | id, user_id, reason, by_admin, created_at, lifted_at, lifted_by | → users C; idx (user_id, lifted_at) | FK by_admin, lifted_by; one open suspension per user (partial UC) |
| `kyc_applications` | user_id, kind, pan, gstin, fssai, fpo, registration, status, note, version, submitted_at, reviewed_at, reviewed_by | PK → users C; CHECK kind, status | UC gstin; FK reviewed_by; idx status; history (a resubmission overwrites) |
| `user_activity` | Active-user counts: user_id, day | PK (user, day) → users C; idx day | — |
| `meta` | key, value (holds the generated signing secret) | PK key | The secret should not live in the database |

### Marketplace

| Table | Purpose and columns | Relations, existing constraints | Missing |
|---|---|---|---|
| `lots` | Produce for sale: id, user_id, crop, quantity, unit, grade, harvest_date, location, status, asking_price, photo, accepted_option, accepted_at, created_at, updated_at | → users C; CHECK quantity > 0; idx user, status | CHECK status, crop, grade, asking_price > 0; `harvest_date` is free text ("Not set"); `photo` is a base64 data URL in the row |
| `offers` | Bids: id, lot_id, static_lot_ref, listing_id, buyer_id, farmer_id, buyer_name, buyer_ref, farmer_name, crop, quantity, unit, price, amount, status, created_at, updated_at | → lots C, buyer C, farmer N; CHECK quantity, price > 0, status; idx lot, buyer, farmer | **One pending bid per buyer per listing is enforced only in code** (needs partial UC); idx (buyer_id, listing_id, status); CHECK amount; `static_lot_ref` points at sample data |
| `orders` | Agreed sales: id, lot_id, farmer_id, buyer_id, offer_id, crop, quantity, unit, buyer_name, rate, amount, stage, created_at, updated_at | → lots C, farmer C, buyer N, offer N; idx farmer, buyer | CHECK quantity, rate > 0, stage range; **one open order per lot only in code**; idx lot_id; cascades destroy history (section 0) |
| `order_events` | Stage timeline: id, order_id, stage, at, user_id | → orders C | FK user_id; idx order_id |
| `demands` | Buyer wanted-ads: id, buyer_id, crop, quantity, grade, price, needed_by, note, status, created_at | → users C; CHECK quantity, price, status; idx (crop, status, created_at) | idx buyer_id; the 10-open limit is only in code |
| `demand_responses` | demand_id, lot_id, farmer_id, created_at | PK (demand, lot); → demands, lots, users C | idx farmer_id |
| `ratings` | One per person per order: id, order_id, rater_id, ratee_id, stars, paid_on_time, comment, created_at | UC (order, rater); CHECK stars; → orders, users C; idx ratee | idx rater_id; CHECK paid_on_time; rater ≠ ratee |

### Community

| Table | Purpose and columns | Relations, existing constraints | Missing |
|---|---|---|---|
| `grievances` | id, user_id, type, description, ref, status, created_at | → users C; idx user | CHECK type, status; `ref` unchecked; updated_at |
| `grievance_events` | id, grievance_id, status, at, by_user, note | → grievances C | FK by_user; idx grievance_id |
| `grievance_staff` | grievance_id, assignee_id, assigned_at, escalated_at, escalation_note | PK → grievances C | FK assignee_id; idx assignee_id |
| `pools` | FPO selling rounds: id, crop, grade, buyer_ref, buyer, base_price, target_qty, base_pooled_qty, closes, tiers_json | — | **Seeded from sample data**; `closes` is text so rounds never close; no owner FPO; CHECKs |
| `pool_contributions` | pool_id, user_id, qty, updated_at | PK; → pools, users C; CHECK qty > 0 | idx user_id; capacity only in code |
| `shared_trips` | id, route, when_text, provider_id, vehicle, capacity_qtl, base_booked_qtl, distance_km, rate_per_km, solo_vehicle, solo_rate_per_km, solo_capacity_qtl | — | **Seeded from sample data**; `when_text` is text so trips never depart; no providers table |
| `trip_bookings` | trip_id, user_id, qty, per_qtl, my_cost, created_at | PK; → shared_trips, users C; CHECK qty > 0 | idx user_id; capacity only in code |
| `bookings` | Transport and storage requests: id, user_id, type, name, ref_id, created_at | UC (user, type, name); CHECK type; → users C | `ref_id` points at sample providers; no status |
| `notifications` | id, user_id, kind, title, body, link, created_at, read_at | → users C; idx (user, read_at) | Retention; delivery state per channel |
| `price_reports` | id, user_id, crop, mandi, price, quantity, report_day, created_at | UC (user, crop, mandi, day); CHECK price; → users C; idx (crop, day) | Market is free text |
| `feedback` | id, user_id, role, rating, category, message, page, user_agent, created_at | → users N; CHECK rating | CHECK category; idx created_at |

### Prices, alerts, push

| Table | Purpose and columns | Relations, existing constraints | Missing |
|---|---|---|---|
| `mandi_prices` | crop, mandi_key, mandi, state, price_date, price, source, fetched_at | PK (crop, mandi_key, date); CHECK price; idx (crop, date) | min, max, arrivals, variety; market and crop reference tables; idx mandi_key |
| `price_alerts` | id, user_id, crop, mandi, mandi_key, radius_km, lat, lon, near, target_price, watch_rise, armed, status, created_at, updated_at | → users C; CHECK status; idx user | CHECK "market or radius"; the 20-per-user limit is only in code |
| `alert_events` | id, alert_id, user_id, kind, crop, mandi, price, price_date, target_price, rise_pct, dedupe_key, at | UC (alert, kind, dedupe); CHECK kind; → users C; idx user | No FK on alert_id (deliberate: history outlives the alert) |
| `push_subscriptions` | endpoint, user_id, p256dh, auth, created_at | PK endpoint; → users C | idx user_id |

### Chat, crop health, contracts, earnings, audit

| Table | Purpose and columns | Relations, existing constraints | Missing |
|---|---|---|---|
| `conversations` | id, farmer_id, buyer_id, kind, ref, crop, created_at, last_at | UC (farmer, buyer, kind, ref); CHECK kind; → users C; idx buyer | `ref` is polymorphic (lot or order) with no FK; idx last_at |
| `chat_messages` | id, conversation_id, sender_id, body, quick, image, client_id, created_at, read_at | UC (sender, client_id); → conversations, users C; idx (conversation, id) | `image` is a base64 data URL in the row |
| `chat_blocks` | blocker_id, blocked_id, created_at | PK; → users C | — |
| `chat_reports` | id, conversation_id, reporter_id, reason, grievance_id, created_at, reviewed_at, review_action | → conversations, users C | FK grievance_id; idx conversation_id, grievance_id; one open report per reporter only in code |
| `crop_checks` | id, user_id, crop, source, result_json, thumbnail, created_at | CHECK source; → users C; idx user | Thumbnail in the row |
| `contracts` | 30 columns: parties, lot_ref, terms, price formula, window, status, turn, version, expiry, order, claim fields, timestamps | CHECK price_type, status (10 values); → users C; idx buyer, farmer | FK order_id, lot_ref, turn, cancelled_by, defaulted_by, claim_by, claim_grievance; CHECK quantity > 0, window order; idx (status, window_start), order_id |
| `contract_events` | id, contract_id, user_id, action, detail, at | → contracts C; idx (contract, id) | FK user_id |
| `sale_choices` | order_id, farmer_id, chosen_net, baseline_net, baseline_label, quantity, created_at | PK → orders C; → users C | **Both nets are computed from sample prices** |
| `fpo_shares` | farmer_id, fpo, shared_at | PK → users C | idx fpo; FPO is a name, not a reference |
| `fpo_verifications` | user_id, fpo, verified_at | PK → users C | verified_by |
| `admin_audit` | id, at, admin_id, admin_name, action, method, path, entity, entity_id, note, outcome, ip | No FKs (deliberate) | idx at; nothing prevents edits at database level |
| `audit_log` | id, at, user_id, action, entity, entity_id, ip | No FKs (deliberate) | idx (user_id, at); retention |

**Not present at all:** payments, files, idempotency keys, outbox, job or ingestion runs, OTPs, consents,
reference tables (states, districts, markets, crops, units, MSP), FPOs and companies.

### The biggest risk in moving to PostgreSQL

Many "check, then write" steps are safe today only because SQLite has **one writer** and the server holds a
process-wide write lock. Under PostgreSQL each needs a row lock (`SELECT … FOR UPDATE`) or a unique index,
or two requests will both succeed:

accepting a bid · pool capacity · trip seats · duplicate pending bid · 10-open-demand limit · 20-alert limit ·
20-open-contract limit · daily chat photo limit · "allocate an unused id" loops · "first unread message"
notification · duplicate booking · KYC version · updating an alert (reads outside any transaction today).

---

## 2. API routes

**113 routes** (112 in the router plus `GET /api/stream`). Authentication is declared per route and checked in
one place (`App.handle`). `tests/contract/routes.py` lists every route and who may call it, and
`tests/contract/` records what each accepts and returns.

Notation: **public** no sign-in · **user** any signed-in account · **F** farmer · **B** buyer · **O** FPO
operator · **admin** admin role or `X-Admin-Key`.

Validation today is hand-written helpers (`util.text`, `util.number`, `util.client_id`) plus checks in each
handler: the body must be a JSON object, with a JSON content type, up to 2 MB (but see section 0). Errors are
already `{"error": {"code", "message", "details"?}}` with an `X-Request-Id` header.

| Routes | Auth | Validation and ownership checks |
|---|---|---|
| `GET health`, `catalog`, `forecast`, `mandi/trend` | public | Query lengths and allowed values |
| `GET mandi` | public | Lengths only; **cache keyed on any text** |
| `POST auth/register` | public | Role list, name 2–60, Indian mobile, password 6–128; per-address limit |
| `POST auth/login` | public | Types; 5 failures per phone and address per 5 min |
| `POST auth/logout`, `logout-all`; `GET auth/me`, `sync`; `PATCH`/`DELETE me`; `POST me/password` | user | Password re-checked for change and delete; demo accounts locked |
| `POST stream/ticket` · `GET stream?ticket=` | user · signed ticket (60 s) | Session re-checked; 5 streams per user |
| `GET`/`POST lots`; `PATCH`/`DELETE lots/{id}`; `POST lots/{id}/accept`, `cancel-accept` | F | Crop, grade, quantity 1–100,000, photo ≤ 450,000 chars; own lot only. `accept` without a bid trusts client buyer and rate |
| `GET lots/{id}` | user | Closed lots hidden from others; **suspension not checked** |
| `GET market/lots` | user | Paging clamped |
| `POST demands`, `demands/{id}/close` · `respond` · `GET demands` | B · F · F B O | Crop, price, date ≤ 180 days; ownership |
| `POST offers`, `offers/{id}/withdraw` · `decline` · `GET offers` | B · F · B F | Own bid or lot; duplicate and quantity checks; **sample listings accepted** |
| `GET orders`, `orders/{id}`; `POST orders/{id}/stage`, `rating` | B F | Party to the order; only the farmer confirms payment; one rating each |
| `GET users/{id}/reputation` | user | None: any id |
| `GET`/`POST grievances`; `GET grievances/{id}`; `POST grievances/{id}/advance` | user | Own only; advance works only in demo mode; `ref` not checked |
| `GET pools`, `trips`; `PUT`/`DELETE pools/{id}/contribution` · `POST`/`DELETE trips/{id}/book` | user · F · F O | Stock and room checks |
| `GET`/`POST bookings`; `DELETE bookings/{id}` | user | Provider must exist in the sample catalogue; own only |
| `GET notifications`; `POST notifications/read`, `feedback`; `GET price-reports` | user | Own only; limits |
| `POST price-reports` | F O | Plausibility against recent reports **or sample prices**; 10 a day |
| `GET`/`PUT kyc` | B O | Format only; no registry lookup |
| `GET chats`, `chats/{id}`; `POST chats`, `read`, `messages`, `report`, `block`; `DELETE block` | B F | Party to the chat; 40 messages a minute; 30 photos a day; numbers masked before an order |
| `GET ai/status`, `POST ai/chat` · `ai/grade` · `ai/parse-lot` | user · F O · F | Hourly quota (in memory); size and type checks |
| `POST`/`GET crop-health`; `DELETE crop-health/{id}` | F | Own only |
| `GET alerts`; `POST`/`PATCH`/`DELETE alerts` | F | Own only; known market; limit 20 |
| `GET alerts/places`, `push/key`; `POST`/`DELETE push/subscription` | user | Push hosts allow-listed |
| `GET contract-markets`, `contracts`, `contracts/{id}`; `POST …/accept`, `counter`, `decline`, `withdraw`, `cancel`, `claim-default`, `dispute` | B F | Party to the contract; turn and version checks |
| `POST contracts` | B | Open lot; term limits |
| `GET earnings` · `PUT earnings/fpo-share` | F B O · F | Own data; FPO totals only for verified operators |
| `admin/*`: `stats`, `feedback`, `metrics`, `audit`, `users`, `users/{id}/suspend`, `unsuspend`, `kyc`, `kyc/{id}/decision`, `grievances` and `assign`/`escalate`/`resolve`/`advance`, `contract-claims` and `decide`, `chat-reports`, `{id}`, `review`, `mandi-prices` | admin | Central check; audit entry written before the action; cannot decide own case |

### Compared with `docs/API.md`

| Route | Documentation |
|---|---|
| `GET /api/grievances/{id}` | Missing |
| `GET /api/ai/status` | Missing |
| `DELETE /api/bookings/{id}` | Documented as `DELETE /bookings`, without the id |
| `POST /api/contracts/{id}/withdraw` | Listed with `decline`; fine |

Also, `GET /users/{id}/reputation` is documented as returning `ratings`; the field is `count`.

---

## 3. Sample data, demo mode and estimates

`KM_DEMO_MODE` **defaults to on** (`server/config.py`). The Dockerfile sets it to 0; `render.yaml` sets it
to 1. "Production path" below means: runs with demo mode off.

### Server

| What | In production path? | Note |
|---|---|---|
| `server/seed.json` (exported from `js/data.js`) read by `seed.catalogue()` | **Yes** | Source of everything in the next rows |
| `seed_catalogue()` writes sample pools and trips, with invented amounts already pooled and booked | **Yes**, every start | |
| `GET /api/catalog` returns sample buyers, transporters, storage and commodity prices | **Yes** | |
| `create_offer` accepts the built-in sample listings | **Yes** | Section 0, #2 |
| `bookings` are against sample providers | **Yes** | A booking reaches nobody |
| Price-report plausibility falls back to sample prices | **Yes** | |
| `net_returns.options` ranks sample prices; used by the AI tool and by earnings "savings" | **Yes** | Shown to farmers as an estimate |
| AI `get_mandi_prices` falls back to sample prices, labelled SAMPLE | **Yes** | Also when the live feed fails |
| Crop health without an AI key returns a labelled example result | **Yes** | Should be "not available" |
| Forecast file `server/forecasts.json` | **Yes** | Real third-party data, but stale (below) |
| `seed_demo_users` (password `demo123`), demo lots, orders and a bid | Demo only | |
| Daily demo reset thread | Demo only | |
| `grievances/{id}/advance` | Demo only | |
| FPO earnings without verification | Demo accounts only | |
| `KM_ALLOW_SYNTHETIC_FORECAST`, `ml/data/sample_prices.csv` | Development only | |

**Forecasts:** generated 1 December 2026 from data ending **20 April 2026**, so the server reports them as
stale. The source is a third-party copy not verified against the official one (`ml/data_sources.json`). In the
file's own backtest the served method has a lower error than "tomorrow = today" in 4 of 17 series, the same in
2 and a higher one in 11.

### Front end (`js/`)

| What | Shown when signed in to a server? |
|---|---|
| `remote.marketLots()` adds `D.AVAILABLE_LOTS` to real lots | **Yes** |
| `livePools()`, `liveTrips()` are built from `D.POOLS`, `D.SHARED_TRIPS` | **Yes** |
| `D.ALERTS` on home, buyer home, FPO home | **Yes** |
| `D.FPO_INFO`, `D.FPO_MEMBER_LOTS` on FPO pages | **Yes** |
| `D.FARMER_SUPPLIERS` (buyer suppliers), `D.BUYERS` (buyers page, verification) | **Yes** |
| `D.COMMODITIES` prices on market, lot comparison, logistics | **Yes**; the market chart is labelled sample unless the live trend loads |
| `D.TRANSPORT_PROVIDERS`, `D.STORAGE_FACILITIES` | **Yes** |
| Weather: `D.WEATHER_FALLBACK` alerts and tips even with live weather; invented values (28 °C, 60 %, 10, 20) when a field is missing | **Yes** |
| `D.DEFAULT_FARMER`/`BUYER`/`FPO_OPERATOR` merged into the user; default location "Rangareddy District, Telangana"; `fpoJoined: true` | **Yes** |
| `D.SEED_BIDS` | No (offline demo only) |
| MSP table in `js/data.js` | **Yes**; hand-kept with source links |

The GitHub Pages demo has no server and depends on all of this. Removing it from production (P5, P6) must be
done **by mode**, not by deleting `js/data.js`.

**Status after P5 (9 December 2026):** the rows marked "Yes" in the two tables above are gone from the production path
(demo mode off), by mode: `seed.catalogue_for(cfg)`, `js/production.js`, and the gates listed in [DATA.md](DATA.md). Still there: the
MSP table (hand-kept, with sources), `D.SEED_BIDS` (offline demo only), `store.js`'s default location "Rangareddy District,
Telangana" and `fpoJoined: true` (a stand-in profile value; P6 replaces it with the user's own; **done in P6**: the default location is empty and the first-run screen sets `fpoJoined` from the FPO the user names), and the forecast file's age (data to 20 April 2026
until the weekly retrain runs with a key).

---

## 4. In-process state

Everything here is wrong, lost or doubled with two instances.

| State | Where | With more than one instance | Replacement |
|---|---|---|---|
| SSE subscribers and queues | `events.EventHub` | An event reaches only clients on the same instance; missed events are lost (no `Last-Event-ID`) | Redis stream + pub/sub (P4) |
| Online count in `/health` | `EventHub.online` | Per instance | Redis |
| Rate limits (register, login, admin key, admin denied, chat, AI, crop demo, price reports, feedback) | `security.RateLimiter` | Limits multiply by instance count and reset on restart; keys never removed | Redis with expiry (P4) |
| Pending events per thread | `events._pending` | Breaks under asyncio even on one instance | Per-request context, publish after commit (P3) |
| Mandi proxy cache | `routes_community._mandi_cache` | Per instance, unbounded | Redis with TTL |
| Trend cache | `routes_mandi._cache` | Per instance | Redis with TTL |
| Forecast file cache | `forecasts._cache` | Instances can differ after a refresh | Forecast tables (P5) |
| Catalogue and knowledge caches | `lru_cache` | Harmless while the files ship with the code | Tables (P5) |
| "Already counted today" set | `admin.ActivityLog` | Extra writes only; the row is unique | Keep |
| Database connection pool and write lock | `db.Database` | The lock does not span processes | PostgreSQL locks (P2) |
| Signing secret generated into `meta` if unset | `app.App` | Works with one shared database; should be required config | Setting, validated at start (P8) |
| Push messages sent from a daemon thread | `alerts` / `webpush` | Lost on restart, no retry | Outbox + worker (P4, P7) |
| Three scheduler threads started in `App.__init__` | `app.App` | **Every instance runs every job** | One scheduler process (P4) |
| Contract sweep run lazily inside reads | `sync`, `contracts`, `earnings` | `GET` requests write | Scheduled job; keep an idempotent sweep |
| Photos and thumbnails in database rows | `lots`, `chat_messages`, `crop_checks` | Shared, but bloats the database and backups | Object storage (P7) |

---

## 5. Background and periodic jobs

### Existing

| Job | Trigger | Failure handling | Move to |
|---|---|---|---|
| Demo reset | thread, `KM_DEMO_RESET_HOURS` (24) | Printed unless quiet; next run | Scheduler, only with `APP_ENV=demo` |
| Price poll then alert check | thread, `KM_PRICE_CHECK_MINUTES` (180), first after 20 s | Failed crops silently skipped | `ingest_prices` → `evaluate_alerts` |
| Contract sweep | thread, `KM_CONTRACT_SWEEP_MINUTES` (60), and lazily | Next run | Scheduler |
| Push send | thread per message | No retry; subscription deleted on 404/410 | Outbox delivery job |
| Alert check on alert create/update and price upload | inside the request | Request fails | Enqueue |
| Forecast refresh | GitHub Action, Mondays 07:00 IST, commits to `main` | Workflow says it has not run against the live API | Worker job writing to tables |
| Backup | `scripts/backup.py`, by hand | — | Nightly `pg_dump` + restore test |

### Needed and missing

| Job | Why | Step |
|---|---|---|
| Daily price ingestion with an `ingestion_runs` record, pagination and backfill | Today: 300 rows per crop, one state, no record | P5 |
| Weekly forecast retrain and data-quality checks | Data is months old | P5 |
| Notification delivery, retries, dead letter | Nothing is retried | P7 |
| Expired session cleanup | Rows are never deleted | P4 |
| Old notification cleanup | Grows without limit | P4 |
| Demand expiry, pool closing, trip departure | Demands expire only at query time; pools and trips never | P4/P5 |
| OTP expiry · idempotency key cleanup (24 h) | New features | P6 · P9 |
| Payment reconciliation | Missed webhooks | P7 |
| Image processing (resize, strip EXIF) and orphan cleanup | New storage | P7 |

Every job must be safe to run twice, retry with back-off, and log start, end, counts and errors.

**Queue choice (asked for by P4): RQ.** It needs only Redis, which is already in the design, runs jobs as plain
functions (the same code the synchronous domain layer uses), supports retries with intervals, keeps failed jobs
in a registry that can serve as the dead letter, and from 2.5 has a built-in scheduler (`rq cron`).
Not **arq**: its README says it is in [maintenance-only mode](https://github.com/python-arq/arq). Not
**Celery**: more moving parts and settings than a handful of jobs justify. Checks to make in P4: the
[cron scheduler](https://python-rq.org/docs/cron/) was marked beta when it appeared, so pin the version and run
exactly one scheduler; interval retries need a worker started with `--with-scheduler`; RQ workers need Linux
(on Windows, run them in Docker).

---

## 6. External services

| Service | Used for | Timeout | When it fails | Gaps |
|---|---|---|---|---|
| Anthropic Messages API (server) | Assistant, grading, spoken lot, crop health | 25 s per call; 60 s and 5 calls per question | Clean errors: `ai_misconfigured`, `ai_busy` (with `Retry-After`), `ai_unavailable`, `ai_timeout`; `503 ai_disabled` without a key | No retry; quota in memory; no daily cost cap |
| data.gov.in live resource | Proxy, poller, AI tool | 5 s proxy, 8 s poller, 6 s tool | Proxy `502` (**includes the exception text**); poller skips silently; tool falls back to **sample** prices | No pagination, no run record, no alert on failure |
| data.gov.in history resource | 7-day trend | 4 s, 7 in parallel | `502` only if all 7 fail; partial answers not cached | The code says it has never run against the real service |
| Open-Meteo | AI weather tool; **also called from the browser** | 6 s (server) | Tool error; browser shows fallback values | No cache; invented fallbacks |
| Nominatim (browser) | Name of the user's location | Browser default | "Your Location" | **Exact latitude and longitude leave the device**; usage policy limits |
| Web Push services | Notifications | 8 s | Subscription removed on 404/410; no retry | Needs optional `cryptography`; not tried with a real vendor |
| Hugging Face | Training data import (`ml/`) | — | Script fails | Third-party copy, unverified |
| `cdn.tailwindcss.com`, Google Fonts | Styling | — | **App renders unstyled** | CDN build is not for production; blocks a strict CSP along with inline scripts in `index.html` |
| Browser Web Speech | Voice input and output | — | Feature hidden or typed input | Audio handled by the browser vendor |

Needed later and not integrated: SMS/OTP (P6), object storage, Razorpay, WhatsApp (P7), Sentry (P9).

---

## 7. Target architecture

```mermaid
flowchart LR
  subgraph Clients
    PWA["PWA (vanilla JS)<br/>offline store + outbox"]
    Pages["GitHub Pages demo<br/>no server"]
  end

  Proxy["TLS proxy / load balancer<br/>sets the real client IP"]

  subgraph Web["Web service, 2+ identical instances"]
    API["FastAPI + Pydantic v2<br/>router per feature<br/>static files, SSE"]
    Domain["Domain layer<br/>(contracts, earnings, alerts, AI tools)"]
    ORM["SQLAlchemy 2"]
    API --> Domain --> ORM
  end

  Redis[("Redis<br/>event stream + pub/sub<br/>rate limits, caches, job queue")]
  PG[("PostgreSQL 16<br/>schema by Alembic")]
  S3[("S3-compatible storage<br/>public images, private KYC")]

  subgraph Background
    Sched["Scheduler<br/>exactly one"]
    Worker["RQ workers<br/>ingest, forecast, alerts,<br/>sweeps, outbox, cleanup"]
  end

  subgraph External
    AI["Anthropic API"]
    Gov["data.gov.in"]
    Weather["Open-Meteo"]
    Msg["SMS, WhatsApp, Web Push"]
    Pay["Razorpay"]
  end

  Obs["Logs, Sentry, Prometheus"]

  PWA -->|HTTPS, SSE| Proxy --> API
  PWA -->|presigned upload| S3
  ORM --> PG
  API <--> Redis
  API -->|presigned URLs| S3
  API --> AI
  Pay -->|signed webhook| API
  Sched --> Redis
  Redis --> Worker
  Worker --> PG
  Worker --> Redis
  Worker --> S3
  Worker --> Gov
  Worker --> Weather
  Worker --> Msg
  Worker --> Pay
  API --> Obs
  Worker --> Obs
```

Rules that keep it correct:

1. Nothing that must survive a restart or be shared lives in a web process.
2. An event or message is published only **after** the database commit; notifications go through an outbox
   table written in the same transaction.
3. Money is `NUMERIC(12,2)` in the database and still a JSON **number** on the wire.
4. Times are `TIMESTAMPTZ`; "today" for business rules stays Indian time.
5. The domain rules stay synchronous Python and are moved, not rewritten. Routes that use them are plain
   `def`, so FastAPI runs them in a thread pool.

---

## 8. Migration order and risks

Each step is merged only when `server` tests, front-end tests, end-to-end tests and `tests/contract/` pass.
Work happens on the `production` branch; `main` stays as it is.

| Step | Do | Front end keeps working because | Main risks | Guard |
|---|---|---|---|---|
| **P1** (this) | Audit, contract tests | No code change | Contract tests record shapes, not rules | Keep `server/tests` and port them |
| **Before P2** | Install Docker (or PostgreSQL 16 and Redis). **None is on the development machine**; installing needs your go-ahead. Decide on the uncommitted work (below) | — | P2 cannot be tested without them | — |
| **P2** | PostgreSQL, SQLAlchemy models, Alembic, copy script with row counts, row locks, 20-way bid acceptance test, CI service | Same server and same JSON; only storage changes | Lost write safety (section 1); `REAL`→`NUMERIC` rounding; ids and timestamps; orphan rows rejected by new keys; SQL dialect (`INSERT OR REPLACE`, `?`, `LIKE` case) | Contract + concurrency tests; copy script reports and refuses on count mismatch; keep the SQLite file until verified |
| **P3** | FastAPI, one router per `routes_*.py`, role dependencies, strict validation, `/healthz`, `/readyz` | Same paths, bodies, status and error codes | Strict models rejecting what is accepted today; FastAPI's default `422` shape; `404`/`405`/`413`/`415` behaviour; trailing slashes; auth running after body parsing; SSE | Contract suite against both servers; delete the old one only when all pass |
| **P4** | Redis events and limits, worker and scheduler, two instances | SSE event names unchanged | Duplicate or lost events; jobs run twice; proxy buffering SSE. Resume needs a query parameter, because the client opens a new `EventSource` with a fresh ticket | Two-instance test; idempotent jobs |
| **P5** | Reference tables, ingestion, forecasts in the database, remove production fallbacks | New "no recent data" states; Pages demo stays in demo mode | Empty screens before data arrives; market names not matching; data.gov.in behaviour untested | Needs your data.gov.in key; data-health page |
| **P6** | Phone OTP, cookie sessions + CSRF, onboarding, KYC upload, remove demo users | Front end changes in the same step | **Changes the API contract**: update the contract snapshots deliberately. Existing password users; SMS cost and sender approval (DLT) in India | Needs an SMS provider account |
| **P7** | Object storage, outbox, Razorpay (test mode) | Old data-URL images migrated and still served | **Changes order stages**; webhook replay; handling money may need a licence | Verified webhooks; legal check |
| **P8** | Security pass, strict CSP, settings validation, scans | — | CSP needs a Tailwind build step and no inline scripts; the app has no build today | Visual check of every page |
| **P9** | Privacy (consent, export, deletion), logs, metrics, backups, runbook | — | Anonymise instead of cascade (section 0, #3); legal text needs a qualified reviewer | Restore test |
| **P10** | Clean-clone start, lifecycle test, load and chaos tests, launch checklist | — | Targets may fail on small hosting | Report measured numbers only |

### Points to decide

- **Section 0 now or later?** 1, 4 and 5 are small. I suggest fixing them before anything is deployed.
- **Standard-library-only server.** Today's rule is that the core server needs no packages. P3 ends that.
- **GitHub Pages demo.** Keep it as an explicit demo mode when P5 and P6 remove sample data and demo users.
- **Languages.** P9 asks for policy text in English, Hindi and Marathi. Bengali, Telugu and Tamil support is
  partly written and not committed; if it ships, the legal text needs those too.
- **Unfinished language work** in the working tree (menu redesign and six languages) is not part of this
  audit. One safety gap must be closed before it ships: the crop-health filter that removes pesticide names and
  doses does not yet recognise them in Bengali, Telugu or Tamil.
- **Role names.** The code uses `fpo_operator`, and admin is a separate table, not a fourth role.

### Only you can provide

data.gov.in API key · SMS provider (and DLT registration) · object storage · Razorpay account · hosting,
managed PostgreSQL and Redis, domain · Sentry · a privacy and legal review.
