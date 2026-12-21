"""What the admin panel is built on: the audit trail, suspensions, response times and the metrics.

Nothing here is estimated. Every number is counted from this database, and the shared demo accounts are
left out so that sample data never shows up as usage.
"""
import threading
from datetime import date, timedelta

from . import contracts, messages
from .alerts import today_ist
from .core import is_admin, notify, suspension
from .events import queue_event
from .util import ApiError, conflict, forbidden, not_found, now_ms

RESPONSE_TARGET_HOURS = 48          # an open grievance with no answer for longer than this is flagged
_HOUR = 3_600_000
_DAY = 24 * _HOUR

messages.add({
    'kyc.approved.title': {'en': 'Your details were approved', 'hi': 'आपका विवरण मंज़ूर हो गया', 'mr': 'तुमचा तपशील मंजूर झाला', 'bn': 'আপনার তথ্য অনুমোদিত হয়েছে', 'te': 'మీ వివరాలు ఆమోదించబడ్డాయి', 'ta': 'உங்கள் விவரங்கள் ஒப்புதல் பெற்றன'},
    'kyc.rejected.title': {'en': 'Your details were not approved', 'hi': 'आपका विवरण मंज़ूर नहीं हुआ', 'mr': 'तुमचा तपशील मंजूर झाला नाही', 'bn': 'আপনার তথ্য অনুমোদিত হয়নি', 'te': 'మీ వివరాలు ఆమోదించబడలేదు', 'ta': 'உங்கள் விவரங்களுக்கு ஒப்புதல் கிடைக்கவில்லை'},
    'grievance.review.title': {'en': 'Grievance {id}: Under Review', 'hi': 'शिकायत {id}: समीक्षा में', 'mr': 'तक्रार {id}: तपासणी सुरू', 'bn': 'অভিযোগ {id}: পর্যালোচনায়', 'te': 'ఫిర్యాదు {id}: పరిశీలనలో ఉంది', 'ta': 'புகார் {id}: பரிசீலனையில்'},
    'grievance.escalated.title': {'en': 'Grievance {id}: escalated', 'hi': 'शिकायत {id}: आगे भेजी गई', 'mr': 'तक्रार {id}: वरिष्ठांकडे पाठवली', 'bn': 'অভিযোগ {id}: উপরে পাঠানো হয়েছে', 'te': 'ఫిర్యాదు {id}: పై స్థాయికి పంపబడింది', 'ta': 'புகார் {id}: மேல்நிலைக்கு அனுப்பப்பட்டது'},
    'grievance.resolved.title': {'en': 'Grievance {id}: Resolved', 'hi': 'शिकायत {id}: सुलझ गई', 'mr': 'तक्रार {id}: सोडवली', 'bn': 'অভিযোগ {id}: মীমাংসিত', 'te': 'ఫిర్యాదు {id}: పరిష్కరించబడింది', 'ta': 'புகார் {id}: தீர்க்கப்பட்டது'},
    'chat.warning.title': {'en': 'Warning from support about a chat', 'hi': 'एक चैट के बारे में सहायता टीम की चेतावनी', 'mr': 'एका चॅटबद्दल सहाय्य टीमचा इशारा', 'bn': 'একটি চ্যাট নিয়ে সহায়তা দলের সতর্কবার্তা', 'te': 'ఒక చాట్ గురించి సహాయ బృందం నుండి హెచ్చరిక', 'ta': 'ஒரு அரட்டை குறித்து உதவிக் குழுவின் எச்சரிக்கை'},
})


def suspended_error(row):
    return ApiError(403, 'account_suspended', f"This account is suspended. Reason: {row['reason']}", {'reason': row['reason']})


def tell(conn, user_id, key, body='', link='', **params):
    language = messages.language_of(conn, user_id)
    notify(conn, user_id, key.split('.')[0], messages.msg(language, f'{key}.title', **params), body, link)


# ------------------------------------------------------------------ the audit trail

def start_entry(ctx, action):
    user = ctx.user
    return ctx.db.write(
        'INSERT INTO admin_audit(at, admin_id, admin_name, action, method, path, outcome, ip) VALUES (?,?,?,?,?,?,?,?) RETURNING id',
        (now_ms(), user['id'] if user else None, user['full_name'] if user else 'admin key', action, ctx.method,
         ctx.path[:200], 'started', ctx.ip)).fetchone()['id']


def finish_entry(db, entry_id, ctx, outcome):
    note = ctx.admin_note
    entity_id = note.get('entity_id') or next(iter(ctx.params.values()), None)
    db.write('UPDATE admin_audit SET outcome = ?, entity = ?, entity_id = ?, note = ? WHERE id = ?',
             (outcome, note.get('entity'), str(entity_id)[:60] if entity_id is not None else None,
              (note.get('note') or '')[:1000] or None, entry_id))


# ------------------------------------------------------------------ who used the app on which day

class ActivityLog:
    """Writes one row per user per day, remembering who it has already written so most requests write nothing."""

    def __init__(self, db):
        self.db = db
        self._lock = threading.Lock()
        self._day, self._seen = None, set()

    def seen(self, user_id):
        day = today_ist().isoformat()
        with self._lock:
            if day != self._day:
                self._day, self._seen = day, set()
            if user_id in self._seen:
                return
        self.db.write('INSERT INTO user_activity(user_id, day) SELECT id, ? FROM users WHERE id = ? ON CONFLICT DO NOTHING', (day, user_id))
        with self._lock:
            self._seen.add(user_id)


# ------------------------------------------------------------------ suspensions

def check_can_suspend(conn, actor_id, user_id):
    user = conn.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()
    if not user:
        raise not_found('User')
    if user['is_demo']:
        raise forbidden('Shared demo accounts cannot be suspended.')
    if user_id == actor_id:
        raise conflict('You cannot suspend yourself.', 'own_case')
    if is_admin(conn, user_id):
        raise conflict('Remove the admin role on the server before suspending an admin.', 'is_admin')
    if suspension(conn, user_id):
        raise conflict('This account is already suspended.', 'already_suspended')
    return user


def suspend(conn, actor_id, user_id, reason):
    """Sign the account out everywhere and stop it doing business. Returns what it still has open."""
    check_can_suspend(conn, actor_id, user_id)
    conn.execute('INSERT INTO suspensions(user_id, reason, by_admin, created_at) VALUES (?,?,?,?)', (user_id, reason, actor_id, now_ms()))
    conn.execute('UPDATE sessions SET revoked = 1 WHERE user_id = ?', (user_id,))
    queue_event('close', {}, user_id=user_id)          # ends any live connection it has open
    queue_event('market', {}, role='buyer')            # its listings disappear
    from .earnings import paid_stage
    orders = conn.execute('SELECT COUNT(*) AS n FROM orders WHERE (farmer_id = ? OR buyer_id = ?) AND stage < ? AND deleted_at IS NULL',
                          (user_id, user_id, paid_stage())).fetchone()['n']
    binding = conn.execute("SELECT COUNT(*) AS n FROM contracts WHERE (farmer_id = ? OR buyer_id = ?) AND status IN ('accepted','active')",
                           (user_id, user_id)).fetchone()['n']
    return {'openOrders': orders, 'openContracts': binding}


def lift(conn, actor_id, user_id):
    if not suspension(conn, user_id):
        raise conflict('This account is not suspended.', 'not_suspended')
    now = now_ms()
    conn.execute('UPDATE suspensions SET lifted_at = ?, lifted_by = ? WHERE user_id = ? AND lifted_at IS NULL', (now, actor_id, user_id))
    # They could not answer a default claim while locked out, so the time to answer it starts again.
    for row in conn.execute("SELECT * FROM contracts WHERE status = 'active' AND claim_at IS NOT NULL AND claim_grievance IS NULL"
                            ' AND claim_by != ? AND (farmer_id = ? OR buyer_id = ?)', (user_id, user_id, user_id)).fetchall():
        contracts.update(conn, row, claim_at=now)
    queue_event('market', {}, role='buyer')


# ------------------------------------------------------------------ grievances

def pending_decision(conn, grievance_id):
    """'chat' or 'contract' when closing this grievance needs a decision made on its own screen."""
    if conn.execute('SELECT 1 FROM chat_reports WHERE grievance_id = ? AND reviewed_at IS NULL', (grievance_id,)).fetchone():
        return 'chat'
    if conn.execute("SELECT 1 FROM contracts WHERE claim_grievance = ? AND status = 'active'", (grievance_id,)).fetchone():
        return 'contract'
    return None


def set_status(conn, row, status, by, note=None):
    """Move a grievance on and tell the person who raised it."""
    conn.execute('UPDATE grievances SET status = ? WHERE id = ?', (status, row['id']))
    conn.execute('INSERT INTO grievance_events(grievance_id, status, at, by_user, note) VALUES (?,?,?,?,?)',
                 (row['id'], status, now_ms(), by, note))
    key = 'grievance.resolved' if status == 'Resolved' else 'grievance.review'
    tell(conn, row['user_id'], key, note or '', '#/grievances', id=row['id'])


def close_grievance(conn, grievance_id, by, note):
    row = conn.execute('SELECT * FROM grievances WHERE id = ?', (grievance_id,)).fetchone()
    if row and row['status'] != 'Resolved':
        set_status(conn, row, 'Resolved', by, note)


# A response is a status change made by someone other than the person who raised it.
_GRIEVANCE_SQL = (
    'SELECT g.*, u.full_name AS who, u.role AS who_role, u.is_demo, s.assignee_id, s.escalated_at, s.escalation_note,'
    ' a.full_name AS assignee_name,'
    " (SELECT MIN(at) FROM grievance_events e WHERE e.grievance_id = g.id AND e.status != 'Submitted' AND e.by_user IS DISTINCT FROM g.user_id) AS responded_at,"
    " (SELECT MIN(at) FROM grievance_events e WHERE e.grievance_id = g.id AND e.status = 'Resolved' AND e.by_user IS DISTINCT FROM g.user_id) AS resolved_at"
    ' FROM grievances g JOIN users u ON u.id = g.user_id LEFT JOIN grievance_staff s ON s.grievance_id = g.id'
    ' LEFT JOIN users a ON a.id = s.assignee_id')


def hours(start, end):
    return None if end is None else round(max(0, end - start) / _HOUR, 1)


def overdue(row, now):
    return row['status'] != 'Resolved' and row['responded_at'] is None and now - row['created_at'] > RESPONSE_TARGET_HOURS * _HOUR


def grievance_rows(db, where='', args=(), limit=200):
    return db.all(f"{_GRIEVANCE_SQL} {where} ORDER BY g.status = 'Resolved', s.escalated_at IS NULL, g.created_at LIMIT {int(limit)}", args)


def response_summary(db, now=None):
    now = now or now_ms()
    rows = db.all(f'{_GRIEVANCE_SQL} WHERE u.is_demo = 0')
    open_rows = [r for r in rows if r['status'] != 'Resolved']
    answered = [r['responded_at'] - r['created_at'] for r in rows if r['responded_at'] is not None]
    resolved = [r['resolved_at'] - r['created_at'] for r in rows if r['resolved_at'] is not None]
    average = lambda spans: round(sum(spans) / len(spans) / _HOUR, 1) if spans else None
    return {'open': len(open_rows), 'unassigned': sum(not r['assignee_id'] for r in open_rows),
            'escalated': sum(r['escalated_at'] is not None for r in open_rows), 'overdue': sum(overdue(r, now) for r in open_rows),
            'answered': len(answered), 'avgFirstResponseHours': average(answered),
            'resolved': len(resolved), 'avgResolutionHours': average(resolved), 'targetHours': RESPONSE_TARGET_HOURS}


# ------------------------------------------------------------------ metrics

def _counts(db, source, column, week, month):
    row = db.one(f'SELECT COUNT(*) AS total, COUNT(*) FILTER (WHERE {column} >= ?) AS last7, COUNT(*) FILTER (WHERE {column} >= ?) AS last30 FROM {source}',
                 (week, month))
    return {'total': row['total'], 'last7': row['last7'], 'last30': row['last30']}


def metrics(db, now=None, today=None):
    now, today = now or now_ms(), today or today_ist()
    week, month = now - 7 * _DAY, now - 30 * _DAY

    def active(days):
        return db.one('SELECT COUNT(DISTINCT a.user_id) AS n FROM user_activity a JOIN users u ON u.id = a.user_id'
                      ' WHERE u.is_demo = 0 AND a.day >= ?', ((today - timedelta(days=days - 1)).isoformat(),))['n']

    users = _counts(db, 'users WHERE is_demo = 0 AND deleted_at IS NULL', 'created_at', week, month)
    users['byRole'] = {r['role']: r['n'] for r in db.all('SELECT role, COUNT(*) AS n FROM users WHERE is_demo = 0 AND deleted_at IS NULL GROUP BY role')}
    orders = _counts(db, 'orders o JOIN users u ON u.id = o.farmer_id WHERE u.is_demo = 0 AND o.deleted_at IS NULL', 'o.created_at', week, month)
    orders['value'] = db.one('SELECT COALESCE(SUM(o.amount), 0) AS n FROM orders o JOIN users u ON u.id = o.farmer_id WHERE u.is_demo = 0 AND o.deleted_at IS NULL')['n']
    # Lots a forward contract created were never open to bids, so they are left out of the waiting time.
    waits = db.all(
        'SELECT l.created_at, (SELECT MIN(o.created_at) FROM offers o JOIN users b ON b.id = o.buyer_id'
        ' WHERE o.lot_id = l.id AND b.is_demo = 0) AS first_bid FROM lots l JOIN users u ON u.id = l.user_id'
        ' WHERE u.is_demo = 0 AND l.deleted_at IS NULL AND l.id NOT IN (SELECT o.lot_id FROM orders o JOIN contracts c ON c.order_id = o.id WHERE o.lot_id IS NOT NULL)')
    spans = sorted(max(0, r['first_bid'] - r['created_at']) for r in waits if r['first_bid'] is not None)
    median = None
    if spans:
        middle = len(spans) // 2
        median = spans[middle] if len(spans) % 2 else (spans[middle - 1] + spans[middle]) / 2
    alert_source = 'alert_events e JOIN users u ON u.id = e.user_id WHERE u.is_demo = 0'
    alerts = _counts(db, alert_source, 'e.at', week, month)
    alerts['byKind'] = {r['kind']: r['n'] for r in db.all(f'SELECT e.kind, COUNT(*) AS n FROM {alert_source} GROUP BY e.kind')}
    first_day = db.one('SELECT MIN(day) AS d FROM user_activity')['d']
    ai_source = "audit_log a JOIN users u ON u.id = a.user_id WHERE u.is_demo = 0 AND a.action IN ('ai_chat', 'ai_grade', 'ai_parse_lot')"
    assistant = _counts(db, ai_source, 'a.at', week, month)
    assistant['byKind'] = {r['action']: r['n'] for r in db.all(f'SELECT a.action, COUNT(*) AS n FROM {ai_source} GROUP BY a.action')}
    return {
        'users': users,
        'activeUsers': {'today': active(1), 'last7': active(7), 'last30': active(30), 'countedSince': first_day},
        'lots': _counts(db, 'lots l JOIN users u ON u.id = l.user_id WHERE u.is_demo = 0 AND l.deleted_at IS NULL', 'l.created_at', week, month),
        'bids': _counts(db, 'offers o JOIN users u ON u.id = o.buyer_id WHERE u.is_demo = 0', 'o.created_at', week, month),
        'orders': orders,
        'firstBid': {'lotsWithBids': len(spans), 'lotsWithoutBids': len(waits) - len(spans),
                     'averageHours': round(sum(spans) / len(spans) / _HOUR, 1) if spans else None,
                     'medianHours': None if median is None else round(median / _HOUR, 1)},
        'alertTriggers': alerts,
        'assistant': assistant,           # how many requests, never what was asked
        'daily': daily(db, now, today),
        'crops': popular_crops(db),
    }


DAILY_DAYS = 14
_IST_OFFSET = 19_800_000        # 5 h 30 min
_EPOCH = date(1970, 1, 1)


def daily(db, now, today, days=DAILY_DAYS):
    """New accounts, lots, bids and orders for each of the last `days` days (Indian dates, oldest first), demo accounts left out."""
    since = now - (days + 1) * _DAY
    sources = {
        'users': ('users u WHERE u.is_demo = 0 AND u.deleted_at IS NULL', 'u.created_at'),
        'lots': ('lots l JOIN users u ON u.id = l.user_id WHERE u.is_demo = 0 AND l.deleted_at IS NULL', 'l.created_at'),
        'bids': ('offers o JOIN users u ON u.id = o.buyer_id WHERE u.is_demo = 0', 'o.created_at'),
        'orders': ('orders o JOIN users u ON u.id = o.farmer_id WHERE u.is_demo = 0 AND o.deleted_at IS NULL', 'o.created_at'),
    }
    labels = [(today - timedelta(days=days - 1 - i)).isoformat() for i in range(days)]
    series = {day: {k: 0 for k in sources} for day in labels}
    for kind, (source, column) in sources.items():
        for row in db.all(f'SELECT {column} AS at FROM {source} AND {column} >= ?', (since,)):
            day = (_EPOCH + timedelta(days=(row['at'] + _IST_OFFSET) // _DAY)).isoformat()
            if day in series:
                series[day][kind] += 1
    return [{'day': day, **series[day]} for day in labels]


def popular_crops(db, limit=8):
    """The crops people list, bid on and watch, most used first (demo accounts left out)."""
    lots = db.all('SELECT l.crop AS crop, COUNT(*) AS n FROM lots l JOIN users u ON u.id = l.user_id'
                  ' WHERE u.is_demo = 0 AND l.deleted_at IS NULL GROUP BY l.crop')
    bids = db.all('SELECT l.crop AS crop, COUNT(*) AS n FROM offers o JOIN lots l ON l.id = o.lot_id JOIN users u ON u.id = o.buyer_id'
                  ' WHERE u.is_demo = 0 GROUP BY l.crop')
    watched = db.all('SELECT p.crop AS crop, COUNT(*) AS n FROM price_alerts p JOIN users u ON u.id = p.user_id'
                     ' WHERE u.is_demo = 0 GROUP BY p.crop')
    table = {}
    for field, rows in (('lots', lots), ('bids', bids), ('alerts', watched)):
        for r in rows:
            table.setdefault(r['crop'], {'crop': r['crop'], 'lots': 0, 'bids': 0, 'alerts': 0})[field] = r['n']
    ranked = sorted(table.values(), key=lambda c: (-(c['lots'] + c['bids'] + c['alerts']), c['crop']))
    return ranked[:limit]


def queues(db):
    """How much is waiting for an admin."""
    one = lambda sql: db.one(sql)['n']
    return {
        'kyc': one("SELECT COUNT(*) AS n FROM kyc_applications WHERE status = 'pending'"),
        'grievances': one("SELECT COUNT(*) AS n FROM grievances WHERE status != 'Resolved'"),
        'chatReports': one('SELECT COUNT(*) AS n FROM chat_reports WHERE reviewed_at IS NULL'),
        'contractClaims': len(open_claims(db)),
        'suspended': one('SELECT COUNT(DISTINCT user_id) AS n FROM suspensions WHERE lifted_at IS NULL'),
    }


def open_claims(db):
    """Default claims a person has to decide: disputed ones, and ones against an account that is locked out."""
    return db.all(
        "SELECT c.* FROM contracts c WHERE c.status = 'active' AND c.claim_at IS NOT NULL AND (c.claim_grievance IS NOT NULL"
        ' OR EXISTS (SELECT 1 FROM suspensions x WHERE x.lifted_at IS NULL AND x.user_id ='
        ' CASE WHEN c.claim_by = c.farmer_id THEN c.buyer_id ELSE c.farmer_id END)) ORDER BY c.claim_at LIMIT 200')
