# Project status: Kisan Mitra

Updated 24 December 2026, on branch `finish-kisan-mitra`. "Stand-in" means a local fake of an outside service used by the tests.

**In one paragraph.** The marketplace works end to end on one machine: accounts, lots, bids, orders, chat, contracts, admin, live updates and six languages, on PostgreSQL and
Redis, with about 1,200 automated tests. **It has never been deployed, and no outside service (data.gov.in, Claude, MSG91, Razorpay, email, S3) has ever been called for real**, because
no keys have been added. The forecast data ends in April 2026, so the app marks it out of date. What only the owner can do is in [OWNER_TODO.md](OWNER_TODO.md).

## 1. What it is built from

| Layer | What is used | Where |
|---|---|---|
| Front end | Vanilla JavaScript PWA with no build step for scripts, Tailwind CSS built ahead of time, service worker | `index.html`, `js/`, `sw.js`, `css/` |
| Server | Python: FastAPI on uvicorn, own SQL layer, Server-Sent Events, worker and scheduler | `server/`, `devserver.py` |
| Database | PostgreSQL 16, 52 tables, Alembic migrations 0001 to 0008 | `server/schema.py`, `server/migrations/` |
| Queues, limits, live events | Redis 7 | [docs/REDIS.md](docs/REDIS.md) |
| Sign-in | Phone code or password, email code as a fallback, authenticator app for admins; signed, revocable sessions in an HttpOnly cookie | `server/security.py`, `server/totp.py`, `server/routes_second_factor.py` |
| Assistant | Claude Messages API with read-only tools; rules when there is no key | `server/ai.py`, `server/tools.py` |
| Forecast | LightGBM and simple methods, tested walk-forward, trained offline | `ml/` |
| Hosting | **None.** Only the static demo is online: https://vinay-alla.github.io/KISAN-MITRA/ | `deploy/`, `render.yaml` |

How to run it: [README.md](README.md#-run-it). Commands: [CLAUDE.md](CLAUDE.md). Why it is built this way: [docs/DECISIONS.md](docs/DECISIONS.md). Test counts: the results table in the README.

## 2. What works

✅ built and tested · ⚠️ built, but depends on a service or data that is not there yet, or quality is not measured

| Area | | Notes |
|---|---|---|
| Sign-up, sign-in, reset by phone code | ⚠️ | Never sent through MSG91. Codes go to a file in development |
| Email code | ⚠️ | Never sent through a real mail server |
| Password sign-in, sessions, roles | ✅ | Every route declares who may call it, and a test checks all of them |
| Admin second step | ✅ | Authenticator app, ten recovery codes, reset by a server command |
| Consent, data download, deletion | ✅ | The notice and terms are drafts: no lawyer has read them |
| Lots, bids, offers, orders, receipts | ✅ | Accepting a bid is one database transaction |
| Live updates, chat, demand board, pools, trips, grievances | ✅ | Chat is not end-to-end encrypted |
| Forward contracts | ⚠️ | No money is held; no lawyer has checked the agreement |
| Buyer verification | ⚠️ | PAN and GSTIN are encrypted. Only the format is checked, then a person decides; nothing is checked with the government |
| Online advance | ⚠️ | Razorpay test mode only, never called. No refunds or payouts |
| Mandi prices and alerts | ⚠️ | Never fetched with a real key. The app shows "no recent data", or labelled samples in the demo |
| Price forecast | ⚠️ | Out of date. Overall error 10.33% against 10.06% for a 7-day average; better than every simple method only for soybean and wheat |
| Assistant, photo grading, crop check, speak a lot | ⚠️ | Never run against Claude; accuracy not measured; crop notes not reviewed by an agronomist |
| Weather and place names | ✅ | Open-Meteo and OpenStreetMap, no key |
| Six languages | ⚠️ | Tests open every screen, press every button and question the assistant in every language, and fail on English. Every server error a person can meet is translated; only errors for programmers calling the API are English (`server/tests/test_error_language.py`). No native speaker has read the translations |
| Loading, empty and error states | ✅ | Checked on every screen by a test |
| Offline shell and updates | ✅ | The cache is named after the files' contents, so a new version is always picked up |
| Speed on slow 3G | ⚠️ | Main content after 10.7 s, was 26.2 s. Better, not fast ([docs/PERFORMANCE.md](docs/PERFORMANCE.md)) |

## 3. Finished in December 2026

| Task | Proof |
|---|---|
| `CLAUDE.md` with commands and architecture | `tests/docs.test.js` checks that the files it names exist |
| Cache version made from file contents | `tests/service-worker.test.js`, `e2e/offline.spec.js` |
| Every screen, window and message in every language, no English sample text; km/h translated | `e2e/sample-text.spec.js`, `e2e/languages.spec.js`, `tests/i18n-coverage.test.js` |
| One whole deal, on a computer, a 375-pixel phone and in Hindi | `e2e/full-deal.spec.js` |
| No error in the browser console on any screen, for any role, in all three modes | `e2e/quiet.spec.js` |
| Loading, empty and error states | `e2e/states.spec.js` |
| Two-step sign-in for admins | `server/tests/test_second_factor.py`, `e2e/admin-second-step.spec.js` |
| PAN and GSTIN encrypted, old rows migrated | `server/tests/test_vault.py` |
| Fonts from the app itself; no inline styles | `tests/strict-page.test.js`, `e2e/csp.spec.js` |
| `scripts/verify_live.py` | `server/tests/test_verify_live.py` |
| Documents match the code | `tests/docs.test.js` |
| Smaller first visit | `tests/loading.test.js`, `docs/PERFORMANCE.md` |

## 4. Known limits

- **Sample data** in `js/data.js` and `server/seed.json` is for the demo and is labelled; real mode empties it.
- **Fixed in code, edited by hand:** the five crops, MSP figures, transport and commission rates, soil and crop suggestions by state, scheme notes.
- **Security:** no outside review. No malware scan of uploads. Scanned documents and chats are not encrypted by the app. A suspended person can sign up with another number.
  The GitHub Pages demo cannot send security headers. Full list: [docs/SECURITY.md](docs/SECURITY.md).
- **Inline styles** stay allowed only on a server with online payment switched on, because Razorpay's own script needs them.
- **A known hole in Pillow 13.0.0** (CVE-2026-137940), the newest version, has no fix yet. The app never uses the affected part (`ImageMath`) and accepts only JPEG, PNG and
  WebP, so `scripts/security_scan.sh` accepts this one finding for now, and fails if `ImageMath` is ever used ([OWNER_TODO.md](OWNER_TODO.md)).
- **Measured on one development machine only**, both load and page speed.
- `data/kisanmitra.db` on the developer's machine is a file from before PostgreSQL. It is ignored by git and used by nothing; `scripts/legacy/` can still import it.

## 5. Future scope

Not started, on purpose:

- **A crops table.** The five crops also run through the forecasts, the price ingestion and the translations, so a table alone would not make a sixth crop work.
- **Paid hosting.** Needs the owner's server, domain and budget.
- Refunds, payouts and live payments: a legal question first.
- Passkeys for admins, a malware scan for uploads, an appeal route for suspended people.
- Arrivals and weather as inputs to the forecast, once fresh prices are coming in.
- WhatsApp messages; a phone-tested speed measurement.
