<div align="center">

<img src="docs/banner.jpg" alt="Kisan Mitra — market intelligence for farmers, buyers and FPOs" width="100%" />

**A full-stack marketplace in six languages that helps farmers decide _when_, _where_ and _to whom_ to sell — live bidding, price forecasting on real mandi data, and a tool-using AI assistant.**

Live demo (static pages with sample data, no server): **https://vinay-alla.github.io/KISAN-MITRA/** · [Run it locally](#-run-it) · [Results](#-results) · [Architecture](#%EF%B8%8F-architecture) · [Decisions](docs/DECISIONS.md) · [API](docs/API.md)

<img src="docs/demo.gif" alt="Two phones side by side: a farmer lists cotton, a buyer bids, the bid appears on the farmer's phone, the farmer accepts, and the app switches to Hindi" width="720" />

![Python](https://img.shields.io/badge/server-Python%20%2B%20PostgreSQL-3776AB?style=flat-square&logo=python&logoColor=white)
![JavaScript](https://img.shields.io/badge/app-vanilla%20JS%20%2B%20PWA-F7DF1E?style=flat-square&logo=javascript&logoColor=black)
![ML](https://img.shields.io/badge/ML-LightGBM%20walk--forward-0F766E?style=flat-square)
![AI](https://img.shields.io/badge/AI-Claude%20tool%20use-7C3AED?style=flat-square)
![Languages](https://img.shields.io/badge/UI-6%20languages-16A34A?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-2563EB?style=flat-square)

</div>

---

Built for Smart India Hackathon 2026, **Problem Statement 26132** (*strengthening market linkages and price discovery for farmers*), by **The 6 Innovators**.

## 🔍 What's real and what's simulated

| Area | Status |
|---|---|
| Accounts, lots, bids, orders, grievances, pool and truck bookings | **Real** with the backend: PostgreSQL, server-side auth, validation. In the static demo they live in the browser |
| Live updates between users | **Real** (Server-Sent Events) |
| Price forecasts and their error figures | **Real** model and real historical prices ([Results](#-results)). The committed data ends in April 2026, so the app shows that forecast as **out of date** and gives rule-of-thumb advice until the data is refreshed |
| AI assistant and photo grading | **Real Claude calls when `ANTHROPIC_API_KEY` is set**; tested against a mock, not yet verified against the live API. Grading accuracy has **not** been measured. Without a key: a rule-based assistant and a clearly labelled demo estimate |
| Weather and place names | **Real** (Open-Meteo, OpenStreetMap), with fallbacks |
| Crop health check | **Claude looks at the photo when a key is set** (tested against a mock, not the live API; **accuracy not measured**), held to a fixed answer shape with pesticide names and doses filtered out. Without a key: a clearly labelled example that does not look at the photo. The 25 reference problems in `server/knowledge/crop_health.json` were written by the developer and **not reviewed by an agronomist** |
| Create a lot by speaking | Browser speech recognition, then **Claude when a key is set** (tested against a mock, not the live API) or **simple rules on the phone** that know only listed words and mandis. The 20 test sentences in `tests/fixtures/voice-lot-sentences.json` were written by the developer: passing them is **not** a measure of accuracy, and no real farmer's speech has been tried |
| Farmer–buyer chat | **Real** with the backend (PostgreSQL, delivered over SSE). Phone numbers are withheld, and masked in messages, until an order exists; numbers in photos or spelt out are not caught. Not end-to-end encrypted. Not available in the static demo |
| Forward contracts | **Real** with the backend: offer, counter, accept, expiry, order creation, cancellation and default record, live updates. A formula price needs mandi prices coming in. Nothing is enforced beyond the profile record: **no money is held, no penalty collected, and the agreement has not been checked by a lawyer**. Not available in the static demo |
| Earnings, spend and FPO totals | **Real** sums over the orders in the database. "Did I beat the market?" uses only mandi prices the server received for the same day and says how many sales that covers. "Savings from net-return choices" is an **estimate built on the app's sample prices and distances**, and pool premiums are **expected, not earned** |
| Price alerts | **Real** checks and in-app (SSE) notifications. They need incoming prices (a data.gov.in key or the admin price feed), and forecast alerts need a current forecast, which the committed data is not. Web Push is implemented and tested against a stand-in; **not yet tried with a real push service** |
| Mandi price cards and 7-day chart | With a server and `KM_DEMO_MODE=0`: **prices stored by the scheduled data.gov.in ingestion** (newest price per market, median per day), or **"no recent data"**; never a sample figure ([docs/DATA.md](docs/DATA.md)). The GitHub Pages demo and demo-mode servers show **labelled sample data**. The ingestion is tested against a stand-in service only, not yet against the real API (no key yet) |
| Admin panel | **Real** with the backend: server-checked role, KYC decisions, grievance queue with response times, suspension, reported-chat review, contract claim decisions, metrics counted from the database, audit log. **KYC is a format check plus a person's decision; nothing is verified against government records.** Not available in the static demo |
| Buyers shown in the sample list and their KYC badges, transport and storage providers, FPO members | **Sample data** |
| Farmer-reported prices, "Is this price fair?" and ratings | **Real** with the backend, but only as good as the number of users reporting: a comparison needs reports from 3 farmers. Nothing is shown from invented data |
| MSP figures (wheat, soybean, cotton) | **Hand-entered** and checked against the linked PIB press releases on 2 December 2026; they must be updated by hand each season. None shown for onion or tomato (no MSP) |
| Phone codes and password reset | **Built** with the backend. Here the codes go to a development sender; sending real SMS (MSG91) is written but **has never been run against the real service** |
| Email code as a sign-in fallback | **Built**, off unless a mail server (`KM_SMTP_*`) is configured. Tested with a stand-in; **never run against a real mail service** |
| Advance payments | Razorpay **test mode only**, off unless keys are set; tested against a stand-in, never against Razorpay. No refunds and no payouts to farmers |

## ✨ What it does

| Role | Highlights |
|---|---|
| 🧑‍🌾 **Farmer** | Sell-or-hold advice with reasons, net return after transport and commission, live reverse bidding, 24-hour cancel window, order tracking and receipts, FPO pooling with price tiers, shared trucks, storage calculator, photo grading, grievances, **demand board** (see what buyers want and offer a lot), **price alerts** (a target price or a forecast rise, at one market or within a distance, with push notifications), **fair-price check** against prices other farmers reported plus MSP, **buyer ratings** (paid on time), **chat with bidders** (quick replies in your language, photos, report and block), **create a lot by speaking** (English, Hindi, Bengali, Marathi, Telugu or Tamil, checked on screen before saving), **crop health check** from a leaf photo (not a diagnosis), **forward contracts** (sell a coming harvest at a fixed or mandi-linked price), **My Earnings** (by crop and month, against the same-day mandi average, pending payments, CSV), works offline and syncs later |
| 🏢 **Buyer** | Browse real farmers' lots, bid, withdraw, follow orders, business verification profile, **chat with the farmer** about a lot or order, **forward contracts** with a printable agreement, **spend by crop and supplier** with CSV export, **demand board** (say what you want and your ceiling price; farmers growing it are told) |
| 🤝 **FPO operator** | Members and pooled lots, verified buyers, market view, **member totals and expected pool premiums** (only for farmers who chose to share, after verification) |
| 🛡️ **Admin** | Approve or reject buyer KYC and FPO operators with notes, **grievance queue** (assign, escalate, resolve, response times), suspend accounts, **review reported chats**, decide disputed contract defaults, **metrics** and an **audit log** of every admin action |
| 🤖 **Assistant** | Looks up prices, forecasts, net returns, weather, your lots and government schemes (with source links); drafts a lot that you confirm. It cannot create, accept or cancel anything |

<div align="center">
<table>
<tr>
<td align="center" width="25%"><img src="docs/screenshots/home.jpg" width="200" alt="Farmer home" /><br/><sub>Today's recommendation</sub></td>
<td align="center" width="25%"><img src="docs/screenshots/lot-detail.jpg" width="200" alt="Lot with a live bid" /><br/><sub>Advice and live bids</sub></td>
<td align="center" width="25%"><img src="docs/screenshots/market.jpg" width="200" alt="Market page" /><br/><sub>Market and forecast</sub></td>
<td align="center" width="25%"><img src="docs/screenshots/home-hindi.jpg" width="200" alt="Hindi interface" /><br/><sub>In Hindi, one of six languages</sub></td>
</tr>
<tr>
<td align="center"><img src="docs/screenshots/fpo-pools.jpg" width="200" alt="FPO pooling" /><br/><sub>FPO pooling tiers</sub></td>
<td align="center"><img src="docs/screenshots/logistics.jpg" width="200" alt="Storage calculator" /><br/><sub>Store or sell</sub></td>
<td align="center"><img src="docs/screenshots/buyer-browse.jpg" width="200" alt="Buyer browsing lots" /><br/><sub>Buyer marketplace</sub></td>
<td align="center"><img src="docs/screenshots/buyer-verification.jpg" width="200" alt="Buyer verification" /><br/><sub>Buyer verification</sub></td>
</tr>
</table>

More: [login](docs/screenshots/login.jpg) · [quality grading](docs/screenshots/quality.jpg) · [assistant](docs/screenshots/assistant.jpg) · [receipt](docs/screenshots/receipt.jpg) · [crop suggestions](docs/screenshots/crop-suggestions.jpg) · [FPO members](docs/screenshots/fpo-members.jpg) · [buyer profile](docs/screenshots/buyer-profile.jpg)
</div>

## ⚙️ Engineering highlights

- **Race-safe trading.** Accepting a bid creates the order, locks the lot and declines rivals in one write transaction; pool capacity and truck seats are checked inside the same kind of transaction (a test fires eight bookings at two free seats).
- **Optimistic UI, authoritative server.** Actions apply instantly, are sent in order, and the server's answer wins; other users' changes arrive over SSE, published only after the database commit.
- **Small, explicit backend.** FastAPI on PostgreSQL and Redis, with our own auth (PBKDF2, revocable signed sessions, rate limits), the Claude tool loop and BM25 retrieval.
- **Honest ML.** Time-ordered splits with a test that fails if a feature can see the future; the model is chosen per market on validation data only; synthetic data cannot overwrite published results.
- **Bounded agent.** Read-only tools, caps on steps, tool calls and time, forced-schema grading re-validated by the server, no name, phone or village sent to the model.
- **Escape by default** templates, with a test that renders every page with hostile input, and a content-security policy that forbids inline scripts and styles.
- **Two-step sign-in for admins** (authenticator app and recovery codes), and PAN, GSTIN and authenticator keys encrypted in the database.
- **Light first visit.** One language and one page are fetched at a time: 1,115 KB became 246 KB, and on simulated slow 3G the main content shows after 10.7 s instead of 26.2 s ([measurements](docs/PERFORMANCE.md), including what got slower).
- **Found by testing, then fixed:** database lock errors under concurrent load (a connection per request), bid latency tails from SQLite writer starvation (before the move to PostgreSQL), a partial bid shown as the whole lot, server errors from malformed input.

## 📊 Results

<!-- results:start -->

### Price forecasting — 382,932 out-of-sample forecasts

214,797 daily mandi records (2023-01-01 to 2026-04-20), 343 market series, 5 walk-forward folds of 90 days, 1–14 days ahead. MAPE in %, lower is better; **bold** is the best in the row.

| Crop | Last price | 7-day average | Same weekday last week | LightGBM | Used by the app |
|---|---:|---:|---:|---:|---:|
| Cotton | **1.4** | 1.45 | 1.71 | 1.49 | 1.42 |
| Onion | **12.58** | 12.88 | 14.58 | 13.18 | 12.98 |
| Soybean | 3.12 | 3.04 | 3.6 | **2.97** | 3.02 |
| Tomato | 23.92 | **23.7** | 26.85 | 24.74 | 24.53 |
| Wheat | 3.51 | 3.24 | 3.8 | **3.15** | 3.2 |
| All crops | 10.12 | **10.06** | 11.47 | 10.33 | 10.26 |

#### LightGBM against last week's price

The naive baseline is the price on the same weekday a week before the day being forecast. MAPE in %; a negative change means LightGBM had the smaller error.

| Crop | Last week's price | LightGBM | Change | Verdict | Best simple method | LightGBM beats it? |
|---|---:|---:|---:|---|---|---|
| Cotton | 1.71 | 1.49 | -0.22 pp (-12.9%) | LightGBM better | last price (1.4) | no |
| Onion | 14.58 | 13.18 | -1.40 pp (-9.6%) | LightGBM better | last price (12.58) | no |
| Soybean | 3.6 | 2.97 | -0.63 pp (-17.5%) | LightGBM better | 7-day average (3.04) | yes |
| Tomato | 26.85 | 24.74 | -2.11 pp (-7.9%) | LightGBM better | 7-day average (23.7) | no |
| Wheat | 3.8 | 3.15 | -0.65 pp (-17.1%) | LightGBM better | 7-day average (3.24) | yes |
| All crops | 11.47 | 10.33 | -1.14 pp (-9.9%) | LightGBM better | 7-day average (10.06) | no |

**Overall the model does not beat the best simple baseline** (10.33% against 10.06% for the 7-day average). It is the best method for: Soybean, Wheat. The 80% error band held the true price 78.3% of the time. Full tables: [ml/results.md](ml/results.md).

### Load test

50 buyers bidding at once with 10 farmers connected live, on one development machine ([method and caveats](docs/PERFORMANCE.md)):

| | p50 | p95 |
|---|---:|---:|
| Place a bid | 185.0 ms | 224.0 ms |
| Bid sent → farmer notified | 195.0 ms | 303.8 ms |

263.1 requests/second during the burst; 300 of 300 notifications delivered; 0 server errors.

### Tests and languages

| Suite | Tests |
|---|---:|
| Front end (`node --test`) | 364 |
| API (`unittest`) | 709 |
| ML pipeline (`unittest`) | 36 |
| Browser end-to-end (Playwright) | 128 |
| **Total** | **1237** |

Interface languages: 6 (English, हिंदी, বাংলা, मराठी, తెలుగు, தமிழ்).

<sub>Generated by `python scripts/readme_results.py`; do not edit by hand.</sub>

<!-- results:end -->

## 🏗️ Architecture

```mermaid
flowchart LR
  subgraph Browser["Browser — vanilla JS PWA, no build step"]
    UI["pages/*.js<br/>one module per page"] --> ST["store.js<br/>local-first state"]
    ST <--> SY["remote.js + api.js<br/>optimistic sync"]
    SW["service worker<br/>offline shell"] -.-> UI
  end

  subgraph Server["server/ — Python"]
    API["REST API<br/>auth · market · community"]
    SSE["event hub<br/>Server-Sent Events"]
    DB[("PostgreSQL 16<br/>row locks")]
    AG["agent loop<br/>ai.py"]
    TL["read-only tools<br/>prices · net returns · lots · weather"]
    KB["BM25 over<br/>scheme notes"]
    FC["forecasts.json"]
    API --> DB
    API --> SSE
    AG --> TL
    TL --> DB
    TL --> KB
    TL --> FC
    API --> FC
  end

  subgraph ML["ml/ — offline pipeline"]
    D["mandi prices"] --> CL["clean"] --> TR["LightGBM vs baselines<br/>walk-forward"] --> EV["results.json"]
    TR --> FC
  end

  SY -->|"/api/*"| API
  SSE -->|"live events"| SY
  API --> AG
  AG -->|"Messages API + tool use"| CLAUDE["Claude"]
  TL --> OM["Open-Meteo"]
  TL --> GOV["data.gov.in"]
  D -.-> GOV

  subgraph Deploy["Deploy"]
    DK["Docker image"] --> RD["Render or any host<br/>+ Caddy TLS"]
    GH["GitHub Pages<br/>static, no backend"]
  end
```

```
js/            app: router, store, sync, pure logic, pages/ (one module per page)
server/        API, SSE, agent, tools, knowledge notes, forecasts.json, loadtest.py, simulate.py
ml/            fetch · features · backtest · train · evaluate, with its own tests and requirements
tests/  server/tests/  ml/tests/  e2e/
docs/          DECISIONS.md · API.md · DEPLOY.md · RUNBOOK.md · SECURITY.md · PRIVACY.md · CHAOS.md · LAUNCH.md · PERFORMANCE.md
scripts/       verify_live · backup · seed export · screenshots · README results
```

## 🚀 Run it

The server needs Python 3.11+, PostgreSQL 16 and Redis 7. The quickest way to have all three is Docker ([details and settings](docs/DEPLOY.md)):

```bash
git clone https://github.com/vinay-alla/KISAN-MITRA.git
cd KISAN-MITRA
cp .env.example .env        # then edit it: see docs/DEPLOY.md for the values that must be set
docker compose up -d --build
```

Without Docker: start PostgreSQL and Redis yourself, `pip install -r requirements.txt`, set `KM_DATABASE_URL` and `KM_REDIS_URL`, run `alembic upgrade head`, then `python devserver.py`.
The static pages alone (no server, sample data, labelled as a demo) also work from any file server, which is what the GitHub Pages demo is.

Open **http://127.0.0.1:8800** and press a **Try Demo … Account** button. For the live flow, sign a farmer up in one window and a buyer in a private window.

Optional environment variables (see [API.md](docs/API.md#configuration)): `ANTHROPIC_API_KEY` for the assistant and grading, `DATA_GOV_IN_API_KEY` for live prices.

### Tests

```bash
node --test                                            # front end (Node 20+)
python -m unittest discover -s server/tests -t .       # API
python -m unittest discover -s ml/tests -t .           # ML pipeline
npm install && npm run typecheck && npm run test:e2e   # types and browser tests (Microsoft Edge, or Chromium with CI=1)
python -m server.simulate --farmers 100 --buyers 80    # consistency under load
```

CI runs all of these (except the long simulation) and builds the Docker image. `python scripts/verify_live.py` checks the outside services you have keys for.

### Forecasting

`python -m ml.fetch_data`, `python -m ml.train_forecast`, `python -m ml.evaluate` — see [ml/README.md](ml/README.md). The committed results use a pinned third-party copy of data.gov.in's daily price data ([sources and checksums](ml/data_sources.json)); it has not been verified against the official source.

## 🚢 Deploy and operate

- **Docker:** `docker compose up -d --build` (add `--profile tls` for automatic HTTPS with Caddy).
- **Render:** [`render.yaml`](render.yaml) blueprint. Step-by-step: [docs/DEPLOY.md](docs/DEPLOY.md).
- **Backups:** `python scripts/backup.py` takes a consistent snapshot while the server runs.
- **Pilot feedback:** the in-app *Send feedback* form (profile screen) stores messages; read them at `/api/admin/feedback`.
- **Admins:** register in the app, then run `python scripts/make_admin.py <phone>` on the server ([details](docs/DEPLOY.md#making-someone-an-admin)).
- **Public demo safety:** shared demo accounts are locked and reset daily.

## 👤 My contribution

<!-- TODO(owner): list the modules you personally built -->

## ⚠️ Known limitations

What is still open, and who has to do it: [OWNER_TODO.md](OWNER_TODO.md) (keys, accounts, reviews), [docs/LAUNCH.md](docs/LAUNCH.md) (before real users) and [PROJECT_STATUS.md](PROJECT_STATUS.md) (future scope).

- The forecasting model does not beat simple baselines overall, and the committed data is out of date; price data after October 2025 is thin in the source copy.
- The assistant and photo grading have not been evaluated against the live API or labelled photos.
- Never deployed to a real host: only the static demo is online. Razorpay, MSG91, data.gov.in, Claude and S3 storage have been tested against stand-ins only. The server has no TLS of its own (use a proxy, or the Compose `tls` profile).
- Hindi, Bengali, Marathi, Telugu and Tamil cover the fixed interface text (tests open every screen, press every button and ask the assistant every suggested question in each language, and fail on English). Still English: text written by other users (notes, chat), the names of real businesses and people that are not in the demo data, and about 120 rarer error messages from the server (mostly admin pages, set-up problems and messages that name a field). Lot sizes and units, dates, the demo data's places, mandis, businesses and people, soil and weather notes, the bid, offer and pool messages, the sell-or-hold advice, the buyer options and their reasons, the sample market notes and alerts, and the demo sign-in buttons follow the chosen language. The translations were largely written with an AI assistant and **have not been reviewed by a native speaker**.
- Voice input and spoken replies depend on what the browser and device offer for each language, and have not been tested with recorded speech.
- Without a backend, data stays in the browser and can be edited by whoever uses it. The demand board, ratings, farmer-reported prices and the offline outbox need the backend.
- Ratings and the fair-price check start empty: they become useful only once enough real users take part. Reputation is shown as "new" until 3 ratings.
- The crop health check is not a diagnosis: it has not been tested on labelled field photos, its reference notes are unreviewed, and the filter that removes pesticide names and doses is a word list that can miss things.
- Speaking a lot depends on the browser's speech recognition (not available in every browser; typing works everywhere). The browser may send audio to its maker, and with a Claude key the words go to Anthropic.
- Payment is confirmed by the farmer's tap. Apart from the optional test-mode advance, the app does not move money.
- The earnings comparison depends on prices having been collected on the sale day (it cannot be filled in afterwards from this server's data), averages all reporting markets rather than the nearest one, and ignores grade.
- Forward contracts rest on trust: a default only shows on a profile, and a person who opens a new account starts clean (sign-up does not verify identity). Disputed claims wait until an admin decides them, on the evidence the two sides typed. The delivery day of a formula price is the day either side marks the order delivered. Contract actions need a connection (they are not queued offline).
- Chat messages and photos are stored unencrypted in the server's database, and chat notifications reach a closed app only as in-app notices on next open (no push). Admins can read a chat only if someone reported it.
- Admin: KYC numbers are encrypted in the database but checked for format only, and scanned documents are not encrypted by the app; the audit log lives in the same database, so whoever holds the file can change it; a suspended person has no way to appeal inside the app and could register again with another number; metrics describe this one server and count active users only from when this version first ran.

## 👥 Team & context

Built by **The 6 Innovators** for **Smart India Hackathon 2026** — Problem Statement **26132**.

## 🙏 Credits

- Code: MIT License — see [LICENSE](LICENSE).
- Mandi price data: Government of India open data (Agmarknet via data.gov.in), Government Open Data License – India.
- Logo: designed by the project team.
- Navigation icons: [Icons8](https://icons8.com) (Fluency style).
- Photographs from [Pexels](https://www.pexels.com) (free to use): photos
  [16144796](https://www.pexels.com/photo/16144796/),
  [1093837](https://www.pexels.com/photo/1093837/),
  [4022083](https://www.pexels.com/photo/4022083/),
  [10159434](https://www.pexels.com/photo/10159434/),
  [2573532](https://www.pexels.com/photo/2573532/),
  [35069664](https://www.pexels.com/photo/35069664/),
  [7843985](https://www.pexels.com/photo/7843985/),
  [30573590](https://www.pexels.com/photo/30573590/),
  [19746166](https://www.pexels.com/photo/19746166/),
  [4307869](https://www.pexels.com/photo/4307869/),
  [2965707](https://www.pexels.com/photo/2965707/),
  [17358983](https://www.pexels.com/photo/17358983/).
  The remaining images (crop thumbnails, farmer/buyer avatars, orders background) came from free stock sources whose original IDs were not recorded — verify their licences before any commercial use.
