# Progress

The steps are described in [PRODUCTION_PLAN.md](PRODUCTION_PLAN.md), section 8. One step at a time, on the
`production` branch.

| Step | State |
|---|---|
| P1 Audit and contract tests | Done (`7da02cd`) |
| P2 PostgreSQL | **In progress.** Schema and first migration written. The server still runs on SQLite |
| P3 to P10 | Not started |

## P2: where it stands (9 December 2026)

Plan approved, with these choices: PostgreSQL only (no SQLite option once switched), existing queries stay as SQL
run through SQLAlchemy, and outside packages are allowed.

### Done

- `server/schema.py`: SQLAlchemy models for all 41 tables. Money `NUMERIC(12,2)`, quantities `NUMERIC(12,3)`,
  `TIMESTAMPTZ` and `DATE`, the missing foreign keys, indexes and checks, `deleted_at` on users, lots and orders.
- Four rules that only the code enforced are now unique indexes: one pending bid per buyer and listing, one live
  order per lot, one open suspension per user, one open chat report per reporter and chat.
- `server/migrations/` and `alembic.ini`: the first migration. The database address comes from `KM_DATABASE_URL`.
- `requirements.txt`, installed in the CI backend job.
- `server/tests/test_schema.py` (14 tests).

**The running application is unchanged.** Nothing imports the new schema yet.

### Verified, and how

- The models keep every table, column, default, `NOT NULL`, foreign key, unique rule and index of the SQLite
  schema (compared by the tests).
- The migration renders the same PostgreSQL SQL as the models (`alembic upgrade head --sql`).
- The tests fail when a unique index is missing from the migration, a money column becomes floating point,
  SQLite gains a column the models lack, or an order would cascade away with its farmer (each tried once).

### Not verified

- **No PostgreSQL has run any of this.** Docker and PostgreSQL are not installed on the development machine.
  Whether PostgreSQL accepts the SQL and enforces the rules is untested.
- CI: nothing has been pushed. Python 3.10 and 3.12 have not run the new files (3.14 here).
- Without the packages the new tests are skipped, not run.

### Still to do

0. Waiting for Docker Desktop: the user is installing it (decided 9 December).
1. Run the migration on PostgreSQL 16, and add tests that need a real database.
2. Switch the server to PostgreSQL. API responses must stay the same.
3. Row locks, and the test with 20 simultaneous bid acceptances.
4. Soft delete in the server (this fixes audit defect 3).
5. SQLite to PostgreSQL copy script with row count checks.
6. Admin, backup and load-test scripts, Docker Compose, Render settings, CI with PostgreSQL, documents.
7. All tests from a clean copy.

### Found while reading the code, to settle during the switch

- **Large totals:** decided (9 December): reject. A bid, a computed-option sale and a fixed-price contract whose
  total is ₹1,000 crore or more now get `400 total_too_large` (`server/util.py`, `check_total`), tested on the
  current server. This is the one change to the API contract in P2. The message is English only, like every
  other server error message. A formula contract's total is not checked (it comes from a market price).
- Shared trip costs are stored unrounded today. They will be rounded to paise.
- The demo reset deletes lots before contracts and orders. The new foreign keys need the opposite order.
- An old database may hold references to accounts already deleted. The copy script must report them.
- Order rate and amount allow 0, not "above 0" as the audit suggested: the contract code falls back to 0 when a
  formula contract finds no market price.
- Raw queries will return `Decimal` and `datetime`. The database layer must turn them back into the numbers and
  milliseconds the API sends.
- The GitHub Pages workflow also runs the server tests. It will need the packages and a database, or deploying
  the demo will fail.
- Not added, because each changes behaviour or needs new data: unique GSTIN, KYC history, `granted_by` and
  `verified_by`, FPO and company tables, a `CHECK` on crop names.

## Also done, outside the numbered steps

| What | Commit |
|---|---|
| Three audit defects fixed (request body length, suspended farmer's lot, address behind a proxy) | `02e8907` |
| Top menu redesign | `64f1b53` |
| Six languages | `8e3de55` |

Still not verified from that work: the translations (no native reviewer), voice input with real speech, and which
client address the server records on a live host.
