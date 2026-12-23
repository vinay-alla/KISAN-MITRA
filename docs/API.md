# Kisan Mitra API

A JSON REST API served by `devserver.py` (FastAPI on uvicorn, backed by PostgreSQL 16 through SQLAlchemy). The
same process also serves the static app. Base path: `/api`. The interactive OpenAPI pages (`/docs`, `/openapi.json`)
are switched off: this document and `tests/contract/` are the reference.

Besides `/api/health` (what the app shows), two plain endpoints exist for hosting platforms: `GET /healthz`
(the process is alive) and `GET /readyz` (the database answers; `503` if not).

```
KM_DATABASE_URL=postgresql+psycopg://user:password@localhost:5432/kisan_mitra alembic upgrade head   # once
python devserver.py                      # http://127.0.0.1:8800
python -m unittest discover -s server/tests -t .     # API tests
```

## Conventions

- **Auth:** two ways, both tied to a server-side session row (so logout / password change revokes them at once) and both
  HMAC-signed, expiring after 7 days.
  - `Authorization: Bearer <token>`: what scripts and a page on another origin use. The token comes from `/auth/login` or `/auth/register`.
  - A cookie, for the app on the server's own origin: send `"session": "cookie"` with the sign-in and the answer has **no `token`**; the session is
    in `km_session` (`HttpOnly`, `SameSite=Lax`, `Secure` over HTTPS, path `/api`) and the page also gets `km_csrf`, which it must echo in the
    `X-CSRF-Token` header on every request that is not a `GET`. A cookie request is also refused (`403 csrf`) when its `Origin` or `Referer` is
    another site. A request with an `Authorization` header needs no CSRF token. Logout clears both cookies.
- **Errors:** every non-2xx response is `{"error": {"code": "...", "message": "...", "details"?: {...}}}`. Any route can answer `503` with `Retry-After` when a dependency is down or slow: `database_unavailable` (cannot reach PostgreSQL), `timeout` (no answer within `KM_REQUEST_TIMEOUT`), `busy` (deadlock or serialization failure; retry).
  `message` is safe to show to a user; branch on `code`.
- **IDs:** clients may mint `LOT-1234`, `OFR-1234`, `ORD-1234`, `GR-ABC123` ids so an optimistic UI and the
  server agree; a clash returns `409 id_taken`. The server validates the shape.
- **Money / quantity:** rupees and quintals as JSON numbers. `amount` is **always computed server-side**
  (price × quantity); a client-sent amount is ignored.
- **Limits:** 2 MB request bodies (`413`) sent with a plain `Content-Length` (`400 invalid_content_length`; no
  chunked bodies, `411 length_required`), JSON content type required (`415`), 5 failed logins per
  phone+IP per 5 min (`429` + `Retry-After`), 10 sign-ups/hour/IP (`KM_REGISTER_LIMIT`).
- **Roles:** `farmer`, `buyer`, `fpo_operator`. A route restricted to other roles returns `403 forbidden`.
  **Admin** is an extra permission on one of these accounts, not a sign-up choice (see [Admin](#admin)).
- **Suspended accounts** get `403 account_suspended` (with `details.reason`) at sign-in and on every request.

## Endpoints

### Public
| | | |
|---|---|---|
| GET | `/health` | `{status, features: {ai, livePrices, forecast, realtime, demoAccounts}, forecastDataThrough, …}` — the front end uses it to detect a backend |
| GET | `/catalog` | commodities, transport providers, storage facilities, buyers, order stages. With `KM_DEMO_MODE=0` the lists are empty and commodities carry no prices or trends: only names, units and order stages remain |
| GET | `/mandi?commodity=&state=` | proxy for live mandi prices (503 unless `DATA_GOV_IN_API_KEY` is set), cached 5 min |
| GET | `/mandi/trend?commodity=&state=` | last 7 days for the market chart: the median modal price reported each day across that state's mandis (days with no reports are left out). 503 without a key, 502 if the service is down; cached 6 h. Field names follow the historical resource that `ml/fetch_data.py` reads; tested against a stand-in, not yet against the live service |
| GET | `/prices?crop=` | the newest stored price in each market for one crop (from the scheduled data.gov.in ingestion, see [DATA.md](DATA.md)): `{crop, available, unit, source, maxAgeDays, newestPriceDate, asOf, mandis: [{name, price, date}], days: [{date, price, markets}]}`. With no price newer than `KM_PRICE_MAX_AGE_DAYS`: `available: false`, `reason: "no_recent_data"`, empty `mandis`. Nothing is invented or carried forward |
| GET | `/forecast?crop=&mandi=` | precomputed 1–14 day price forecasts with an 80% band (see below) |

### Accounts
| | | |
|---|---|---|
| POST | `/auth/register` | `{role, fullName, phone, password, location?, company?, fpo?, language?, weather?, proof?, session?, acceptPolicy?}` → `201 {token?, user}`. `acceptPolicy` is the version from `GET /health` → `policy.version`; with `KM_REQUIRE_CONSENT` on, `400 policy_not_accepted` without it. With `KM_REQUIRE_OTP` on (the default with demo mode off) `proof` is required: `400 phone_not_verified` without a valid one, `503 otp_unavailable` if the server cannot send codes. A valid proof marks the number verified |
| POST | `/auth/login` | `{phone, password, role?, session?}` → `{token?, user}`. `401 invalid_credentials` (identical for unknown number and wrong password), `403 role_mismatch` only after the password is correct |
| POST | `/auth/otp/request` | `{phone, purpose: "signup" \| "login" \| "reset", channel?: "sms" \| "email"}` → `{sent, expiresIn, resendIn}`. `email` is for `login` only, goes to the account's proved address, and answers the same whether there is one or not; send the same `channel` to `/auth/otp/verify`. Sends a 6-digit code. For `login` and `reset` the answer is the same whether or not the number has an account (and nothing is sent if it has none); `signup` for a number with an account is `409 phone_taken`. `429 otp_wait` (one code per `KM_OTP_RESEND` seconds per number), `429 rate_limited` (`KM_OTP_PER_PHONE_HOUR` per number, `KM_OTP_PER_IP_HOUR` per address), `502 sms_failed`, `503 otp_unavailable` |
| POST | `/auth/otp/verify` | `{phone, purpose, code, role?, session?}`. A code is valid for `KM_OTP_TTL` seconds (300), works once, and dies after 5 wrong guesses; every failure is the same `400 invalid_code`. `signup` / `reset` → `{proof, expiresIn: 600}` (a signed token that is good for that number and purpose only); `login` → a session, like `/auth/login` |
| POST | `/auth/password/reset` | `{phone, proof, password}`: a new password (and the account's email address removed) for whoever proved they hold the number (`purpose: "reset"`). Signs the account out everywhere |
| POST | `/me/email/request` | `{email, password}`: sends a code to the address. Needs the account password. `503 email_unavailable` without a mail server |
| POST | `/me/email/verify` | `{email, code}` → `{email}`: the address is stored only now. A code proves only the address it was sent to |
| DELETE | `/me/email` | `{password}` → `{email: null}` |
| POST | `/auth/logout`, `/auth/logout-all` | revoke this / every session |
| GET | `/auth/me` | current user; `isAdmin` says whether the admin role is held |
| PATCH | `/me` | `fullName, location, company (buyer), fpo, language, weather, designation` |
| POST | `/me/onboarding` | `{location, company (buyer, required), fpo (FPO operator, required), language?}`: the first-run screen. Saves them and sets `user.onboarded`. The shared demo accounts count as set up and cannot use it |
| POST | `/me/phone/request`, `/me/phone/verify` | send a code to the number on this account, then `{code}`: marks it verified (`user.phoneVerified`). `409 already_verified` |
| POST | `/me/password` | `{currentPassword, newPassword}`; revokes the other sessions |
| DELETE | `/me` | `{password}` — deletes what is only about the person and anonymises the account (name "Deleted user", number `deleted:<id>`, no password); orders, bids, contracts, ratings and payment records the other side relies on stay. `409 open_contracts` / `409 open_orders` while one is unfinished. What goes and what stays, with reasons: [PRIVACY.md](PRIVACY.md) |
| GET | `/me/export` | everything the server holds about the person, as JSON (no password hash, session ids or picture bytes). At most `KM_EXPORT_PER_HOUR` (5) a hour → `429 rate_limited` |
| POST | `/me/policy` | `{version}`: accepts the privacy notice and terms in force → `{ok, policyVersion}`; `400 policy_changed` for any other version. With `KM_REQUIRE_CONSENT` on, a person who has not accepted the current version can read but every other write is `403 policy_not_accepted`, except this call, sign-out, `DELETE /me` and `POST /stream/ticket` (demo accounts are never asked) |
| GET | `/sync` | snapshot of everything the client mirrors for the signed-in user (lots, offers, orders, grievances, pool/trip totals, bookings, marketplace, `unreadNotifications`, `unreadChats`) |

### Marketplace (farmer ↔ buyer)
| | | |
|---|---|---|
| GET/POST | `/lots` | farmer's lots / create `{crop, quantity, grade, harvestDate?, location?, askingPrice?, photo?, id?}` |
| GET/PATCH/DELETE | `/lots/{id}` | PATCH `quantity, grade, …` (locked while an offer is accepted); DELETE refused while accepted |
| GET | `/market/lots?crop=&q=&limit=&offset=` | other farmers' open lots (buyers browse these) |
| POST | `/offers` | buyer bids `{lotId, farmerLotId?, price, quantity, id?}`. Rejects own lot, closed lot, qty > lot, duplicate pending bid |
| GET | `/offers` | buyer: bids placed · farmer: bids received |
| POST | `/offers/{id}/withdraw` · `/offers/{id}/decline` | buyer / farmer, pending offers only |
| POST | `/lots/{id}/accept` | farmer: `{optionId, offerId?, buyer?, rate?, orderId?}`. Atomically creates the order, locks the lot, accepts the bid and declines rivals. With `offerId` the buyer, rate and quantity come from the stored bid |
| POST | `/lots/{id}/cancel-accept` | 24-hour cooling-off, only before pickup (`window_closed`, `pickup_started`) |
| GET | `/orders`, `/orders/{id}` | either party; detail includes the stage timeline. Every order carries `advance`: `null` (none asked: payments off, a demo party, an order made before payments were switched on, or no amount) or `{amount, status: "due" \| "paid", paidAt}` |
| POST | `/orders/{id}/payments` | buyer of the order: starts the advance payment, or resumes one made in the last 30 minutes → `201`/`200 {payment, checkout: {keyId, orderId, amount (paise), currency}}`, which is what Razorpay Checkout needs. The amount is the server's (`KM_ADVANCE_PERCENT` of the order, at least ₹1) and nothing sent by the page changes it. `503 payments_unavailable` without keys, `409 no_advance`, `409 already_paid`, `502 payment_provider_error` (nothing is stored then), `403` for a demo account |
| POST | `/orders/{id}/payments/verify` | buyer: `{razorpayOrderId, razorpayPaymentId, razorpaySignature}` as Checkout hands them to the page. Only a signature that checks out against the key secret counts → `{status: "paid" \| "already_paid", order}`; otherwise `400 invalid_signature` and nothing changes |
| GET | `/orders/{id}/payments` | either party: `{payments: [{id, orderId, amount, currency, status: created\|paid\|failed\|expired, createdAt, paidAt}]}` |
| POST | `/payments/razorpay/webhook` | **Razorpay → us, no sign-in.** The body is believed only if `X-Razorpay-Signature` is the HMAC-SHA256 of the exact bytes with `KM_RAZORPAY_WEBHOOK_SECRET` (`400 invalid_signature` otherwise; `503` when not set up). Each `X-Razorpay-Event-Id` is acted on once (a repeat answers `{ok: true, duplicate: true}`); `payment.captured` / `order.paid` record the advance when the amount matches, `payment.failed` notes why. An event for an order that is not ours is acknowledged and kept in `payment_events` |
| GET | `/files/{id}?e=&s=` | **a stored picture** (lot photo, chat photo, crop-check thumbnail), no sign-in: the address itself carries a signature and an expiry (about an hour, stable within a slot so browsers can cache it) and comes with the response that mentions the picture. Anything else is `404`. KYC documents are never served here |
| POST | `/orders/{id}/stage` | `{stage}` — must be exactly the next stage; **pickup (stage 1) waits for the advance** when the order has one: `409 advance_unpaid`; the other party is notified; the final stage closes the lot. **Only the farmer can confirm the last stage (payment received)**: a buyer gets `403 payment_confirmation` |
| POST | `/orders/{id}/rating` | `{stars 1–5, paidOnTime?}` — one rating per person per **delivered** order, from the other party only (`409 already_rated`, `409 not_delivered`) |
| GET | `/users/{id}/reputation` | `{ratings, average, paidOnTimePct, provisional}`; `provisional` while fewer than 3 ratings. Also attached to lots (`farmerReputation`) and bids (`buyerReputation`) |
| GET/POST | `/demands` | **demand board.** Buyer posts `{crop, quantity, price (the most they will pay), grade?, neededBy?, note?}` (max 10 open, 30 days); farmers and FPO operators list open demands, farmers also get `myLots` that match. Posting notifies farmers growing the crop |
| POST | `/demands/{id}/respond` | farmer `{lotId}` — tells the buyer about a matching lot (`409 wrong_crop`, `already_responded`). Not a sale: the buyer still places an ordinary bid |
| POST | `/demands/{id}/close` | buyer closes their own demand |

### Community
| | | |
|---|---|---|
| GET/POST | `/grievances` | `{type, description (10–1000 chars), ref?, id?}` |
| POST | `/grievances/{id}/advance` | **demo mode only** — stands in for a support agent |
| GET / PUT | `/kyc` | buyer: `{pan, gstin, fssai?}` · FPO operator: `{registration}` → `{application}` with `status` `pending`, `approved` or `rejected` and the admin's `note`. Format checks only (the GSTIN must contain the PAN). Not for demo accounts. With demo mode off at least one document must be attached first (`409 documents_required`) |
| GET / POST | `/kyc/documents` | the caller's own documents (`{documents: [{id, kind, filename, contentType, size, uploadedAt}], maxBytes, maxDocuments}`) / attach one: `{kind: pan\|gstin\|fssai\|registration\|other, filename?, data}` with `data` the file in base64 → `201 {document}`. The type comes from the file's first bytes (JPEG, PNG or PDF, else `415 unsupported_document`); `413 document_too_large`, `409 too_many_documents`, `409 duplicate_document`, `409 kyc_locked` once approved |
| GET / DELETE | `/kyc/documents/{id}` | read back (`{document, data}`) / remove one of your own; anyone else's is `404` |
| GET | `/pools` | rounds with live totals, tier status and the caller's share |
| PUT/DELETE | `/pools/{id}/contribution` | farmer commits `{qty}`; limited to the quintals they have unsold of that crop and to the pool's remaining room |
| GET | `/trips` | shared trips with seats left |
| POST/DELETE | `/trips/{id}/book` | `{qty}`; seat checks run inside a write transaction (a concurrency test fires 8 racing bookings at 2 free seats) |
| GET/POST/DELETE | `/bookings` | transport / storage reservations |
| GET | `/notifications?unread=1` · POST `/notifications/read` | `{ids?}` marks given (or all) as read |

### Price discovery
| | | |
|---|---|---|
| POST | `/price-reports` | farmer `{crop, mandi, price}` — what they were actually paid. Rejected when implausible against the reference price (`422`), max 10 a day |
| GET | `/price-reports?crop=&days=` | median / low / high per mandi from farmer reports. Reporters are never named, and a figure is marked `reliable` only with reports from **3 or more different farmers** |

The app compares a bid with that median ("Is this price fair?") and shows the Minimum Support Price for wheat, soybean and cotton beside it. MSP figures are a hand-kept table in `js/data.js` with the source link next to each; check them against the latest notification before relying on them.

### Offline behaviour
With a backend, changes made offline are kept in a per-user outbox in the browser and replayed in order when the connection returns (with back-off). Creates carry client-minted ids, so a retry after a lost response cannot make a duplicate. Syncing from the server is paused until the outbox is empty so it cannot overwrite unsent work; the header shows how many changes are waiting.

### Chat (farmer ↔ buyer)
One conversation per farmer, buyer and lot (or order). Only the two people in it can read it.

| | | |
|---|---|---|
| POST | `/chats` | `{orderId}`, `{offerId}` or `{lotId}` (buyer only) → `201 {chat}`; returns the existing chat if there is one. A farmer can start one only from a bid or an order, so a farmer cannot cold-message buyers |
| GET | `/chats` | `{chats, unread}`, latest first |
| GET | `/chats/{id}?after=` | `{chat, messages}`: up to 100 messages newer than `after`, oldest first. `chat.readUpTo` is the last of your messages the other person has read |
| POST | `/chats/{id}/messages` | `{clientId, body? (≤1000), quick?, image?}`. `quick`: `price_final`, `tomorrow`, `send_photo` (each client shows it in its own language). `image`: JPEG/PNG/WebP data URL up to 450,000 characters. Sending the same `clientId` again returns the stored message (`200`) |
| POST | `/chats/{id}/read` | marks the other side's messages read → `{unread}` |
| POST | `/chats/{id}/report` | `{reason (10–1000), block?}` → `201 {grievanceId, chat}`: opens a `Chat report` grievance and flags the chat for review |
| POST / DELETE | `/chats/{id}/block` | block / lift your own block. While either side has blocked, nobody can send and no new chat opens between them |

- **Live delivery:** the event stream sends `chat` events carrying only `{chatId}`; the client then reads over the authorised API. The first unread message of a burst also creates a notification (by SSE; chat does not send Web Push).
- **Phone numbers:** `chat.phone` is `null` until an order exists between the two (for that lot or order). Until then, mobile numbers typed into a message are replaced with dots before storing (`masked: true`). This is a deterrent, not a guarantee: numbers spelt out in words or written inside a photo get through.
- **Limits:** 40 messages a minute (`429 rate_limited`), 30 photos a day (`429 photo_limit`). Demo accounts chat only with demo accounts and cannot send photos.
- **Offline:** the app keeps unsent messages in its outbox and sends them in order when the connection returns.

### Crop health (farmer)
Separate from quality grading, and **never a diagnosis**.

| | | |
|---|---|---|
| POST | `/crop-health` | `{crop, image (data URL), thumbnail?}` → `201 {check: {id, crop, source, thumbnail, at, result}}`. The image is sent to Claude and not stored; only the thumbnail is |
| GET | `/crop-health` | `{checks}`, newest first (50 kept) |
| DELETE | `/crop-health/{id}` | remove one |

`result` is `{issueId, issue, confidence: "low"|"medium"|"high", symptoms[], firstSteps[], kvk}`, in the farmer's language.
`issueId` is one of the crop's five reference problems, or `healthy`, `other`, `unsure`. The server rejects an answer of
the wrong shape (`502 ai_unreadable`), a non-plant photo is `422 not_plant`, and lines that name a pesticide or a dose
are removed. Without a key `source` is `"demo"` and the result says the photo was not analysed. Demo accounts keep no
picture. Each real check counts as two uses of the hourly AI limit.

### Forward contracts (farmer ↔ buyer)
A buyer agrees today to buy a harvest to be delivered later. Only the two parties can see a contract.

| | | |
|---|---|---|
| GET | `/contract-markets?crop=` | `{markets: [{mandi, price, priceDate}]}`: markets a formula price can refer to |
| POST | `/contracts` | buyer: `{lotId, quantity, grade, priceType: "fixed", price}` or `{…, priceType: "formula", mandi, pct (−50…50)}`, plus `windowStart`, `windowEnd`, `note?` → `201 {contract}`. The crop and farmer come from the lot, which is left untouched |
| GET | `/contracts`, `/contracts/{id}` | yours, newest first / one with `history`. `/sync` also carries `contracts` |
| POST | `/contracts/{id}/accept` | whoever's turn it is: `{version}` from the screen they saw (`409 terms_changed` if the terms moved on) |
| POST | `/contracts/{id}/counter` | whoever's turn it is: new terms (same fields as above) |
| POST | `/contracts/{id}/decline` / `withdraw` | decline the other side's terms / take back your own |
| POST | `/contracts/{id}/cancel` | `{reason?, acceptDefault?}`; after free cancellation ends, `acceptDefault: true` is required (`409 late_cancel`) and it counts as your default. `409 pickup_started` once goods have moved |
| POST | `/contracts/{id}/claim-default` | `{reason (10–300)}` |
| POST | `/contracts/{id}/dispute` | `{reason (10–300)}` by the accused: opens a `Contract dispute` grievance |

`contract.actions` lists what the caller may do now. `contract.status`: `offered`, `countered`, `accepted`,
`active` (delivery window open, order created), `completed`, `declined`, `withdrawn`, `expired`, `cancelled`, `defaulted`.

**Rules**

- Delivery must start 8 to 270 days ahead and the window lasts at most 30 days. A buyer may have 20 unanswered offers. Demo accounts contract only with demo accounts.
- An unanswered offer or counter-offer **expires** after 7 days, or when the window would start.
- When the window opens an accepted contract becomes an ordinary lot and order. That order cannot be undone with the 24-hour "cancel acceptance".
- **Formula price** = the mandi's modal price on the delivery day × (100 + pct) / 100, rounded to the rupee. "Delivery day" is the day the order is marked *Delivered*. The order shows a provisional price until then. If that day's price has not arrived 2 days later, the latest price of the 3 days before delivery is used; if there is none, the price stays provisional. An amount is never rewritten after payment is confirmed.
- **Free cancellation** up to and including 7 days before the window starts. Later cancellation is a default.
- A **default can be claimed** by either side if the goods are not delivered when the window has closed, and by the farmer if payment is not confirmed 7 days after delivery. Unless disputed within 7 days it is recorded; a disputed claim stays open as a grievance until an admin decides it.
- A default shows on the profile (`reputation.contractsDefaulted`; completed ones as `contractsCompleted`). No money is held and no penalty is collected. An account with an accepted contract cannot be deleted (`409 open_contracts`).
- **Live updates:** `contracts` events carrying `{id}`, plus notifications in the reader's language. Time-based steps run when someone looks, and every `KM_CONTRACT_SWEEP_MINUTES` (the contract sweep job).
- Phone numbers typed into notes and reasons are masked. The printable agreement is a record of the terms, not legal advice.

### Earnings
| | | |
|---|---|---|
| GET | `/earnings` | the caller's view, by role (below) |
| PUT | `/earnings/fpo-share` | farmer: `{share: true \| false}`. Off by default; `409 no_fpo` without an FPO on the profile |

- **Farmer:** `{totals, byCrop, byMonth, market, savings, pending, sales, share}`. **Buyer:** `{totals, byCrop, bySupplier, byMonth, pending, sales}`.
- **Paid** means the farmer confirmed payment. Totals count only paid orders, by the month (India time) of confirmation; every other order is `pending`.
- **`market`:** each sale's rate against the plain average of the mandi prices this server holds for that crop on the same day: the day the order was agreed, or for a forward contract the delivery day. No neighbouring day is substituted and provisional prices are left out. `compared` of `of` sales had a price; the summary is weighted by quantity. Mandi prices are gross (before transport and commission), across whatever markets were reported, not the nearest one.
- **`savings`:** recorded only when a farmer accepts an entry from "Compare Options": that entry's estimated net per quintal minus the nearest mandi's, times quantity, both computed by the server from the app's **sample** prices, distances and commission. It is an estimate. Bids accepted from buyers are not counted (their transport cost is unknown).
- **FPO operator:** `{fpo, verified, members, totals, byCrop, pools, expectedPremium}`. Empty unless an administrator has verified the operator for that exact FPO name (demo accounts excepted), and then only farmers who turned sharing on for the same name; demo and real accounts never mix. Names and totals only. `expectedPremium` is the pool's current price tier uplift times member quantity: not earned until the pooled sale happens.
- **CSV** is built in the browser from this response; text that a spreadsheet would run as a formula is prefixed with `'`.

### Price alerts
| | | |
|---|---|---|
| GET | `/alerts` | farmer: `{alerts, history, forecast: {current, dataThrough}, prices: {liveFeed, latestDate}}` |
| POST | `/alerts` | `{crop, mandi}` **or** `{crop, radiusKm (1–500), lat, lon, near?}`, plus `targetPrice?` and `watchRise?` (default true); at least one of the two. Max 20 per farmer (`409 too_many_alerts`). Checked at once; `triggered` says how many events fired |
| PATCH / DELETE | `/alerts/{id}` | `{status: "active" \| "paused", targetPrice?}` / delete (history is kept) |
| GET | `/alerts/places` | market names, with approximate coordinates where known |
| GET | `/push/key` | `{enabled, publicKey}` |
| POST / DELETE | `/push/subscription` | the browser's `PushSubscription` JSON / `{endpoint}`. Only known push services are accepted (`invalid_endpoint`); max 5 browsers per user; not for demo accounts |
| GET | `/admin/outbox` | admin: what the delivery queue holds — `{counts: {pending, sent, gone, dead}, oldestPending, dead: [{id, userId, channel, attempts, error, at}]}`. Never the message text |
| POST | `/admin/outbox/{id}/retry` | admin: put a message the queue gave up on (`dead`) back for another go (`404` if it is not dead) |
| GET | `/admin/ingestion?limit=` | admin: the latest price-ingestion runs (counts, newest price date, status, error) and whether prices are fresh: `{runs, prices: {newest, ageDays, fresh}, today, configured}` |
| POST | `/admin/mandi-prices` | admin: `{records: [{crop, mandi, price, date?, state?}]}` → `{stored, skipped, triggered}`. A second way to feed prices, and how to try alerts without a data.gov.in key |

**What fires an alert**

- `price_reached`: a price dated within the last 3 days, in a matching market, is at or above the target. It fires once, then stays quiet until that market drops below the target again.
- `forecast_target` / `forecast_rise`: a **current** forecast (not older than `KM_FORECAST_MAX_AGE_DAYS`) expects the target, or a rise of more than 8% over the last price, within 7 days. At most once per forecast. These are always worded as forecasts.

Prices arrive from the price-check job (every `KM_PRICE_CHECK_MINUTES`, when `DATA_GOV_IN_API_KEY` is set) or the admin feed. Notifications go to the in-app list and the SSE stream, and by Web Push when set up. Distance alerts only consider the markets with coordinates in `server/places.py`.

**Web Push** needs three settings made with `python scripts/make_vapid_keys.py`. Messages are encrypted for the browser (RFC 8291) and signed with VAPID (RFC 8292). Tested against a stand-in push service that decrypts and verifies them; **not yet tried with a real browser vendor's push service**. On iPhones it works only after the app is added to the home screen.

### Admin

Every `/admin/…` route accepts either a signed-in account with the **admin role**, or the header `X-Admin-Key`
matching `KM_ADMIN_KEY` (for scripts; ten wrong keys in ten minutes block the address). Signed out: `401`.
Signed in without the role: `403 forbidden`. A test calls every admin route as each kind of non-admin.

The role is given only on the server itself, never through the API, and never to a demo account:

```bash
python scripts/make_admin.py <phone>             # the account must exist already
python scripts/make_admin.py <phone> --revoke
python scripts/make_admin.py <phone> --reset-2fa # lost phone and no recovery codes: they set it up again
```

**Second step.** With demo mode off (or `KM_REQUIRE_ADMIN_2FA=1`) an admin's session opens these routes only after it has shown a
code from an authenticator app (RFC 6238: SHA-1, 30 s, 6 digits), and again every `KM_ADMIN_2FA_HOURS`. Until then every admin route
answers `403 second_factor_setup_required` or `403 second_factor_required`. An admin who has turned it on is always asked, on a demo
server too. `X-Admin-Key` is for scripts and has no second step: leave `KM_ADMIN_KEY` unset if you do not need it.

| | | for a signed-in admin, before or after the second step |
|---|---|---|
| GET | `/admin/2fa` | `{required, enabled, verified, recoveryCodesLeft}` |
| POST | `/admin/2fa/setup` | `{password}` → `{secret, uri}`, shown once. Replacing an existing key needs the second step first |
| POST | `/admin/2fa/confirm` | `{code}` from the new key → `{recoveryCodes}` (ten, shown once). Every other session of this admin must show a code again |
| POST | `/admin/2fa/verify` | `{code}`: from the app, or a recovery code; each counts once (`403 invalid_code`). Five wrong ones block for 15 minutes (`429`) |
| POST | `/admin/2fa/recovery` | `{code}` from the app → ten new `{recoveryCodes}`; the old ones stop working |

| | | |
|---|---|---|
| GET | `/admin/metrics` | `{metrics: {users, activeUsers, lots, bids, orders, firstBid, alertTriggers, assistant, daily, crops}, grievances, queues}`. `daily` is the last 14 Indian days (new accounts, lots, bids, orders); `crops` ranks crops by lots, bids and price alerts; `assistant` counts AI requests, never their text` |
| GET | `/admin/kyc?status=pending` | applications with the applicant's name, phone and numbers, how many `documents` came with it and whether the `phoneVerified` |
| GET | `/admin/kyc/{userId}/documents`, `/admin/kyc/documents/{id}` | the list of an applicant's documents; one document's bytes (`{document, data}`, base64). Both are written to the admin audit log |
| POST | `/admin/kyc/{userId}/decision` | `{decision: "approve" \| "reject", note (required to reject), version}`; `409 stale_application` if the details changed since they were read |
| GET | `/admin/grievances?status=all\|open\|resolved` | queue (escalated first, then oldest) with assignee, times and `overdue`, plus a response-time summary and the list of admins |
| POST | `/admin/grievances/{id}/assign` | `{adminId?}` (default: yourself); a new grievance moves to *Under Review* |
| POST | `/admin/grievances/{id}/escalate` | `{note}`, seen by admins only; the person is told it was escalated. Once only |
| POST | `/admin/grievances/{id}/resolve` | `{note}`: the answer the person sees. `409 decision_required` for a chat report or a disputed contract claim |
| POST | `/admin/grievances/{id}/advance` | one step along, for scripts |
| GET | `/admin/contract-claims` | disputed default claims, and claims against a suspended account |
| POST | `/admin/contract-claims/{contractId}/decide` | `{decision: "uphold" \| "reject", note}` |
| GET | `/admin/chat-reports?status=open\|reviewed` | reported chats |
| GET | `/admin/chat-reports/{id}` | that chat's last 200 messages, phone numbers masked. There is no route to a chat nobody reported |
| POST | `/admin/chat-reports/{id}/review` | `{action: "dismiss" \| "warn" \| "suspend", note}`; closes the grievance with the note |
| GET | `/admin/users?q=` | accounts (200 at most) with suspension, KYC and admin status |
| POST | `/admin/users/{id}/suspend` | `{reason}` → `{openOrders, openContracts}`. Not yourself, another admin or a demo account |
| POST | `/admin/users/{id}/unsuspend` | lift it (the person signs in again) |
| GET | `/admin/audit?limit=&before=` | the audit log, newest first |
| GET | `/admin/stats`, `/admin/feedback` | simple counts / pilot feedback |
| POST | `/admin/mandi-prices` | price feed (see [Price alerts](#price-alerts)) |

- **Audit log (`admin_audit`):** every request that changes something, successful or not, is written *before* it runs and marked with the outcome afterwards; so are reads of private data (`/admin/users`, `/admin/kyc`, a reported chat) and refused attempts by signed-in non-admins (up to 20 an hour per account). Granting and removing the role is logged too. No route edits or deletes entries; anyone with access to the database file still can.
- **Own cases:** an admin cannot decide their own KYC, grievance, chat or contract (`409 own_case`).
- **Suspension:** signs the account out everywhere and closes its live connection; hides its lots and demands; stops new bids, accepted bids, contract steps and chat messages with it; stops its price alerts. Orders and contracts already running are left as they are (the response counts them). A default claim against a suspended account does not take effect by itself, and the days to answer start again when the suspension is lifted.
- **KYC:** approval shows as `reputation.kycApproved` on a buyer, and for an FPO operator unlocks the member totals. Changing the name it was approved for sends it back to the queue. Nothing is checked against a government registry.
- **Grievance times:** a *response* is the first status change made by someone other than the person who raised it. Open and unanswered for more than 48 hours is *overdue*.
- **Metrics:** counted from this database, demo accounts left out. *Active* means made a signed-in request that day (India time), recorded from the day this version first ran. *Time to first bid* is over lots that got a bid; lots without one are counted beside it, and lots created by forward contracts are left out.

## Price forecasts

`GET /forecast` serves the newest forecast run stored in the database ([DATA.md](DATA.md)), which is the file written by [`ml/train_forecast.py`](../ml/README.md) loaded at start-up and every 6 hours; both filters are optional.

```json
{"available": true, "stale": false, "ageDays": 1, "dataThrough": "YYYY-MM-DD", "source": "…", "horizonDays": 14,
 "series": [{"crop": "…", "mandi": "…", "market": "…", "method": "model | naive | seasonal | ma7",
             "lastDate": "YYYY-MM-DD", "lastPrice": 0, "bandLevel": 0.8,
             "backtest": {"n": 0, "mape": 0, "mae": 0, "naiveMape": 0, "bandCoverage": 0},
             "points": [{"date": "YYYY-MM-DD", "price": 0, "low": 0, "high": 0}]}]}
```

With nothing to show it answers `200` with `available: false` and a `reason`: `no_forecast` (file missing or
invalid), `synthetic` (made from test data, never served) or `no_match`. `stale: true` means the newest price
is older than `KM_FORECAST_MAX_AGE_DAYS`; clients should not act on it. `method` says what produced the
numbers: `model`, or the baseline that did at least as well on validation data. `/health` includes
`forecast: true` only when a current, real forecast is available.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `KM_DATABASE_URL` | **required** | PostgreSQL 16, e.g. `postgresql+psycopg://user:password@host:5432/dbname`. `postgres://` and `postgresql://` also work. Keep it out of the repository |
| `KM_DB_POOL` | `10` | connections kept open per server (up to three times that under load) |
| `KM_DB_SCHEMA` | unset | use this PostgreSQL schema instead of `public` (the tests give every test class its own) |
| `KM_REDIS_URL` | required | Redis 7 for live events, rate limits, caches and the job queue, e.g. `redis://:password@host:6379/0` (a secret if it has a password) |
| `KM_REDIS_PREFIX` | `km:` | every Redis key starts with this (the tests give every test class its own) |
| `KM_JOBS_INLINE` | `0` | run a queued job right where it was asked for, instead of waiting for a worker (tests, one-box setups) |
| `KM_ROLE` | `server` | in the Docker image: `server`, `worker`, `scheduler` or `migrate` |
| `KM_NOTIFICATION_KEEP_DAYS` | `90` | the daily cleanup deletes notifications older than this |
| `KM_AUDIT_KEEP_DAYS` | `365` | the daily retention job deletes action-log lines older than this |
| `KM_DELETED_CHAT_KEEP_DAYS` | `365` | chat text written by an account that was deleted this long ago is erased (unless an open report covers the chat) |
| `KM_POLICY_VERSION` | `2026-12-draft` | the privacy notice and terms in force (the text is `js/pages/legal.js`); raise it when their meaning changes |
| `KM_REQUIRE_CONSENT` | `0` | `1`: sign-up needs the box ticked and everyone must accept each new version (see `POST /me/policy`). **Switch it on before real users** (it is off so the existing tests and the Pages demo run unchanged) |
| `KM_EXPORT_PER_HOUR` | `5` | downloads of a person's own data per person per hour |
| `KM_REQUEST_TIMEOUT` | `30` | seconds before a request is answered `503 timeout` (`Retry-After: 5`); the assistant and crop-check routes get four times as long. The work already started may still finish |
| `KM_LOG_FORMAT` | `text` | `json`: one JSON line per request and event on standard error ([RUNBOOK.md](RUNBOOK.md)) |
| `KM_LOG_ERROR_DETAIL` | `0` | `1`: error log lines include the exception message (it may quote personal data; debugging only) |
| `KM_METRICS_TOKEN` | unset | set it (long, random) to serve `GET /metrics` with `Authorization: Bearer <token>`; unset means the endpoint does not exist |
| `KM_SECRET` | generated, stored in the DB | token-signing secret (made once, safely, even if several servers start together) |
| `KM_DATA_KEYS` | made and kept in the DB in demo mode; **required** with demo mode off | encrypts authenticator keys, PAN and GSTIN in the database (AES-256-GCM). One or more keys of 32+ characters, separated by commas: the first writes, all of them read. Changing it: [SECURITY.md](SECURITY.md#changing-the-data-key) |
| `KM_REQUIRE_ADMIN_2FA` | `1` with demo mode off, else `0` | admins need a second step (see [Admin](#admin)) |
| `KM_ADMIN_2FA_HOURS` | `12` | hours before an admin's session is asked for a code again |
| `KM_TOKEN_TTL` | `604800` | session lifetime, seconds |
| `KM_SMS_PROVIDER` | unset | how one-time codes are sent: `msg91`, or `memory` / `console` / `file` (development: the code is shown to the developer, so these are refused with demo mode off unless `KM_DEV_SMS=1`) |
| `MSG91_AUTH_KEY` / `MSG91_TEMPLATE_ID` | unset | MSG91 account key (a secret) and the id of the DLT-approved OTP template. **The MSG91 call has not been run against the real service** |
| `KM_SMS_BASE_URL` | `https://control.msg91.com` | where the MSG91 call goes (tests point it at a stand-in) |
| `KM_SMS_FILE` | unset | for `KM_SMS_PROVIDER=file`: each code is appended to this file as a JSON line (tests only) |
| `KM_DEV_SMS` | `0` | allow the development senders with demo mode off (a development or test server only) |
| `KM_REQUIRE_OTP` | `1` with demo mode off, else `0` | sign-up needs a verified phone |
| `KM_OTP_TTL` / `KM_OTP_RESEND` | `300` / `30` | seconds a code is valid / seconds before the same number may ask again |
| `KM_OTP_PER_PHONE_HOUR` / `KM_OTP_PER_IP_HOUR` | `5` / `20` | codes one number may ask for, and one address may ask for, per hour |
| `KM_COOKIE_SECURE` | `0` | always add `Secure` to the session cookies (they get it anyway when the request came over HTTPS, or through a trusted proxy that says so) |
| `KM_KYC_MAX_BYTES` | `1000000` | the largest KYC document (the file itself, before base64) |
| `KM_S3_BUCKET` / `KM_S3_ACCESS_KEY` / `KM_S3_SECRET_KEY` | unset | object storage for pictures and KYC documents (any S3-compatible service). All three on = storage on (`features.storage`); the keys are secrets. Without them pictures stay in the database as before |
| `KM_S3_ENDPOINT` / `KM_S3_REGION` | unset / `ap-south-1` | the service's address (empty = Amazon S3) and region |
| `KM_FILE_URL_TTL` / `KM_FILE_ORPHAN_MINUTES` | `3600` / `60` | how long a picture address works / how long an unused stored file is kept before the cleanup removes it |
| `KM_IMAGE_MAX_EDGE` / `KM_KYC_IMAGE_MAX_EDGE` | `1280` / `2000` | pictures are re-encoded as JPEG (camera data such as GPS position removed, turned upright) with the longest side at most this many pixels |
| `KM_OUTBOX_MAX_ATTEMPTS` | `6` | tries before a push message is given up on (waits of 1, 5, 30, 120 and 360 minutes between them) |
| `KM_RAZORPAY_KEY_ID` / `KM_RAZORPAY_KEY_SECRET` | unset | Razorpay keys. Only `rzp_test_` keys are used unless `KM_RAZORPAY_LIVE=1`. **The Razorpay calls have never been run against the real service** |
| `KM_RAZORPAY_WEBHOOK_SECRET` | unset | the secret set on the webhook in the Razorpay dashboard (a different value from the key secret) |
| `KM_RAZORPAY_BASE_URL` / `KM_RAZORPAY_LIVE` | `https://api.razorpay.com` / `0` | where calls go (tests use a stand-in) / allow `rzp_live_` keys: read the legal note in [DEPLOY.md](DEPLOY.md) first |
| `KM_ADVANCE_PERCENT` | `10` | the share of an accepted bid the buyer pays as an advance (0 = none) |
| `KM_DEMO_MODE` | `1` | seeds demo accounts (password `demo123`) and enables grievance advancing. **Set `0` for any real deployment** |
| `KM_ADMIN_KEY` | unset | lets scripts call `/admin/*` with `X-Admin-Key` (people use the admin role instead) |
| `KM_CORS_ORIGIN` | unset | allow a browser app on another origin (e.g. GitHub Pages); set the front end's backend with `localStorage['kisanmitra:apiBase']` |
| `ANTHROPIC_API_KEY` | unset | assistant and grading |
| `KM_AI_MODEL` | `claude-haiku-5-5` | model name |
| `KM_AI_PER_HOUR` / `KM_AI_MAX_STEPS` / `KM_AI_DEADLINE` | `30` / `5` / `60` | per-user quota, model calls per question, seconds |
| `KM_DEMO_RESET_HOURS` | `24` | demo data reset interval, by the scheduler (0 = never; only in demo mode) |
| `KM_TRUST_PROXY` | `0` | take the caller's address from the proxy in front (only behind a proxy) |
| `KM_PROXY_HOPS` | `1` | proxies in front; the `X-Forwarded-For` entry this many places from the end is used |
| `KM_CLIENT_IP_HEADER` | unset | use this header instead, if your proxy always overwrites it (Render: `CF-Connecting-IP`) |
| `KM_REGISTER_LIMIT` | `10` | sign-ups per hour from one address (raise it where many people share one connection) |
| `DATA_GOV_IN_API_KEY` | unset | live mandi prices (also used by `ml/fetch_data.py`) |
| `KM_PRICE_CHECK_MINUTES` | `180` | how often the scheduler queues the price-and-alert check (0 = never) |
| `KM_VAPID_PUBLIC_KEY` / `KM_VAPID_PRIVATE_KEY` / `KM_VAPID_SUBJECT` | unset | Web Push; the private key is a secret |
| `KM_CONTRACT_SWEEP_MINUTES` | `60` | how often the scheduler queues the contract sweep (0 = only when read) |
| `KM_PUSH_ALLOWED_HOSTS` | unset | extra push service host names, comma separated |
| `KM_FORECAST_PATH` | `server/forecasts.json` | forecast file stored in the database (start-up, `load_forecasts` job, `scripts/import_forecasts.py`) |
| `KM_PRICE_MAX_AGE_DAYS` | `3` | a stored price older than this is not shown as current ("no recent data") |
| `KM_INGEST_STATES` | `Maharashtra` | states the price ingestion fetches, comma separated |
| `KM_FORECAST_MAX_AGE_DAYS` | `7` | older forecasts are reported as stale |
| `KM_ALLOW_SYNTHETIC_FORECAST` | `0` | development only: serve forecasts made from synthetic data |

## Security notes

- Passwords: PBKDF2-HMAC-SHA-256, 200k iterations, per-user salt; constant-time comparison; unknown users are
  verified against a dummy hash so timing doesn't reveal which numbers exist.
- All SQL is parameterised. Only `index.html`, `manifest.json`, `sw.js`, `css/`, `js/`, `assets/`, `docs/` are
  web-visible — never `server/`, `data/`, tests or dotfiles (tested, including `..` and `%2e%2e`).
- Responses carry `nosniff`, `X-Frame-Options: DENY`, a strict referrer policy and a content-security policy (see [SECURITY.md](SECURITY.md)); API responses are `no-store`.
- Admin routes are declared as such and checked centrally; the role cannot be granted over HTTP. Admins need a second step (an authenticator code) before any admin route answers; see "Second step" and [SECURITY.md](SECURITY.md).
- PAN, GSTIN and registration numbers are stored unencrypted and shown in full to admins and their owner only.
- One-time codes: 6 digits, stored only as a keyed hash bound to the number and purpose, valid 5 minutes, usable once, 5 guesses, limited per number and
  per address. The code is never in an API answer or a log (the development senders are refused with demo mode off).
- The session cookie is `HttpOnly` and `SameSite=Lax`; a write needs the CSRF token and a same-site `Origin`. Bearer tokens remain for scripts and for a page on
  another origin (they are readable by that page's scripts, which is why the app on its own origin does not use them).
- KYC documents are in PostgreSQL (JPEG, PNG or PDF by their first bytes, at most `KM_KYC_MAX_BYTES`, 6 per account), readable only by their owner and by admins, never listed to anyone else.
  With object storage on they are kept in the bucket instead (still only readable through those routes). They are not scanned for malware, and encryption at rest is whatever the bucket is set to do.
- Not included: TLS (put it behind a reverse proxy), a second factor for admins, real payment rails (Razorpay runs in test mode only). See [SECURITY.md](SECURITY.md) for what was scanned and what was not.

## Real-time, AI and operations (added)

- `POST /stream/ticket` → `{ticket}` (60 s, single purpose); `GET /stream?ticket=…` is a Server-Sent-Events stream. Events: `hello`, `notification` (private to the recipient), `market` (buyers), `pools`, `trips`, `resync`. Events are published only after the request that caused them has committed. Max 5 streams per user, counted over all server instances. Every event carries an `id:` (its Redis stream id); a client that reconnects may add `&last=<that id>` to the stream address and is sent what it missed (or a `resync` event if that is too much, or if Redis was away). The recipients of an event are the same whichever server instance a request or a connection reaches.
- AI endpoints: see [Assistant and grading](#assistant-and-grading).
- `POST /feedback {rating 1-5, category, message, page?}`; admin: `GET /admin/feedback`.
- Deploy: `Dockerfile`, `docker-compose.yml` (+ optional Caddy TLS profile), `render.yaml`, `.env.example`; `python scripts/backup.py` for consistent online backups; `python -m server.simulate --farmers 100 --buyers 80` for a concurrent-user consistency/load test.

## Assistant and grading

Enabled by `ANTHROPIC_API_KEY` (`503 ai_disabled` otherwise). Calls go to the Messages API with `urllib`.

**`POST /ai/chat`** `{message (≤800), history?}` → `{reply, tools, drafts, sources, model}`. The model may call:

| Tool | Reads |
|---|---|
| `get_mandi_prices` | live data.gov.in prices when a key is set, otherwise built-in sample prices (labelled) |
| `get_forecast` | the forecast file; says when it is missing or out of date |
| `compare_net_returns` | mandis and buyers ranked by what the farmer keeps (same logic as the app, checked by a shared fixture) |
| `get_weather` | Open-Meteo for one of nine Maharashtra districts |
| `list_my_lots` | the caller's lots (crop, quantity, grade, status) |
| `draft_lot` | farmers only; returns a draft the user must confirm in the app — it writes nothing |
| `search_schemes` | BM25 search of the notes in `server/knowledge/` (PM-KISAN, PMFBY, e-NAM, MSP) with source links |

Limits: 5 model calls and 8 tool runs per question, a 60 s deadline, `KM_AI_PER_HOUR` per user. The last
model call is made with tools disabled so a question always ends in an answer or a clear error.

**`POST /ai/parse-lot`** (farmer) `{text (3–300)}` → `{fields: {crop, quantity, unit: "quintal"|"kg"|"tonne", grade,
readyDate, location}, source, model}`; any field not said is `null`. One forced tool call; the server checks every
value (unknown crop or grade, quantity over 100,000 quintals, date before yesterday or past 400 days become `null`).
Only the sentence (phone numbers masked) and today's date in India are sent. **Nothing is saved**: the app shows an
editable check screen and then creates the lot through `POST /lots`. Without a key it returns `503 ai_disabled` and
the app reads the sentence with the rules in `js/voice-lot.js`, which it also does if the call fails.

**`POST /ai/grade`** `{image (JPEG/PNG/WebP data URL), crop?}` → `{factors: {colour, size, shape, defects,
maturity, disease: {score, reason}}, summary, cropDetected}`. The model must answer through one tool whose
schema the server re-validates; anything else is `502 ai_unreadable`. No accuracy figure is claimed: it has
not been measured against labelled photos.

**Privacy:** requests carry the role, language, state, the user's question and the tool results above. Name,
phone number, village and address are never included. A photo you submit for grading is sent as it is.

## Demo accounts

With `KM_DEMO_MODE=1` the three shared accounts cannot change their password, be deleted, be signed out
everywhere, be renamed or receive uploaded photos (`403 demo_locked`); visitors' locations are not stored on
them; their data is reset every `KM_DEMO_RESET_HOURS`.
