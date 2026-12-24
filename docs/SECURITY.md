# Security

What the server and the page do to protect people, what was scanned and found, and what has **not** been checked. Last scan: 24 December 2026 (`bash scripts/security_scan.sh`).

## Where it is enforced

| Area | What happens | Where |
|---|---|---|
| Passwords | PBKDF2-HMAC-SHA-256, 200,000 rounds, per-user salt, constant-time check; unknown numbers cost the same time as known ones | `server/security.py` |
| Phone codes | 6 digits, keyed hash bound to number and purpose, 5 minutes, one use, 5 guesses, limits per number and per address | `server/otp.py` |
| Email fallback | off unless a mail server is set; sign-in only (never sign-up or password reset); the address is stored only after its code is entered and needs the password to add or remove; a password reset removes it; an email code does not count as proof of the phone; the sign-in answer does not say whether an address exists; TLS required to a remote mail server | `server/mail.py`, `server/routes_otp.py` |
| Sessions | `HttpOnly`, `SameSite=Lax`, `Secure` over HTTPS cookie plus a CSRF token on every write; Bearer tokens only for scripts and other origins | `server/sessions.py` |
| Admins | after the password, a code from an authenticator app or a one-use recovery code; asked again every 12 hours; five guesses in 15 minutes; a code counts once; the key is encrypted and recovery codes are hashed in the database; only someone with the server can reset it | `server/routes_second_factor.py`, `server/totp.py` |
| PAN and GSTIN | AES-256-GCM in the database, tied to the person and the column, with keys from `KM_DATA_KEYS` that are not in the database; the database itself refuses a readable value; the server does not start without a key it needs | `server/vault.py`, migration 0008 |
| Roles | every route says who may call it; checked in one place; the contract suite asserts the rule for every route | `server/core.py`, `tests/contract/` |
| Content-security policy | the page runs under `script-src 'self'` and `style-src 'self'`: no inline script, no `eval`, no inline styles, no fonts or scripts from other hosts. With online payment on, Razorpay's hosts and inline styles are added, because its checkout needs them. API answers carry `default-src 'none'` | `page_policy` and `API_CSP` in `server/web.py`, `e2e/csp.spec.js`, `tests/strict-page.test.js` |
| Other headers | `X-Content-Type-Options`, `X-Frame-Options: DENY`, `frame-ancestors 'none'`, strict `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy: same-origin-allow-popups` (so Razorpay's window can open), `Strict-Transport-Security` only on HTTPS | `server/web.py` |
| Uploads | pictures are decoded and re-encoded (camera data such as GPS removed); KYC documents are typed by their first bytes, size-limited, owner/admin only, never given a public address; stored pictures are served with `sandbox` and `nosniff` | `server/files.py`, `routes_files.py`, `routes_kyc_docs.py` |
| Payments | money counts only after a checked signature (checkout answer or webhook, own secrets), each webhook event once, amounts matched, one paid payment per order enforced by the database; live keys refused unless `KM_RAZORPAY_LIVE=1` | `server/payments.py` |
| SQL | every value is a bound parameter. 54 built queries exist; each interpolates only table, column or condition text written in the code, or a list of `?` placeholders (reviewed one by one, see below) | all of `server/` |
| Outgoing calls | only configured http(s) addresses; a start-up check refuses `file:` and similar | `server/settings_check.py` |
| Settings | on start, unsafe combinations stop the process and list what to change (`*` as the CORS origin, short admin key or secret, half-set-up S3, Razorpay, push or SMS, live payments without a webhook secret); softer problems are warnings. Run `python -m server.settings_check` to see them | `server/settings_check.py` |
| What the web server publishes | only `index.html`, `manifest.json`, `sw.js`, `css/`, `js/`, `assets/` (not `docs/`, `server/`, tests or dotfiles; tested) | `server/web.py` |

## Scans (this machine, 24 December 2026)

| Scan | Result |
|---|---|
| `pip-audit` on `requirements.txt`, `requirements-push.txt`, `requirements-dev.txt` | **1 known, no fix published yet:** CVE-2026-137940 in Pillow 13.0.0, the newest version. A crafted TIFF can crash a program that uses Pillow's `ImageMath`. The app does not use it, and an upload meets only the JPEG, PNG and WebP parsers (`process_image` in `server/files.py`, tested). Older versions have dozens of known holes, so `requirements.txt` no longer allows them. Accepted for now, in `scripts/security_scan.sh`: only this finding is ignored, and the scan fails if `ImageMath` appears in the code; see [OWNER_TODO.md](../OWNER_TODO.md) |
| `npm audit` | 0 vulnerabilities |
| `bandit` on `server/`, `scripts/`, `ml/` (13,166 lines), medium and high | 0 high. "URL open" (B310), medium: the server's calls open a configured http(s) address that is checked at start and are marked `# nosec B310`; 2 more are in `scripts/rehearsal.py` and `scripts/chaos_check.py`, which call only this machine. 54 medium "SQL string" warnings (B608), all read again on 24 December: they interpolate names and conditions written in the code, names from the database's own catalogue, or placeholder lists, never a value or a key from a request; values are always bound |
| Secret patterns in tracked files (AWS keys, private keys, `rzp_live_`, Anthropic, Slack and GitHub tokens) and tracked `.env` files | none |

The scans are in CI (`security` job) and cover only what they know about: they do not replace a review by a person who attacks systems for a living.

## Not done, or not verified

- **No penetration test or outside review.** Everything here was checked by the people who wrote it, with tools they chose.
- **Inline styles are allowed only on a server that takes online payments.** Razorpay's checkout script writes a `<style>` block and style attributes into the page, and its payment window does not work without them. An injected `style` could change how such a page looks, but not run code. Every other server forbids them (`page_policy` in `server/web.py`).
- **The GitHub Pages demo cannot send headers**, so it runs without the policy. It holds no real accounts (demo mode only).
- **Email sign-in timing:** the answer is the same with or without an address, but sending the message takes longer than not sending it, so a patient caller could tell. Text codes have the same property.
- **`KM_ADMIN_KEY`**, if set, is a shared secret that opens every admin route without a second step. It is for scripts; leave it unset otherwise. **The first set-up of the second step** is protected by the password alone, so a new admin should do it at once. A code typed into a fake page can still be passed on while it is valid: passkeys would prevent that, and are not built.
- **No malware scan** of uploaded files. KYC **documents** (a photo of a PAN card shows the number), FSSAI and FPO registration numbers, phone numbers and names are not encrypted by the app; bucket and disk encryption depend on the host.
- **Rate limits** exist for sign-in, codes, sign-up, AI and uploads; there is no network-level protection against floods (that belongs to the host or a CDN).
- **TLS** is not done by the server: put it behind a proxy. HSTS is sent only when a request arrives as HTTPS (directly, or through a proxy you told the server to trust).
- `docs/` is no longer served by the app, but this repository is public on GitHub: anything in `docs/` is readable there.
- Razorpay's own script and window are third-party code that run in the buyer's browser while paying.

## Encrypted values

`KM_DATA_KEYS` encrypts PAN, GSTIN and admins' authenticator keys. It protects a copy of the database alone (a stolen backup, a leaked
dump, a read-only SQL hole). It does not protect against someone who controls the running server, which has to read the values.

- **Keep a copy of the key somewhere safe, and not next to the database backups.** If it is lost, these values are lost: applicants
  have to enter their numbers again, and admins set up two-step sign-in again (`scripts/make_admin.py <phone> --reset-2fa`).
- **After migration 0008** the old readable values can still be in the table's dead rows and in the write-ahead log. Run
  `VACUUM FULL kyc_applications;` once. Backups made before the migration still hold readable numbers: delete them when you no longer
  need them, or store them encrypted.
- With demo mode on and no key set, the server makes one and keeps it in the database, next to the data. That is for demos only; a real
  server refuses to start without `KM_DATA_KEYS`.

### Changing the data key

Do this if the key may have leaked, or when someone who knew it leaves. Nothing goes offline.

1. Make a new key: `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. Set `KM_DATA_KEYS=<new>,<old>` and restart every server. (With several servers running at once, first set `<old>,<new>` and restart
   them all, so that each can read what the others will write.)
3. Run `python scripts/rotate_data_key.py` (in Docker: `docker compose exec kisan-mitra python scripts/rotate_data_key.py`). It
   encrypts every value again with the new key and says when the old one is no longer needed. It can be run again.
4. Set `KM_DATA_KEYS=<new>` and restart. Keep the old key for as long as you keep backups from before the change: they need it.

If a leaked copy of the database is the reason, the numbers in that copy stay readable to whoever has it and the old key.

## Reporting a problem

Open a private security advisory on the GitHub repository, or write to the maintainer listed there. Please do not post details in a public issue first.
