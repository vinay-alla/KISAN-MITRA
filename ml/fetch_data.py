"""Collect historical mandi prices and write the cleaned daily table ml/data/prices.csv.

    python -m ml.fetch_data                      # download from data.gov.in (needs DATA_GOV_IN_API_KEY)
    python -m ml.fetch_data --since 2023-01-01
    python -m ml.fetch_data --import ml/data/raw/*.csv        # use manually downloaded CSVs instead
    python -m ml.fetch_data --import onion.csv --commodity Onion --market Lasalgaon

Raw downloads are kept in ml/data/raw/ (git-ignored). Every run rebuilds prices.csv from those files and
prints a coverage report, also saved to ml/data/coverage.json. No third-party packages needed.
"""
import argparse
import csv
import glob
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

from .common import (CROPS, DATA_DIR, FIELDS, PRICES_CSV, RAW_DIR, STATE, clean_rows, coverage, env_value, map_header,
                     parse_date, read_price_csv, utf8_console, write_daily)

# "Variety-wise Daily Market Prices Data of Commodity" on data.gov.in (Agmarknet history).
HISTORY_RESOURCE = '35985678-0d79-46b4-9ed6-6f13308a1d24'
API_COMMODITY = {'Tomato': 'Tomato', 'Onion': 'Onion', 'Wheat': 'Wheat', 'Cotton': 'Cotton', 'Soybean': 'Soyabean'}
PAGE = 1000


class FetchError(RuntimeError):
    pass


def http_json(url, *, attempts=4, timeout=60, opener=urllib.request.urlopen, sleep=time.sleep):
    for attempt in range(1, attempts + 1):
        try:
            with opener(urllib.request.Request(url, headers={'User-Agent': 'kisan-mitra-ml/1.0'}), timeout=timeout) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403):
                raise FetchError(f'data.gov.in rejected the request (HTTP {e.code}). Check that DATA_GOV_IN_API_KEY is valid.') from None
            problem = f'HTTP {e.code}'
        except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
            problem = type(e).__name__        # never include the URL: it contains the API key
        if attempt == attempts:
            raise FetchError(f'data.gov.in did not answer after {attempts} attempts ({problem}).')
        sleep(2 ** attempt)


def api_url(key, crop, offset, limit=PAGE):
    return f'https://api.data.gov.in/resource/{HISTORY_RESOURCE}?' + urllib.parse.urlencode({
        'api-key': key, 'format': 'json', 'limit': limit, 'offset': offset,
        'filters[State]': STATE, 'filters[Commodity]': API_COMMODITY[crop]})


def records_to_rows(records):
    """API records (field names vary in case and style) -> rows keyed like our CSV reader's output."""
    for rec in records:
        keys = list(rec)
        cols = map_header(keys)
        yield {f: (str(rec[keys[cols[f]]]) if f in cols else '') for f in FIELDS}


def fetch_crop(key, crop, *, since=None, max_records=None, fetch=http_json, log=print):
    rows, offset = [], 0
    while True:
        data = fetch(api_url(key, crop, offset))
        records = data.get('records') or []
        if not records:
            break
        rows.extend(records_to_rows(records))
        offset += len(records)
        total = int(data.get('total') or 0)
        log(f'  {crop}: {offset}{"/" + str(total) if total else ""} records')
        if (max_records and offset >= max_records) or (total and offset >= total):
            break
        time.sleep(0.2)
    if since:
        rows = [r for r in rows if (parse_date(r['date']) or date.min) >= since]
    return rows


def save_raw(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def build_table(files, *, commodity=None, market=None, out=PRICES_CSV, log=print):
    """Clean every raw file into one daily table. Returns the coverage dictionary."""
    rows = []
    for f in files:
        found = list(read_price_csv(f, commodity=commodity, market=market))
        log(f'  read {len(found):>7} rows from {f}')
        rows.extend(found)
    records, report = clean_rows(rows)
    if not records:
        raise FetchError(f'No usable rows after cleaning: {report}')
    write_daily(records, out)
    cov = {**coverage(records), 'cleaning': report, 'files': len(files)}
    out.with_name('coverage.json').write_text(json.dumps(cov, indent=2), encoding='utf-8')
    return cov


def print_coverage(cov, log=print):
    log('\nCleaning: ' + ', '.join(f'{k}={v}' for k, v in cov['cleaning'].items()))
    log('\nApp mandis with data:')
    for r in cov['app_mandis']:
        log(f"  {r['crop']:<8} {r['mandi']:<18} ({r['market']}): {r['days']} days, {r['from']} to {r['to']}")
    if not cov['app_mandis']:
        log('  none — check MANDI_ALIASES in ml/common.py against the market names below')
    log('\nLargest other markets (add to MANDI_ALIASES if one of these is an app mandi):')
    for r in cov['other_markets'][:15]:
        log(f"  {r['crop']:<8} {r['market']}: {r['days']} days")


NO_KEY_HELP = f"""No DATA_GOV_IN_API_KEY found (environment or .env file).

Either:
  1. Get a free key at https://www.data.gov.in/ and put this line in a file named .env in the project root:
         DATA_GOV_IN_API_KEY=your-key
  2. Or download daily price CSVs yourself and place them in ml/data/raw/ :
         source  : https://www.data.gov.in/resource/variety-wise-daily-market-prices-data-commodity
                   (or https://agmarknet.gov.in/ price reports)
         filters : State = {STATE}; commodities {', '.join(API_COMMODITY.values())}; 2-3 years
         columns : date, market, commodity, min / max / modal price (variety, grade, district optional)
     then run:  python -m ml.fetch_data --import "ml/data/raw/*.csv"
"""


def main(argv=None):
    utf8_console()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--import', dest='files', nargs='+', metavar='CSV', help='use these CSV files instead of the API')
    ap.add_argument('--commodity', help='commodity name, for CSVs that lack the column')
    ap.add_argument('--market', help='market name, for CSVs that lack the column')
    ap.add_argument('--crops', nargs='+', choices=list(CROPS), default=list(CROPS))
    ap.add_argument('--since', type=date.fromisoformat, help='drop API rows before this date (YYYY-MM-DD)')
    ap.add_argument('--max-records', type=int, help='stop each crop after this many API records (for a quick check)')
    args = ap.parse_args(argv)
    try:
        if args.files:
            files = sorted({m for pattern in args.files for m in (glob.glob(pattern) or [pattern])})
        else:
            key = env_value('DATA_GOV_IN_API_KEY')
            if not key:
                print(NO_KEY_HELP, file=sys.stderr)
                return 2
            for crop in args.crops:
                rows = fetch_crop(key, crop, since=args.since, max_records=args.max_records)
                if rows:
                    save_raw(RAW_DIR / f'api_{crop.lower()}.csv', rows)
                else:
                    print(f'  {crop}: the API returned no records for {STATE}', file=sys.stderr)
            files = sorted(str(p) for p in RAW_DIR.glob('*.csv'))
        if not files:
            print('No raw files to build from.\n\n' + NO_KEY_HELP, file=sys.stderr)
            return 2
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        cov = build_table(files, commodity=args.commodity, market=args.market)
    except (FetchError, ValueError, FileNotFoundError) as e:
        print(f'ERROR: {e}', file=sys.stderr)
        return 1
    print_coverage(cov)
    print(f'\nWrote {PRICES_CSV}. Next (with ml/requirements.txt installed): python -m ml.train_forecast')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
