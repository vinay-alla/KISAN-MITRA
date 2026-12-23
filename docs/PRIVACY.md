# Privacy: what the software holds, and what it does about it

This is the engineering view behind the notice people read in the app (`js/pages/legal.js`). **The notice and terms are drafts written by the developers. They have not been reviewed by a lawyer.** India's Digital Personal Data Protection Act, 2023 and its rules decide what a service like this must do; nobody qualified has checked this project against them. Do not open the service to the public on this text alone.

## What is stored, where, and why

| Data | Table or place | Why | Leaves the server to |
|---|---|---|---|
| Name, phone, role, location, company/FPO, language | `users` | the account; other users see name, role, location, company, ratings | — |
| Password (PBKDF2 hash) | `users.password_hash` | sign-in | — |
| Phone codes (keyed hash only) | `otp_codes` | prove the number | MSG91 gets the number and the code |
| Sign-ins (address, browser name) | `sessions` | stay signed in, list/revoke devices | — |
| Lots, photos, bids, orders, contracts, ratings, grievances | `lots`, `offers`, `orders`, `contracts`, `ratings`, `grievances` and their events | the trade itself; the other party has the same record | — |
| Chat text and pictures | `chat_messages`, `files` | talking to the trade partner | — |
| Business numbers (PAN, GSTIN, FSSAI, registration) and documents | `kyc_applications` (PAN and GSTIN encrypted), `kyc_documents`/`files` | admin verification | — |
| Advance payments | `payments`, `payment_events` | the order's advance | Razorpay gets what the person types in its window |
| Alerts, bookings, price reports, crop checks | `price_alerts`, `alert_events`, `bookings`, `pool_contributions`, `trip_bookings`, `price_reports`, `crop_checks` | features | the crop picture and the typed questions go to Anthropic when the person uses those features; the server does not send name or phone |
| Push address | `push_subscriptions`, `outbox` | notifications | the browser vendor's push service |
| Notifications | `notifications` | the bell | — |
| Action log (who did what, address) | `audit_log` | fraud and abuse checks | — |
| Which days a person used the app | `user_activity` | usage counts | — |
| Feedback | `feedback` | improving the app | — |

Not stored: card, UPI or bank details; precise device location (the browser may send coordinates to Open-Meteo/OpenStreetMap for weather and place names; the server never receives them).

## What the person can do

| Right | How | Code |
|---|---|---|
| **See and download everything held about them** | Profile → "Download my data" (`GET /api/me/export`, limited to 5 a hour) | `server/privacy.py` |
| **Correct** | Profile → Edit; `PATCH /api/me` | `routes_auth.py` |
| **Delete** | Profile → "Delete my account" (`DELETE /api/me`, asks for the password) | `routes_auth.remove_account` |
| **Accept or not** | a box on the sign-up form; people already registered are asked when the notice changes (`KM_POLICY_VERSION`) | `routes_auth.py`, `js/pages/privacy-panel.js` |

### What deletion does

Done at once, in one transaction: sessions, push addresses, notifications, alerts and their history, bookings, pool and trip bookings, crop checks, price reports, KYC application and documents (and the stored files), FPO shares and verifications, demands and replies, blocks, feedback, activity days, and the outbox. The account row stays but its name becomes "Deleted user", its phone becomes `deleted:<id>`, and password, location, company, FPO and profile are cleared. Lot photos and chat pictures are removed. Open lots are closed and pending bids on them declined. The address in the action log is cleared.

**Refused** while the person has a forward contract in progress or an order that has not reached its last stage (`409 open_contracts`, `409 open_orders`), because the other party relies on them. Finish or cancel them first.

**Kept, on purpose**, because another person's records depend on them or because accounting may require them:

- orders, offers, contracts, ratings, grievances and payment records, with the name the person used at the time (not the phone number, password or documents);
- chat messages the person wrote stay visible to the other party for `KM_DELETED_CHAT_KEEP_DAYS` (365) after deletion, then the daily retention job erases them;
- the action log, minus the address, for `KM_AUDIT_KEEP_DAYS` (365);
- backups, until they age out (`--keep` in `scripts/backup.py`).

A test (`server/tests/test_privacy.py`) lists every table that points at a user and fails if one is neither exported, nor deleted, nor named in the "kept" list above, so a future table cannot be forgotten.

## What is not done

- **No legal review** of the notice, terms, consent wording, retention periods or the list of recipients.
- **No data-protection officer, grievance officer, breach procedure or parental consent flow.** The app says it is for adults.
- **Consent is recorded as a version and a time** (`users.policy_version`, `users.policy_accepted_at`); older versions of the text are not archived by the software (keep them in git).
- **The export** covers what the server holds about the person. It does not include the other side's copy of a shared record (a partner's messages are the partner's data) and it leaves out picture bytes and KYC document files (it lists them).
- **Keys and numbers are not encrypted in the database** (PAN, GSTIN); the database host and backups must be protected.
- **Weather and place names** come from Open-Meteo and OpenStreetMap, directly from the browser. Fonts are served by the app itself, so opening it tells no one else.
- **Hindi and Marathi text** is machine-assisted; the other four app languages show the English text for the notice.
