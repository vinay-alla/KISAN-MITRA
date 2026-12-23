# What only you can do

Everything here needs an account, a key, money, a decision or a qualified person. The code is ready for each item, and nothing here has been done.
The wider launch checklist (operations, reviews, the first week) is [docs/LAUNCH.md](docs/LAUNCH.md).

**How to enter a key.** Run the command shown. It asks for the value, hides what you type and writes it into `.env`, which git ignores. Never paste a
key into a chat, an issue or a file in the repository. Settings that are not secret (a host name, a bucket name) can be typed into `.env` directly;
`.env.example` shows every name.

**How to check a key.** `python scripts/verify_live.py` prints one line per service: pass, fail, not sent or no key. It never prints a key and sends
no message unless you add `--sms-to` or `--email-to`. On 23 December 2026 it said "no key" for all six services.

## 1. Mandi prices (data.gov.in): free, do this first

1. Register at https://www.data.gov.in, sign in, open **My Account** and copy the API key.
2. `python scripts/set_env_key.py DATA_GOV_IN_API_KEY`
3. `python scripts/verify_live.py` should show a real onion price. Compare it with a mandi board or https://agmarknet.gov.in.
4. `python -m server.ingest` stores today's prices; `python -m server.ingest --backfill 30` adds the last 30 days.
5. Refresh the forecast. Until this is done the app keeps saying the forecast is out of date, which is true:
   ```
   pip install -r ml/requirements.txt
   python -m ml.fetch_data
   python -m ml.train_forecast
   python -m ml.evaluate
   python scripts/check_refresh.py
   python scripts/readme_results.py --keep-test-counts
   ```
   Publish the result whatever it says, including where a simple average beats the model.
6. For a weekly refresh, add the same key as the repository secret `DATA_GOV_IN_API_KEY` (GitHub: Settings, Secrets and variables, Actions).

## 2. Assistant, photo grading, crop check (Anthropic): paid per use

1. Create a key at https://console.anthropic.com and **set a monthly spending limit** there.
2. `python scripts/set_env_key.py ANTHROPIC_API_KEY`, then `python scripts/verify_live.py`.
3. Ask the assistant ten questions you know the answers to. Grade at least 20 photos whose grade you know and write down how many were right: accuracy
   has never been measured, and the app says so.

## 3. SMS codes (MSG91): paid, and takes days

1. Register the sender with a DLT operator (an Indian rule for business SMS) and get the one-time-code template approved.
2. Create an MSG91 account and add that template.
3. `python scripts/set_env_key.py MSG91_AUTH_KEY` and `python scripts/set_env_key.py MSG91_TEMPLATE_ID`; put `KM_SMS_PROVIDER=msg91` in `.env`.
4. `python scripts/verify_live.py --sms-to <your own number>` sends one real code. Check that it arrives.

## 4. Online advance (Razorpay): test mode only

1. Create an account at https://razorpay.com, switch the dashboard to **Test mode**, generate keys (they start with `rzp_test_`).
2. `python scripts/set_env_key.py KM_RAZORPAY_KEY_ID`, then the same for `KM_RAZORPAY_KEY_SECRET` and `KM_RAZORPAY_WEBHOOK_SECRET`.
3. In the dashboard add the webhook `https://<your host>/api/payments/razorpay/webhook` with that webhook secret.
4. `python scripts/verify_live.py`, then pay one advance in the app with Razorpay's published test card.
5. Do not use live keys before a lawyer has looked at holding money between two other people. The app has no refunds and no payouts.

## 5. Email codes (any SMTP provider): optional

1. In `.env`: `KM_MAIL_PROVIDER=smtp`, `KM_SMTP_HOST`, `KM_SMTP_PORT=587`, `KM_SMTP_USER`, `KM_MAIL_FROM`.
2. `python scripts/set_env_key.py KM_SMTP_PASSWORD`
3. `python scripts/verify_live.py --email-to <your own address>`

## 6. Photo storage (Amazon S3, Cloudflare R2 or similar): optional

Without it photos stay in the database, which works.

1. Create a **private** bucket and an access key that can use only that bucket.
2. In `.env`: `KM_S3_BUCKET`, `KM_S3_REGION`, and `KM_S3_ENDPOINT` for anything other than Amazon.
3. `python scripts/set_env_key.py KM_S3_ACCESS_KEY` and `python scripts/set_env_key.py KM_S3_SECRET_KEY`, then `python scripts/verify_live.py`.

## 7. A server and a domain: paid

1. A Linux server with Docker and a domain name pointing at it. On the server: `bash deploy/setup.sh` ([docs/DEPLOY.md](docs/DEPLOY.md)).
2. It writes its own secrets. Do not copy your development `.env` there.
3. **Copy `KM_DATA_KEYS` from the server's `.env` to a password manager**, not next to the database backups. Without it PAN, GSTIN and admins'
   authenticator keys cannot be read again.
4. If the database existed before migration 0008, run `VACUUM FULL kyc_applications;` once and delete old backups: both can still hold readable numbers.
5. Make yourself admin (`python scripts/make_admin.py <phone>`), open the Admin page at once, set up the authenticator app, write down the recovery codes.

## 8. People and decisions

- **Who runs this service**: a legal name, an address and a grievance officer for the privacy notice and terms.
- **A lawyer** for the notice, the terms, the contract agreement and the payment question (`js/lang/legal/`, six languages).
- **A native speaker** for each of Hindi, Marathi, Bengali, Telugu and Tamil. The translations were written with an AI assistant. Start with sign-in,
  the sell-or-hold advice, and the notice and terms.
- **An agronomist** for the 25 crop problems in `server/knowledge/crop_health.json`.
- **An outside security test** before real users.
- **"My contribution"** in [README.md](README.md): only you can write it.

## 9. Two small decisions from the last check (24 December 2026)

- **A known hole in Pillow, with no fix yet.** `bash scripts/security_scan.sh` reports CVE-2026-137940 in Pillow 13.0.0, the newest version, so the scan and
  the CI security job fail. It lets a crafted TIFF picture crash a program that uses Pillow's `ImageMath`. This app does not use it and accepts only
  JPEG, PNG and WebP; every older version has many more known holes, so going back would be worse. When a new version is out:
  `pip install -U "Pillow<14"`, run the scan again, and raise the lower limit in `requirements.txt`. If you would rather have the job pass until then, add
  `--ignore-vuln CVE-2026-137940` to the `pip_audit` line in the script; nobody has switched the warning off for you.
- **The old SQLite importer** is kept in `scripts/legacy/`, not deleted: it is the only way to read `data/kisanmitra.db` on your computer, and its tests
  would have had to go with it. If you do not need that file, delete `scripts/legacy/`, `server/tests/test_copy.py`, the SQLite comparison in
  `server/tests/test_schema.py`, and `data/kisanmitra.db*`.
