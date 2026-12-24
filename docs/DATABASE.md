# The database

PostgreSQL 16. Written in step P2 of [PRODUCTION_PLAN.md](PRODUCTION_PLAN.md); what was and was not checked is in
[PROGRESS.md](PROGRESS.md).

| Piece | File | What it does |
|---|---|---|
| Tables | `server/schema.py` | The 52 tables as SQLAlchemy models: types, keys, checks, indexes |
| Migrations | `server/migrations/` | Alembic. `alembic upgrade head` creates or updates the tables. The newest is `0008`: PAN and GSTIN encrypted |
| Runtime layer | `server/db.py` | A pooled connection per request thread; runs the SQL the routes write |
| Old data | `scripts/legacy/sqlite_to_postgres.py` | Copies a pre-P2 SQLite file in, with counts and a report |
| Backups | `scripts/backup.py` | `pg_dump` to a checked file |

## Running it

```bash
docker compose up -d db redis                             # PostgreSQL 16 and Redis 7 (need POSTGRES_PASSWORD and REDIS_PASSWORD in .env)
export KM_DATABASE_URL=postgresql+psycopg://km:<password>@127.0.0.1:5432/kisan_mitra
export KM_REDIS_URL=redis://:<password>@127.0.0.1:6379/0   # see REDIS.md
alembic upgrade head                                      # create / update the tables
python devserver.py
```

Tests: `KM_TEST_DATABASE_URL` names a PostgreSQL the tests may use (it defaults to
`postgresql+psycopg://km@127.0.0.1:5432/kisan_mitra`). Each test class creates a private schema of empty tables in it and
drops it afterwards; leftovers from a killed run are removed after two hours.

## Types

| What | Column type | Why |
|---|---|---|
| Money (prices, amounts, costs) | `NUMERIC(12,2)` | exact paise. The API still sends numbers |
| Quantities | `NUMERIC(12,3)` | quintals to the kilogram |
| Times | `TIMESTAMPTZ` | the API still sends and receives milliseconds or ISO text, as before |
| Calendar days | `DATE` | price day, delivery window, activity day |
| Ids | `BIGINT` identity, or the text ids the app already makes (`LOT-1234`) | |

A money total must stay under 10^10 rupees (₹1,000 crore): the server answers `400 total_too_large` instead of letting
the database refuse it.

## Rules the database enforces

Foreign keys everywhere. Records that two people rely on (lots, offers, orders, ratings, contracts, chats,
grievances, suspensions) use `ON DELETE RESTRICT`: an account with such records cannot be deleted outright. Check
constraints keep quantities and prices positive, stars between 1 and 5, flags 0 or 1, and statuses to the allowed
words. Four partial unique indexes turn rules that used to live only in code into database rules:

| Index | Rule |
|---|---|
| `uq_offers_pending_per_buyer_listing` | one pending bid per buyer and listing |
| `uq_orders_live_per_lot` | one live (not deleted) order per lot |
| `uq_suspensions_open_per_user` | one open suspension per account |
| `uq_chat_reports_open_per_reporter` | one open report per reporter and chat |

## Two requests at the same moment

PostgreSQL runs requests at the same time, so every "check, then save" is protected by a row lock
(`SELECT … FOR NO KEY UPDATE`, which does not block other tables' foreign keys) or a unique index. The loser waits for
the lock and then sees the new state; it does not fail midway. If two requests still race to insert the same row, the
unique index makes the second one fail and the server answers `409` (`database_error` in `server/db.py`).

| Action | Protected by |
|---|---|
| Accept a bid / computed option, delete a lot, change a lot, cancel an acceptance | lock on the lot row |
| Place a bid (while the lot may be accepted) | lock on the lot row; the unique index for a second pending bid |
| Withdraw / decline a bid | lock on the offer row |
| Advance an order, rate an order | lock on the order row; rating also has a unique (order, rater) |
| Join a pool, book a trip seat | lock on the pool / trip row, so the room left is read under the lock |
| Book transport or storage twice | unique (user, type, name) with `ON CONFLICT` |
| 10 open demands, 20 price alerts, 20 open contracts | lock on the user row, so the count is read under the lock |
| Answer a contract, background expiry of contracts | lock on the contract row (also makes two server instances safe) |
| Chat: retry of the same message, daily photo limit, "first unread" notice | lock on the sender's user row; unique (sender, client id) |
| KYC resubmission (version number) | advisory lock on the user |

`server/tests/test_concurrency.py` releases 20 requests at the same instant for the important ones (20 bids accepted at
once make one order; the same bid accepted 20 times makes one; 20 identical bids leave one; 20 demands stop at 10; …).
Taking the lot lock out of `_own_lot` makes those tests fail.

## Deleting things (soft delete)

`users`, `lots` and `orders` have a `deleted_at` column. Deleting sets it; every list, count and lookup skips deleted rows.

| Delete | What happens |
|---|---|
| A lot | marked deleted; bids still pending on it become Declined |
| An order cancelled inside the 24-hour window, or by a defaulted/cancelled contract | marked deleted; the lot can get a new order (the unique index ignores deleted orders) |
| An account | sessions, alerts, bookings, notices, demands, KYC, blocks and the like are removed. The account row stays with no name, number, password, company or FPO (`Deleted user`), its lots are marked deleted, its pending bids are closed. Orders, bids, contracts, ratings, chats and grievances stay, so **a buyer no longer loses an order when the farmer leaves** |

Known gaps, for later steps: the buyer's or farmer's *display name copied into* an order or bid (`buyer_name`,
`farmer_name`) and chat messages stay until step P9 (privacy); an order that is still in progress when one party
leaves stays open with a deleted counterparty.

## Old data

`scripts/legacy/sqlite_to_postgres.py` is described in [DEPLOY.md](DEPLOY.md#copying-an-old-sqlite-database). The SQLite schema
it reads is frozen in `scripts/legacy/legacy_sqlite_schema.py`.
