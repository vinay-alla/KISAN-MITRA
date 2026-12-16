"""Scheduled price ingestion from data.gov.in into `mandi_prices`, with a record of every run.

    python -m server.ingest                 # one run now: today's prices
    python -m server.ingest --backfill 30   # the last 30 days, one request per crop and day

The daily run reads the "current daily price" resource. A backfill reads the day-by-day history resource, because the
current one only holds the latest day. Both page through the whole answer (offset and limit) and write every row
that passes `alerts.store_prices` (known crop, known market, sensible price and date). What was fetched, stored and
skipped, how many requests failed, and the newest price date seen are saved in `ingestion_runs`.

Nothing here invents a price: a request that fails adds no rows, and the app shows "no recent data" when the newest
stored price is too old (`price_status`).

NOT YET RUN AGAINST THE LIVE API. There was no data.gov.in key when this was written, so it is tested against recorded
sample responses (server/tests/test_ingest.py). The field names below are the ones the existing live code already reads
(`market`, `modal_price`, `arrival_date`), accepted in any key style, but the real answer may differ.
"""
import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import statistics
from datetime import date, timedelta

from .alerts import CROPS, store_prices, today_ist
from .util import now_ms

SOURCE = 'data.gov.in'
LIVE_RESOURCE = '9ef84268-d588-465a-a308-a864a43d0070'       # current daily price of commodities in markets
HISTORY_RESOURCE = '35985678-0d79-46b4-9ed6-6f13308a1d24'    # day-by-day history
API_COMMODITY = {'Soybean': 'Soyabean'}                      # the feed's spelling
PAGE = 500                                                   # records asked for per request
MAX_PAGES = 40                                               # never page forever, whatever the feed says
STALE_RUN_S = 3600                                           # a run still "running" after this did not finish
REQUEST_TRIES = 2


def _field(record, *names):
    """Feed records vary in key case and style (Modal_Price, modal_price, Modal Price)."""
    lowered = {re.sub(r'[^a-z]', '', str(k).lower()): v for k, v in record.items()}
    for name in names:
        key = re.sub(r'[^a-z]', '', name.lower())
        if key in lowered:
            return lowered[key]
    return None


class Counters:
    def __init__(self):
        self.requests = self.failed = 0
        self.last_error = None


def _get(url, timeout, counters):
    """The decoded JSON answer, or None after the tries are used up (counted as a failed request)."""
    for attempt in range(REQUEST_TRIES):
        counters.requests += 1
        try:
            request = urllib.request.Request(url, headers={'User-Agent': 'kisan-mitra-ingest/1.0'})
            with urllib.request.urlopen(request, timeout=timeout) as response:  # nosec B310
                return json.loads(response.read())
        except Exception as e:                 # network error, bad key, rate limit, malformed JSON
            counters.failed += 1
            counters.last_error = f'{type(e).__name__}: {str(e)[:160]}'.replace(url, '<url>')
            if attempt + 1 < REQUEST_TRIES:
                time.sleep(0.5)
    return None


def fetch_records(cfg, crop, state, day=None, counters=None, timeout=15):
    """Every record of one crop in one state, all pages. `day=None` reads the current-day resource."""
    counters = counters or Counters()
    resource = HISTORY_RESOURCE if day else LIVE_RESOURCE
    commodity = API_COMMODITY.get(crop, crop)
    out, offset = [], 0
    for _ in range(MAX_PAGES):
        params = {'api-key': cfg.mandi_api_key, 'format': 'json', 'limit': str(PAGE), 'offset': str(offset),
                  'filters[commodity]' if not day else 'filters[Commodity]': commodity,
                  'filters[state]' if not day else 'filters[State]': state}
        if day:
            params['filters[Arrival_Date]'] = day.strftime('%d/%m/%Y')
        body = _get(f'{cfg.mandi_base_url}/resource/{resource}?' + urllib.parse.urlencode(params), timeout, counters)
        records = (body or {}).get('records') if isinstance(body, dict) else None
        if not records:
            break
        out += [r for r in records if isinstance(r, dict)]
        if len(records) < PAGE:
            break
        offset += len(records)
    return out


def _normalise(crop, state, records):
    rows = []
    for r in records:
        rows.append({'crop': crop, 'state': state, 'mandi': _field(r, 'market', 'Market'), 'price': _field(r, 'modal_price', 'Modal_Price', 'modal price'),
                     'date': _field(r, 'arrival_date', 'Arrival_Date', 'arrival date')})
    return rows


def _mark_unfinished(db):
    """A worker that died mid-run leaves a 'running' row; say so instead of leaving it looking busy forever."""
    db.write("UPDATE ingestion_runs SET status = 'failed', finished_at = ?, error = 'the run did not finish (the worker stopped)'"
             " WHERE status = 'running' AND started_at < ?", (now_ms(), now_ms() - STALE_RUN_S * 1000))


def ingest(db, cfg, days=1, trigger='scheduled', today=None, fetch=fetch_records):
    """One run. Returns the finished `ingestion_runs` row as a dict, or None when there is no API key (nothing is recorded)."""
    if not cfg.mandi_api_key:
        return None
    today = today or today_ist()
    wanted = [today - timedelta(days=i) for i in range(days - 1, -1, -1)] if days > 1 or trigger == 'backfill' else [None]
    first, last = (wanted[0] or today), (wanted[-1] or today)
    _mark_unfinished(db)
    run_id = db.one("INSERT INTO ingestion_runs(source, trigger, started_at, status, first_day, last_day) VALUES (?,?,?,'running',?,?) RETURNING id",
                    (SOURCE, trigger, now_ms(), first.isoformat(), last.isoformat()))['id']
    counters, fetched, stored, error = Counters(), 0, 0, None
    try:
        for day in wanted:
            for state in cfg.ingest_states:
                for crop in CROPS:
                    records = fetch(cfg, crop, state, day, counters)
                    rows = _normalise(crop, state, records)
                    fetched += len(rows)
                    stored += store_prices(db, rows, SOURCE)
    except Exception as e:                       # a bug or a database error: the run is recorded as failed, then the job fails
        error = f'{type(e).__name__}: {str(e)[:200]}'
        raise
    finally:
        if error is None and counters.failed and counters.failed >= counters.requests:
            error = counters.last_error or 'every request failed'
        status = 'failed' if error else ('partial' if counters.failed else 'ok')
        newest = db.one('SELECT MAX(price_date) AS d FROM mandi_prices WHERE source = ?', (SOURCE,))
        db.write('UPDATE ingestion_runs SET finished_at = ?, status = ?, requests = ?, failed_requests = ?, rows_fetched = ?, rows_stored = ?,'
                 ' rows_skipped = ?, newest_price_date = ?, error = ? WHERE id = ?',
                 (now_ms(), status, counters.requests, counters.failed, fetched, stored, fetched - stored, newest['d'] if newest else None,
                  error or (counters.last_error if counters.failed else None), run_id))
    return run_dict(db.one('SELECT * FROM ingestion_runs WHERE id = ?', (run_id,)))


def run_dict(row):
    if not row:
        return None
    return {'id': row['id'], 'source': row['source'], 'trigger': row['trigger'], 'status': row['status'], 'startedAt': row['started_at'],
            'finishedAt': row['finished_at'], 'firstDay': str(row['first_day']), 'lastDay': str(row['last_day']), 'requests': row['requests'],
            'failedRequests': row['failed_requests'], 'rowsFetched': row['rows_fetched'], 'rowsStored': row['rows_stored'],
            'rowsSkipped': row['rows_skipped'], 'newestPriceDate': str(row['newest_price_date']) if row['newest_price_date'] else None,
            'error': row['error']}


# ------------------------------------------------------------------ what the app may show

def price_status(db, cfg, today=None):
    """{'newest': date or None, 'ageDays': int or None, 'fresh': bool}: is there a recent real price at all?"""
    today = today or today_ist()
    row = db.one('SELECT MAX(price_date) AS d FROM mandi_prices')
    newest = row['d'] if row else None
    newest = date.fromisoformat(str(newest)) if newest else None
    age = (today - newest).days if newest else None
    return {'newest': newest.isoformat() if newest else None, 'ageDays': age, 'fresh': age is not None and age <= cfg.price_max_age_days}


def recent_prices(db, cfg, crop, today=None):
    """The newest price of `crop` in each market, none older than `price_max_age_days`. Empty when there is no recent data."""
    today = today or today_ist()
    since = (today - timedelta(days=cfg.price_max_age_days)).isoformat()
    rows = db.all('SELECT mandi_key, mandi, price, price_date FROM mandi_prices WHERE crop = ? AND price_date >= ? AND price_date <= ? ORDER BY price_date',
                  (crop, since, (today + timedelta(days=1)).isoformat()))
    latest = {r['mandi_key']: r for r in rows}
    return sorted(({'name': r['mandi'], 'price': float(r['price']), 'date': str(r['price_date'])} for r in latest.values()), key=lambda m: -m['price'])


def price_history(db, crop, days=14, today=None):
    """Median stored price per day, oldest first. Days with no prices are left out, never filled in."""
    today = today or today_ist()
    rows = db.all('SELECT price_date, price FROM mandi_prices WHERE crop = ? AND price_date >= ? AND price_date <= ? ORDER BY price_date',
                  (crop, (today - timedelta(days=days - 1)).isoformat(), (today + timedelta(days=1)).isoformat()))
    by_day = {}
    for r in rows:
        by_day.setdefault(str(r['price_date']), []).append(float(r['price']))
    return [{'date': d, 'price': round(statistics.median(p)), 'markets': len(p)} for d, p in sorted(by_day.items())]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--backfill', type=int, metavar='DAYS', help='fetch the last DAYS days from the history resource')
    args = ap.parse_args(argv)
    from .app import App
    from .config import Config
    app = App(Config(), role='worker')
    try:
        if not app.cfg.mandi_api_key:
            raise SystemExit('DATA_GOV_IN_API_KEY is not set (put it in the git-ignored .env, never in the repository).')
        run = ingest(app.db, app.cfg, days=args.backfill or 1, trigger='backfill' if args.backfill else 'manual')
        print(json.dumps(run, indent=2, default=str))
        return 0 if run and run['status'] != 'failed' else 1
    finally:
        app.close()


if __name__ == '__main__':
    sys.exit(main())
