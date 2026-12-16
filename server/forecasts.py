"""Price forecasts, stored in the database and served from it.

`python -m ml.train_forecast` writes one JSON file. `import_file` checks it and stores it (`forecast_runs`,
`forecast_series`); the server only ever reads the database. The same file imported twice is stored once. The newest
run is the one served. The server never runs a model: it reports honestly when there is nothing, when the data is
synthetic test data, or when it is out of date.

The file is imported when a server starts, by the `load_forecasts` job (every few hours, so a refreshed file that
reaches the worker is picked up) and by `python scripts/import_forecasts.py`.
"""
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

from .util import now_ms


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


def parse(raw: bytes):
    """The checked document (invalid series dropped), or None if the file is not a forecast document at all."""
    try:
        doc = json.loads(raw.decode('utf-8'))
        if not isinstance(doc, dict) or doc.get('schema') != 1:
            return None
        date.fromisoformat(doc['dataThrough'])
        doc['series'] = [s for s in doc['series'] if _valid_series(s)]
        return doc
    except (KeyError, TypeError, ValueError, RecursionError, UnicodeDecodeError):
        return None


def _generated_at(doc):
    try:
        stamp = datetime.fromisoformat(str(doc.get('generatedAt')))
        return int((stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)).timestamp() * 1000)
    except ValueError:
        return now_ms()


def import_file(db, path) -> dict:
    """Stores the forecast file if it is valid and new. Returns {'imported': bool, 'reason': str, ...}."""
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return {'imported': False, 'reason': 'no_file'}
    doc = parse(raw)
    if doc is None:
        return {'imported': False, 'reason': 'invalid'}
    digest = hashlib.sha256(raw).hexdigest()
    with db.transaction() as c:
        run = c.execute('INSERT INTO forecast_runs(generated_at, data_through, source, synthetic, horizon_days, content_hash, imported_at)'
                        ' VALUES (?,?,?,?,?,?,?) ON CONFLICT (content_hash) DO NOTHING RETURNING id',
                        (_generated_at(doc), doc['dataThrough'], str(doc.get('source') or '')[:300], 1 if doc.get('synthetic') else 0,
                         doc.get('horizonDays') if isinstance(doc.get('horizonDays'), int) else None, digest, now_ms())).fetchone()
        if not run:
            return {'imported': False, 'reason': 'already_stored'}
        for s in doc['series']:
            c.execute('INSERT INTO forecast_series(run_id, crop, mandi, series_json) VALUES (?,?,?,?) ON CONFLICT DO NOTHING',
                      (run['id'], s['crop'], s['mandi'], json.dumps(s, ensure_ascii=False)))
    return {'imported': True, 'reason': 'stored', 'runId': run['id'], 'series': len(doc['series'])}


def _latest(conn):
    return conn.execute('SELECT * FROM forecast_runs ORDER BY generated_at DESC, id DESC LIMIT 1').fetchone()


def snapshot(conn, cfg, crop=None, mandi=None, today=None) -> dict:
    """`conn` is a database connection (`db.conn()`, or the one inside a transaction)."""
    run = _latest(conn)
    if run is None:
        return {'available': False, 'reason': 'no_forecast', 'series': []}
    if run['synthetic'] and not cfg.allow_synthetic_forecast:
        return {'available': False, 'reason': 'synthetic', 'series': []}
    through = date.fromisoformat(str(run['data_through']))
    age = ((today or date.today()) - through).days
    sql, args = 'SELECT series_json FROM forecast_series WHERE run_id = ?', [run['id']]
    for column, wanted in (('crop', crop), ('mandi', mandi)):
        if wanted:
            sql, args = sql + f' AND lower({column}) = lower(?)', args + [wanted]
    rows = conn.execute(sql + ' ORDER BY crop, mandi', args).fetchall()
    series = [json.loads(r['series_json']) for r in rows]
    out = {'available': bool(series), 'generatedAt': datetime.fromtimestamp(run['generated_at'] / 1000, timezone.utc).isoformat(timespec='seconds'),
           'dataThrough': through.isoformat(), 'ageDays': age, 'stale': age > cfg.forecast_max_age_days, 'source': run['source'] or None,
           'synthetic': bool(run['synthetic']), 'horizonDays': run['horizon_days'], 'series': series}
    if not series:
        out['reason'] = 'no_match'
    return out


def data_through(conn):
    """The date the newest forecast's data ends (ISO text), or None."""
    run = _latest(conn)
    return str(run['data_through']) if run else None


def is_live(conn, cfg, today=None) -> bool:
    """True when there is a current, real forecast to show. Cheap: reads the run's header and counts its series."""
    run = _latest(conn)
    if run is None or (run['synthetic'] and not cfg.allow_synthetic_forecast):
        return False
    age = ((today or date.today()) - date.fromisoformat(str(run['data_through']))).days
    has = conn.execute('SELECT 1 FROM forecast_series WHERE run_id = ? LIMIT 1', (run['id'],)).fetchone()
    return bool(has) and age <= cfg.forecast_max_age_days
