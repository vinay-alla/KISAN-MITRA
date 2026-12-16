# API contract tests

These record what the **current** server accepts and answers on every route, so that a rewrite can be checked
against it. They talk to a running server over HTTP. The tests need only the Python standard library (one helper also uses `psycopg` to move a
delivery window); `run_local.py` boots the server on PostgreSQL 16, so it needs `pip install -r requirements.txt` and a database (`KM_TEST_DATABASE_URL`).

```bash
python tests/contract/run_local.py            # boot a throwaway server, compare with snapshots.json
python tests/contract/run_local.py --record   # rewrite snapshots.json from this server
```

Against a server you started yourself (use a **fresh database**; the tests create accounts and data):

```bash
KM_CONTRACT_BASE_URL=http://127.0.0.1:8800 python -m unittest discover -s tests/contract
```

| Variable | Needed for |
|---|---|
| `KM_CONTRACT_BASE_URL` | everything; without it all tests are skipped |
| `KM_CONTRACT_ADMIN_PHONE`, `KM_CONTRACT_ADMIN_PASSWORD` | admin routes and anything that loads prices (an account you gave the admin role with `scripts/make_admin.py`) |
| `KM_CONTRACT_ADMIN_KEY` | the `X-Admin-Key` case |
| `KM_CONTRACT_STUBS=1`, `KM_CONTRACT_PUSH_ENDPOINT` | success shapes of AI, live price and push routes; the server must point at the stand-ins in `stubs.py` |
| `KM_CONTRACT_DATABASE_URL`, `KM_CONTRACT_DB_SCHEMA` | contract claim and dispute cases, which need a delivery window moved into the past: the server's PostgreSQL (and schema, if it uses one). Skipped without it |
| `KM_CONTRACT_RECORD=1` | record instead of compare |

The server needs `KM_REGISTER_LIMIT=100000` and runs in both modes: `run_local.py` makes four passes (stand-in services or none, demo mode on or off). Cases that need the built-in sample catalogue are marked `@demo_only` and run only with demo mode on (that is the contract the app had before P5, unchanged); `test_production.py` holds the cases for demo mode off. `--add` records new cases and still compares every recorded one.

## What is compared

For each case (`METHOD /path [case]` in `snapshots.json`): the status, content type, `Cache-Control`, whether
`X-Request-Id` and `Retry-After` are present, the error code, and the **shape** of the body (field names and
JSON types). For each protected route, an `[access]` entry holds who is refused and with which code. Values are
not compared, apart from those listed here. A new, missing or retyped field fails.

- `routes.py` lists every route and who may call it. While `server/` exists, a test fails if the two differ.
- `test_contract.py` has the cases route by route; `test_populated.py` repeats routes with the optional parts
  filled in, so that fields which are usually `null` still have a type on record.

## What is not covered

- Business rules, calculations and wording. `server/tests/` covers those and must be ported with the rewrite.
- Success shapes of AI, price and push routes come from **local stand-ins**, never the real services.
- `POST /grievances/{id}/advance` is recorded only with demo mode off (it answers `403`).
- Static file serving, CORS headers, and every error code a route can return.
- `KM_CONTRACT_DATABASE_URL` writes to the server's PostgreSQL directly (`backdate_contract` in `harness.py`).

## When the contract is changed on purpose

Record again and review the diff of `snapshots.json` in the same commit as the change, with the reason.

### Changed on purpose in P6 (phone codes, cookie sessions, onboarding, KYC documents)

All additive; no recorded field was removed or retyped.

- New routes: `POST /api/auth/otp/request`, `POST /api/auth/otp/verify`, `POST /api/auth/password/reset`, `POST /api/me/onboarding`,
  `POST /api/me/phone/request`, `POST /api/me/phone/verify`, `GET|POST /api/kyc/documents`, `GET|DELETE /api/kyc/documents/{id}`,
  `GET /api/admin/kyc/{id}/documents`, `GET /api/admin/kyc/documents/{id}`.
- New fields: `user.phoneVerified` and `user.onboarded` (every answer that carries a user); `features.otp`, `features.otpRequired` and
  `features.cookieSessions` on `/api/health`; `documents` and `phoneVerified` on each application of `GET /api/admin/kyc`.
- New request fields: `proof` on register (the result of a verified code), `session: "cookie"` on register, login and `otp/verify`
  (the answer then has no `token`; the session is in an `HttpOnly` cookie and writes need `X-CSRF-Token`).
- New behaviour with demo mode off only (`require_otp` is on by default then): registering without a proof is `400 phone_not_verified` (or
  `503 otp_unavailable` when the server has no way to send a code); `PUT /api/kyc` without an attached document is `409 documents_required`.
  The four passes sign people up through a real code: the server writes each code to a file (`KM_SMS_PROVIDER=file`, development only) that the harness reads.
- `snapshots.json` was re-recorded with `--record`; the two push entries (recorded where `cryptography` is installed) were kept from the previous file.
