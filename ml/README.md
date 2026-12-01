# Price forecasting

Daily mandi price forecasts (1–14 days) for Tomato, Onion, Wheat, Cotton and Soybean in Maharashtra.
The server never runs a model: this folder produces `server/forecasts.json`, which the server serves at
`/api/forecast`.

```
python -m ml.fetch_data          ->  ml/data/prices.csv           (standard library only)
python -m ml.train_forecast      ->  ml/artifacts/, server/forecasts.json   (needs requirements.txt)
python -m ml.evaluate            ->  ml/results.json, ml/results.md
```

## Setup

Fetching, cleaning, evaluating and the tests need only Python. Training needs Python 3.12+ and:

```bash
python -m venv ml/.venv
ml/.venv/Scripts/python -m pip install -r ml/requirements.txt     # Windows
ml/.venv/bin/python -m pip install -r ml/requirements.txt         # macOS / Linux
```

## Getting data

**With an API key** (free from [data.gov.in](https://www.data.gov.in/)): put `DATA_GOV_IN_API_KEY=your-key` in
a git-ignored `.env` file in the project root, then `python -m ml.fetch_data` (add `--max-records 2000` for a
quick first check, `--since 2023-01-01` to limit the history).

**Without a key, from the pinned public copy** (the source of the committed results; about 200 MB, needs
`pyarrow`):

```bash
ml/.venv/Scripts/python -m pip install pyarrow==26.0.1
ml/.venv/Scripts/python -I ml/import_parquet.py --download
```

The files, revision and checksums are listed in [`data_sources.json`](data_sources.json). It is a third-party
copy of data.gov.in's dataset and has not been verified against it. Coverage thins out after October 2025.

**With downloaded CSVs:** put daily price files (date, market, commodity, modal price; min, max, variety,
grade and district optional) in `ml/data/raw/`, then:

```bash
python -m ml.fetch_data --import "ml/data/raw/*.csv"
python -m ml.fetch_data --import onion.csv --commodity Onion --market Lasalgaon   # if a file lacks those columns
```

Always read the **coverage report** it prints. The market spellings in `MANDI_ALIASES` (`ml/common.py`) are
unverified guesses until checked against real data; an app mandi with no data is usually a missing alias.

## Method

- **Cleaning:** Maharashtra rows for the five crops only; one price per crop, market and day (median modal price
  across varieties); rows with a modal price outside min–max are dropped; values 5x away from the *preceding*
  prices (unit mistakes) are dropped. Missing days are never filled in.
- **Baselines:** last price; same weekday in the latest known week; 7-day average.
- **Model:** LightGBM on the log price change, with lags, rolling means, volatility, reporting frequency,
  weekday and time of year; one model across all markets, horizon as a feature.
- **Testing:** five walk-forward folds of 90 days. Each is trained on earlier data, tuned on a following validation
  window, and scored on the window after that. A test fails the build if any feature can see a later price.
- **Gating:** per market, the model is used only if it beat the best baseline on *validation* data (never on
  the test window). Otherwise that baseline is published, and the app says so.
- **Error band:** the 10th–90th percentile of validation errors by crop and horizon. `results.json` reports how
  often the actual price really fell inside it.

## What the results say

See [`results.md`](results.md). Overall the model does not beat the simple baselines; it does better for some
crops. Choosing per market on a recent validation window did not help overall either. Read the numbers before
relying on the "Model forecast" label.

## Keeping it fresh

Forecasts older than `KM_FORECAST_MAX_AGE_DAYS` (default 7) are treated as stale: the app returns to its
rule-of-thumb advice. Re-run the three commands and commit `server/forecasts.json` to refresh.

`--synthetic` marks made-up test input. Such runs cannot write `server/forecasts.json` or `ml/results.json`,
and the server refuses to serve synthetic forecasts.

## Tests

```bash
python -m unittest discover -s ml/tests -t .                 # LightGBM tests are skipped if it is absent
ml/.venv/Scripts/python -m unittest discover -s ml/tests -t .
```
