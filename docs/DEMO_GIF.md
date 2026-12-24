# Recording `docs/demo.gif`

The film is made by a script that plays the farmer and the buyer in two real browser windows against a running server. Nothing in it is drawn or sped up.
Record it again whenever the screens it shows change.

```bash
# an empty database just for the recording
createdb km_demo                       # or: docker exec km-postgres createdb -U km km_demo
export KM_DATABASE_URL=postgresql+psycopg://km@127.0.0.1:5432/km_demo KM_REDIS_URL=redis://127.0.0.1:6379/3 KM_DEMO_MODE=1
alembic upgrade head
python devserver.py 8820               # leave it running; in another terminal:
node scripts/record_demo.mjs http://127.0.0.1:8820/ docs/demo.gif
```

What it shows, about 50 seconds long and under 10 MB:

| # | Window | What happens | What the viewer should notice |
|---|---|---|---|
| 1 | Farmer | signs in with **Try Demo Farmer Account** | one tap |
| 2 | Farmer | the home screen and its recommendation | net return and reasons (sample data) |
| 3 | Farmer | lists 18 quintals of cotton | a new listing in a few taps |
| 4 | Buyer | creates an account for "Demo Textiles" | a second, separate person |
| 5 | Buyer | bids ₹6,600 for 12 quintals | the farmer's lot is there |
| 6 | Farmer | does nothing: "New bid" appears | live delivery |
| 7 | Farmer | accepts the bid | an order for ₹79,200 |
| 8 | Buyer | **My Offers** shows *Accepted* | both sides agree |
| 9 | Farmer | switches to Hindi | the same app in another language |

The assistant is not in the film: without an `ANTHROPIC_API_KEY` it answers with fixed rules, and that should not be presented as the real thing.
