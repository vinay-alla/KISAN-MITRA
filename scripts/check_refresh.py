"""Refuse to publish a forecast refresh that is worse than the one already committed.

    python scripts/check_refresh.py            # compares ml/results.json and server/forecasts.json with git HEAD

The weekly workflow fetches from a rate-limited public API. If that fetch is cut short, the model would be
trained on less data and the committed forecasts would silently get worse. Exit status 1 stops the commit.
Exit status 0 means "safe to publish" (it may still print warnings).
"""
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CROPS = ('Cotton', 'Onion', 'Soybean', 'Tomato', 'Wheat')
KEEP_AT_LEAST = 0.7        # new data must have at least this share of the previous records / series
STALE_AFTER_DAYS = 14      # warn if the newest price is older than this


def problems(new, old, forecasts, today=None):
    """Returns (errors, warnings) as lists of sentences."""
    errors, warnings = [], []
    run = new.get('run', {})
    if run.get('synthetic'):
        errors.append('the new results come from synthetic data')
    missing = [c for c in CROPS if c not in new.get('byCrop', {})]
    if missing:
        errors.append(f"the new results have no scores for: {', '.join(missing)}")
    if not forecasts.get('series'):
        errors.append('server/forecasts.json has no forecast series')
    if forecasts.get('synthetic'):
        errors.append('server/forecasts.json is marked synthetic')
    if old:
        before = old.get('run', {})
        if run.get('dataThrough', '') < before.get('dataThrough', ''):
            errors.append(f"the newest price went backwards ({run.get('dataThrough')} < {before.get('dataThrough')})")
        for key, label in (('dailyRecords', 'daily records'), ('series', 'market series')):
            if before.get(key) and run.get(key, 0) < KEEP_AT_LEAST * before[key]:
                errors.append(f"only {run.get(key, 0)} {label} against {before[key]} before: the fetch looks incomplete")
    through = run.get('dataThrough')
    if through:
        age = ((today or date.today()) - date.fromisoformat(through)).days
        if age > STALE_AFTER_DAYS:
            warnings.append(f'the newest price is {age} days old ({through}); the app will still call the forecast out of date')
    return errors, warnings


def committed(path):
    p = subprocess.run(['git', 'show', f'HEAD:{path}'], cwd=ROOT, capture_output=True, text=True, encoding='utf-8')
    return json.loads(p.stdout) if p.returncode == 0 and p.stdout.strip() else None


def main():
    new = json.loads((ROOT / 'ml' / 'results.json').read_text(encoding='utf-8'))
    forecasts = json.loads((ROOT / 'server' / 'forecasts.json').read_text(encoding='utf-8'))
    errors, warnings = problems(new, committed('ml/results.json'), forecasts)
    for w in warnings:
        print(f'::warning::{w}')
    for e in errors:
        print(f'::error::{e}')
    if errors:
        print('Not publishing this refresh.')
        return 1
    print(f"Refresh looks sound: data through {new['run']['dataThrough']}, {new['run']['dailyRecords']} records, {new['run']['series']} series.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
