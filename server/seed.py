"""Loads the catalogue (server/seed.json, exported from js/data.js) and seeds the database."""
import json
from functools import lru_cache
from pathlib import Path

from .security import hash_password
from .util import now_ms, phone_key

SEED_PATH = Path(__file__).with_name('seed.json')
DEMO_PASSWORD = 'demo123'
PROFILE_KEYS = ('weather', 'memberSince', 'verified', 'reliability', 'designation')


@lru_cache(maxsize=1)
def catalogue() -> dict:
    return json.loads(SEED_PATH.read_text(encoding='utf-8'))


SAMPLE_LISTS = ('availableLots', 'pools', 'sharedTrips', 'storageFacilities', 'transportProviders', 'buyers', 'demoUsers', 'demoLots', 'demoOrders')


@lru_cache(maxsize=1)
def _structure_only() -> dict:
    """The catalogue without anything invented: crop names and units and the order stages (real structure), no prices,
    listings, providers, buyers, pools, trips or demo people."""
    cat = dict(catalogue())
    for name in SAMPLE_LISTS:
        cat[name] = []
    cat['commodities'] = [{'id': c['id'], 'name': c['name'], 'unit': c['unit'], 'trend': [], 'forecast': None, 'mandis': []} for c in cat['commodities']]
    return cat


def catalogue_for(cfg) -> dict:
    """What this server may show. Demo mode: the built-in sample catalogue. Otherwise: structure only, because a sample
    price or a sample provider shown as real is a made-up number."""
    return catalogue() if cfg.demo_mode else _structure_only()


def remove_sample_catalogue(db):
    """Takes the built-in sample pools and trips out of a database that has them (it ran in demo mode before). One that real
    people already contributed to or booked stays, because those people did commit to it. Returns (pools, trips) removed."""
    cat = catalogue()
    pool_ids, trip_ids = [p['id'] for p in cat['pools']], [t['id'] for t in cat['sharedTrips']]
    with db.transaction() as c:
        pools = c.execute('DELETE FROM pools WHERE id = ANY(?) AND NOT EXISTS (SELECT 1 FROM pool_contributions x WHERE x.pool_id = pools.id)', (pool_ids,)).rowcount
        trips = c.execute('DELETE FROM shared_trips WHERE id = ANY(?) AND NOT EXISTS (SELECT 1 FROM trip_bookings x WHERE x.trip_id = shared_trips.id)', (trip_ids,)).rowcount
    return pools, trips


def remove_demo_users(db):
    """The shared demo accounts have a well-known password. A database that ran in demo mode and is switched to production must not
    keep them: each is closed like a deleted account (no name, number or password left, its own data removed). Returns how many."""
    from .routes_auth import remove_account          # routes_auth imports this module
    now = now_ms()
    with db.transaction() as c:
        rows = c.execute('SELECT id FROM users WHERE is_demo = 1 AND deleted_at IS NULL').fetchall()
        for row in rows:
            remove_account(c, row['id'], now)
        if rows:
            c.execute('UPDATE sessions SET revoked = 1 WHERE user_id IN (SELECT id FROM users WHERE is_demo = 1)')
    return len(rows)


def seed_catalogue(db):
    """Pools and shared trips are definitions the server owns; contributions/bookings reference them. Demo mode only."""
    cat = catalogue()
    with db.transaction() as c:
        for p in cat['pools']:
            c.execute(
                'INSERT INTO pools(id, crop, grade, buyer_ref, buyer, base_price, target_qty, base_pooled_qty, closes, tiers_json)'
                ' VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',
                (p['id'], p['crop'], p['grade'], p.get('buyerId'), p['buyer'], p['basePrice'], p['targetQty'], p['pooledQty'], p['closes'], json.dumps(p['tiers'])))
        for t in cat['sharedTrips']:
            c.execute(
                'INSERT INTO shared_trips(id, route, when_text, provider_id, vehicle, capacity_qtl, base_booked_qtl, distance_km,'
                ' rate_per_km, solo_vehicle, solo_rate_per_km, solo_capacity_qtl) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',
                (t['id'], t['route'], t['when'], t['providerId'], t['vehicle'], t['capacityQtl'], t['bookedQtl'], t['distanceKm'],
                 t['ratePerKm'], t['soloVehicle'], t['soloRatePerKm'], t['soloCapacityQtl']))


def seed_demo_users(db):
    """The three demo accounts the login screen's "Try Demo" buttons use, plus the demo farmer's lots."""
    cat = catalogue()
    now = now_ms()
    pw_hash = None
    farmer_id = None
    with db.transaction() as c:
        for u in cat['demoUsers']:
            key = phone_key(u['phone'])
            if c.execute('SELECT 1 FROM users WHERE phone = ?', (key,)).fetchone():
                continue
            pw_hash = pw_hash or hash_password(DEMO_PASSWORD)
            profile = {k: u[k] for k in PROFILE_KEYS if k in u}
            c.execute(
                'INSERT INTO users(phone, phone_display, role, full_name, name, password_hash, location, company, fpo, language, profile_json, is_demo, created_at)'
                ' VALUES (?,?,?,?,?,?,?,?,?,?,?,1,?)',
                (key, u['phone'], u['role'], u['fullName'], u['name'], pw_hash, u.get('location', ''), u.get('company'), u.get('fpo'),
                 u.get('language', 'English'), json.dumps(profile), now))
        row = c.execute("SELECT id FROM users WHERE role = 'farmer' AND is_demo = 1 ORDER BY id LIMIT 1").fetchone()
        farmer_id = row['id'] if row else None
        if farmer_id:
            # the demo farmer shares totals with the demo FPO operator, so that view has something to show
            c.execute('INSERT INTO fpo_shares(farmer_id, fpo, shared_at) SELECT id, fpo, ? FROM users WHERE id = ? AND fpo IS NOT NULL ON CONFLICT DO NOTHING', (now, farmer_id))
            for lot in cat['demoLots']:
                c.execute(
                    'INSERT INTO lots(id, user_id, crop, quantity, unit, grade, harvest_date, location, status, created_at, updated_at)'
                    ' VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',
                    (lot['id'], farmer_id, lot['crop'], lot['quantity'], lot['unit'], lot['grade'], lot['harvestDate'], lot['location'], lot['status'], now, now))
            # The demo farmer's order history (completed / in-flight sales shown on the Orders page).
            for o in cat.get('demoOrders', []):
                c.execute(
                    'INSERT INTO orders(id, lot_id, farmer_id, crop, quantity, unit, buyer_name, rate, amount, stage, created_at, updated_at)'
                    ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',
                    (o['id'], o['lotId'], farmer_id, o['crop'], o['quantity'], o['unit'], o['buyer'], o['rate'], o['amount'], o['stage'], now, now))
            # A live bid waiting for the demo farmer, so the bid -> accept flow can be tried straight away.
            buyer = c.execute("SELECT id, company, full_name FROM users WHERE role = 'buyer' AND is_demo = 1 ORDER BY id LIMIT 1").fetchone()
            lot = c.execute("SELECT * FROM lots WHERE id = 'LOT-1042' AND user_id = ? AND status = 'Recommendation Ready'", (farmer_id,)).fetchone()
            farmer = c.execute('SELECT full_name FROM users WHERE id = ?', (farmer_id,)).fetchone()
            if buyer and lot:
                name = buyer['company'] or buyer['full_name']
                ref = next((b['id'] for b in cat['buyers'] if b['name'] == name), None)
                c.execute(
                    'INSERT INTO offers(id, lot_id, listing_id, buyer_id, farmer_id, buyer_name, buyer_ref, farmer_name, crop, quantity, unit, price, amount, created_at, updated_at)'
                    ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING',
                    ('OFR-10000001', lot['id'], lot['id'], buyer['id'], farmer_id, name, ref, farmer['full_name'], lot['crop'], 20, lot['unit'], 1645, 1645 * 20, now, now))


def reset_demo_data(db):
    """Put the shared demo accounts back to their starting state (visitors' changes are removed)."""
    with db.transaction() as c:
        demo = 'SELECT id FROM users WHERE is_demo = 1'
        # offers and orders hang off lots; offers made BY the demo buyer on other people's lots go too
        # Real records point at each other, so they go in an order that never leaves one pointing at something removed.
        c.execute(f'DELETE FROM contracts WHERE farmer_id IN ({demo}) OR buyer_id IN ({demo})')
        c.execute(f'DELETE FROM conversations WHERE farmer_id IN ({demo}) OR buyer_id IN ({demo})')
        c.execute(f'DELETE FROM orders WHERE farmer_id IN ({demo})')
        for table, column in (('offers', 'buyer_id'), ('lots', 'user_id'), ('grievances', 'user_id'), ('pool_contributions', 'user_id'),
                              ('trip_bookings', 'user_id'), ('bookings', 'user_id'), ('notifications', 'user_id'),
                              ('price_alerts', 'user_id'), ('alert_events', 'user_id'), ('push_subscriptions', 'user_id'),
                              ('crop_checks', 'user_id'), ('fpo_shares', 'farmer_id')):
            c.execute(f'DELETE FROM {table} WHERE {column} IN ({demo})')
        c.execute(f'DELETE FROM chat_blocks WHERE blocker_id IN ({demo})')
        c.execute(f"UPDATE users SET language = 'English' WHERE id IN ({demo})")
    seed_demo_users(db)
