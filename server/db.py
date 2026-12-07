"""SQLite storage: schema, per-thread connections and a transaction helper."""
import json
import queue
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS users (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  phone         TEXT NOT NULL UNIQUE,            -- canonical 10-digit key
  phone_display TEXT NOT NULL,
  role          TEXT NOT NULL CHECK (role IN ('farmer','buyer','fpo_operator')),
  full_name     TEXT NOT NULL,
  name          TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  location      TEXT NOT NULL DEFAULT '',
  company       TEXT,
  fpo           TEXT,
  language      TEXT NOT NULL DEFAULT 'English',
  profile_json  TEXT NOT NULL DEFAULT '{}',      -- verified, reliability, memberSince, weather, ...
  is_demo       INTEGER NOT NULL DEFAULT 0,
  created_at    INTEGER NOT NULL,
  last_login_at INTEGER
);

CREATE TABLE IF NOT EXISTS sessions (
  id         TEXT PRIMARY KEY,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  revoked    INTEGER NOT NULL DEFAULT 0,
  ip         TEXT,
  user_agent TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS lots (
  id              TEXT PRIMARY KEY,
  user_id         INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  crop            TEXT NOT NULL,
  quantity        REAL NOT NULL CHECK (quantity > 0),
  unit            TEXT NOT NULL DEFAULT 'Quintals',
  grade           TEXT NOT NULL,
  harvest_date    TEXT NOT NULL DEFAULT 'Not set',
  location        TEXT NOT NULL DEFAULT '',
  status          TEXT NOT NULL DEFAULT 'Recommendation Ready',
  asking_price    REAL,
  photo           TEXT,
  accepted_option TEXT,
  accepted_at     INTEGER,
  created_at      INTEGER NOT NULL,
  updated_at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lots_user ON lots(user_id);
CREATE INDEX IF NOT EXISTS idx_lots_status ON lots(status);

CREATE TABLE IF NOT EXISTS offers (
  id             TEXT PRIMARY KEY,
  lot_id         TEXT REFERENCES lots(id) ON DELETE CASCADE,   -- a real farmer lot, or ...
  static_lot_ref TEXT,                                         -- ... a built-in sample listing
  listing_id     TEXT,                                         -- id the buyer saw in the marketplace
  buyer_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  farmer_id      INTEGER REFERENCES users(id) ON DELETE SET NULL,
  buyer_name     TEXT NOT NULL,
  buyer_ref      TEXT,
  farmer_name    TEXT NOT NULL,
  crop           TEXT NOT NULL,
  quantity       REAL NOT NULL CHECK (quantity > 0),
  unit           TEXT NOT NULL,
  price          REAL NOT NULL CHECK (price > 0),
  amount         REAL NOT NULL,
  status         TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending','Accepted','Declined','Withdrawn')),
  created_at     INTEGER NOT NULL,
  updated_at     INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_offers_lot ON offers(lot_id);
CREATE INDEX IF NOT EXISTS idx_offers_buyer ON offers(buyer_id);
CREATE INDEX IF NOT EXISTS idx_offers_farmer ON offers(farmer_id);

CREATE TABLE IF NOT EXISTS orders (
  id          TEXT PRIMARY KEY,
  lot_id      TEXT NOT NULL REFERENCES lots(id) ON DELETE CASCADE,
  farmer_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  buyer_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
  offer_id    TEXT REFERENCES offers(id) ON DELETE SET NULL,
  crop        TEXT NOT NULL,
  quantity    REAL NOT NULL,
  unit        TEXT NOT NULL,
  buyer_name  TEXT NOT NULL,
  rate        REAL NOT NULL,
  amount      REAL NOT NULL,
  stage       INTEGER NOT NULL DEFAULT 0,
  created_at  INTEGER NOT NULL,
  updated_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_orders_farmer ON orders(farmer_id);
CREATE INDEX IF NOT EXISTS idx_orders_buyer ON orders(buyer_id);

CREATE TABLE IF NOT EXISTS order_events (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id TEXT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  stage    INTEGER NOT NULL,
  at       INTEGER NOT NULL,
  user_id  INTEGER
);

CREATE TABLE IF NOT EXISTS grievances (
  id          TEXT PRIMARY KEY,
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  type        TEXT NOT NULL,
  description TEXT NOT NULL,
  ref         TEXT NOT NULL DEFAULT '',
  status      TEXT NOT NULL DEFAULT 'Submitted',
  created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_grievances_user ON grievances(user_id);

CREATE TABLE IF NOT EXISTS grievance_events (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  grievance_id TEXT NOT NULL REFERENCES grievances(id) ON DELETE CASCADE,
  status       TEXT NOT NULL,
  at           INTEGER NOT NULL,
  by_user      INTEGER,
  note         TEXT
);

CREATE TABLE IF NOT EXISTS pools (
  id              TEXT PRIMARY KEY,
  crop            TEXT NOT NULL,
  grade           TEXT NOT NULL,
  buyer_ref       TEXT,
  buyer           TEXT NOT NULL,
  base_price      REAL NOT NULL,
  target_qty      REAL NOT NULL,
  base_pooled_qty REAL NOT NULL,
  closes          TEXT NOT NULL,
  tiers_json      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pool_contributions (
  pool_id    TEXT NOT NULL REFERENCES pools(id) ON DELETE CASCADE,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  qty        REAL NOT NULL CHECK (qty > 0),
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (pool_id, user_id)
);

CREATE TABLE IF NOT EXISTS shared_trips (
  id                TEXT PRIMARY KEY,
  route             TEXT NOT NULL,
  when_text         TEXT NOT NULL,
  provider_id       TEXT,
  vehicle           TEXT NOT NULL,
  capacity_qtl      REAL NOT NULL,
  base_booked_qtl   REAL NOT NULL,
  distance_km       REAL NOT NULL,
  rate_per_km       REAL NOT NULL,
  solo_vehicle      TEXT NOT NULL,
  solo_rate_per_km  REAL NOT NULL,
  solo_capacity_qtl REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS trip_bookings (
  trip_id    TEXT NOT NULL REFERENCES shared_trips(id) ON DELETE CASCADE,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  qty        REAL NOT NULL CHECK (qty > 0),
  per_qtl    REAL NOT NULL,
  my_cost    REAL NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (trip_id, user_id)
);

CREATE TABLE IF NOT EXISTS bookings (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  type       TEXT NOT NULL CHECK (type IN ('transport','storage')),
  name       TEXT NOT NULL,
  ref_id     TEXT,
  created_at INTEGER NOT NULL,
  UNIQUE (user_id, type, name)
);

CREATE TABLE IF NOT EXISTS notifications (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind       TEXT NOT NULL,
  title      TEXT NOT NULL,
  body       TEXT NOT NULL DEFAULT '',
  link       TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL,
  read_at    INTEGER
);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id, read_at);

-- What buyers are looking for. Farmers see open demands for the crops they grow and are told when one is posted.
CREATE TABLE IF NOT EXISTS demands (
  id         TEXT PRIMARY KEY,
  buyer_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  crop       TEXT NOT NULL,
  quantity   REAL NOT NULL CHECK (quantity > 0),
  grade      TEXT NOT NULL DEFAULT 'Any',
  price      REAL NOT NULL CHECK (price > 0),       -- the most the buyer will pay per quintal
  needed_by  TEXT,
  note       TEXT NOT NULL DEFAULT '',
  status     TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open','Closed')),
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_demands_open ON demands(crop, status, created_at);

CREATE TABLE IF NOT EXISTS demand_responses (
  demand_id  TEXT NOT NULL REFERENCES demands(id) ON DELETE CASCADE,
  lot_id     TEXT NOT NULL REFERENCES lots(id) ON DELETE CASCADE,
  farmer_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (demand_id, lot_id)
);

-- One rating per person per order, written after delivery. This is where a buyer's or farmer's reputation
-- comes from: what real trading partners said, not a hand-entered score.
CREATE TABLE IF NOT EXISTS ratings (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id     TEXT NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  rater_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  ratee_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  stars        INTEGER NOT NULL CHECK (stars BETWEEN 1 AND 5),
  paid_on_time INTEGER,                 -- only a farmer rating a buyer after payment: 1 yes, 0 no
  comment      TEXT NOT NULL DEFAULT '',
  created_at   INTEGER NOT NULL,
  UNIQUE (order_id, rater_id)
);
CREATE INDEX IF NOT EXISTS idx_ratings_ratee ON ratings(ratee_id);

-- Prices farmers say they actually got. One per person, crop, market and day (a new report replaces it).
CREATE TABLE IF NOT EXISTS price_reports (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  crop       TEXT NOT NULL,
  mandi      TEXT NOT NULL,
  price      REAL NOT NULL CHECK (price > 0),
  quantity   REAL,
  report_day TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  UNIQUE (user_id, crop, mandi, report_day)
);
CREATE INDEX IF NOT EXISTS idx_price_reports_crop ON price_reports(crop, report_day);

CREATE TABLE IF NOT EXISTS feedback (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
  role       TEXT,
  rating     INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
  category   TEXT NOT NULL,
  message    TEXT NOT NULL,
  page       TEXT,
  user_agent TEXT,
  created_at INTEGER NOT NULL
);

-- Mandi prices as they arrive (data.gov.in poller or the admin feed). Alerts and earnings read these.
CREATE TABLE IF NOT EXISTS mandi_prices (
  crop       TEXT NOT NULL,
  mandi_key  TEXT NOT NULL,
  mandi      TEXT NOT NULL,
  state      TEXT NOT NULL DEFAULT '',
  price_date TEXT NOT NULL,
  price      REAL NOT NULL CHECK (price > 0),
  source     TEXT NOT NULL,
  fetched_at INTEGER NOT NULL,
  PRIMARY KEY (crop, mandi_key, price_date)
);
CREATE INDEX IF NOT EXISTS idx_mandi_prices_day ON mandi_prices(crop, price_date);

CREATE TABLE IF NOT EXISTS price_alerts (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  crop         TEXT NOT NULL,
  mandi        TEXT,                       -- one named market, or ...
  mandi_key    TEXT,
  radius_km    REAL,                       -- ... any market within this distance of lat/lon
  lat          REAL,
  lon          REAL,
  near         TEXT NOT NULL DEFAULT '',
  target_price REAL,
  watch_rise   INTEGER NOT NULL DEFAULT 1,
  armed        INTEGER NOT NULL DEFAULT 1,  -- 0 after the target was reached, until the price drops again
  status       TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','paused')),
  created_at   INTEGER NOT NULL,
  updated_at   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_price_alerts_user ON price_alerts(user_id);

CREATE TABLE IF NOT EXISTS alert_events (   -- history; deliberately kept when the alert is deleted
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  alert_id     INTEGER NOT NULL,
  user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind         TEXT NOT NULL CHECK (kind IN ('price_reached','forecast_target','forecast_rise')),
  crop         TEXT NOT NULL,
  mandi        TEXT NOT NULL,
  price        REAL NOT NULL,
  price_date   TEXT NOT NULL,
  target_price REAL,
  rise_pct     REAL,
  dedupe_key   TEXT NOT NULL,
  at           INTEGER NOT NULL,
  UNIQUE (alert_id, kind, dedupe_key)
);
CREATE INDEX IF NOT EXISTS idx_alert_events_user ON alert_events(user_id);

CREATE TABLE IF NOT EXISTS push_subscriptions (
  endpoint   TEXT PRIMARY KEY,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  p256dh     TEXT NOT NULL,
  auth       TEXT NOT NULL,
  created_at INTEGER NOT NULL
);

-- One chat per farmer, buyer and thing being discussed (a lot or an order).
CREATE TABLE IF NOT EXISTS conversations (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  farmer_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  buyer_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind       TEXT NOT NULL CHECK (kind IN ('lot','order')),
  ref        TEXT NOT NULL,
  crop       TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  last_at    INTEGER NOT NULL,
  UNIQUE (farmer_id, buyer_id, kind, ref)
);
CREATE INDEX IF NOT EXISTS idx_conversations_buyer ON conversations(buyer_id);

CREATE TABLE IF NOT EXISTS chat_messages (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  sender_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  body            TEXT NOT NULL DEFAULT '',
  quick           TEXT,
  image           TEXT,
  client_id       TEXT NOT NULL,           -- minted by the sender's phone so a retry cannot send twice
  created_at      INTEGER NOT NULL,
  read_at         INTEGER,
  UNIQUE (sender_id, client_id)
);
CREATE INDEX IF NOT EXISTS idx_chat_messages ON chat_messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS chat_blocks (
  blocker_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  blocked_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (blocker_id, blocked_id)
);

CREATE TABLE IF NOT EXISTS chat_reports (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  reporter_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  reason          TEXT NOT NULL,
  grievance_id    TEXT,
  created_at      INTEGER NOT NULL,
  reviewed_at     INTEGER,
  review_action   TEXT
);

-- Crop health checks. The photo itself is not kept, only a small thumbnail.
CREATE TABLE IF NOT EXISTS crop_checks (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  crop        TEXT NOT NULL,
  source      TEXT NOT NULL CHECK (source IN ('claude','demo')),
  result_json TEXT NOT NULL,
  thumbnail   TEXT,
  created_at  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_crop_checks_user ON crop_checks(user_id);

-- Forward contracts: a buyer agrees today to buy a future harvest (see server/contracts.py).
CREATE TABLE IF NOT EXISTS contracts (
  id                 TEXT PRIMARY KEY,
  buyer_id           INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  farmer_id          INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  lot_ref            TEXT,              -- the marketplace lot the buyer started from
  crop               TEXT NOT NULL,
  quantity           REAL NOT NULL,
  grade              TEXT NOT NULL,
  price_type         TEXT NOT NULL CHECK (price_type IN ('fixed','formula')),
  price              REAL,
  formula_mandi      TEXT,
  formula_mandi_key  TEXT,
  formula_pct        REAL,
  window_start       TEXT NOT NULL,
  window_end         TEXT NOT NULL,
  note               TEXT NOT NULL DEFAULT '',
  status             TEXT NOT NULL CHECK (status IN ('offered','countered','accepted','active','declined','withdrawn','expired','completed','cancelled','defaulted')),
  turn               INTEGER,           -- whose answer is awaited while negotiating
  version            INTEGER NOT NULL DEFAULT 1,
  expires_at         INTEGER NOT NULL,
  order_id           TEXT,
  provisional        INTEGER NOT NULL DEFAULT 0,
  delivered_on       TEXT,
  cancelled_by       INTEGER,
  defaulted_by       INTEGER,
  claim_by           INTEGER,
  claim_reason       TEXT,
  claim_at           INTEGER,
  claim_grievance    TEXT,
  created_at         INTEGER NOT NULL,
  updated_at         INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contracts_buyer ON contracts(buyer_id);
CREATE INDEX IF NOT EXISTS idx_contracts_farmer ON contracts(farmer_id);
CREATE TABLE IF NOT EXISTS contract_events (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  contract_id TEXT NOT NULL REFERENCES contracts(id) ON DELETE CASCADE,
  user_id     INTEGER,
  action      TEXT NOT NULL,
  detail      TEXT NOT NULL DEFAULT '{}',
  at          INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contract_events ON contract_events(contract_id, id);

-- Earnings: what a pick from "Compare Options" was worth against the nearest mandi, as estimated then.
CREATE TABLE IF NOT EXISTS sale_choices (
  order_id       TEXT PRIMARY KEY REFERENCES orders(id) ON DELETE CASCADE,
  farmer_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  chosen_net     REAL NOT NULL,
  baseline_net   REAL NOT NULL,
  baseline_label TEXT NOT NULL,
  quantity       REAL NOT NULL,
  created_at     INTEGER NOT NULL
);
-- A farmer's consent to show their totals to their FPO, and the check that an operator really runs it.
CREATE TABLE IF NOT EXISTS fpo_shares (
  farmer_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  fpo       TEXT NOT NULL,
  shared_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS fpo_verifications (
  user_id     INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  fpo         TEXT NOT NULL,
  verified_at INTEGER NOT NULL
);

-- The admin role. Granted only from the server's own console (scripts/make_admin.py), never through the API.
CREATE TABLE IF NOT EXISTS admins (
  user_id    INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  granted_at INTEGER NOT NULL
);

-- Every admin action. No foreign keys on purpose: an entry outlives the accounts it mentions.
CREATE TABLE IF NOT EXISTS admin_audit (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  at         INTEGER NOT NULL,
  admin_id   INTEGER,
  admin_name TEXT NOT NULL,
  action     TEXT NOT NULL,
  method     TEXT NOT NULL,
  path       TEXT NOT NULL,
  entity     TEXT,
  entity_id  TEXT,
  note       TEXT,
  outcome    TEXT NOT NULL,          -- 'started', 'ok', 'denied' or the error code
  ip         TEXT
);

CREATE TABLE IF NOT EXISTS kyc_applications (
  user_id      INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  kind         TEXT NOT NULL CHECK (kind IN ('buyer','fpo')),
  pan          TEXT,
  gstin        TEXT,
  fssai        TEXT,
  fpo          TEXT,
  registration TEXT,
  status       TEXT NOT NULL CHECK (status IN ('pending','approved','rejected')),
  note         TEXT NOT NULL DEFAULT '',
  version      INTEGER NOT NULL DEFAULT 1,
  submitted_at INTEGER NOT NULL,
  reviewed_at  INTEGER,
  reviewed_by  INTEGER
);

CREATE TABLE IF NOT EXISTS suspensions (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  reason     TEXT NOT NULL,
  by_admin   INTEGER,
  created_at INTEGER NOT NULL,
  lifted_at  INTEGER,
  lifted_by  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_suspensions_user ON suspensions(user_id, lifted_at);

CREATE TABLE IF NOT EXISTS grievance_staff (
  grievance_id    TEXT PRIMARY KEY REFERENCES grievances(id) ON DELETE CASCADE,
  assignee_id     INTEGER,
  assigned_at     INTEGER,
  escalated_at    INTEGER,
  escalation_note TEXT
);

-- One row per signed-in user per day (Indian time), for the active-user counts.
CREATE TABLE IF NOT EXISTS user_activity (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  day     TEXT NOT NULL,
  PRIMARY KEY (user_id, day)
);
CREATE INDEX IF NOT EXISTS idx_user_activity_day ON user_activity(day);

CREATE TABLE IF NOT EXISTS audit_log (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  at        INTEGER NOT NULL,
  user_id   INTEGER,
  action    TEXT NOT NULL,
  entity    TEXT,
  entity_id TEXT,
  ip        TEXT
);
"""


class Database:
    def __init__(self, path):
        self.path = Path(path)
        if str(path) != ':memory:':
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._pool: queue.LifoQueue = queue.LifoQueue()
        self._all = []
        self._lock = threading.Lock()
        # SQLite allows one writer. Left to itself, waiting writers sleep and retry with growing back-off,
        # so under a burst some are starved for a second or more. Queueing them here lets the next one start
        # the moment the current one commits. (busy_timeout still covers other processes, e.g. a backup.)
        self._write_lock = threading.RLock()
        conn = self.conn()
        conn.execute('PRAGMA journal_mode = WAL')   # persistent in the file; set once, not on every connection
        conn.executescript(SCHEMA)
        conn.execute('INSERT OR IGNORE INTO meta(key, value) VALUES (?, ?)', ('schema_version', str(SCHEMA_VERSION)))
        self.release()

    def _connect(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False, timeout=20)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA foreign_keys = ON')
        c.execute('PRAGMA busy_timeout = 20000')
        c.execute('PRAGMA synchronous = NORMAL')   # safe with WAL; far fewer fsyncs under write load
        with self._lock:
            self._all.append(c)
        return c

    def conn(self) -> sqlite3.Connection:
        """The calling thread's connection. The server runs one thread per request, so connections are
        pooled and handed back with release() — a new connection per request would leak handles and
        contend for the write lock while connecting."""
        c = getattr(self._local, 'conn', None)
        if c is None:
            try:
                c = self._pool.get_nowait()
            except queue.Empty:
                c = self._connect()
            self._local.conn = c
        return c

    def release(self):
        c = getattr(self._local, 'conn', None)
        if c is None:
            return
        self._local.conn = None
        try:
            if c.in_transaction:
                c.execute('ROLLBACK')
        except Exception:
            try:
                c.close()
            except Exception:
                pass
            return
        self._pool.put(c)

    @contextmanager
    def transaction(self):
        """BEGIN IMMEDIATE takes the write lock up front, so check-then-write sequences (seat
        counts, pool capacity) cannot interleave between concurrent requests."""
        with self._write_lock:
            c = self.conn()
            c.execute('BEGIN IMMEDIATE')
            try:
                yield c
            except BaseException:
                c.execute('ROLLBACK')
                raise
            else:
                c.execute('COMMIT')

    def write(self, sql, args=()):
        """A single autocommit write, queued with the transactions. Returns the cursor."""
        with self._write_lock:
            return self.conn().execute(sql, args)

    def one(self, sql, args=()):
        cur = self.conn().execute(sql, args)
        try:
            return cur.fetchone()
        finally:
            cur.close()   # an unfinished SELECT would keep a stale read snapshot open

    def all(self, sql, args=()):
        cur = self.conn().execute(sql, args)
        try:
            return cur.fetchall()
        finally:
            cur.close()

    def get_meta(self, key):
        row = self.one('SELECT value FROM meta WHERE key = ?', (key,))
        return row['value'] if row else None

    def set_meta(self, key, value):
        self.conn().execute('INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value', (key, value))

    def close(self):
        with self._lock:
            for c in self._all:
                try:
                    c.close()
                except Exception:
                    pass
            self._all.clear()
        self._pool = queue.LifoQueue()
        self._local = threading.local()


def loads(text, default=None):
    try:
        return json.loads(text) if text else default
    except ValueError:
        return default
