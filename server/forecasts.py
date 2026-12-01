"""Serves the precomputed price forecasts written by `python -m ml.train_forecast`.

The server never runs a model: it reads one JSON file, checks it, and reports honestly when the file is
missing, malformed, made from synthetic test data, or out of date.
"""
import json
import threading
from datetime import date
from pathlib import Path

_lock = threading.Lock()
_cache: dict = {}      # path -> ((mtime_ns, size), parsed document or None)


def _valid_point(p):
    return (isinstance(p, dict) and isinstance(p.get('date'), str)
            and all(isinstance(p.get(k), (int, float)) and not isinstance(p.get(k), bool) for k in ('price', 'low', 'high'))
            and 0 < p['low'] <= p['price'] <= p['high'])


def _valid_series(s):
    try:
        date.fromisoformat(s['lastDate'])
        return (all(isinstance(s[k], str) and s[k] for k in ('crop', 'mandi', 'method'))
                and s['lastPrice'] > 0 and bool(s['points']) and all(_valid_point(p) and date.fromisoformat(p['date']) for p in s['points']))
    except (KeyError, TypeError, ValueError):
        return False


def _parse(path: Path):
    try:
        doc = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(doc, dict) or doc.get('schema') != 1:
            return None
        date.fromisoformat(doc['dataThrough'])
        doc['series'] = [s for s in doc['series'] if _valid_series(s)]
        return doc
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        return None


def load(path):
    """The parsed forecast file (re-read when it changes on disk), or None."""
    path = Path(path)
    try:
        stat = path.stat()
    except OSError:
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)
    with _lock:
        hit = _cache.get(path)
        if not hit or hit[0] != stamp:
            hit = _cache[path] = (stamp, _parse(path))
        return hit[1]


def snapshot(cfg, crop=None, mandi=None, today=None) -> dict:
    doc = load(cfg.forecast_path)
    if doc is None:
        return {'available': False, 'reason': 'no_forecast', 'series': []}
    if doc.get('synthetic') and not cfg.allow_synthetic_forecast:
        return {'available': False, 'reason': 'synthetic', 'series': []}
    age = ((today or date.today()) - date.fromisoformat(doc['dataThrough'])).days
    series = [s for s in doc['series'] if (not crop or s['crop'].lower() == crop.lower()) and (not mandi or s['mandi'].lower() == mandi.lower())]
    out = {'available': bool(series), 'generatedAt': doc.get('generatedAt'), 'dataThrough': doc['dataThrough'], 'ageDays': age,
           'stale': age > cfg.forecast_max_age_days, 'source': doc.get('source'), 'synthetic': bool(doc.get('synthetic')),
           'horizonDays': doc.get('horizonDays'), 'series': series}
    if not series:
        out['reason'] = 'no_match'
    return out


def is_live(cfg) -> bool:
    """True when there is a current, real forecast to show."""
    s = snapshot(cfg)
    return s['available'] and not s['stale']
