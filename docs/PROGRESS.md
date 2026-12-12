# Progress

The steps are described in [PRODUCTION_PLAN.md](PRODUCTION_PLAN.md), section 8. One step at a time, on the
`production` branch.

| Step | State |
|---|---|
| P1 Audit and contract tests | Done (`7da02cd`) |
| P2 PostgreSQL | **Done on this machine** (commit "PostgreSQL 16 for the whole server (P2)"). CI and Docker image not yet run, see below |
| P3 FastAPI | **Done on this machine** (commit "FastAPI on uvicorn with the same API contract (P3)") |
| P4 Redis, worker, scheduler | **Done on this machine** (commit "Redis for events, limits and jobs; worker and scheduler (P4)"). CI and Render not yet run |
| P5 Real data only | **Done on this machine** (commit "Real data only: price ingestion, forecasts in the database, no sample data in production (P5)"). Ingestion **not run against the live data.gov.in API** (no key) |
| P6 Phone codes, cookie sessions, KYC documents | **Done on this machine** (commit "Phone codes, cookie sessions, first-run screen, KYC documents (P6)"). **MSG91 never called for real**, see below |
| P7 Object storage, delivery queue, advance payments | **Done on this machine** (commit "Object storage, delivery queue, Razorpay test-mode advance (P7)"). **Razorpay never called for real; S3 only against a local stand-in** |
| P8 Security hardening | **Done on this machine** (commit "Security, privacy, operations and launch readiness (P8 to P10)", one commit for the three). No outside review, CI not run |
| P9 Privacy, logs, metrics, backups, runbook | **Done on this machine** (commit "Security, privacy, operations and launch readiness (P8 to P10)", one commit for the three). Notice and terms **not reviewed by a lawyer** |
| P10 Whole-life test, load, chaos, launch checklist | **Done on this machine** (commit "Security, privacy, operations and launch readiness (P8 to P10)", one commit for the three). Nothing measured on a real host; see [LAUNCH.md](LAUNCH.md) |

## P10: whole-life test, load, chaos, launch checklist (12 December 2026)

### What was done

- **Whole life of a sale as one test** (`server/tests/test_lifecycle.py`): sign-up refused without consent, two accounts, lot, bid, accepted bid asking an advance, pickup refused until the advance is paid (against the Razorpay stand-in), delivery, chat, ratings, a grievance, deletion refused while the order is open, the data download, the farmer's deletion (no phone or name left in any text column; the buyer keeps the finished order), the buyer's deletion, the number reused by someone new.
- **Chaos check** (`scripts/chaos_check.py`, results in [CHAOS.md](CHAOS.md)): disposable PostgreSQL and Redis containers and a server process; Redis stopped, PostgreSQL stopped, the server killed, PostgreSQL frozen (`docker pause`). The first run **found three real problems**, now fixed:
  1. With PostgreSQL down, the API answered `500`. It now answers `503 database_unavailable` with `Retry-After` (`server/db.py`, `database_error`).
  2. With PostgreSQL frozen (connection open, nothing answering) a request waited for ever (the check gave up at 90 s). Requests now have a deadline, `KM_REQUEST_TIMEOUT` (30 s; four times that for the AI routes), and answer `503 timeout`; database connections use a 10 s connect timeout and TCP keepalives. The worker thread may still finish the work after the answer is sent (writes carry client ids a retry can reuse).
  3. `/readyz` could hang with the database frozen; it now answers within 5 s. `/healthz` no longer uses a worker thread.
  (The two other failures in the first run were wrong expectations in the script, which counted lots wrongly.)
- **Load test** run again (`python -m server.loadtest`); it had been broken since P6 (sign-up now needs a phone code), fixed by switching codes off for that run only. [PERFORMANCE.md](PERFORMANCE.md) is regenerated.
- **Launch checklist** [LAUNCH.md](LAUNCH.md): what only a person can do (operator, legal review, payment position, keys and accounts, host), the settings, operations, and the checks to run on the final commit.
- A browser test raced the page's own follow-up requests (it cleared the session while the page was still saving it back); it now waits for the page to settle (`signedOut` in `e2e/production.spec.js`). This was a test problem, not an app problem.

### Verified, and how (this machine)

| Check | Result |
|---|---|
| Server (`unittest`, full) | 631 tests OK in 855 s |
| Chaos (`scripts/chaos_check.py`) | all expectations met, see CHAOS.md (numbers there) |
| Load (`server.loadtest`) | 300 of 300 bids and notifications, 0 server errors, 0 broken invariants; **263 requests/s, bid p50 185 ms, p95 224 ms**; on 9 December it was 308 requests/s, p50 165 ms, p95 194 ms. **It is about 15 % slower**; not investigated (the changes since are phone-code sessions, the consent gate, request logging and metrics, the request deadline). |
| Consistency (`server.simulate --farmers 100 --buyers 80`) | PASS: 7,159 requests, 0 server errors apart from the assistant's expected `503` (no AI key), 0 invariant violations |

### Not verified

- All of it ran on one development machine against one server process. Nothing was measured on the hosting that will be used, or with several processes, a real proxy, or real traffic. The load numbers are not a capacity estimate.
- Outages longer than a minute, full disks, and slow networks were not tried. The restore is tested separately (P9).
- CI: first run on 12 December 2026 (pull request 1) showed the server cannot run on Python 3.10 (FastAPI, uvicorn, SQLAlchemy need 3.11), so CI now tests 3.11 and 3.12 and the README says 3.11+. Python 3.11 has not been run locally (3.14 here); CI will be the first run of it.

### Clean copy

`bash scripts/clean_copy_check.sh 6ca9fc6` (fresh worktree of the commit, tracked files only, this machine's PostgreSQL, Redis, `.venv` and `node_modules`): server 631 OK (869 s), contract five passes OK (178, 178, 185, 185, 8), ML 36 OK, node 314 OK, typecheck clean, Playwright 28 passed. It covers P7 to P10.

### Next

[LAUNCH.md](LAUNCH.md): the items that need a person.

## P9: privacy, logs, metrics, backups, runbook (12 December 2026)

### What was done

- **Consent and policy version**: `users.policy_version` and `policy_accepted_at` (migration `0005`); `KM_POLICY_VERSION`; `POST /api/me/policy`; with `KM_REQUIRE_CONSENT=1` sign-up needs `acceptPolicy` equal to the current version and everyone who has not accepted it gets `403 policy_not_accepted` on writes until they do (the page shows a gate). Off by default in code, **on in the Docker image**.
- **Data download** `GET /api/me/export` (rate-limited, audited); **account deletion** rewritten around one list (`server/privacy.py`: what is exported, what is erased, what is kept and why) with tests that fail if a new column is added without being listed; deletion refused with `409 open_orders` while an order is unfinished; pictures and documents removed from the bucket too.
- **Retention job** (`apply_retention`, daily): audit log older than `KM_AUDIT_KEEP_DAYS` (365), chat of deleted accounts after `KM_DELETED_CHAT_KEEP_DAYS` (365, except chats with an open report).
- **Logs and metrics** (`server/obs.py`): `KM_LOG_FORMAT=json`, a request id per request, no address, path or query in the access line, error lines without the exception text unless `KM_LOG_ERROR_DETAIL=1`; `GET /metrics` (Prometheus text, off unless `KM_METRICS_TOKEN` is set); every job counted and logged.
- **Backups**: `scripts/restore_check.py` restores a dump into a scratch database and compares it with the source (tables, migration version, constraints, indexes, row counts); tested with a real `pg_dump`.
- **Pages**: privacy notice and terms (`/privacy`, `/terms`, readable signed out), a privacy panel on the profile (download, delete), a consent box on sign-up. [PRIVACY.md](PRIVACY.md), [RUNBOOK.md](RUNBOOK.md).

### API contract: what changed

Additive: `GET /api/health` has `policy: {version, required}`; every user object has `policyVersion` (`null` until accepted); register accepts `acceptPolicy`; new `POST /api/me/policy`, `GET /api/me/export`; new error codes `policy_not_accepted`, `policy_changed`, `open_orders`. The snapshot diff is 202 added lines and none removed.

### Verified, and how

| Check | Result |
|---|---|
| New server tests | `test_privacy` 25, `test_observability` 13 (+3 added in P10 for outages and the deadline), `test_backup_restore` 5, `test_lifecycle` 1 |
| Front end | 314 OK (5 new in `tests/legal.test.js`), typecheck clean |
| Contract | five passes OK after re-recording (additions only) |
| Browser | `e2e/privacy.spec.js` on its own server (port 8815): consent box, gate, download, deletion |

### Not verified

- **No lawyer has read the notice or terms.** They are drafts; Hindi and Marathi are machine-assisted; Bengali, Telugu and Tamil show English.
- No error tracker (Sentry or similar) is connected: logs and metrics only. Job metrics exist only inside the process that runs the job (the worker logs a line per job).
- There is no table of idempotency keys, so nothing to clean. The restore was tested on this machine, not on the host.

## P8: security hardening (12 December 2026)

### What was done

- **Content-Security-Policy** with no inline scripts and no CDN: Tailwind is built (`npm run build:css`, `css/tailwind.css`), the service-worker registration moved to `js/register-sw.js`; HSTS, COOP, Permissions-Policy, a stricter policy on API answers; the static server no longer serves `docs/`.
- **Start-up settings check** (`server/settings_check.py`, also `python -m server.settings_check`): the server, worker and scheduler refuse unsafe settings (short secret, demo mode with real keys, and so on) and print warnings for the rest.
- **Scans** (`scripts/security_scan.sh`): `pip-audit`, `npm audit`, `bandit`, and a search for secrets; a `security` job in CI. [SECURITY.md](SECURITY.md) says what is covered and what is not.

### Verified, and how

Server suite 584 tests OK at the end of P8 (631 now); front end 309 then; `e2e/csp.spec.js` and the payments browser spec passed; scans: no known vulnerable Python or npm package, no bandit finding of high severity (one medium class reviewed and annotated).

### Not verified

- **No penetration test and no outside review.** CI has never run. The scanners know only published problems.
- The CSP was checked in one browser (Edge) on the pages the tests visit.

## P7: object storage, a delivery queue, advance payments in Razorpay test mode (12 December 2026)

Decisions you made: S3-compatible storage (the MinIO image could not be downloaded, so the local stand-in is moto, a Python package for development only); no Razorpay keys yet, so the code is built against a local stand-in;
the buyer pays an **advance** on an accepted bid; web push is the only delivery channel (no SMS or WhatsApp).

### What was done

- **Pictures and documents in object storage** (`server/files.py`, `routes_files.py`; table `files`): with `KM_S3_*` set, lot photos, chat photos, crop-check thumbnails and KYC documents go to a private bucket. Pictures are re-encoded as JPEG
  (camera data such as GPS removed, turned upright, at most 1280 px), PDFs are kept as they are, and pictures are shown through short-lived signed addresses (`api/files/<id>?e=&s=`). KYC documents never get an address: only the owner and admins read them, as before.
  Without the settings nothing changes (data URLs in rows) and `features.storage` is false. Old data-URL photos are moved by an hourly job (`migrate_files`, or `python -m server.files --migrate`); rows are changed only after the object is stored. A sweep removes unused files and unused bucket objects.
- **Delivery queue** (`server/outbox.py`; table `outbox`): every notification writes one row per push subscription in the same transaction; the worker delivers with a lease, waits of 1, 5, 30, 120 and 360 minutes, and sets a message aside after 6 tries.
  Gone subscriptions are removed. `GET /api/admin/outbox` and `POST /api/admin/outbox/{id}/retry` show and re-queue what is stuck (never the message text). Price-alert pushes now go through the same queue.
- **Advance payments** (`server/payments.py`, `routes_payments.py`; tables `payments`, `payment_events`; columns `orders.advance_paise`, `advance_paid_at`): an accepted bid asks the buyer for `KM_ADVANCE_PERCENT` (10 %, at least ₹1) of the amount; **the stages were not renumbered**: "Picked Up" is refused with `409 advance_unpaid` until it is paid.
  Money is recorded only after a checked signature: the one Razorpay Checkout gives the page (HMAC of `order_id|payment_id` with the key secret) or the webhook's (HMAC of the exact bytes, own secret). Each webhook event id is acted on once; amounts must match; two payments for one order cannot both be recorded (the second is marked for a manual refund);
  a reconcile job asks Razorpay about payments whose webhook never came and closes unpaid ones after a day. Only `rzp_test_` keys are used unless `KM_RAZORPAY_LIVE=1`. No keys: no advance, no change to how orders work. Demo accounts and old orders never get one.
- **Front end:** buyer sees "Pay advance ₹X" (Razorpay Checkout, loaded only then) and what is paid; the farmer sees the advance due or received and a disabled "Picked Up" meanwhile; picture values are accepted only as an inline image or one of our signed addresses (`pictureSrc`). Ten new strings in six languages. Service worker cache `v22`.
- **Bug found and fixed on the way:** `POST /api/push/subscription` used SQLite-only SQL (`LIMIT -1 OFFSET ?`) and failed on PostgreSQL. It had been hidden because the push tests were skipped when the `cryptography` package was missing.
  Also fixed: a variable in `tests/contract/run_local.py` that shadowed the test schema once `cryptography` was installed.
- Migration `0004`; new settings in [API.md](API.md#configuration), [DEPLOY.md](DEPLOY.md) and `.env.example`; `requirements.txt` gained `boto3` and `Pillow`; `requirements-dev.txt` has `moto` (tests only).

### API contract: what changed

Additive only (checked by comparing the old and new `snapshots.json`: nothing removed or retyped except that each order now has an `advance` field, `null` when none is asked): new routes `GET /api/files/{id}`, `POST /api/orders/{id}/payments`, `POST /api/orders/{id}/payments/verify`,
`GET /api/orders/{id}/payments`, `POST /api/payments/razorpay/webhook`, `GET /api/admin/outbox`, `POST /api/admin/outbox/{id}/retry`; `features.storage` and `features.payments`; `order.advance`. With payments on, `POST /api/orders/{id}/stage` to stage 1 can answer `409 advance_unpaid`.
With storage on, a picture field holds `api/files/...` instead of a data URL (still a string). A fifth contract pass (payments and storage on, against stand-ins) records the success shapes.

### Verified, and how (this machine; PostgreSQL 16 and Redis 7 in Docker)

| Check | Result |
|---|---|
| Server (`unittest`) | 567 tests OK (5 failures from the first full run were stale expectations for the new tables, columns, features and the fuzz test's "feature off" answers; fixed and rerun) |
| New: storage (`test_files.py`) | 28: re-encoding and GPS removal, signed addresses (expiry, tampering), KYC never served, orphan sweep, legacy migration, account deletion, against a moto S3 |
| New: queue (`test_outbox.py`) | 21: transactional write, retry waits, lease, dead letters, gone subscriptions, admin view and retry; real encrypted web push to a stand-in push service |
| New: payments (`test_payments.py`) | 39 against a local Razorpay stand-in: amounts, resume, wrong buyer, forged and missing signatures, replayed events, amount mismatch, parallel confirmations and webhooks, duplicate charge, reconcile, the pickup gate, payments off |
| API contract (`run_local.py`, five passes) | 176 + 176 + 183 + 183 + 8 tests OK; snapshots re-recorded, changes additive |
| Front end | 308 OK (7 new in `tests/payments.test.js`), typecheck clean, six-language coverage passes |
| Browser (Playwright) | 23 pass. New: a buyer pays the advance through a faked Checkout signed with the stand-in's secret, the farmer's pickup button is disabled until then |

### Not verified

- **Razorpay has never been called.** The order call, the Checkout answer signature, the webhook signature and the payments-of-an-order call were written from Razorpay's public documentation and tested only against a stand-in written by the same author, so a misunderstanding would be in both. Create a test account, add the keys and the webhook, and pay once with a test card.
  The real Checkout window was replaced by a fake in the browser test.
- **S3 was run only against moto**, not a real bucket (permissions, regions, encryption, costs, latency).
- **Money:** no refunds, no payouts to farmers, no settlement reports; a duplicate charge is only flagged. **Legal check not done:** taking payments for others may need a licensed payment aggregator, and terms, refund and grievance wording must say what happens to the money. Live keys are therefore refused.
- Web push is the only channel; a phone with no push gets nothing outside the app. Delivery to real push services (FCM, Apple) has not been tried.
- Razorpay's `checkout.js` is an external script, which the content-security policy planned for P8 must allow. KYC documents in the bucket depend on the bucket's own encryption setting.
- Not run: CI, a different machine. Translations are AI-written.

### Next

P8: security hardening (CSP, headers, secrets, dependency audit).

## P6: phone codes, cookie sessions, first-run screen, KYC documents (12 December 2026)

Decisions you made: MSG91 for SMS; password sign-in kept and codes added; KYC files in PostgreSQL until P7; cookie + CSRF on the app's own origin, Bearer tokens kept for scripts and other origins.

### What was done

- **Phone codes** (`server/otp.py`, `sms.py`, `routes_otp.py`; table `otp_codes`): 6 digits, stored only as a keyed hash bound to number and purpose, 5 minutes, one use,
  5 guesses (counted atomically, so parallel guesses cannot exceed it), one code per 30 s per number, 5 per number and 20 per address per hour, 30 wrong codes per address per 15 min.
  Used for sign-up (a signed 10-minute `proof` goes into `register`), login with a code, forgot password (`/auth/password/reset`, signs out everywhere) and verifying the number of an
  existing account. Sign-up requires a proof when `KM_REQUIRE_OTP` is on (default with demo mode off). Login and reset answer the same for numbers with and without an account.
  Development senders (`memory`, `console`, `file`) are refused with demo mode off unless `KM_DEV_SMS=1`.
- **Cookie sessions + CSRF** (`server/sessions.py`): `km_session` (`HttpOnly`, `SameSite=Lax`, `Secure` over HTTPS) and a readable `km_csrf`; writes need `X-CSRF-Token` and a same-site `Origin`/`Referer`.
  A browser on the server's origin asks for `session: "cookie"` and never receives the token; the page keeps a marker. Bearer still works and needs no CSRF token.
- **First-run screen** (`#/welcome`, `POST /api/me/onboarding`): location, company or FPO. Shown only on a real server (demo mode off). Existing users were marked set up by the migration.
  The stand-ins `Rangareddy District, Telangana` and `fpoJoined: true` are gone from a real user's path.
- **KYC documents** (`kyc_documents`, `server/routes_kyc_docs.py`): JPEG/PNG/PDF by magic bytes, 1 MB each (`KM_KYC_MAX_BYTES`), 6 per account, owner and admins only, admin reads audited, kept when approved,
  deleted with the account. A real server needs one before `PUT /api/kyc`. The page shrinks photos to fit. Admin panel shows the count, whether the phone is verified, and a viewer.
- **Demo accounts out of production:** starting a demo-off server on a database that had them closes them like deleted accounts (no name, number or password left).
- Migration `0003`; six languages for every new string; new settings in [API.md](API.md#configuration) and [DEPLOY.md](DEPLOY.md).

### API contract: what changed

Additive only (see `tests/contract/README.md`): 12 new routes, `user.phoneVerified` and `user.onboarded`, `features.otp|otpRequired|cookieSessions` on `/api/health`, `documents` and `phoneVerified` on the admin KYC queue,
request fields `proof` and `session`. With demo mode off: register without a proof is `400 phone_not_verified` / `503 otp_unavailable`, and `PUT /api/kyc` without a document is `409 documents_required`.

### Verified, and how (this machine; PostgreSQL 16 and Redis 7 in Docker)

| Check | Result |
|---|---|
| Server (`unittest`, PostgreSQL 16 + Redis 7) | 485 tests OK, 6 skipped (the skips are the same optional-service cases as before) |
| New: `server/tests/test_otp.py` | codes (expiry, replay, wrong and parallel guesses, purposes, limits), sign in and reset by code, cookies and CSRF (flags, other-site origin, proxy host), first-run screen, KYC documents (type by bytes, size, count, ownership, admin audit), MSG91 call against a stand-in, development senders refused |
| API contract (`tests/contract/run_local.py`, four passes: stand-ins / no keys x demo on / off) | 167 + 167 + 174 + 174 tests OK; snapshots re-recorded, changes are additive only |
| ML pipeline (`unittest`) | 36 OK, 2 skipped |
| Front end | 301 OK (11 new in `tests/otp-ui.test.js`), typecheck clean, six-language coverage passes. The new test caught an unescaped phone number in the code screen; fixed |
| Browser (Playwright) | 22 pass. New: wrong then right code, the cookie is `HttpOnly` and the page holds no token, first-run screen blocks other pages, login with a code and password reset, document attach/remove. The demo-off server uses the file sender |

### Clean-copy check for P6 (12 December 2026)

A fresh `git worktree` of commit `6c19db3` (tracked files only; this machine's `.venv`, `node_modules` and the Docker PostgreSQL/Redis reused): server tests 485 OK (6 skipped),
contract suite four passes OK (167, 167, 174, 174), front end 301 OK, typecheck clean, 22 browser tests pass. Not a different machine, a different Python version or CI.

### Not verified

- **MSG91 has never been called.** The request (`POST {base}/api/v5/otp` with `authkey` header, `template_id`, `mobile` as `91`+10 digits, our own `otp`, `otp_expiry`) was written from third-party SDK descriptions because MSG91's own pages were not reachable; only a stand-in was tested. You need an account, a DLT sender and an approved template, then send yourself a code and check the response (we require `"type": "success"`).
- No real SMS has been delivered, so delivery time, cost and DLT behaviour are unknown.
- The cookie `Secure` flag over real HTTPS and behind Render's proxy is tested with a simulated `X-Forwarded-Proto`, not on Render.
- KYC documents are not encrypted at rest and not scanned for malware (P7 and P8).
- A phone number is verified as "can receive a code", not as belonging to that person; PAN and GSTIN are still format-checked only.
- Not run: CI, a different machine. Translations are AI-written. Two requests at the same instant could slip one extra code past the resend wait (the address limit still holds).

### Next

P7: object storage for documents, notifications, payments.

## P5: real data only (9 December 2026)

Details: [DATA.md](DATA.md).

### What was done

- **Price ingestion** (`server/ingest.py`): the `price_check` job (every 3 hours) fetches every crop for `KM_INGEST_STATES` from data.gov.in,
  page by page, tries a failed request twice, stores only rows with a market, a price above zero and a real date, and writes one
  `ingestion_runs` row per run (requests, failures, rows fetched/stored/skipped, newest date, status, error). `python -m server.ingest --backfill N`
  loads history. No key: nothing happens. A run cut off by a restart is marked failed by the next one.
- **Forecasts in the database** (`forecast_runs`, `forecast_series`, migration `0002`): the file is stored at start-up, by the `load_forecasts` job (6 hours)
  and by `scripts/import_forecasts.py`, once per distinct content; `/api/forecast`, `/api/health`, price alerts and the assistant read the database.
- **No sample data with demo mode off:** `seed.catalogue_for(cfg)` (structure only), no sample pools/trips (and unused ones are removed from a database that
  had them), bids on sample listings refused, orders only from a buyer's real bid, no bookings against sample providers, no "compare options" estimate,
  assistant tools say "no recent price data" / unavailable, price-report check uses real prices only, crop health without a key is `503`.
- **Front end:** `js/production.js` empties the sample catalogue when the server says `demoMode: false`; the market page reads `GET /api/prices` and shows
  "no recent data" with the newest date we have; weather, sell-or-hold, profile stand-ins and the "illustrative mock data" notice no longer show invented values.
  Six languages for every new string.
- New routes: `GET /api/prices?crop=`, `GET /api/admin/ingestion`. New settings: `KM_PRICE_MAX_AGE_DAYS`, `KM_INGEST_STATES`.

### API contract: what changed

With demo mode **on** nothing changed: every recorded case still matches (checked by comparing, not re-recording). With demo mode **off**:

| Route | Before | Now |
|---|---|---|
| `GET /api/catalog` | sample buyers, providers, storage, mandi prices | empty lists; commodities without prices or trends |
| `GET /api/pools`, `/api/trips` | sample pools and trips | `[]` |
| `POST /api/offers` on a built-in sample listing | `201` | `404 sample_listing` |
| `POST /api/lots/{id}/accept` without `offerId` | `201` (order from an estimate) | `400 offer_required` |
| `POST /api/bookings` | `201` against a sample provider | `404` |
| `POST /api/crop-health` with no AI key | `201` labelled example | `503 ai_unavailable` |
| `GET /api/prices`, `GET /api/admin/ingestion` | did not exist | new |

The contract suite now makes four passes (stand-in services or none, demo mode on or off); cases that need the sample catalogue are `@demo_only`,
and `tests/contract/test_production.py` holds the demo-off cases (354 new snapshot lines, none of the old ones changed).

### Verified, and how (this machine; PostgreSQL 16 and Redis 7 in Docker)

| Check | Result |
|---|---|
| Server tests | 422 OK, 6 skipped (was 377) |
| New: `test_ingest.py` (22) | stand-in data.gov.in: pagination, page cap, bad rows, key styles, replace on re-run, partial and failed runs, non-JSON answer, crash recorded, cut-off run marked, backfill, freshness limit, `/api/prices`, admin list |
| New: `test_production_mode.py` (17) | every demo-off gate above, stored prices used by the assistant tool, removal of unused sample pools/trips from an old database |
| Forecast tests (extended) | stored once per content, newest run served, exact round trip, bad files store nothing, served without the file |
| Contract tests | four passes OK (157, 157, 164, 164 tests; 11 to 31 skipped by mode or missing stand-ins) |
| Front end | 290 OK (4 new: `tests/production.test.js`), typecheck clean, six-language coverage test passes |
| Browser (Playwright) | 18 pass (7 new, against a second server with demo mode off: every page for each role has no script error and no sample text; "no recent data"; stored prices listed and stale ones left out; lot page) |
| README results | regenerated by `scripts/readme_results.py`: 766 tests in total |

### Clean-copy check for P3, P4 and P5 together (10 December 2026)

A fresh `git worktree` of the P5 commit (only tracked files; this machine's `.venv`, `node_modules` and the Docker PostgreSQL/Redis reused): server tests 422 OK
(6 skipped), contract suite four passes OK, front end 290 OK, typecheck clean, 18 browser tests pass. Not a different machine, a different Python version or CI.

### Not verified

- **The ingestion has never talked to data.gov.in.** There was no API key. Resource ids, field names and the `dd/mm/yyyy` date are from the documentation and the
  existing `ml/fetch_data.py`; only a stand-in in the same shape was tested. After adding a key (in the git-ignored `.env`, by you), check `GET /api/admin/ingestion`.
- CI and Render still not run. The weekly forecast retrain is still a GitHub Action that commits the file; it reaches a deployed server only with the next deploy.
- Pool closing and trip departure are still unscheduled (no real pools or trips exist yet). Transport and storage providers, buyers and pools have no real source until a later step.
- Market names from the feed are matched to known places only by `server/places.py`'s normalisation.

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
