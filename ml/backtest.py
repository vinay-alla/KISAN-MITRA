"""Walk-forward backtest, model gating, error bands and forecast export. Standard library only; the model
is passed in as a function so this logic is testable without LightGBM.

    fit(train_samples, valid_samples) -> predict(samples) -> list of predicted log price ratios

Time layout of one fold (S = start of the test window, V = validation length, L = test length):

    train: targets <= S-V   |   validation: origins > S-V, targets <= S   |   test: S < origins <= S+L

Nothing used to fit, choose or calibrate can see a price dated after S, so test results are out of sample.
"""
import math
from collections import defaultdict
from datetime import date

from .features import BASELINES, HORIZON, baselines, features

HORIZON_BUCKETS = ((1, 3), (4, 7), (8, 14))
BAND = (0.10, 0.90)          # an 80% band
MIN_GATE_SAMPLES = 30


def folds(all_samples, n_folds=3, test_days=60, valid_days=90):
    last = max(s['target'] for s in all_samples)
    for k in range(n_folds, 0, -1):
        start = last - k * test_days
        train = [s for s in all_samples if s['target'] <= start - valid_days]
        valid = [s for s in all_samples if s['origin'] > start - valid_days and s['target'] <= start]
        test = [s for s in all_samples if start < s['origin'] <= start + test_days]
        if train and valid and test:
            yield {'fold': n_folds - k + 1, 'start': start, 'train': train, 'valid': valid, 'test': test}


def mae(pairs):
    return sum(abs(p - a) for p, a in pairs) / len(pairs)


def mape(pairs):
    return 100 * sum(abs(p - a) / a for p, a in pairs) / len(pairs)


def predicted_prices(samples_, ratios):
    return [s['price'] * math.exp(max(-1.0, min(1.0, r))) for s, r in zip(samples_, ratios)]


def choose_methods(valid, model_prices):
    """For each (crop, market): use the model only if it beat the best baseline on VALIDATION data."""
    rows = defaultdict(list)
    for s, m in zip(valid, model_prices):
        rows[(s['crop'], s['market'])].append((s, m))
    chosen = {}
    for key, items in rows.items():
        errors = {b: mae([(s[b], s['actual']) for s, _ in items]) for b in BASELINES}
        best = min(errors, key=errors.get)
        model_error = mae([(m, s['actual']) for s, m in items])
        chosen[key] = 'model' if len(items) >= MIN_GATE_SAMPLES and model_error < errors[best] else best
    return chosen


def bucket(h):
    return next((i for i, (lo, hi) in enumerate(HORIZON_BUCKETS) if lo <= h <= hi), len(HORIZON_BUCKETS) - 1)


def quantile(sorted_values, q):
    pos = q * (len(sorted_values) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def residuals(valid, prices):
    """log(actual / predicted), grouped by crop and horizon bucket (plus a crop-wide pool)."""
    out = defaultdict(list)
    for s, p in zip(valid, prices):
        r = math.log(s['actual'] / p)
        out[(s['crop'], bucket(s['h']))].append(r)
        out[(s['crop'], None)].append(r)
        out[(None, None)].append(r)
    return out


def band_for(res, crop, h):
    for key in ((crop, bucket(h)), (crop, None), (None, None)):
        values = res.get(key)
        if values and len(values) >= MIN_GATE_SAMPLES:
            v = sorted(values)
            return math.exp(min(quantile(v, BAND[0]), 0.0)), math.exp(max(quantile(v, BAND[1]), 0.0))
    return 0.8, 1.25    # too little evidence: say so with a deliberately wide band


def gated_prices(samples_, model_prices, methods):
    return [m if methods.get((s['crop'], s['market']), 'naive') == 'model' else s[methods.get((s['crop'], s['market']), 'naive')]
            for s, m in zip(samples_, model_prices)]


def run_backtest(all_samples, fit, *, n_folds=3, test_days=60, valid_days=90, log=print):
    """Returns (rows, residual_pool, latest_methods). `rows` are out-of-sample test predictions."""
    rows, pool, latest = [], defaultdict(list), {}
    for f in folds(all_samples, n_folds, test_days, valid_days):
        predict = fit(f['train'], f['valid'])
        valid_model = predicted_prices(f['valid'], predict(f['valid']))
        methods = choose_methods(f['valid'], valid_model)
        res = residuals(f['valid'], gated_prices(f['valid'], valid_model, methods))
        test_model = predicted_prices(f['test'], predict(f['test']))
        test_gated = gated_prices(f['test'], test_model, methods)
        for s, m, g in zip(f['test'], test_model, test_gated):
            lo, hi = band_for(res, s['crop'], s['h'])
            rows.append({'fold': f['fold'], 'crop': s['crop'], 'market': s['market'], 'origin': date.fromordinal(s['origin']).isoformat(),
                         'target': date.fromordinal(s['target']).isoformat(), 'h': s['h'], 'actual': s['actual'], **{b: s[b] for b in BASELINES},
                         'model': m, 'gated': g, 'low': g * lo, 'high': g * hi, 'method': methods.get((s['crop'], s['market']), 'naive')})
        for key, values in res.items():
            pool[key].extend(values)
        latest = methods
        log(f"fold {f['fold']}: train {len(f['train'])}, validation {len(f['valid'])}, test {len(f['test'])}; "
            f"model chosen for {sum(v == 'model' for v in methods.values())} of {len(methods)} series")
    if not rows:
        raise ValueError('Not enough history for a walk-forward backtest. Fetch a longer date range.')
    return rows, pool, latest


def series_metrics(rows):
    """Out-of-sample error of the chosen method and of the naive baseline for each (crop, market)."""
    grouped = defaultdict(list)
    for r in rows:
        grouped[(r['crop'], r['market'])].append(r)
    return {key: {'n': len(rs),
                  'mape': round(mape([(r['gated'], r['actual']) for r in rs]), 2),
                  'mae': round(mae([(r['gated'], r['actual']) for r in rs]), 1),
                  'naiveMape': round(mape([(r['naive'], r['actual']) for r in rs]), 2),
                  'bandCoverage': round(100 * sum(r['low'] <= r['actual'] <= r['high'] for r in rs) / len(rs), 1)}
            for key, rs in grouped.items()}


def forecast_series(series_list, predict, methods, pool, metrics, mandi_of, *, data_through, horizon=HORIZON, max_gap_days=14):
    """Forecasts for every series that maps to one of the app's mandis and has recent data."""
    out = []
    for s in series_list:
        mandi = mandi_of(s.market)
        i = len(s.days) - 1
        if not mandi or data_through - s.days[i] > max_gap_days:
            continue
        method = methods.get((s.crop, s.market))
        if method is None:
            continue                     # never validated on recent data: publish nothing rather than guess
        todo = [{'price': s.prices[i], 'x': features(s, i, h), 'h': h, 'crop': s.crop, 'market': s.market, **baselines(s, i, h)}
                for h in range(1, horizon + 1)]
        if method == 'model':
            prices = predicted_prices(todo, predict(todo))
        else:
            prices = [t[method] for t in todo]
        points = []
        for t, p in zip(todo, prices):
            lo, hi = band_for(pool, s.crop, t['h'])
            points.append({'date': date.fromordinal(s.days[i] + t['h']).isoformat(), 'price': round(p), 'low': round(p * lo), 'high': round(p * hi)})
        out.append({'crop': s.crop, 'mandi': mandi, 'market': s.market, 'method': method, 'lastDate': date.fromordinal(s.days[i]).isoformat(),
                    'lastPrice': round(s.prices[i]), 'bandLevel': round(BAND[1] - BAND[0], 2), 'backtest': metrics.get((s.crop, s.market)), 'points': points})
    return out
