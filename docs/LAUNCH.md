# Launch checklist

Step-by-step instructions for the accounts and keys are in [OWNER_TODO.md](../OWNER_TODO.md).

What has to be true before real farmers and buyers use Kisan Mitra, and who has to do each thing. **Everything in the first two sections needs a person**: an account, a key, a decision or a qualified reviewer. The software cannot do them, and none has been done.

Legend: ☐ not done · ☑ done and checked on this machine (where, and how, is in [PROGRESS.md](PROGRESS.md)).

## 1. Decisions and reviews only a person can make

- ☐ **Who runs this.** The privacy notice says "run by its developers, not by a registered company". Decide the operator (a company, an FPO, an institution), and put its name, address and contact in the notice, the terms, and [RUNBOOK.md](RUNBOOK.md) ("Who to tell").
- ☐ **Legal review** of `js/lang/legal/` (privacy notice and terms in six languages) against India's Digital Personal Data Protection Act, 2023 and its rules, the IT Act, and consumer-protection rules for marketplaces; the retention periods in [PRIVACY.md](PRIVACY.md); the list of recipients (Anthropic, MSG91, Razorpay, Open-Meteo, OpenStreetMap, the host). Then raise `KM_POLICY_VERSION`. The five translations were written with an AI assistant and need a native speaker as well as the lawyer.
- ☐ **Payments: legal position.** Taking an advance for a sale between two other people may need a licensed payment aggregator or an escrow arrangement; refund, payout and dispute wording must say what happens to the money. The code refuses live Razorpay keys (`KM_RAZORPAY_LIVE=1` is needed) and has **no refunds or payouts**. Decide before switching live payments on, or leave payments off.
- ☐ **A grievance and abuse process**: who reads the Grievances page and the chat reports, how fast they answer, what they may do (suspend, delete content). The admin screens exist; the staffing and the rules do not.
- ☐ **Admins**: who gets the admin role (`python scripts/make_admin.py <phone>`). Each sets up two-step sign-in on their first visit to the Admin page, which should be straight away: until then their password alone protects it. Use few, trusted people and long passwords, and leave `KM_ADMIN_KEY` unset unless a script needs it.
- ☐ **A penetration test or outside security review** (see [SECURITY.md](SECURITY.md), "Not done").

## 2. Accounts and keys (put them in the host's environment, never in the repository)

- ☐ **PostgreSQL 16** and **Redis 7** with passwords, backups switched on at the host as well, not reachable from the internet.
- ☐ **TLS** in front (Caddy file in `deploy/Caddyfile`, or the host's); `KM_TRUST_PROXY=1` with `KM_PROXY_HOPS` or `KM_CLIENT_IP_HEADER` set for that proxy; confirm in the admin audit which address is recorded.
- ☐ **MSG91** account, a DLT-registered sender and OTP template (`MSG91_AUTH_KEY`, `MSG91_TEMPLATE_ID`, `KM_SMS_PROVIDER=msg91`). **The call has never been made against MSG91.** Send a code to your own phone first.
- ☐ **data.gov.in** API key (`DATA_GOV_IN_API_KEY`). The ingestion has only run against a stand-in. Run it once, look at the admin data-health page, and compare a few prices with the mandi's own board.
- ☐ **Razorpay** test account first (`rzp_test_` keys, webhook secret, webhook URL `https://<host>/api/payments/razorpay/webhook`). **Razorpay has never been called**; pay once with a test card and watch the order. Live keys only after section 1's payment decision.
- ☐ **Object storage** (S3-compatible, private bucket, versioning on; `KM_S3_*`). Only run against a local stand-in so far; try one upload, one KYC document, one deletion.
- ☐ **Anthropic** key (`ANTHROPIC_API_KEY`) if the assistant and crop-health checks are wanted, and a spending limit on that account.
- ☐ **Web Push** keys (`python scripts/make_vapid_keys.py`).
- ☐ A **domain**, and `KM_CORS_ORIGIN` only if the page is hosted on a different origin.

## 3. Settings (the server refuses to start with the dangerous ones and warns about the rest: `python -m server.settings_check`)

- ☐ `KM_DEMO_MODE=0` (the image already sets it), `KM_REQUIRE_CONSENT=1` and `KM_LOG_FORMAT=json` (the image sets both).
- ☐ `KM_DATA_KEYS` (32+ characters; `deploy/setup.sh` makes it). Store a copy somewhere other than the database backups: without it PAN, GSTIN and authenticator keys cannot be read again, and next to a backup it protects nothing.
- ☐ `KM_SECRET` (32+ characters) and `KM_ADMIN_KEY` (24+, or unset), `KM_METRICS_TOKEN` (24+) if metrics are wanted.
- ☐ `python scripts/verify_live.py` on the host: every service you use says pass.
- ☐ Read every warning the check prints and decide on each.
- ☐ Remove the demo accounts if the database ever had demo mode on (`scripts/make_admin.py` is for real accounts only).

## 4. Operations

- ☑ Backup and **restore tested** on this machine (`scripts/backup.py`, `scripts/restore_check.py`, `server/tests/test_backup_restore.py`). ☐ Schedule the backup on the host; ☐ run the restore check against the host's own database once; ☐ keep backups encrypted and set a retention period.
- ☐ Alerts on `/readyz`, 5xx counts, `km_outbox_dead` ([RUNBOOK.md](RUNBOOK.md)); ☐ someone is on call and knows where the runbook is.
- ☑ Failure behaviour measured: [CHAOS.md](CHAOS.md) (Redis, PostgreSQL and the server process; one machine). ☐ Repeat on the real host.
- ☑ Load measured on a development machine: [PERFORMANCE.md](PERFORMANCE.md). ☐ **Not measured on the hosting you will choose.** Small plans may be slower than the targets you want; repeat `python -m server.loadtest` there.
- ☐ A way to deploy a fix and go back ([RUNBOOK.md](RUNBOOK.md), "Deploying a change").
- ☐ The `docs/` folder and `PRODUCTION_PLAN.md` list known defects and are public on GitHub. Decide what stays public.

## 5. Checks to run once on the final commit

- ☑ Server, contract, front-end, type and browser tests on this machine (counts in the README and PROGRESS.md).
- ☑ `bash scripts/clean_copy_check.sh <commit>`: the same, in a fresh checkout of the commit, which proves nothing depends on files that are only on one machine. 16 December 2026, merged `main` (40d0fe8): server 636, contract (five passes), ML 36, front end 314, types clean; the 28 browser tests passed on the same code in the working folder.
- ☑ CI green on GitHub: every check on pull requests 1 to 4 and on `main` (17 December 2026), including the job that runs `deploy/setup.sh` on Linux with HTTPS. ☐ Not yet run on your own server.
- ☑ Real-mode rehearsal on this machine (24 December 2026): `python scripts/rehearsal.py --database <an empty database> --redis <an unused Redis database>`: demo mode off, consent and phone codes required, web server, worker and scheduler; two sign-ups, a lot, a bid delivered live, the order to the end, data download, deletion. 32 checks passed. Codes went to a file, not SMS; no AI or price keys. ☐ Repeat on the real host with a real SMS sender.
- ☑ `bash scripts/security_scan.sh` (24 December 2026): passes with **one accepted finding**, a known hole in Pillow 13.0.0 that has no fix yet and that the app does not reach ([SECURITY.md](SECURITY.md)). No vulnerable npm package, no committed secrets, 0 high-severity findings. Remove the exception when Pillow has a new version.
- ☐ A person who did not write it signs up as a farmer, lists a lot, and a second person bids, on the real host, with a real phone. Watch the logs while they do.

## 6. What the first week should include

- Read the logs and the grievances every day. Expect problems no test found.
- Start with few people (one FPO, one buyer group) and a low advance, or none.
- Keep the GitHub Pages demo labelled as a demo; do not point real users at it.
