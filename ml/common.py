"""Shared names, paths, parsing and cleaning for mandi price data. Standard library only."""
import csv
import os
import re
import statistics
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / 'ml' / 'data'
RAW_DIR = DATA_DIR / 'raw'
PRICES_CSV = DATA_DIR / 'prices.csv'
ARTIFACTS_DIR = ROOT / 'ml' / 'artifacts'
FORECASTS_JSON = ROOT / 'server' / 'forecasts.json'
RESULTS_JSON = ROOT / 'ml' / 'results.json'
RESULTS_MD = ROOT / 'ml' / 'results.md'

STATE = 'Maharashtra'
# App crop name -> spellings used by Agmarknet.
CROPS = {
    'Tomato': ('tomato',),
    'Onion': ('onion',),
    'Wheat': ('wheat',),
    'Cotton': ('cotton',),
    'Soybean': ('soyabean', 'soybean', 'soya bean'),
}
# App mandi name -> normalised Agmarknet market names (first match wins). These spellings are a best
# guess until checked against real downloads: `fetch_data` prints a coverage report listing every
# market it saw, so wrong or missing aliases are easy to spot and add here.
MANDI_ALIASES = {
    'Lasalgaon Mandi': ('lasalgaon',),
    'Niphad Mandi': ('lasalgaon niphad', 'niphad'),
    'Pimpalgaon Market': ('pimpalgaon', 'pimpalgaon baswant'),
    'Nashik APMC': ('nashik', 'nasik'),
    'Pune Market Yard': ('pune',),
    'Malegaon Mandi': ('malegaon',),
    'Amravati Mandi': ('amravati', 'amarawati', 'amarvati'),
}
FIELDS = ('date', 'state', 'district', 'market', 'commodity', 'variety', 'grade', 'min_price', 'max_price', 'modal_price')


def norm(text) -> str:
    """'Lasalgaon(Niphad) APMC' -> 'lasalgaon niphad'."""
    words = re.sub(r'[^a-z0-9]+', ' ', str(text or '').lower()).split()
    return ' '.join(w for w in words if w not in ('apmc', 'market', 'mandi'))


def canonical_market(name) -> str:
    """One spelling per market. The source renamed many markets late in 2025 ("Lasalgaon" became
    "Lasalgaon APMC"), which would otherwise split each price history into two short ones."""
    s = re.sub(r'(?i)\bapmc\b', ' ', str(name or ''))
    return ' '.join(s.split()).strip(' -,')


def crop_of(commodity: str):
    n = norm(commodity)
    for crop, names in CROPS.items():
        if n in names or any(n.startswith(x + ' ') for x in names):
            # "Onion Green", "Wheat Atta" etc. are different products from the traded crop.
            rest = n.split()[1:]
            if any(w in ('green', 'atta', 'flour', 'seed', 'seeds', 'oil', 'cake', 'waste') for w in rest):
                return None
            return crop
    return None


def mandi_of(market: str):
    n = norm(market)
    for mandi, aliases in MANDI_ALIASES.items():
        if n in aliases:
            return mandi
    return None


DATE_FORMATS = ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d %b %Y', '%d-%b-%Y', '%d-%b-%y', '%d %B %Y', '%Y-%m-%dT%H:%M:%S')


def parse_date(text):
    s = str(text or '').strip()
    for fmt in DATE_FORMATS:
        try:
            d = datetime.strptime(s, fmt).date()
        except ValueError:
            continue
        return d if date(2000, 1, 1) <= d <= date.today() else None
    return None


def parse_price(text):
    s = str(text or '').replace(',', '').replace('₹', '').strip()
    try:
        v = float(s)
    except ValueError:
        return None
    return v if 0 < v < 10_000_000 else None


def map_header(header):
    """Column index for each field, tolerating the API's and Agmarknet's different header spellings."""
    found = {}
    for i, raw in enumerate(header):
        h = re.sub(r'[^a-z]+', '', str(raw).lower().replace('x0020', ''))
        if 'modal' in h:
            key = 'modal_price'
        elif 'price' in h and 'min' in h:
            key = 'min_price'
        elif 'price' in h and 'max' in h:
            key = 'max_price'
        elif 'date' in h:
            key = 'date'
        elif 'district' in h:
            key = 'district'
        elif 'market' in h:
            key = 'market'
        elif 'commodity' in h and 'code' not in h:
            key = 'commodity'
        elif 'variety' in h:
            key = 'variety'
        elif 'grade' in h:
            key = 'grade'
        elif 'state' in h:
            key = 'state'
        else:
            continue
        found.setdefault(key, i)
    return found


def read_price_csv(path, *, commodity=None, market=None, state=STATE):
    """Read one downloaded CSV. Agmarknet reports often start with title lines and omit columns that are
    constant for the whole report, so the header row is located and missing values can be supplied."""
    path = Path(path)
    with open(path, encoding='utf-8-sig', errors='replace', newline='') as fh:
        rows = list(csv.reader(fh))
    header_at = next((i for i, r in enumerate(rows[:30]) if 'modal_price' in map_header(r) and 'date' in map_header(r)), None)
    if header_at is None:
        raise ValueError(f'{path.name}: no header row with a date column and a modal price column was found.')
    cols = map_header(rows[header_at])
    defaults = {'commodity': commodity, 'market': market, 'state': state}
    for need in ('commodity', 'market'):
        if need not in cols and not defaults[need]:
            raise ValueError(f'{path.name}: no {need} column. Pass --{need} "<name>" for this file.')
    for r in rows[header_at + 1:]:
        if not any(c.strip() for c in r):
            continue
        yield {f: (r[cols[f]].strip() if f in cols and cols[f] < len(r) else defaults.get(f) or '') for f in FIELDS}


def clean_rows(rows):
    """Normalise raw records. Returns (records, report) where report counts every dropped row by reason."""
    report = defaultdict(int)
    grouped = defaultdict(list)
    for r in rows:
        report['read'] += 1
        state = norm(r.get('state'))
        if state and state != norm(STATE):
            report['other_state'] += 1
            continue
        crop = crop_of(r.get('commodity'))
        if not crop:
            report['other_commodity'] += 1
            continue
        day = parse_date(r.get('date'))
        if not day:
            report['bad_date'] += 1
            continue
        modal = parse_price(r.get('modal_price'))
        if modal is None:
            report['bad_price'] += 1
            continue
        lo, hi = parse_price(r.get('min_price')), parse_price(r.get('max_price'))
        if lo and hi and not lo * 0.99 <= modal <= hi * 1.01:
            report['modal_outside_min_max'] += 1
            continue
        market = canonical_market(r.get('market'))
        if not market:
            report['no_market'] += 1
            continue
        variety = ' '.join(str(r.get('variety') or '').split())
        grouped[(crop, norm(market), day)].append((modal, lo, hi, market, ' '.join(str(r.get('district') or '').split()), variety))
    # One price per crop, market and day: the median across varieties/grades (and across duplicate downloads).
    daily = []
    for (crop, _, day), items in grouped.items():
        unique = list({(i[0], i[1], i[2], i[5]): i for i in items}.values())
        report['duplicates_removed'] += len(items) - len(unique)
        daily.append({'date': day, 'crop': crop, 'market': unique[0][3], 'district': unique[0][4],
                      'modal': float(statistics.median(i[0] for i in unique)), 'varieties': len(unique)})
    daily.sort(key=lambda d: (d['crop'], norm(d['market']), d['date']))
    kept = drop_unit_errors(daily, report)
    report['daily_records'] = len(kept)
    return kept, dict(report)


def drop_unit_errors(daily, report, window=15, factor=5.0):
    """Remove prices that are wildly off (typically entered per kg or per tonne). Each price is compared only
    with EARLIER prices in the same series, so cleaning never looks into the future."""
    kept, history = [], defaultdict(list)
    for d in daily:
        past = history[(d['crop'], norm(d['market']))]
        if len(past) >= 5:
            ref = statistics.median(past[-window:])
            if not ref / factor <= d['modal'] <= ref * factor:
                report['unit_error_outliers'] += 1
                continue
        past.append(d['modal'])
        kept.append(d)
    return kept


def write_daily(records, path=PRICES_CSV):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['date', 'crop', 'market', 'district', 'modal', 'varieties'])
        for d in records:
            w.writerow([d['date'].isoformat(), d['crop'], d['market'], d['district'], f"{d['modal']:.2f}", d['varieties']])


def read_daily(path=PRICES_CSV):
    with open(path, encoding='utf-8', newline='') as fh:
        return [{'date': date.fromisoformat(r['date']), 'crop': r['crop'], 'market': r['market'], 'district': r['district'],
                 'modal': float(r['modal']), 'varieties': int(r['varieties'])} for r in csv.DictReader(fh)]


def coverage(records):
    """Per crop and app mandi: how many days of data, and the date range. Also lists unmapped markets."""
    by = defaultdict(list)
    for d in records:
        by[(d['crop'], d['market'])].append(d['date'])
    mapped, unmapped = [], []
    for (crop, market), days in sorted(by.items()):
        row = {'crop': crop, 'market': market, 'mandi': mandi_of(market), 'days': len(days), 'from': min(days).isoformat(), 'to': max(days).isoformat()}
        (mapped if row['mandi'] else unmapped).append(row)
    return {'app_mandis': mapped, 'other_markets': sorted(unmapped, key=lambda r: -r['days'])}


def utf8_console():
    """Windows consoles default to a legacy code page that cannot print ₹; switch the CLI output to UTF-8."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, 'reconfigure', None)
        if reconfigure:
            reconfigure(encoding='utf-8', errors='replace')


def env_value(name):
    """An environment variable, falling back to a git-ignored .env file in the project root."""
    if os.environ.get(name):
        return os.environ[name].strip()
    env = ROOT / '.env'
    if env.exists():
        for line in env.read_text(encoding='utf-8-sig').splitlines():
            m = re.match(r'^\s*(?:export\s+)?' + re.escape(name) + r'\s*=\s*(.*?)\s*$', line)
            if m:
                return m.group(1).strip().strip('"\'')
    return ''
