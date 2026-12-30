# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Kisan Mitra is a farm-produce marketplace (farmer, buyer, FPO operator, admin): a vanilla-JS PWA, a Python server on PostgreSQL 16 and Redis 7, and an offline forecasting pipeline in `ml/`.

## Commands

The server and its tests need PostgreSQL 16 and Redis 7 running (`docker compose up -d`, or any instance named by `KM_DATABASE_URL` and `KM_REDIS_URL`; tests use `KM_TEST_DATABASE_URL` / `KM_TEST_REDIS_URL` when set and create their own schemas). There is no in-memory mode. Use the project's virtualenv Python (`.venv/Scripts/python` on Windows, `.venv/bin/python` elsewhere).

```bash
pip install -r requirements.txt && npm install
alembic upgrade head                 # apply migrations to KM_DATABASE_URL
python devserver.py                  # app + API on http://127.0.0.1:8800

node --test                                              # front end
node --test tests/logic.test.js                          # one file; add --test-name-pattern="..." for one test
npm run typecheck                                        # tsc over the `// @ts-check` JavaScript
python -m unittest discover -s server/tests -t .         # server, 10 minutes or more
python -m unittest server.tests.test_otp                 # one file; append .Class.test_name for one test
python -m unittest discover -s ml/tests -t .             # forecasting (needs ml/requirements.txt)
npm run test:e2e                                         # Playwright; starts its own servers on ports 8810-8816
npx playwright test e2e/csp.spec.js -g "part of a title" # one browser test
python tests/contract/run_local.py                       # HTTP contract; --record rewrites tests/contract/snapshots.json

npm run build:css                    # after adding a Tailwind class; css/tailwind.css is committed
npm run build:sw                     # last, after changing anything in index.html, css/, js/ or assets/: names the offline cache after the files and lists the preloads
python scripts/verify_live.py        # calls each outside service that has a key; sends no message
bash scripts/security_scan.sh        # pip-audit, npm audit, bandit, secret patterns
python scripts/readme_results.py     # reruns suites and rewrites the README results block (never edit it by hand)
```

Each server test file makes its own database schema and Redis prefix, so files can run in parallel processes.

## Architecture

**Front end (`js/`, no build step for scripts).** `app.js` is the hash router and shell; `pages.js` maps a path to a `render*` function in `js/pages/`, fetched when first opened; `i18n.js` likewise fetches only the chosen language. A page returns `{ html, mount }`: the markup, and a function that attaches its events. All state lives in `store.js` (localStorage), so the app works with no server at all: that is the GitHub Pages demo. `api.js` detects a server at start. When there is one, `remote.js` sends each store action in order and then pulls the authoritative state back, and listens to Server-Sent Events. The server's answer always wins. `logic.js` holds the pure decision rules.

There are three modes, and a page has to be right in all of them: static demo (no server, samples from `data.js`), demo server (`KM_DEMO_MODE=1`, seeded accounts), and real mode, where `production.js` empties the samples in place so pages show "no recent data" instead of an invented figure.

**Server (`server/`).** Route functions are plain `fn(ctx)` registered with `@route(method, pattern, auth, roles)` from `core.py` in the `routes_*.py` modules. `web.py` builds the FastAPI app from that table, with middleware for headers, body limits and errors, and runs each handler on a worker thread. `db.py` is a thin layer over SQLAlchemy's pool: handlers write SQL with `?` placeholders, timestamps are read as epoch milliseconds and dates as `YYYY-MM-DD`. Tables are declared in `schema.py` and changed only through Alembic (`server/migrations/`).

Handlers never publish events directly: they call `queue_event`, and events go out through Redis Streams (`bus.py`) only after the transaction commits. Messages that must not be lost go through the database outbox (`outbox.py`). `worker.py` and `scheduler.py` run `jobs.py`; every job must be safe to run twice. Redis is a courier and counter, never the source of truth.

Outside services (Claude in `ai.py`, MSG91 in `sms.py`, `mail.py`, Razorpay in `payments.py`, S3 in `files.py`, data.gov.in in `ingest.py`) are each switched off without their settings; `/api/health` lists what is on and the client hides the rest. `settings_check.py` refuses to start on unsafe combinations.

**Forecasting (`ml/`).** Trains offline and writes results the server only reads (`ml/results.json`, `server/forecasts.json`). A forecast whose data is old is marked out of date and the app falls back to rules; do not remove that label without fresh data.

## Rules the tests enforce

- **Languages.** Every fixed sentence needs all six: the English text is the key, and `js/lang/{hi,mr,bn,te,ta}.js` hold the translations with matching placeholders (the notice and terms are in `js/lang/legal/`). Use `t()` / `tf()` in pages, and `messages.add({...})` with `msg(language, key)` for text the server writes. A server error is looked up by its English sentence; its translations are in `js/lang/errors/`, and one with a value inside needs its form in `js/server-errors.js`.
- **Escaping.** Templates are strings: pass any value through `esc()`. A test renders every page with hostile input.
- **A new route** needs an entry in `tests/contract/routes.py` and a contract check. A new `/api/health` flag, or a new "switched off" 503 code, is listed in `test_api.py` / `test_fuzz.py`.
- **A new column or table** is listed in `server/tests/test_schema.py`, and in `server/privacy.py` (export and erase) if it holds personal data.
- **A new JavaScript file** is listed in `APP_SHELL` in `sw.js` (a language file in `ONE_LANGUAGE`). The version line there and the preload block in `index.html` are generated (`npm run build:sw`), never typed.
- Sample data shown to a user must be labelled as sample data; unmeasured quality is stated as not measured.

## Where to look

`docs/API.md` (routes and settings), `docs/DECISIONS.md` (why it is built this way), `docs/DATABASE.md`, `docs/REDIS.md`, `docs/DEPLOY.md`, `docs/SECURITY.md`, `docs/LAUNCH.md` (what is left before real users), `OWNER_TODO.md` (keys and accounts to add), `PROJECT_STATUS.md` (what works, what is unproven).
