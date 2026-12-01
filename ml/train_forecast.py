"""Train the LightGBM price model, backtest it walk-forward against the baselines, and export forecasts.

    ml/.venv/Scripts/python -m ml.train_forecast        # Windows
    ml/.venv/bin/python -m ml.train_forecast            # macOS / Linux

Reads ml/data/prices.csv. Writes the out-of-sample predictions to ml/artifacts/ (input of ml.evaluate)
and the forecasts the server serves to server/forecasts.json. Needs ml/requirements.txt.
"""
import argparse
import csv
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

from .backtest import forecast_series, run_backtest, series_metrics
from .common import ARTIFACTS_DIR, FORECASTS_JSON, PRICES_CSV, mandi_of, read_daily, utf8_console
from .features import CATEGORICAL, FEATURE_NAMES, HORIZON, build_series, samples

PARAMS = {
    'objective': 'regression_l1', 'metric': 'l1', 'learning_rate': 0.03, 'num_leaves': 31, 'min_data_in_leaf': 100,
    'feature_fraction': 0.8, 'bagging_fraction': 0.8, 'bagging_freq': 1, 'lambda_l2': 1.0, 'seed': 42, 'deterministic': True,
    'force_row_wise': True, 'verbosity': -1,
}
SYNTHETIC_MARKER = 'SYNTHETIC'


def matrix(rows):
    """Feature rows -> float32 matrix, filled in place to avoid a temporary list of lists."""
    import numpy as np
    out = np.empty((len(rows), len(FEATURE_NAMES)), dtype=np.float32)
    for i, r in enumerate(rows):
        out[i] = r['x']
    return out


def lightgbm_fit(max_rounds=2000, patience=100, params=None):
    """Returns fit(train, valid) -> predict(samples), and remembers the last booster."""
    import lightgbm as lgb
    import numpy as np
    state = {}

    def fit(train, valid):
        common = {'feature_name': list(FEATURE_NAMES), 'categorical_feature': list(CATEGORICAL), 'free_raw_data': False}
        dtrain = lgb.Dataset(matrix(train), label=np.asarray([r['y'] for r in train]), **common)
        dvalid = lgb.Dataset(matrix(valid), label=np.asarray([r['y'] for r in valid]), reference=dtrain, **common)
        booster = lgb.train(params or PARAMS, dtrain, num_boost_round=max_rounds, valid_sets=[dvalid],
                            callbacks=[lgb.early_stopping(patience, verbose=False)])
        state['booster'] = booster
        state['rounds'] = booster.best_iteration or booster.current_iteration()
        return lambda rows: booster.predict(matrix(rows), num_iteration=booster.best_iteration or None).tolist()

    fit.state = state
    return fit


def refit_on_everything(all_samples, rounds, params=None):
    import lightgbm as lgb
    import numpy as np
    x = matrix(all_samples)
    y = np.fromiter((r['y'] for r in all_samples), dtype=np.float32, count=len(all_samples))
    booster = lgb.train(params or PARAMS, lgb.Dataset(x, label=y, feature_name=list(FEATURE_NAMES), categorical_feature=list(CATEGORICAL)),
                        num_boost_round=rounds)
    return booster, lambda rows: booster.predict(matrix(rows)).tolist()


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main(argv=None):
    utf8_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--data', default=str(PRICES_CSV))
    ap.add_argument('--artifacts', default=str(ARTIFACTS_DIR))
    ap.add_argument('--forecasts', default=str(FORECASTS_JSON))
    ap.add_argument('--source', default='Agmarknet mandi prices (data.gov.in)', help='description of where the data came from')
    ap.add_argument('--synthetic', action='store_true', help='the input is made-up test data: never publish it')
    ap.add_argument('--folds', type=int, default=5, help='5 folds of 90 days cover more than a year of seasons')
    ap.add_argument('--test-days', type=int, default=90)
    ap.add_argument('--valid-days', type=int, default=90)
    ap.add_argument('--min-series-days', type=int, default=250)
    ap.add_argument('--max-rounds', type=int, default=2000)
    args = ap.parse_args(argv)
    if args.synthetic and Path(args.forecasts).resolve() == FORECASTS_JSON.resolve():
        ap.error('refusing to publish forecasts made from synthetic data; pass --forecasts <another path>')
    if not Path(args.data).exists():
        ap.error(f'{args.data} not found. Run `python -m ml.fetch_data` first.')

    records = read_daily(args.data)
    series = build_series(records, args.min_series_days)
    if not series:
        ap.error(f'No market has at least {args.min_series_days} days of prices. Fetch a longer date range.')
    all_samples = list(samples(series))
    print(f'{len(records)} daily records, {len(series)} series, {len(all_samples)} samples')

    fit = lightgbm_fit(args.max_rounds)
    rounds_seen = []

    def tracked(train, valid):
        predict = fit(train, valid)
        rounds_seen.append(fit.state['rounds'])
        return predict

    rows, pool, methods = run_backtest(all_samples, tracked, n_folds=args.folds, test_days=args.test_days, valid_days=args.valid_days)

    out = Path(args.artifacts)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / 'predictions.csv', 'w', encoding='utf-8', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    rounds = max(50, sorted(rounds_seen)[len(rounds_seen) // 2])
    booster, predict = refit_on_everything(all_samples, rounds)
    booster.save_model(str(out / 'model.txt'))

    through = max(s.days[-1] for s in series)
    published = forecast_series(series, predict, methods, pool, series_metrics(rows), mandi_of, data_through=through)
    run = {
        'generatedAt': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'synthetic': args.synthetic,
        'source': (f'{SYNTHETIC_MARKER} test data' if args.synthetic else args.source), 'dataSha256': sha256(args.data),
        'dailyRecords': len(records), 'series': len(series), 'samples': len(all_samples),
        'dataFrom': min(r['date'] for r in records).isoformat(), 'dataThrough': date.fromordinal(through).isoformat(),
        'folds': args.folds, 'testDays': args.test_days, 'validDays': args.valid_days, 'horizonDays': HORIZON, 'finalRounds': rounds,
    }
    (out / 'run.json').write_text(json.dumps(run, indent=2), encoding='utf-8')
    Path(args.forecasts).write_text(json.dumps({
        'schema': 1, 'generatedAt': run['generatedAt'], 'dataThrough': run['dataThrough'], 'source': run['source'],
        'synthetic': args.synthetic, 'horizonDays': HORIZON, 'series': published}, indent=1), encoding='utf-8')
    print(f'Wrote {len(published)} forecast series to {args.forecasts}')
    print('Next: python -m ml.evaluate')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
