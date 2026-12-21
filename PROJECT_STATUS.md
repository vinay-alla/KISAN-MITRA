# Project status: Kisan Mitra

Written on 21 December 2026 from reading the repository at commit `848b65d` (`main`). Nothing in the code was changed to write it.
Where a statement rests on something I ran rather than read, it says so. "Stand-in" means a local fake of an outside service
(Razorpay, MSG91, S3, data.gov.in, Claude) used by the tests.

**Read this first.** The prompt that asked for this file assumes a demo with mock data, no database and no login. This repository is
past that: PostgreSQL, phone-code login, roles, live price ingestion, a Claude assistant and six languages already exist and are
tested (see section 2). The real gaps are smaller and different: **nothing has ever run against a real outside service, nothing is
deployed, and a few things you asked for do not exist** (email login, admin charts for crops and assistant questions). Section 5
is built around that.

---

## 1. Tech stack and how to run it

| Layer | What is used | Where |
|---|---|---|
| Front end | Vanilla JavaScript PWA, no framework and no build step for scripts; Tailwind CSS built ahead of time into `css/tailwind.css`; service worker for offline shell; one module per page | `index.html`, `js/`, `js/pages/` (37 files), `sw.js`, `css/` |
| Back end | Python (FastAPI on uvicorn), own SQL layer, own event hub for Server-Sent Events, background worker and scheduler | `server/`, `devserver.py` |
| Database | PostgreSQL 16, 50 tables (SQLAlchemy models, Alembic migrations 0001 to 0005) | `server/schema.py`, `server/migrations/` |
| Cache and queues | Redis 7 (rate limits, event fan-out, job queue) | `server/queueing.py`, `server/bus.py`, [docs/REDIS.md](docs/REDIS.md) |
| Auth | Phone number + 6-digit code (SMS), or phone + password; PBKDF2-SHA-256 passwords; revocable signed sessions in an HttpOnly cookie with CSRF token; Bearer token for scripts; roles farmer, buyer, FPO operator, admin; demo accounts only when demo mode is on | `server/security.py`, `sessions.py`, `otp.py`, `routes_auth.py`, `routes_otp.py` |
| AI | Claude Messages API with read-only tools and BM25 over short scheme notes; also photo grading, crop-health check and voice-to-lot. Default model `claude-haiku-5-5`. Rule-based fallbacks without a key | `server/ai.py`, `tools.py`, `knowledge.py`, `crop_health.py` |
| Forecasting | LightGBM and baselines, walk-forward evaluation; result file `server/forecasts.json` | `ml/` |
| Live data | Open-Meteo (weather, no key), OpenStreetMap (place names), data.gov.in Agmarknet (mandi prices, needs a key) | `js/pages/shared.js`, `server/ingest.py`, `server/web.py` |
| Hosting | **None.** Only a static GitHub Pages demo is online (https://vinay-alla.github.io/KISAN-MITRA/). Docker Compose, a Render blueprint and a Linux setup script (`deploy/setup.sh` with Caddy HTTPS) exist; the Linux script is run in CI, but has not been run on a real server | `Dockerfile`, `docker-compose.yml`, `render.yaml`, `deploy/` |
| CI | GitHub Actions: front end (Node 20, 22), back end (Python 3.11, 3.12), forecasting, types, contract, browser tests, Docker build, Linux-server setup, security scan | `.github/workflows/ci.yml` |

**Run it locally** (needs Docker, or your own PostgreSQL 16 and Redis 7):

```bash
git clone https://github.com/vinay-alla/KISAN-MITRA.git && cd KISAN-MITRA
cp .env.example .env            # set POSTGRES_PASSWORD, REDIS_PASSWORD, KM_SECRET (32+ chars)
docker compose up -d --build    # then open http://127.0.0.1:8800 and press "Try Demo ... Account"
```

Without Docker: `pip install -r requirements.txt`, set `KM_DATABASE_URL` and `KM_REDIS_URL`, `alembic upgrade head`, `python devserver.py`.
Tests: `node --test` (328), `python -m unittest discover -s server/tests -t .` (636 at the last full run, about 10 minutes, needs
PostgreSQL and Redis), `python -m unittest discover -s ml/tests -t .` (36), `npm run typecheck`, `npm run test:e2e` (43, needs Docker).

**Why not Supabase or Neon.** The database is already PostgreSQL and is reached through one URL (`KM_DATABASE_URL`), so a Neon or
Supabase database should work by changing that value. I have **not** tried it: the code uses row locks, advisory locks and per-test
schemas, and I have not checked them against a pooled hosted connection. Do not assume it works until one run passes.

---

## 2. Features

Legend: ✅ working, built and tested (against the real database, and against a stand-in where an outside service is involved) ·
⚠️ partial, depends on a key or service never called for real, or sample data · ❌ missing.
"Static demo" is the GitHub Pages copy with no server.

### Accounts and access

| Feature | Status | Notes |
|---|---|---|
| Phone-code sign-up, login, password reset | ⚠️ | Built and tested. Codes go to a file or log in development; the MSG91 sender is written but **never called against MSG91** (needs a DLT-registered template) |
| Email login | ❌ | **Does not exist.** No email field, no email sender anywhere. You asked for it as a fallback |
| Password login, logout, 7-day session expiry | ✅ | `KM_TOKEN_TTL` defaults to 7 days. Covered by `test_api.py`, `test_security.py`, contract tests |
| Roles and route protection | ✅ | farmer, buyer, FPO operator, admin. Every route declares who may call it; a test checks all of about 135 routes. A farmer sees only their own lots, orders and chats (tested) |
| Admin without a second factor | ⚠️ | Admin is a role plus the same password login; optional shared `KM_ADMIN_KEY`. No 2FA |
| Policy consent, data export and deletion | ✅ | `privacy-panel.js`, `routes_privacy.py`. The notice and terms are drafts: **no lawyer has read them** |

### Marketplace

| Feature | Status | Notes |
|---|---|---|
| Lots: create, edit, delete, photo, speak-to-create | ✅ / ⚠️ | Typing works everywhere. Speech depends on the browser; the Claude voice path was tested against a mock only; 20 test sentences were written by the developer |
| Bids and offers, accept, withdraw, 24-hour cancel window | ✅ | One transaction accepts a bid, creates the order and declines rivals; a test fires eight bookings at two seats |
| Orders, stages, receipts, CSV export | ✅ | |
| Live updates between users | ✅ | Server-Sent Events published after commit |
| Farmer-buyer chat, block, report | ✅ | Phone numbers withheld until an order exists. Not end-to-end encrypted; photos and messages stored unencrypted |
| Forward contracts | ⚠️ | Offer, counter, accept, expiry, default record work. **No money is held and no penalty collected**; a lawyer has not checked the agreement |
| Demand board | ✅ | Needs the backend; not in the static demo |
| FPO pooling and price tiers, shared trucks, storage calculator | ✅ | Capacity and seats checked in a transaction |
| Ratings, fair-price check, farmer-reported prices | ⚠️ | Work, but start empty: they say nothing until 3 reports or ratings exist |
| Grievances with admin queue and response times | ✅ | Staffing and rules are a human job |
| Buyer KYC: documents, admin decision | ⚠️ | Format check plus a person's decision; **nothing is checked against government records**; PAN and GSTIN stored unencrypted |
| Advance payment (Razorpay test mode) | ⚠️ | Off unless keys set; tested against a stand-in; **never called against Razorpay**. No refunds, no payouts |
| Earnings, spend, FPO totals | ✅ / ⚠️ | Sums are real. "Did I beat the market" needs same-day prices; "savings from net-return choices" is an estimate built on sample prices and distances |

### Data and advice

| Feature | Status | Notes |
|---|---|---|
| Mandi price cards and 7-day chart | ⚠️ | Real ingestion from data.gov.in is written and tested against a stand-in; **no key has been used**. Without it the app shows "no recent data" (real mode) or labelled sample prices (demo) |
| Price forecast | ⚠️ | Real model, real historical data, honest error figures. **Data ends 20 April 2026, so the app marks the forecast out of date** and falls back to rules. Overall the model does not beat the best simple baseline (10.33% vs 10.06% MAPE); it wins for soybean and wheat |
| Sell-or-hold advice with reasons | ✅ | Model-based when a fresh forecast exists, rule-of-thumb otherwise; both translated |
| Weather | ✅ | Open-Meteo, no key; falls back to a sample forecast |
| Price alerts, in-app and Web Push | ⚠️ | Alerts and SSE work; they need incoming prices. Web Push tested against a stand-in only |
| AI assistant (tool use, schemes, drafts a lot) | ⚠️ | Real Claude calls when `ANTHROPIC_API_KEY` is set; tested against a mock, **never against the live API**; quality never measured. Without a key: rule-based replies |
| Photo grading and crop-health check | ⚠️ | Same: mock-tested, accuracy not measured. 25 reference problems were written by the developer and not reviewed by an agronomist |
| Government scheme notes (MSP, PM-Kisan, e-NAM) | ⚠️ | Short hand-written notes; MSP figures entered by hand and must be updated each season |
| Crop suggestions for next season | ⚠️ | Soil and crop plan are **fixed tables in `js/data.js`** keyed by state, not live data |

### Interface

| Feature | Status | Notes |
|---|---|---|
| Languages | ✅ / ⚠️ | **Six**: English, Hindi, Marathi, Bengali, Telugu, Tamil (you asked for three). All fixed text and the demo data are translated and tested. Translations are AI-written, **never reviewed by a native speaker** |
| Mobile-first, installable, offline shell | ✅ | PWA with service worker; a Lighthouse or slow-3G measurement has **not** been done |
| Loading, empty and error states on every screen | ⚠️ | Most pages have them; I have not audited every screen against that rule |
| Admin metrics | ⚠️ | Real counts from the database (users by role, active users, lots, bids, orders and value, time to first bid, alert triggers). **Shown as numbers and tables, with no charts, and nothing on popular crops or assistant questions** |
| Admin: KYC, grievances, suspension, reported chats, contract claims, audit log, data health | ✅ | |
| Feedback form | ✅ | Stored; read through the admin API |

---

## 3. Hardcoded data, mock APIs, TODOs, dead code

### Hardcoded or sample data (all intended; none is in production mode)

| What | Where | Used for |
|---|---|---|
| Demo farmer, buyer and FPO profiles; 5 sample lots, bids, orders, 5 buyers with KYC text, alerts, pools, trips, transport and storage providers, soil by state, crop plan, 7-day prices for 5 crops and their mandis, fallback weather | `js/data.js` (588 lines) | The GitHub Pages demo and demo mode. In real mode `js/production.js` empties them |
| Demo accounts and seed rows | `server/seed.json`, `server/seed.py` | Demo mode only; the server refuses demo mode with real-mode settings |
| Committed forecast results | `server/forecasts.json` (30 KB), `ml/results.json` | Out of date (data ends April 2026) |
| MSP table and scheme notes | `js/data.js` (`MSP`), `server/knowledge/*.txt` | Hand-entered; need yearly updates |
| Crop health reference problems | `server/knowledge/crop_health.json` | 25 entries, unreviewed |
| Only five crops exist (tomato, onion, wheat, cotton, soybean) | `js/data.js` (`COMMODITIES`), forecasts | There is **no crops table**; adding a crop means editing code |
| Net-return rates for transport, storage, commission | `js/data.js`, `js/logic.js` | Fixed constants, not market data |
| Assistant canned replies (English only) | `js/pages/assistant.js`, `js/assistant-replies.js` | Demo and no-key mode |
| Pexels photos and stock images | `assets/` | Original IDs of some not recorded; licences to be verified before commercial use |

### Mock or fake services

All are for tests, not shipped behaviour: `server/tests/razorpay_standin.py`, `server/tests/s3.py`, the file/log SMS sender
(`KM_SMS_PROVIDER=file`, refused unless `KM_DEV_SMS=1`), the data.gov.in stand-in in `test_ingest.py`, the Claude mock in `test_ai.py`.
**This is the main weakness: every one of these integrations is unproven against the real service.**

### TODO markers (only three in the repository)

- `README.md:9` record `docs/demo.gif` (script in `docs/DEMO_GIF.md`)
- `README.md:247` write the "My contribution" section (needs you)
- `docs/DEPLOY.md:178` put the live URL at the top of the README

### Dead or stale code and files

No unused JavaScript or Python module found (checked by looking for any importer). Stale things found:

- `scripts/sqlite_to_postgres.py` and `scripts/legacy_sqlite_schema.py`: migration tools for a SQLite database that no longer exists. Keep only if anyone has an old file.
- `data/kisanmitra.db` (+ `-shm`, `-wal`) on this machine: a leftover SQLite file; git-ignored, so not in a clone.
- `.gitignore` still describes `data/` as the "SQLite database".
- Docs that no longer matched the code, fixed 21 December 2026: `docs/SECURITY.md` pointed to `server/auth.py` (it is `server/security.py`); `docs/DATABASE.md` said 41 tables (there are 50). Still open: the README test counts are 314 front end and 28 end-to-end (now 328 and 43); they are written by `scripts/readme_results.py`, which runs the whole server suite (about 10 minutes), so refresh them with that script, not by hand.
- `README.md` roadmap items overlap with `docs/LAUNCH.md`; two lists of the same open work.

---

## 4. Bugs, security issues, and what breaks on a fresh clone

### Known small bugs

1. ~~Option label `Sharma Trading Co. (Local Trader)` stayed half English.~~ Fixed 21 December 2026 (words in brackets are translated; the page-crawl test now looks for it).
2. ~~`aria-label="Primary"` on the bottom navigation was English.~~ Fixed 21 December 2026 (set from the chosen language).
3. The wind unit is `km/h` in every language (acceptable, but untranslated).
4. In Hindi and Marathi, `Browse Lots` was left in English inside four sentences until 19 December; fixed. Any new sentence added later can reintroduce the same fault; the coverage test checks placeholders, not wording.
5. The service-worker cache name (`kisan-mitra-v25`) is bumped by hand; forgetting it can leave users on old scripts after a deploy.

### Security (full list in [docs/SECURITY.md](docs/SECURITY.md))

- **No outside security review or penetration test.** Own scans only: no known vulnerable packages, 0 high-severity findings, 49 medium SQL-string warnings reviewed one by one.
- Admin has **no second factor**.
- KYC numbers and chat content are stored **unencrypted**; no malware scan on uploads.
- Inline `style` attributes are still allowed by the content-security policy.
- The GitHub Pages demo cannot send security headers and holds only sample data, but anyone can edit its in-browser data.
- Fonts load from Google Fonts (tells Google a visitor opened the app).
- The repository is public and `docs/` lists known defects; decide what stays public.
- A suspended person can register again with another number.
- Rate limits exist per number and address, but there is no network-level flood protection.

### Fresh clone

What I verified: CI builds the Docker image and runs `deploy/setup.sh` on Linux with HTTPS; a clean-copy script re-runs every suite on a new checkout; a real-mode rehearsal passed on this machine (32 of 32 checks).
What can still trip someone:

- **PostgreSQL and Redis are required** for the server and its tests. Without them nothing starts (there is no in-memory mode).
- `.env` must be filled in before `docker compose up`; the server refuses to start with short secrets (by design).
- Server tests take about 10 minutes locally and need a database they may create schemas in.
- `server/tests/test_deploy_setup.py` needs `bash` (Linux, macOS, or Git Bash set through `KM_BASH` on Windows).
- Browser tests use installed Microsoft Edge locally and Chromium in CI; on a machine with neither they fail until `npx playwright install chromium`.
- The documented forecast refresh needs a data.gov.in key; the committed data is old.
- Demo mode on a server with real-mode settings is refused; this is deliberate but surprising.

---

## 5. Roadmap

Ordered by what stands between this project and "a stranger can use it". Each item says whether it needs you.

### Priority 1: prove it against the real world (needs your accounts)

1. **Deploy once** on your Linux server with `deploy/setup.sh`, or on Render (needs you: a server, a domain).
2. **Send one real SMS code** through MSG91 (needs you: account, DLT template). Until then, phone login has never worked for a real phone.
3. **Run price ingestion once** with a data.gov.in key, compare a few prices with the mandi board, then refresh and retrain the forecast so it stops being marked out of date (needs you: key).
4. **Call Claude once** with a key and read the assistant, grading and crop-health answers; measure them on a small labelled set (needs you: key and some real photos).
5. One real person signs up and trades with another on the live host.

### Priority 2: things you asked for that do not exist (I can build these once you approve)

6. **Email as a login fallback**: a table column, a code-by-email flow, a sender (SMTP or a provider). Needs a decision on the provider and on whether email may reset a password.
7. **Admin dashboard charts**: users over time, bids and orders, **popular crops** (count lots, bids and price-alert targets by crop), **assistant questions** (a count only; storing question text has privacy consequences, so decide first). Real charts exist already for earnings (`js/charts.js`); this reuses them.
8. **A crops table and an advisories table** if you want crops and advice editable without a code change. Today there are five crops fixed in code. This is the only schema change I would propose; **I do not recommend redesigning the other 50 tables**, which are tested under load and concurrency.

### Priority 3: quality and polish

9. Fix the small bugs in section 4; add a test that no non-English screen contains a sample string.
10. Audit every screen for loading, empty and error states; add a test per screen.
11. Measure the app on a throttled slow-3G profile (Lighthouse), then fix what it finds; script size and the cost of six translation files are the first suspects.
12. Native-speaker review of the translations, starting with the sell-or-hold sentences and the buyer options.
13. Admin second factor; encrypt KYC numbers; self-host fonts; remove inline styles.
14. Bring README, `docs/SECURITY.md`, `docs/DATABASE.md` and `.gitignore` back in line with the code (section 3).

### Priority 4: portfolio presentation

15. Record `docs/demo.gif`; write the "My contribution" section yourself (the only part of the README nobody else can write).
16. New screenshots for the README after items 7 and 11.
17. A short "decisions and trade-offs" page (why own SQL layer, why vanilla JS, why the forecast does not beat the baseline and the app says so). The honest results table is the project's strongest recruiter signal; keep it.

### What I did not do and why

I did not touch the code, the database or any setting. Several things in your list are already done and I will not redo them: PostgreSQL schema,
migrations, seed data, a data-access layer, `.env` and `.env.example`, OTP login, roles, protected routes, live weather and prices
with fallbacks, a Claude assistant, a multilingual interface. Redoing them would risk the 1,000-plus tests that pin their behaviour.

---

## 6. Questions that need your answer before I build anything

1. Build items 6, 7 and 8 (email login, admin charts, crops and advisories tables)? Or go straight to the real-service proof in Priority 1, which needs your keys?
2. Email provider: SMTP with an address you control, or a service such as Resend or SES? May an emailed code reset a password?
3. For "popular crops" and "queries": count only (recommended), or store question text?
4. Keep six languages, or trim to English, Hindi and Telugu? (Trimming removes work already done and tested; I recommend keeping six.)
5. Is a Neon or Supabase database a real requirement? If yes I will test the code against one first; if not, keep PostgreSQL in Docker.
