# Deploying Kisan Mitra

One container serves the app, the API and the SQLite database. The steps below need your own accounts; nothing
here can be done without your sign-in.

## What you need

| Item | Needed for | Where |
|---|---|---|
| A [Render](https://render.com) account (or any Docker host) | the live full-stack link | render.com |
| `ANTHROPIC_API_KEY` | the assistant and photo grading (optional) | [console.anthropic.com](https://console.anthropic.com) |
| `DATA_GOV_IN_API_KEY` | live prices and fresh forecasts (optional) | [data.gov.in](https://www.data.gov.in/) |

Without the keys the app still works: the assistant answers from built-in rules, grading is a labelled demo
estimate, prices are labelled samples and old forecasts are shown as out of date.

## A. Render (blueprint)

1. Push the repository to GitHub.
2. In Render: **New → Blueprint**, choose the repository. Render reads [`render.yaml`](../render.yaml).
3. When asked, enter `ANTHROPIC_API_KEY` (or leave it empty). `KM_SECRET` and `KM_ADMIN_KEY` are generated.
4. To add live prices, add `DATA_GOV_IN_API_KEY` under the service's **Environment**.
5. Wait for the deploy, then open `https://<your-service>.onrender.com/api/health`. Check `features`.
6. Open the root URL and press **Try Demo Farmer Account**.

**Cost:** the blueprint asks for a paid instance with a 1 GB disk so the database survives restarts. Check
current pricing before confirming. To try it on a free instance, delete the `disk:` block and set `plan: free`;
data then resets on every restart (the demo data is re-seeded automatically).

## B. Any Linux server with Docker

```bash
git clone https://github.com/vinay-alla/KISAN-MITRA.git && cd KISAN-MITRA
cp .env.example .env          # edit: keys, KM_ADMIN_KEY, DOMAIN, KM_TRUST_PROXY=1, KM_BIND=127.0.0.1
docker compose --profile tls up -d --build      # Caddy obtains HTTPS certificates for $DOMAIN
```

Point your domain's DNS at the server first. Without a domain, `docker compose up -d --build` serves port 8800;
leave `KM_TRUST_PROXY=0` and `KM_BIND` unset in that case.

## Environment variables

See the table in [API.md](API.md#configuration). The ones that matter for a public deployment:

| Variable | Suggested | Why |
|---|---|---|
| `KM_DEMO_MODE` | `1` for a portfolio demo, `0` for real users | seeds locked demo accounts, enables the grievance simulator |
| `KM_DEMO_RESET_HOURS` | `24` | clears what visitors did to the demo accounts |
| `KM_TRUST_PROXY` | `1` behind Render or Caddy, else `0` | rate limits see real client addresses |
| `KM_CLIENT_IP_HEADER` | `CF-Connecting-IP` on Render, unset with Caddy | where the proxy puts the caller's address |
| `KM_ADMIN_KEY` | long random value, or unset | lets scripts call `/api/admin/*`; leave unset if only people use the admin panel |
| `ANTHROPIC_API_KEY`, `KM_AI_PER_HOUR` | your key, `30` | the AI costs money per request; the quota is per user, so watch your usage |

## Making someone an admin

Have them register in the app, then run this where the database is (a shell on the server):

```bash
python scripts/make_admin.py <their phone number>
```

It uses `KM_DB_PATH`, like the server. `--revoke` takes the role away. The **Admin** page appears in their
menu after the app next syncs.

## Price alerts and push notifications

Alerts need prices: set `DATA_GOV_IN_API_KEY`, or load them through `POST /api/admin/mandi-prices`. For
notifications while the app is closed, run `python scripts/make_vapid_keys.py` once and add the three
`KM_VAPID_*` values to the service (the Docker image already includes the one package push needs). The
background check only runs while the server is awake, so a free tier that sleeps will check late.

## Keeping forecasts fresh

Forecasts older than seven days are shown as out of date. With a data.gov.in key:

1. GitHub → repository **Settings → Secrets and variables → Actions** → new secret `DATA_GOV_IN_API_KEY`.
2. **Actions → Refresh forecasts → Run workflow** (it also runs weekly). It fetches, trains, evaluates and
   commits `server/forecasts.json` and the results; Render redeploys on the commit.

Before committing, `scripts/check_refresh.py` refuses a refresh that lost crops, lost most of the series, or
whose data is more than 14 days old, so a bad API day cannot overwrite good forecasts. Without the secret the
run is green but shows a warning and changes nothing.

This workflow has not been run yet: the historical API's fields are only tested against a mock until a key
exists, so check the first run by hand. The same key, set on the web service, also switches the market page's
price cards and 7-day chart from labelled sample data to live prices.

## GitHub Pages (static demo)

**Settings → Pages → Build and deployment → Source: GitHub Actions**, then re-run the "Deploy to GitHub Pages"
workflow. Pages has no backend, so the app runs in its browser-only mode.

## After deploying

- Put the live URL at the top of the README (`<!-- TODO(owner): live link -->`).
- Back up the database: `python scripts/backup.py --db /data/kisanmitra.db --out /data/backups`.
- Read pilot feedback: `curl -H "X-Admin-Key: $KM_ADMIN_KEY" https://<host>/api/admin/feedback`.
