# Data: where prices and forecasts come from (P5)

Nothing the app shows as a price or a forecast is made up. With demo mode off (`KM_DEMO_MODE=0`) the server and the app
show prices that were fetched from data.gov.in and stored, forecasts that the model wrote, and "no recent data" when there is nothing.

## Prices

```
data.gov.in (Agmarknet)  ->  server/ingest.py  ->  mandi_prices (PostgreSQL)  ->  /api/prices, price alerts, earnings, the assistant
                               |
                               +--> ingestion_runs (one row per run: counts, newest date, error)
```

- **Resources:** today's prices `9ef84268-d588-465a-a308-a864a43d0070`, history by day `35985678-0d79-46b4-9ed6-6f13308a1d24`.
- **Schedule:** the `price_check` job, every `KM_PRICE_CHECK_MINUTES` (default 180), fetches every crop for each state in
  `KM_INGEST_STATES` (default `Maharashtra`) and then evaluates price alerts. Pages of 500 rows are read until a short page; a
  request that fails is tried twice. No key (`DATA_GOV_IN_API_KEY`) means the job stores nothing and records nothing.
- **What is stored:** a row only when the market, a price above zero and a real date (not in the future) are all there. Anything
  else is counted as `rowsSkipped`. A newer figure for the same market and day replaces the older one. Nothing is filled in or carried forward.
- **What a run records** (`GET /api/admin/ingestion`): trigger, first and last day, requests and failed requests, rows fetched /
  stored / skipped, the newest price date, status (`ok`, `partial`, `failed`) and the error text. The API key is never recorded.
  A run that was cut off (server restarted) is marked failed by the next run.
- **Backfill:** `python -m server.ingest --backfill 30` fetches the last 30 days from the history resource, one request per crop per day.
- **"No recent data":** a price older than `KM_PRICE_MAX_AGE_DAYS` (default 3) is not shown as current. `GET /api/prices?crop=`
  then says `available: false`, `reason: "no_recent_data"` and the newest date we do have, and the app shows exactly that.
  The 14-day median history leaves days with no prices out.

## Forecasts

`ml/train_forecast.py` writes `server/forecasts.json` (the weekly GitHub Action). The server stores it:

- at start-up, every 6 hours (`load_forecasts` job) and with `python scripts/import_forecasts.py`;
- once per distinct file (SHA-256 of the content); the same file again changes nothing; older runs are kept;
- `forecast_runs` holds the run (generated at, data through, source, synthetic flag), `forecast_series` one row per crop and market
  with the series exactly as the model wrote it. `GET /api/forecast` reads the newest run from the database, not the file;
- a run made from synthetic data is stored but never served unless `KM_ALLOW_SYNTHETIC_FORECAST=1` (development);
- a forecast whose newest price is older than `KM_FORECAST_MAX_AGE_DAYS` is served with `stale: true` and the app labels it "out of date".

## What demo mode off removes

| Where | With demo mode off |
|---|---|
| `GET /api/catalog` | crop names, units and order stages only: no buyers, providers, storage, mandi prices or trends |
| Bids and orders | a bid on a built-in sample listing is refused (`404 sample_listing`); an order needs a buyer's real bid (`400 offer_required`) |
| Transport and storage bookings | refused (there are no real providers yet) |
| Pools and trips | the sample ones are not created; a database that had them loses the unused ones at start-up |
| "Compare options" and the assistant's net-return tool | no estimate: the prices and costs behind it are invented |
| Assistant price tool | stored prices, then the live service, then "no recent price data" |
| Price report plausibility check | recent reports, then stored prices; with neither, the check is skipped |
| Crop health without an AI key | `503 ai_unavailable` (demo mode still returns the labelled example) |
| Front end (`js/production.js`) | sample lists, sample weather, stand-in profile values emptied; market page reads `/api/prices` |

The GitHub Pages demo has no server, so it keeps its sample data and says so.

## Not verified

- Ingestion has **not been run against the live data.gov.in service**: there was no API key. It is tested against a stand-in that
  serves responses in the documented shape (pagination, failed requests, bad rows, both resources). Field names and the date
  format (`dd/mm/yyyy`) are from the resource documentation; the first run with a real key may need small changes. Look at
  `GET /api/admin/ingestion` after it.
- Market names from the service are stored as they come; matching them to the places the app knows is by `server/places.py`'s
  normalisation only. Unmatched markets are stored and shown by name but have no distance.
- Pool closing and trip departure are not scheduled (those records are sample data).
