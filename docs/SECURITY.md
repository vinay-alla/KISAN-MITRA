# Security

What the server and the page do to protect people, what was scanned and found, and what has **not** been checked. Last scan: 12 December 2026 (`bash scripts/security_scan.sh`).

## Where it is enforced

| Area | What happens | Where |
|---|---|---|
| Passwords | PBKDF2-HMAC-SHA-256, 200,000 rounds, per-user salt, constant-time check; unknown numbers cost the same time as known ones | `server/security.py` |
| Phone codes | 6 digits, keyed hash bound to number and purpose, 5 minutes, one use, 5 guesses, limits per number and per address | `server/otp.py` |
| Email fallback | off unless a mail server is set; sign-in only (never sign-up or password reset); the address is stored only after its code is entered and needs the password to add or remove; a password reset removes it; an email code does not count as proof of the phone; the sign-in answer does not say whether an address exists; TLS required to a remote mail server | `server/mail.py`, `server/routes_otp.py` |
| Sessions | `HttpOnly`, `SameSite=Lax`, `Secure` over HTTPS cookie plus a CSRF token on every write; Bearer tokens only for scripts and other origins | `server/sessions.py` |
| Admins | after the password, a code from an authenticator app or a one-use recovery code; asked again every 12 hours; five guesses in 15 minutes; a code counts once; the key is encrypted and recovery codes are hashed in the database; only someone with the server can reset it | `server/routes_second_factor.py`, `server/totp.py` |
| Roles | every route says who may call it; checked in one place; the contract suite asserts the rule for every route | `server/core.py`, `tests/contract/` |
| Content-security policy | the page runs under `script-src 'self' https://checkout.razorpay.com`: no inline script, no `eval`, no CDN script. Styles are built ahead of time (`css/tailwind.css`); `style-src` still allows inline `style="…"` attributes because the app writes them. API answers carry `default-src 'none'` | `server/web.py` (`PAGE_CSP`, `API_CSP`) |
| Other headers | `X-Content-Type-Options`, `X-Frame-Options: DENY`, `frame-ancestors 'none'`, strict `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy: same-origin-allow-popups` (so Razorpay's window can open), `Strict-Transport-Security` only on HTTPS | `server/web.py` |
| Uploads | pictures are decoded and re-encoded (camera data such as GPS removed); KYC documents are typed by their first bytes, size-limited, owner/admin only, never given a public address; stored pictures are served with `sandbox` and `nosniff` | `server/files.py`, `routes_files.py`, `routes_kyc_docs.py` |
| Payments | money counts only after a checked signature (checkout answer or webhook, own secrets), each webhook event once, amounts matched, one paid payment per order enforced by the database; live keys refused unless `KM_RAZORPAY_LIVE=1` | `server/payments.py` |
| SQL | every value is a bound parameter. 47 f-string queries exist; each interpolates only table or column names from constants in the code, or a list of `?` placeholders (reviewed one by one, see below) | all of `server/` |
| Outgoing calls | only configured http(s) addresses; a start-up check refuses `file:` and similar | `server/settings_check.py` |
| Settings | on start, unsafe combinations stop the process and list what to change (`*` as the CORS origin, short admin key or secret, half-set-up S3, Razorpay, push or SMS, live payments without a webhook secret); softer problems are warnings. Run `python -m server.settings_check` to see them | `server/settings_check.py` |
| What the web server publishes | only `index.html`, `manifest.json`, `sw.js`, `css/`, `js/`, `assets/` (not `docs/`, `server/`, tests or dotfiles; tested) | `server/web.py` |

## Scans (this machine, 12 December 2026)

| Scan | Result |
|---|---|
| `pip-audit` on `requirements.txt`, `requirements-push.txt`, `requirements-dev.txt` | no known vulnerabilities |
| `npm audit` | 0 vulnerabilities |
| `bandit` on `server/`, `scripts/`, `ml/` (11,280 lines), medium and high | 0 high. 9 medium "URL open" warnings (B310): each opens a configured http(s) base address, now checked at start, marked `# nosec B310`. 49 medium "SQL string" warnings (B608): reviewed (the newest two: table names read from the database's own catalogue in `scripts/restore_check.py`, and table and column names from constants in `server/privacy.py`), all interpolate code constants, catalogue names or placeholder lists, none a request value; values are always bound |
| Secret patterns in tracked files (AWS keys, private keys, `rzp_live_`, Anthropic, Slack and GitHub tokens) and tracked `.env` files | none |

The scans are in CI (`security` job) and cover only what they know about: they do not replace a review by a person who attacks systems for a living.

## Not done, or not verified

- **No penetration test or outside review.** Everything here was checked by the people who wrote it, with tools they chose.
- **Style attributes** are still allowed inline, so an injected `style` could change how a page looks (not run code). Removing every `style="…"` from the JavaScript templates is a larger change than this step.
- **The GitHub Pages demo cannot send headers**, so it runs without the policy. It holds no real accounts (demo mode only).
- **Fonts** are loaded from Google Fonts, which tells Google a visitor opened the app. Self-hosting them would remove that; not done.
- **Email sign-in timing:** the answer is the same with or without an address, but sending the message takes longer than not sending it, so a patient caller could tell. Text codes have the same property.
- **`KM_ADMIN_KEY`**, if set, is a shared secret that opens every admin route without a second step. It is for scripts; leave it unset otherwise. **The first set-up of the second step** is protected by the password alone, so a new admin should do it at once. A code typed into a fake page can still be passed on while it is valid: passkeys would prevent that, and are not built.
- **No malware scan** of uploaded files; no encryption of KYC numbers (PAN, GSTIN) in the database; bucket encryption depends on the bucket.
- **Rate limits** exist for sign-in, codes, sign-up, AI and uploads; there is no network-level protection against floods (that belongs to the host or a CDN).
- **TLS** is not done by the server: put it behind a proxy. HSTS is sent only when a request arrives as HTTPS (directly, or through a proxy you told the server to trust).
- `docs/` is no longer served by the app, but this repository is public on GitHub: anything in `docs/` is readable there.
- Razorpay's own script and window are third-party code that run in the buyer's browser while paying.

## Reporting a problem

Open a private security advisory on the GitHub repository, or write to the maintainer listed there. Please do not post details in a public issue first.
