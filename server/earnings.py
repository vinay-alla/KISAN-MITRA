"""The sums behind "My earnings". Every figure comes from orders, reported mandi prices and pool contributions.

Definitions (also in docs/API.md):
  paid      the farmer confirmed payment (the order's final stage). Totals count only these.
  pending   every other order: agreed, possibly delivered, money not confirmed.
  market    a sale's rate against the average of the mandi prices reported for that crop on the same day:
            the day the price was agreed, or for a forward contract the delivery day.
"""
import json
from datetime import datetime

from .alerts import IST
from .net_returns import options
from .seed import catalogue
from .util import now_ms


def day_of(ms):
    return datetime.fromtimestamp(ms / 1000, IST).date().isoformat()


def _money(value):
    return round(value + 0.0, 2)


def paid_stage():
    return len(catalogue()['orderStages']) - 1


# ------------------------------------------------------------------ the sales themselves

def sales(db, column, user_id):
    """The user's orders as farmer ('farmer_id') or buyer ('buyer_id'), newest first."""
    other = 'buyer_id' if column == 'farmer_id' else 'farmer_id'
    rows = db.all(
        'SELECT o.*, u.full_name AS other_name, u.company AS other_company, c.delivered_on, c.provisional, c.id AS contract_id,'
        ' (SELECT MAX(at) FROM order_events e WHERE e.order_id = o.id AND e.stage = ?) AS paid_at'
        f' FROM orders o LEFT JOIN users u ON u.id = o.{other} LEFT JOIN contracts c ON c.order_id = o.id'
        f' WHERE o.{column} = ? AND o.deleted_at IS NULL ORDER BY o.created_at DESC, o.id', (paid_stage(), user_id))
    out = []
    for r in rows:
        paid = r['stage'] >= paid_stage()
        if column == 'farmer_id':
            party = r['buyer_name']
        else:
            party = r['other_name'] or '—'
        price_day = r['delivered_on'] if r['contract_id'] else day_of(r['created_at'])
        out.append({
            'id': r['id'], 'crop': r['crop'], 'quantity': r['quantity'], 'rate': r['rate'], 'amount': r['amount'],
            'party': party, 'stage': r['stage'], 'paid': paid, 'agreedOn': day_of(r['created_at']),
            'paidOn': day_of(r['paid_at'] or r['updated_at']) if paid else None,
            'priceDay': None if r['provisional'] else price_day, 'provisional': bool(r['provisional']), 'contractId': r['contract_id'],
        })
    return out


def totals(items):
    amount = sum(s['amount'] for s in items)
    quantity = sum(s['quantity'] for s in items)
    return {'amount': _money(amount), 'quantity': _money(quantity), 'sales': len(items),
            'averageRate': _money(amount / quantity) if quantity else None}


def grouped(items, key, name):
    """[{name, amount, quantity, sales, averageRate}], biggest amount first."""
    groups = {}
    for s in items:
        groups.setdefault(key(s), []).append(s)
    return sorted(({name: k, **totals(v)} for k, v in groups.items()), key=lambda g: (-g['amount'], g[name]))


def monthly(items):
    """Paid sales by the month the money was confirmed, oldest first."""
    return sorted(grouped(items, lambda s: s['paidOn'][:7], 'month'), key=lambda g: g['month'])


# ------------------------------------------------------------------ did I beat the market?

def mandi_average(db, crop, day, cache):
    if (crop, day) not in cache:
        row = db.one('SELECT AVG(price) AS price, COUNT(*) AS markets FROM mandi_prices WHERE crop = ? AND price_date = ?', (crop, day))
        cache[crop, day] = (row['price'], row['markets']) if row['markets'] else None
    return cache[crop, day]


def _versus(items):
    """Quantity-weighted, so a large sale counts for more than a small one."""
    quantity = sum(s['quantity'] for s in items)
    received = sum(s['rate'] * s['quantity'] for s in items) / quantity
    market = sum(s['mandiAverage'] * s['quantity'] for s in items) / quantity
    return {'compared': len(items), 'quantity': _money(quantity), 'received': _money(received), 'mandiAverage': _money(market),
            'difference': _money((received - market) * quantity), 'diffPct': round((received - market) / market * 100, 1)}


def market_comparison(db, items):
    """Adds mandiAverage/markets to each sale that has a same-day price, and summarises those."""
    cache, compared = {}, []
    for s in items:
        found = mandi_average(db, s['crop'], s['priceDay'], cache) if s['priceDay'] and s['rate'] > 0 else None
        s['mandiAverage'] = _money(found[0]) if found else None
        s['markets'] = found[1] if found else 0
        if found and s['quantity'] > 0:
            compared.append(s)
    by_crop = {}
    for s in compared:
        by_crop.setdefault(s['crop'], []).append(s)
    return {'of': len(items), **(_versus(compared) if compared else {'compared': 0}),
            'byCrop': [{'crop': crop, **_versus(v)} for crop, v in sorted(by_crop.items())]}


# ------------------------------------------------------------------ choices from the net-return list

def record_choice(conn, order_id, farmer_id, crop, grade, option_id, quantity, cfg):
    """When a farmer picks from "Compare Options", note how it compared with the nearest mandi, using the same
    estimates they were shown. Nothing is recorded for a buyer's bid: its transport cost is not known."""
    listed = options(crop, grade, cfg)
    chosen = next((o for o in listed if o['id'] == option_id), None)
    mandis = [o for o in listed if o['id'].startswith('mandi-')]
    if not chosen or not mandis:
        return
    nearest = min(mandis, key=lambda o: o['transport'])
    conn.execute('INSERT INTO sale_choices(order_id, farmer_id, chosen_net, baseline_net, baseline_label, quantity, created_at)'
                 ' VALUES (?,?,?,?,?,?,?) ON CONFLICT(order_id) DO UPDATE SET farmer_id = excluded.farmer_id, chosen_net = excluded.chosen_net,'
                 ' baseline_net = excluded.baseline_net, baseline_label = excluded.baseline_label, quantity = excluded.quantity, created_at = excluded.created_at', (order_id, farmer_id, chosen['net'], nearest['net'], nearest['label'], quantity, now_ms()))


def savings(db, farmer_id):
    rows = db.all('SELECT s.*, o.crop, o.buyer_name FROM sale_choices s JOIN orders o ON o.id = s.order_id'
                  ' WHERE s.farmer_id = ? AND o.deleted_at IS NULL ORDER BY s.created_at DESC', (farmer_id,))
    items = [{'orderId': r['order_id'], 'crop': r['crop'], 'choice': r['buyer_name'], 'baseline': r['baseline_label'],
              'quantity': r['quantity'], 'perQuintal': _money(r['chosen_net'] - r['baseline_net']),
              'amount': _money((r['chosen_net'] - r['baseline_net']) * r['quantity'])} for r in rows]
    return {'total': _money(sum(i['amount'] for i in items)), 'count': len(items), 'items': items}


# ------------------------------------------------------------------ one view per role

def farmer_view(db, user):
    items = sales(db, 'farmer_id', user['id'])
    paid = [s for s in items if s['paid']]
    market = market_comparison(db, items)
    pending = [s for s in items if not s['paid']]
    share = db.one('SELECT fpo FROM fpo_shares WHERE farmer_id = ?', (user['id'],))
    return {
        'role': 'farmer', 'totals': totals(paid), 'byCrop': grouped(paid, lambda s: s['crop'], 'crop'), 'byMonth': monthly(paid),
        'market': market, 'savings': savings(db, user['id']), 'pending': {**totals(pending), 'items': pending}, 'sales': items,
        'share': {'fpo': user['fpo'], 'shared': bool(share and user['fpo'] and share['fpo'] == user['fpo'])},
    }


def buyer_view(db, user):
    items = sales(db, 'buyer_id', user['id'])
    paid = [s for s in items if s['paid']]
    pending = [s for s in items if not s['paid']]
    return {
        'role': 'buyer', 'totals': totals(paid), 'byCrop': grouped(paid, lambda s: s['crop'], 'crop'),
        'bySupplier': grouped(paid, lambda s: s['party'], 'supplier'), 'byMonth': monthly(paid),
        'pending': {**totals(pending), 'items': pending}, 'sales': items,
    }


# ------------------------------------------------------------------ FPO operator

def operator_verified(db, user):
    """Members' money is only shown to an operator whose link to the FPO was checked (or inside the demo)."""
    if not user['fpo']:
        return False
    if user['is_demo']:
        return True
    row = db.one('SELECT fpo FROM fpo_verifications WHERE user_id = ?', (user['id'],))
    return bool(row and row['fpo'] == user['fpo'])


def pool_premium(db, pool):
    """The extra rupees per quintal the pool's current size has unlocked."""
    others = db.one('SELECT COALESCE(SUM(qty), 0) AS q FROM pool_contributions WHERE pool_id = ?', (pool['id'],))['q']
    size = pool['base_pooled_qty'] + others
    return max((t['uplift'] for t in json.loads(pool['tiers_json']) if size >= t['minQty']), default=0), size


def fpo_view(db, user):
    out = {'role': 'fpo_operator', 'fpo': user['fpo'], 'verified': operator_verified(db, user), 'members': [], 'pools': [],
           'totals': totals([]), 'byCrop': [], 'expectedPremium': 0}
    if not out['verified']:
        return out
    members = db.all('SELECT u.id, u.full_name FROM fpo_shares s JOIN users u ON u.id = s.farmer_id'
                     " WHERE s.fpo = ? AND u.fpo = s.fpo AND u.role = 'farmer' AND u.is_demo = ? ORDER BY u.full_name", (user['fpo'], user['is_demo']))
    ids = [m['id'] for m in members]
    premiums = {}
    for pool in db.all('SELECT * FROM pools ORDER BY id'):
        if not ids:
            break
        marks = ','.join('?' * len(ids))
        rows = db.all(f'SELECT user_id, qty FROM pool_contributions WHERE pool_id = ? AND user_id IN ({marks})', (pool['id'], *ids))
        if not rows:
            continue
        uplift, size = pool_premium(db, pool)
        quantity = sum(r['qty'] for r in rows)
        out['pools'].append({'id': pool['id'], 'crop': pool['crop'], 'buyer': pool['buyer'], 'pooledQty': _money(size), 'memberQty': _money(quantity),
                             'uplift': uplift, 'expectedPremium': _money(uplift * quantity)})
        for r in rows:
            q, p = premiums.get(r['user_id'], (0, 0))
            premiums[r['user_id']] = (q + r['qty'], p + uplift * r['qty'])
    everything = []
    for m in members:
        paid = [s for s in sales(db, 'farmer_id', m['id']) if s['paid']]
        everything += paid
        pooled, premium = premiums.get(m['id'], (0, 0))
        out['members'].append({'name': m['full_name'], **totals(paid), 'pooledQty': _money(pooled), 'expectedPremium': _money(premium)})
    out['members'].sort(key=lambda m: (-m['amount'], m['name']))
    out['totals'] = totals(everything)
    out['byCrop'] = grouped(everything, lambda s: s['crop'], 'crop')
    out['expectedPremium'] = _money(sum(p['expectedPremium'] for p in out['pools']))
    return out
