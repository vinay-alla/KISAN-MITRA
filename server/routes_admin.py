"""Admin panel routes, and the form a buyer or FPO operator fills in to be checked.

Every `/api/admin/...` route is declared with auth='admin'; app.py checks the caller and writes the audit
entry before the handler runs. Handlers only add what happened to `ctx.admin_note`.
"""
import re

from . import admin, contracts, messages, outbox
from .core import audit, grievance_dict, route, sensitive, suspension
from .routes_chat import mask_phones
from .routes_community import _advance
from .util import ApiError, bad, conflict, iso, not_found, now_ms, text

PAN_RE = re.compile(r'^[A-Z]{5}\d{4}[A-Z]$')
GSTIN_RE = re.compile(r'^(0[1-9]|[1-9]\d)[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$')
FSSAI_RE = re.compile(r'^\d{14}$')
KYC_ROLES = ('buyer', 'fpo_operator')

messages.add({
    'contract.claim_rejected': {'en': 'Support did not accept the default claim on the {crop} contract',
                                'hi': '{crop} अनुबंध पर चूक का दावा सहायता टीम ने नहीं माना',
                                'mr': '{crop} करारावरील कसुरीचा दावा सहाय्य टीमने मान्य केला नाही', 'bn': '{crop} চুক্তি খেলাপের দাবি সহায়তা দল গ্রহণ করেনি', 'te': '{crop} ఒప్పంద ఉల్లంఘన ఆరోపణను సహాయ బృందం అంగీకరించలేదు', 'ta': '{crop} ஒப்பந்த மீறல் கோரிக்கையை உதவிக் குழு ஏற்கவில்லை'},
})


def _actor(ctx):
    return ctx.user['id'] if ctx.user else None


def _not_involved(ctx, *user_ids):
    if ctx.user and ctx.user['id'] in user_ids:
        raise conflict('You are part of this case, so another admin has to handle it.', 'own_case')


def _int_param(ctx, name, what):
    try:
        value = int(ctx.params[name])
    except (ValueError, OverflowError):
        raise not_found(what)
    if not 0 < value < 2 ** 62:
        raise not_found(what)
    return value


def _note(value, label='Note', required=True):
    return text(value, label, min_len=5 if required else 0, max_len=500, required=required)


# ------------------------------------------------------------------ asking to be checked

SEALED = ('pan', 'gstin')          # stored encrypted (vault.py)


def _kyc_dict(ctx, row):
    out = {'kind': row['kind'], 'status': row['status'], 'note': row['note'], 'version': row['version'],
           'submittedAt': iso(row['submitted_at']), 'reviewedAt': iso(row['reviewed_at'])}
    keys = ('pan', 'gstin', 'fssai') if row['kind'] == 'buyer' else ('fpo', 'registration')
    out.update({k: ctx.app.vault.unseal(row[k], f'kyc_applications.{k}', row['user_id']) if k in SEALED else row[k] for k in keys if row[k]})
    return out


def _own_kyc(ctx):
    row = ctx.db.one('SELECT * FROM kyc_applications WHERE user_id = ?', (ctx.user['id'],))
    return {'application': _kyc_dict(ctx, row) if row else None}


@route('GET', '/api/kyc', roles=KYC_ROLES)
def read_kyc(ctx):
    return _own_kyc(ctx)


def _registry_number(value, label, pattern, example, required=True):
    cleaned = text(value, label, max_len=40, required=False).replace(' ', '').upper()
    if not cleaned:
        if required:
            raise bad(f'{label} is required.')
        return None
    if not pattern.match(cleaned):
        raise bad(f'{label} should look like {example}.', 'invalid_kyc')
    return cleaned


@route('PUT', '/api/kyc', roles=KYC_ROLES)
def submit_kyc(ctx):
    """Only the format is checked here. Nothing is looked up in a government registry: an admin decides."""
    if ctx.user['is_demo']:
        raise ApiError(403, 'demo_locked', 'This is a shared demo account, so it cannot send personal documents. Create your own account to try it.')
    b = ctx.body()
    fields = dict.fromkeys(('pan', 'gstin', 'fssai', 'fpo', 'registration'))
    if ctx.user['role'] == 'buyer':
        kind = 'buyer'
        fields['pan'] = _registry_number(b.get('pan'), 'PAN', PAN_RE, 'ABCDE1234F')
        fields['gstin'] = _registry_number(b.get('gstin'), 'GSTIN', GSTIN_RE, '27ABCDE1234F1Z5')
        fields['fssai'] = _registry_number(b.get('fssai'), 'FSSAI number', FSSAI_RE, 'a 14-digit number', required=False)
        if fields['gstin'][2:12] != fields['pan']:
            raise bad('The GSTIN does not contain this PAN.', 'invalid_kyc')
    else:
        kind = 'fpo'
        if not ctx.user['fpo']:
            raise conflict('Add your FPO name to your profile first.', 'no_fpo')
        fields['fpo'] = ctx.user['fpo']
        fields['registration'] = text(b.get('registration'), 'Registration number', min_len=5, max_len=40)
    if not ctx.cfg.demo_mode and not ctx.db.one('SELECT 1 FROM kyc_documents WHERE user_id = ?', (ctx.user['id'],)):
        raise conflict('Attach a photo or scan of your registration document first.', 'documents_required')
    for k in SEALED:
        fields[k] = ctx.app.vault.seal(fields[k], f'kyc_applications.{k}', ctx.user['id'])
    with ctx.db.transaction() as c:
        c.execute('SELECT pg_advisory_xact_lock(?)', (ctx.user['id'],))      # two submissions at once must not both read the same version
        old = c.execute('SELECT version FROM kyc_applications WHERE user_id = ?', (ctx.user['id'],)).fetchone()
        c.execute('INSERT INTO kyc_applications(user_id, kind, pan, gstin, fssai, fpo, registration, status, note, version, submitted_at)'
                  " VALUES (?,?,?,?,?,?,?,'pending','',?,?)"
                  ' ON CONFLICT(user_id) DO UPDATE SET kind = excluded.kind, pan = excluded.pan, gstin = excluded.gstin, fssai = excluded.fssai,'
                  " fpo = excluded.fpo, registration = excluded.registration, status = 'pending', note = '', version = excluded.version,"
                  ' submitted_at = excluded.submitted_at, reviewed_at = NULL, reviewed_by = NULL',
                  (ctx.user['id'], kind, *fields.values(), old['version'] + 1 if old else 1, now_ms()))
        c.execute('DELETE FROM fpo_verifications WHERE user_id = ?', (ctx.user['id'],))      # new details, new check
    audit(ctx, 'kyc_submit', 'user', str(ctx.user['id']))
    return _own_kyc(ctx)


# ------------------------------------------------------------------ admin: checking them

@route('GET', '/api/admin/kyc', auth='admin')
@sensitive
def kyc_queue(ctx):
    status = ctx.q('status', 'pending')
    if status not in ('pending', 'approved', 'rejected'):
        raise bad('status must be pending, approved or rejected.')
    rows = ctx.db.all(
        'SELECT k.*, u.full_name, u.company, u.phone_display, u.location, u.role, u.phone_verified_at,'
        ' (SELECT COUNT(*) FROM kyc_documents d WHERE d.user_id = k.user_id) AS documents FROM kyc_applications k JOIN users u ON u.id = k.user_id'
        ' WHERE k.status = ? ORDER BY k.submitted_at LIMIT 200', (status,))
    return {'applications': [{**_kyc_dict(ctx, r), 'userId': r['user_id'], 'name': r['full_name'], 'company': r['company'],
                              'phone': r['phone_display'], 'location': r['location'], 'role': r['role'], 'documents': r['documents'],
                              'phoneVerified': r['phone_verified_at'] is not None} for r in rows]}


@route('POST', '/api/admin/kyc/<uid>/decision', auth='admin')
def decide_kyc(ctx):
    uid = _int_param(ctx, 'uid', 'Application')
    b = ctx.body()
    decision = b.get('decision')
    if decision not in ('approve', 'reject'):
        raise bad("decision must be 'approve' or 'reject'.")
    note = _note(b.get('note'), required=decision == 'reject')
    ctx.admin_note = {'entity': 'kyc', 'note': f'{decision}: {note}'}
    with ctx.db.transaction() as c:
        row = c.execute('SELECT * FROM kyc_applications WHERE user_id = ?', (uid,)).fetchone()
        if not row:
            raise not_found('Application')
        _not_involved(ctx, uid)
        if b.get('version') != row['version']:      # approve only what was actually looked at
            raise conflict('These details have changed since you opened them. Reload and check again.', 'stale_application')
        if row['status'] != 'pending':
            raise conflict('This application has already been decided.', 'already_decided')
        status = 'approved' if decision == 'approve' else 'rejected'
        c.execute('UPDATE kyc_applications SET status = ?, note = ?, reviewed_at = ?, reviewed_by = ? WHERE user_id = ?',
                  (status, note, now_ms(), _actor(ctx), uid))
        if row['kind'] == 'fpo':
            c.execute('DELETE FROM fpo_verifications WHERE user_id = ?', (uid,))
            if status == 'approved':                # what unlocks the FPO earnings view
                c.execute('INSERT INTO fpo_verifications(user_id, fpo, verified_at) VALUES (?,?,?)', (uid, row['fpo'], now_ms()))
        admin.tell(c, uid, f'kyc.{status}', note, '#/profile')
    return {'ok': True, 'status': status}


# ------------------------------------------------------------------ admin: grievances

def _grievance_view(ctx, row, now):
    claim = ctx.db.one("SELECT id FROM contracts WHERE claim_grievance = ? AND status = 'active'", (row['id'],))
    report = ctx.db.one('SELECT id FROM chat_reports WHERE grievance_id = ? AND reviewed_at IS NULL', (row['id'],))
    return {**grievance_dict(ctx.db, row), 'user': row['who'], 'userRole': row['who_role'], 'demo': bool(row['is_demo']),
            'assigneeId': row['assignee_id'], 'assignee': row['assignee_name'], 'escalated': row['escalated_at'] is not None,
            'escalationNote': row['escalation_note'], 'firstResponseHours': admin.hours(row['created_at'], row['responded_at']),
            'resolutionHours': admin.hours(row['created_at'], row['resolved_at']), 'ageHours': admin.hours(row['created_at'], now),
            'overdue': admin.overdue(row, now), 'chatReportId': report['id'] if report else None, 'contractId': claim['id'] if claim else None}


def _admins(db):
    return [{'id': r['id'], 'name': r['full_name']} for r in
            db.all('SELECT u.id, u.full_name FROM admins a JOIN users u ON u.id = a.user_id WHERE u.is_demo = 0 ORDER BY u.full_name')]


@route('GET', '/api/admin/grievances', auth='admin')
def grievance_queue(ctx):
    status = ctx.q('status', 'all')
    where = {'all': '', 'open': "WHERE g.status != 'Resolved'", 'resolved': "WHERE g.status = 'Resolved'"}.get(status)
    if where is None:
        raise bad('status must be all, open or resolved.')
    now = now_ms()
    return {'grievances': [_grievance_view(ctx, r, now) for r in admin.grievance_rows(ctx.db, where)],
            'summary': admin.response_summary(ctx.db, now), 'admins': _admins(ctx.db)}


def _one_grievance(ctx, gid):
    return {'grievance': _grievance_view(ctx, admin.grievance_rows(ctx.db, 'WHERE g.id = ?', (gid,), 1)[0], now_ms())}


def _open_grievance(ctx, conn):
    row = conn.execute('SELECT * FROM grievances WHERE id = ?', (ctx.params['gid'],)).fetchone()
    if not row:
        raise not_found('Grievance')
    _not_involved(ctx, row['user_id'])
    if row['status'] == 'Resolved':
        raise conflict('This grievance is already resolved.', 'already_resolved')
    return row


def _staff(conn, gid):
    conn.execute('INSERT INTO grievance_staff(grievance_id) VALUES (?) ON CONFLICT DO NOTHING', (gid,))


@route('POST', '/api/admin/grievances/<gid>/assign', auth='admin')
def assign_grievance(ctx):
    wanted = ctx.body().get('adminId', _actor(ctx))
    if not isinstance(wanted, int) or isinstance(wanted, bool) or not 0 < wanted < 2 ** 62:
        raise bad('adminId must be the id of an admin.')
    with ctx.db.transaction() as c:
        row = _open_grievance(ctx, c)
        if wanted not in {a['id'] for a in _admins(ctx.db)}:
            raise bad('adminId must be the id of an admin.')
        if wanted == row['user_id']:
            raise conflict('A grievance cannot be given to the person who raised it.', 'own_case')
        _staff(c, row['id'])
        c.execute('UPDATE grievance_staff SET assignee_id = ?, assigned_at = ? WHERE grievance_id = ?', (wanted, now_ms(), row['id']))
        if row['status'] == 'Submitted':
            admin.set_status(c, row, 'Under Review', _actor(ctx))
    ctx.admin_note = {'entity': 'grievance', 'note': f'assigned to user {wanted}'}
    return _one_grievance(ctx, ctx.params['gid'])


@route('POST', '/api/admin/grievances/<gid>/escalate', auth='admin')
def escalate_grievance(ctx):
    note = _note(ctx.body().get('note'))
    ctx.admin_note = {'entity': 'grievance', 'note': note}
    with ctx.db.transaction() as c:
        row = _open_grievance(ctx, c)
        _staff(c, row['id'])
        done = c.execute('UPDATE grievance_staff SET escalated_at = ?, escalation_note = ? WHERE grievance_id = ? AND escalated_at IS NULL',
                         (now_ms(), note, row['id'])).rowcount
        if not done:
            raise conflict('This grievance has already been escalated.', 'already_escalated')
        if row['status'] == 'Submitted':
            admin.set_status(c, row, 'Under Review', _actor(ctx))
        # The note is for the support team; the person is only told that it moved up.
        admin.tell(c, row['user_id'], 'grievance.escalated', '', '#/grievances', id=row['id'])
    return _one_grievance(ctx, ctx.params['gid'])


@route('POST', '/api/admin/grievances/<gid>/resolve', auth='admin')
def resolve_grievance(ctx):
    note = _note(ctx.body().get('note'), 'Answer')
    ctx.admin_note = {'entity': 'grievance', 'note': note}
    with ctx.db.transaction() as c:
        row = _open_grievance(ctx, c)
        need = admin.pending_decision(c, row['id'])
        if need:
            raise conflict(f'Decide the {"chat report" if need == "chat" else "contract claim"} behind this grievance instead.', 'decision_required')
        admin.set_status(c, row, 'Resolved', _actor(ctx), note)
    return _one_grievance(ctx, ctx.params['gid'])


@route('POST', '/api/admin/grievances/<gid>/advance', auth='admin')
def advance_as_admin(ctx):
    """One step along (Submitted, Under Review, Resolved), for scripts."""
    ctx.admin_note = {'entity': 'grievance'}
    row = ctx.db.one('SELECT * FROM grievances WHERE id = ?', (ctx.params['gid'],))
    if row:
        _not_involved(ctx, row['user_id'])
        if row['status'] == 'Under Review' and admin.pending_decision(ctx.db.conn(), row['id']):
            raise conflict('A decision is needed before this grievance can be closed.', 'decision_required')
    return {'grievance': _advance(ctx, ctx.params['gid'], _actor(ctx))}


# ------------------------------------------------------------------ admin: contract default claims

def _name(db, user_id):
    row = db.one('SELECT full_name, company, role FROM users WHERE id = ?', (user_id,))
    return None if not row else (row['company'] if row['role'] == 'buyer' else None) or row['full_name']


@route('GET', '/api/admin/contract-claims', auth='admin')
def claim_queue(ctx):
    out = []
    for r in admin.open_claims(ctx.db):
        accused = r['buyer_id'] if r['claim_by'] == r['farmer_id'] else r['farmer_id']
        answer = ctx.db.one('SELECT description FROM grievances WHERE id = ?', (r['claim_grievance'],)) if r['claim_grievance'] else None
        order = ctx.db.one('SELECT stage FROM orders WHERE id = ? AND deleted_at IS NULL', (r['order_id'],)) if r['order_id'] else None
        out.append({'id': r['id'], 'crop': r['crop'], 'quantity': r['quantity'], 'windowStart': r['window_start'], 'windowEnd': r['window_end'],
                    'orderId': r['order_id'], 'orderStage': order['stage'] if order else None,
                    'claimant': _name(ctx.db, r['claim_by']), 'claimantSide': 'farmer' if r['claim_by'] == r['farmer_id'] else 'buyer',
                    'accused': _name(ctx.db, accused), 'claim': r['claim_reason'], 'answer': answer['description'] if answer else None,
                    'accusedSuspended': suspension(ctx.db.conn(), accused) is not None, 'claimedAt': iso(r['claim_at'])})
    return {'claims': out}


@route('POST', '/api/admin/contract-claims/<cid>/decide', auth='admin')
def decide_claim(ctx):
    b = ctx.body()
    decision = b.get('decision')
    if decision not in ('uphold', 'reject'):
        raise bad("decision must be 'uphold' or 'reject'.")
    note = _note(b.get('note'), 'Reason')
    ctx.admin_note = {'entity': 'contract', 'note': f'{decision}: {note}'}
    contracts.sweep(ctx.db)
    with ctx.db.transaction() as c:
        row = c.execute('SELECT * FROM contracts WHERE id = ?', (ctx.params['cid'],)).fetchone()
        if not row or ctx.params['cid'] not in {r['id'] for r in admin.open_claims(ctx.db)}:
            raise not_found('Claim')
        _not_involved(ctx, row['farmer_id'], row['buyer_id'])
        accused = row['buyer_id'] if row['claim_by'] == row['farmer_id'] else row['farmer_id']
        grievance = row['claim_grievance']
        # The contract history only knows "farmer" and "buyer", so support's own entries carry no user id.
        if decision == 'uphold':
            contracts.default(c, row, accused, None, note)
        else:
            row = contracts.update(c, row, claim_by=None, claim_reason=None, claim_at=None, claim_grievance=None)
            contracts.record(c, row['id'], None, 'claim_rejected', {'reason': note})
            for uid in (row['farmer_id'], row['buyer_id']):
                contracts.tell(c, row, uid, 'claim_rejected')
        if grievance:
            admin.close_grievance(c, grievance, _actor(ctx), note)
    return {'ok': True}


# ------------------------------------------------------------------ admin: flagged chats

def _report_dict(db, r):
    reported = r['buyer_id'] if r['reporter_id'] == r['farmer_id'] else r['farmer_id']
    return {'id': r['id'], 'chatId': r['conversation_id'], 'crop': r['crop'], 'about': r['ref'], 'reason': r['reason'],
            'reporterId': r['reporter_id'], 'reporter': _name(db, r['reporter_id']), 'reportedId': reported, 'reported': _name(db, reported),
            'reportedSuspended': suspension(db.conn(), reported) is not None, 'grievanceId': r['grievance_id'],
            'createdAt': iso(r['created_at']), 'reviewedAt': iso(r['reviewed_at']), 'action': r['review_action']}


_REPORT_SQL = ('SELECT r.*, c.farmer_id, c.buyer_id, c.crop, c.ref FROM chat_reports r'
               ' JOIN conversations c ON c.id = r.conversation_id')


@route('GET', '/api/admin/chat-reports', auth='admin')
def report_queue(ctx):
    status = ctx.q('status', 'open')
    if status not in ('open', 'reviewed'):
        raise bad('status must be open or reviewed.')
    where = 'r.reviewed_at IS NULL ORDER BY r.created_at' if status == 'open' else 'r.reviewed_at IS NOT NULL ORDER BY r.reviewed_at DESC'
    return {'reports': [_report_dict(ctx.db, r) for r in ctx.db.all(f'{_REPORT_SQL} WHERE {where} LIMIT 200')]}


def _report(ctx, conn):
    """Admins reach a chat only through a report on it; there is no route to any other conversation."""
    rid = _int_param(ctx, 'rid', 'Report')
    row = conn.execute(f'{_REPORT_SQL} WHERE r.id = ?', (rid,)).fetchone()
    if not row:
        raise not_found('Report')
    _not_involved(ctx, row['farmer_id'], row['buyer_id'])
    return row


@route('GET', '/api/admin/chat-reports/<rid>', auth='admin')
@sensitive
def read_report(ctx):
    row = _report(ctx, ctx.db.conn())
    ctx.admin_note = {'entity': 'chat', 'entity_id': row['conversation_id'], 'note': f"read for report {row['id']}"}
    messages_ = ctx.db.all('SELECT * FROM chat_messages WHERE conversation_id = ? ORDER BY id DESC LIMIT 200', (row['conversation_id'],))
    return {'report': _report_dict(ctx.db, row),
            'messages': [{'from': 'reporter' if m['sender_id'] == row['reporter_id'] else 'reported', 'body': mask_phones(m['body'])[0],
                          'quick': m['quick'], 'image': ctx.file_url(m['image_file_id']) or m['image'], 'at': iso(m['created_at'])} for m in reversed(messages_)]}


@route('POST', '/api/admin/chat-reports/<rid>/review', auth='admin')
def review_report(ctx):
    b = ctx.body()
    action = b.get('action')
    if action not in ('dismiss', 'warn', 'suspend'):
        raise bad("action must be 'dismiss', 'warn' or 'suspend'.")
    note = _note(b.get('note'))
    ctx.admin_note = {'entity': 'chat_report', 'note': f'{action}: {note}'}
    with ctx.db.transaction() as c:
        row = _report(ctx, c)
        if row['reviewed_at']:
            raise conflict('This report has already been reviewed.', 'already_reviewed')
        reported = row['buyer_id'] if row['reporter_id'] == row['farmer_id'] else row['farmer_id']
        left = None
        if action == 'suspend' and not suspension(c, reported):
            left = admin.suspend(c, _actor(ctx), reported, note)
        elif action == 'warn':
            admin.tell(c, reported, 'chat.warning', note, f"#/chats/{row['conversation_id']}")
        c.execute('UPDATE chat_reports SET reviewed_at = ?, review_action = ? WHERE id = ?', (now_ms(), action, row['id']))
        if row['grievance_id']:
            admin.close_grievance(c, row['grievance_id'], _actor(ctx), note)
    return {'ok': True, **(left or {})}


# ------------------------------------------------------------------ admin: accounts

@route('GET', '/api/admin/users', auth='admin')
@sensitive
def user_list(ctx):
    q = (ctx.q('q') or '').strip()[:60]
    where, args = 'WHERE u.deleted_at IS NULL', ()
    if q:
        like = '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        where += (" AND (u.full_name ILIKE ? ESCAPE '\\' OR u.phone_display ILIKE ? ESCAPE '\\' OR u.company ILIKE ? ESCAPE '\\'"
                  " OR u.fpo ILIKE ? ESCAPE '\\')")
        args = (like,) * 4
    rows = ctx.db.all(
        'SELECT u.id, u.phone_display, u.role, u.full_name, u.company, u.created_at, u.last_login_at, u.is_demo, a.user_id AS admin_id,'
        ' k.status AS kyc, x.reason AS suspended_reason, x.created_at AS suspended_at FROM users u'
        ' LEFT JOIN admins a ON a.user_id = u.id LEFT JOIN kyc_applications k ON k.user_id = u.id'
        f' LEFT JOIN suspensions x ON x.user_id = u.id AND x.lifted_at IS NULL {where} ORDER BY x.id IS NULL, u.id DESC LIMIT 200', args)
    return {'users': [{'id': r['id'], 'phone': r['phone_display'], 'role': r['role'], 'name': r['full_name'], 'company': r['company'],
                       'createdAt': iso(r['created_at']), 'lastLoginAt': iso(r['last_login_at']), 'demo': bool(r['is_demo']),
                       'isAdmin': r['admin_id'] is not None, 'kyc': r['kyc'],
                       'suspended': {'reason': r['suspended_reason'], 'since': iso(r['suspended_at'])} if r['suspended_reason'] else None}
                      for r in rows]}


@route('POST', '/api/admin/users/<uid>/suspend', auth='admin')
def suspend_user(ctx):
    uid = _int_param(ctx, 'uid', 'User')
    reason = _note(ctx.body().get('reason'), 'Reason')
    ctx.admin_note = {'entity': 'user', 'note': reason}
    with ctx.db.transaction() as c:
        left = admin.suspend(c, _actor(ctx), uid, reason)
    return {'ok': True, **left}


@route('POST', '/api/admin/users/<uid>/unsuspend', auth='admin')
def unsuspend_user(ctx):
    uid = _int_param(ctx, 'uid', 'User')
    ctx.admin_note = {'entity': 'user', 'note': 'suspension lifted'}
    with ctx.db.transaction() as c:
        admin.lift(c, _actor(ctx), uid)
    return {'ok': True}


# ------------------------------------------------------------------ admin: numbers and the audit log

@route('GET', '/api/admin/metrics', auth='admin')
def read_metrics(ctx):
    return {'metrics': admin.metrics(ctx.db), 'grievances': admin.response_summary(ctx.db), 'queues': admin.queues(ctx.db)}


@route('GET', '/api/admin/audit', auth='admin')
def read_audit(ctx):
    limit = ctx.q_int('limit', 100, 1, 500)
    before = ctx.q_int('before', 2 ** 62, 1, 2 ** 62)
    rows = ctx.db.all('SELECT * FROM admin_audit WHERE id < ? ORDER BY id DESC LIMIT ?', (before, limit))
    return {'entries': [{'id': r['id'], 'at': iso(r['at']), 'adminId': r['admin_id'], 'admin': r['admin_name'], 'action': r['action'],
                         'method': r['method'], 'path': r['path'], 'entity': r['entity'], 'entityId': r['entity_id'], 'note': r['note'],
                         'outcome': r['outcome'], 'ip': r['ip']} for r in rows]}


# ------------------------------------------------------------------ admin: messages that could not be delivered

@route('GET', '/api/admin/outbox', auth='admin')
def read_outbox(ctx):
    """What is waiting to be delivered, and the messages that were given up on (no message text: only who, how many tries, why)."""
    dead = ctx.db.all("SELECT id, user_id, channel, attempts, last_error, created_at FROM outbox WHERE status = 'dead' ORDER BY id DESC LIMIT 50")
    s = outbox.summary(ctx.db)
    return {'counts': s['counts'], 'oldestPending': iso(s['oldestPending']) if s['oldestPending'] else None,
            'dead': [{'id': r['id'], 'userId': r['user_id'], 'channel': r['channel'], 'attempts': r['attempts'], 'error': r['last_error'], 'at': iso(r['created_at'])} for r in dead]}


@route('POST', '/api/admin/outbox/<oid>/retry', auth='admin')
def retry_outbox(ctx):
    oid = _int_param(ctx, 'oid', 'Message')
    ctx.admin_note = {'entity': 'outbox', 'entity_id': str(oid), 'note': 'put back for another try'}
    done = ctx.db.write("UPDATE outbox SET status = 'pending', attempts = 0, next_attempt_at = ?, last_error = NULL WHERE id = ? AND status = 'dead'", (now_ms(), oid)).rowcount
    if not done:
        raise not_found('Message')
    ctx.app.enqueue('deliver_outbox')
    return {'ok': True}
