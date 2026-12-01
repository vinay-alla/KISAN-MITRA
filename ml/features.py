"""Series, features and baselines. Standard library only.

Leakage rule: everything computed for a forecast made on day t (features and baselines alike) uses only
prices observed on or before t. The target is the price observed h days later; days with no reported price
are never filled in.
"""
import bisect
import math
from array import array
from collections import defaultdict

HORIZON = 14
MIN_SERIES_DAYS = 120      # a market needs this many reported days to be modelled at all
MIN_HISTORY_DAYS = 28      # ... and this much history before its first forecast origin
LAGS = (1, 3, 7, 14, 28)
WINDOWS = (7, 14, 28, 90)

FEATURE_NAMES = (['horizon', 'log_price'] + [f'lag_{k}' for k in LAGS] + [f'mean_{w}' for w in WINDOWS]
                 + ['volatility_14', 'reports_14', 'days_since_previous', 'target_weekday', 'target_year_sin', 'target_year_cos',
                    'crop_id', 'market_id'])
CATEGORICAL = ('target_weekday', 'crop_id', 'market_id')


class Series:
    """One crop in one market: strictly increasing day numbers (date.toordinal) and prices."""

    def __init__(self, crop, market, days, prices, crop_id=0, market_id=0):
        self.crop, self.market, self.days, self.prices = crop, market, days, prices
        self.crop_id, self.market_id = crop_id, market_id

    def index_at(self, day):
        """Index of the latest observation on or before `day`, or None."""
        i = bisect.bisect_right(self.days, day) - 1
        return i if i >= 0 else None

    def window(self, end_index, days_back):
        """Prices observed in the `days_back` days up to and including observation `end_index`."""
        start = bisect.bisect_left(self.days, self.days[end_index] - days_back + 1)
        return self.prices[start:end_index + 1]


def build_series(records, min_days=MIN_SERIES_DAYS):
    grouped = defaultdict(dict)
    for r in records:
        grouped[(r['crop'], r['market'])][r['date'].toordinal()] = r['modal']
    crops = sorted({c for c, _ in grouped})
    markets = sorted({m for _, m in grouped})
    out = []
    for (crop, market), by_day in sorted(grouped.items()):
        if len(by_day) < min_days:
            continue
        days = sorted(by_day)
        out.append(Series(crop, market, days, [by_day[d] for d in days], crops.index(crop), markets.index(market)))
    return out


def features(s: Series, i: int, h: int):
    t, p = s.days[i], s.prices[i]
    row = [h, math.log(p)]
    for k in LAGS:
        j = s.index_at(t - k)
        row.append(math.log(s.prices[j] / p) if j is not None else float('nan'))
    for w in WINDOWS:
        win = s.window(i, w)
        row.append(math.log(sum(win) / len(win) / p))
    win = s.window(i, 14)
    mean = sum(win) / len(win)
    row.append(math.sqrt(sum((x - mean) ** 2 for x in win) / len(win)) / mean)
    row.append(len(win))
    row.append(t - s.days[i - 1] if i else 0)
    target = t + h
    angle = 2 * math.pi * ((target % 365.2425) / 365.2425)
    row += [target % 7, math.sin(angle), math.cos(angle), s.crop_id, s.market_id]
    return row


def baselines(s: Series, i: int, h: int):
    t = s.days[i]
    weeks = (h + 6) // 7                       # the same weekday, in the latest week that is already known
    j = s.index_at(t + h - 7 * weeks)
    win = s.window(i, 7)
    return {'naive': s.prices[i], 'seasonal': s.prices[j if j is not None else i], 'ma7': sum(win) / len(win)}


BASELINES = ('naive', 'seasonal', 'ma7')


class Sample:
    """One (origin, horizon) example. Slots and a 4-byte feature array keep millions of them in memory;
    item access (s['actual']) matches the plain dictionaries used for forecasting."""
    __slots__ = ('crop', 'market', 'origin', 'target', 'h', 'price', 'actual', 'x', 'y', 'naive', 'seasonal', 'ma7')

    def __init__(self, **values):
        for name, value in values.items():
            setattr(self, name, value)

    def __getitem__(self, name):
        return getattr(self, name)

    def get(self, name, default=None):
        return getattr(self, name, default)


def samples(series_list, horizon=HORIZON):
    """Every (origin, horizon) pair whose target was actually observed."""
    for s in series_list:
        price_on = dict(zip(s.days, s.prices))
        for i, t in enumerate(s.days):
            if t - s.days[0] < MIN_HISTORY_DAYS:
                continue
            for h in range(1, horizon + 1):
                actual = price_on.get(t + h)
                if actual is None:
                    continue
                yield Sample(crop=s.crop, market=s.market, origin=t, target=t + h, h=h, price=s.prices[i], actual=actual,
                             x=array('f', features(s, i, h)), y=math.log(actual / s.prices[i]), **baselines(s, i, h))
