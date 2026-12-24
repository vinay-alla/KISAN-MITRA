"""What the server holds about a person (for the download), what it erases when they leave, and what it keeps and why.

The three lists below are checked against the database definition by server/tests/test_privacy.py: every column that points at
`users.id` must be named in EXPORT (or in NOT_EXPORTED with a reason), and in ERASED (or in KEPT with a reason). A new table
that refers to a user therefore cannot be added without deciding what happens to it here.
"""
from __future__ import annotations

import datetime
import decimal

from .util import now_ms
from .vault import SEALED

DAY_MS = 86_400_000

# (name in the download, table, the columns that link a row to the person, columns left out). A row is included if ANY linking column is the person.
EXPORT = (
    ('account', 'users', ('id',), {'password_hash'}),
    ('signIns', 'sessions', ('user_id',), {'id'}),                           # the session id is the secret itself
    ('lots', 'lots', ('user_id',), {'photo'}),
    ('offers', 'offers', ('buyer_id', 'farmer_id'), set()),
    ('orders', 'orders', ('buyer_id', 'farmer_id'), set()),
    ('orderEvents', 'order_events', ('user_id',), set()),
    ('contracts', 'contracts', ('buyer_id', 'farmer_id'), set()),
    ('contractEvents', 'contract_events', ('user_id',), set()),
    ('ratingsGiven', 'ratings', ('rater_id',), set()),
    ('ratingsReceived', 'ratings', ('ratee_id',), set()),
    ('grievances', 'grievances', ('user_id',), set()),
    ('grievanceEvents', 'grievance_events', ('by_user',), set()),
    ('demands', 'demands', ('buyer_id',), set()),
    ('demandResponses', 'demand_responses', ('farmer_id',), set()),
    ('poolContributions', 'pool_contributions', ('user_id',), set()),
    ('tripBookings', 'trip_bookings', ('user_id',), set()),
    ('bookings', 'bookings', ('user_id',), set()),
    ('notifications', 'notifications', ('user_id',), set()),
    ('priceAlerts', 'price_alerts', ('user_id',), set()),
    ('alertEvents', 'alert_events', ('user_id',), set()),
    ('priceReports', 'price_reports', ('user_id',), set()),
    ('cropChecks', 'crop_checks', ('user_id',), {'thumbnail'}),
    ('feedback', 'feedback', ('user_id',), set()),
    ('activityDays', 'user_activity', ('user_id',), set()),
    ('pushSubscriptions', 'push_subscriptions', ('user_id',), {'p256dh', 'auth'}),        # the keys are secrets of the browser
    ('verification', 'kyc_applications', ('user_id',), set()),
    ('verificationDocuments', 'kyc_documents', ('user_id',), {'data'}),                 # the file itself is not in the download; it is listed
    ('fpoShares', 'fpo_shares', ('farmer_id',), set()),
    ('fpoVerifications', 'fpo_verifications', ('user_id',), set()),
    ('chats', 'conversations', ('buyer_id', 'farmer_id'), set()),
    ('chatMessagesSent', 'chat_messages', ('sender_id',), {'image'}),
    ('chatsBlocked', 'chat_blocks', ('blocker_id',), set()),
    ('chatReports', 'chat_reports', ('reporter_id',), set()),
    ('payments', 'payments', ('payer_id',), set()),
    ('saleChoices', 'sale_choices', ('farmer_id',), set()),
    ('suspensions', 'suspensions', ('user_id',), set()),
    ('adminRole', 'admins', ('user_id',), set()),
    ('adminSecondFactor', 'admin_totp', ('user_id',), {'secret', 'pending', 'last_step'}),
    ('adminRecoveryCodes', 'admin_recovery_codes', ('user_id',), {'code_hash'}),
    ('storedFiles', 'files', ('owner_id',), {'storage_key', 'sha256'}),
    ('actionLog', 'audit_log', ('user_id',), set()),
)

# (table, column) pairs that point at a user and are NOT in the download, and why.
NOT_EXPORTED = {
    ('chat_blocks', 'blocked_id'): 'a block somebody else placed is that person\'s record',
    ('kyc_applications', 'reviewed_by'): 'the reviewing admin; a record about the applicant, not about the admin as a person',
    ('suspensions', 'by_admin'): 'the admin who acted',
    ('suspensions', 'lifted_by'): 'the admin who acted',
    ('contracts', 'turn'): 'whose move it is in a negotiation; the same contract is exported through its parties',
    ('contracts', 'cancelled_by'): 'the contract is exported through its parties',
    ('contracts', 'defaulted_by'): 'the contract is exported through its parties',
    ('contracts', 'claim_by'): 'the contract is exported through its parties',
    ('grievance_staff', 'assignee_id'): 'an admin\'s own work assignment',
    ('outbox', 'user_id'): 'a delivery-queue copy of notifications, which are exported',
}

# (table, column) pairs whose rows are removed when the account is deleted (in one transaction, with the account's name and number).
ERASED = (
    ('sessions', 'user_id'), ('push_subscriptions', 'user_id'), ('notifications', 'user_id'), ('price_alerts', 'user_id'),
    ('alert_events', 'user_id'), ('bookings', 'user_id'), ('pool_contributions', 'user_id'), ('trip_bookings', 'user_id'),
    ('crop_checks', 'user_id'), ('price_reports', 'user_id'), ('kyc_applications', 'user_id'), ('kyc_documents', 'user_id'),
    ('fpo_shares', 'farmer_id'), ('fpo_verifications', 'user_id'), ('admins', 'user_id'), ('admin_totp', 'user_id'), ('admin_recovery_codes', 'user_id'), ('user_activity', 'user_id'),
    ('demands', 'buyer_id'), ('demand_responses', 'farmer_id'), ('chat_blocks', 'blocker_id'), ('chat_blocks', 'blocked_id'),
    ('feedback', 'user_id'), ('outbox', 'user_id'), ('files', 'owner_id'),
)

# Pairs that stay after the account is deleted, and why. The account row itself stays, with no name, number or password, so these still point at someone.
KEPT = {
    ('lots', 'user_id'): 'closed on deletion; the photo is removed; orders and bids refer to the lot',
    ('offers', 'buyer_id'): 'the other side\'s record of a bid; keeps the name used at the time',
    ('offers', 'farmer_id'): 'the other side\'s record of a bid; keeps the name used at the time',
    ('orders', 'buyer_id'): 'the other side\'s record of a sale; accounting',
    ('orders', 'farmer_id'): 'the other side\'s record of a sale; accounting',
    ('order_events', 'user_id'): 'part of the order history',
    ('contracts', 'buyer_id'): 'the other side\'s record; deletion is refused while one is in progress',
    ('contracts', 'farmer_id'): 'the other side\'s record; deletion is refused while one is in progress',
    ('contracts', 'turn'): 'part of the contract', ('contracts', 'cancelled_by'): 'part of the contract',
    ('contracts', 'defaulted_by'): 'part of the contract', ('contracts', 'claim_by'): 'part of the contract',
    ('contract_events', 'user_id'): 'part of the contract history',
    ('ratings', 'rater_id'): 'the other side\'s reputation depends on it', ('ratings', 'ratee_id'): 'the person\'s reputation record for the other side',
    ('grievances', 'user_id'): 'a complaint is also a record for the people and admins who handled it',
    ('grievance_events', 'by_user'): 'part of the complaint history',
    ('grievance_staff', 'assignee_id'): 'an admin\'s assignment',
    ('kyc_applications', 'reviewed_by'): 'the reviewing admin',
    ('suspensions', 'user_id'): 'a safety record: a suspended person cannot start again by deleting and re-registering with the same number',
    ('suspensions', 'by_admin'): 'the admin who acted', ('suspensions', 'lifted_by'): 'the admin who acted',
    ('conversations', 'farmer_id'): 'the other side\'s chat; the person\'s messages are erased by the retention job after KM_DELETED_CHAT_KEEP_DAYS',
    ('conversations', 'buyer_id'): 'the other side\'s chat; the person\'s messages are erased by the retention job after KM_DELETED_CHAT_KEEP_DAYS',
    ('chat_messages', 'sender_id'): 'text stays for the other side for KM_DELETED_CHAT_KEEP_DAYS; pictures are removed at once',
    ('chat_reports', 'reporter_id'): 'moderation record',
    ('payments', 'payer_id'): 'accounting; holds no name or number',
    ('sale_choices', 'farmer_id'): 'a number about a sale, no personal text',
    ('audit_log', 'user_id'): 'the address is cleared on deletion; the line goes after KM_AUDIT_KEEP_DAYS',
}


def _plain(value):
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return float(value) if value == value.to_integral_value() or abs(value) < 10 ** 12 else str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return f'<{len(bytes(value))} bytes not included>'
    return value


def build_export(db, uid: int, vault) -> dict:
    """Everything the server holds about this person, as plain JSON. Secrets (the password hash, session ids, push keys) and file
    contents are left out; files are listed."""
    out = {'exportedAt': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
           'about': 'A copy of what Kisan Mitra holds about you. Pictures and documents are listed, not included. Records you share with another person '
                    '(an order, a chat) show your side; the other person\'s own messages and details are not part of your data.'}
    for name, table, columns, left_out in EXPORT:
        where = ' OR '.join(f'{c} = ?' for c in columns)
        rows = db.all(f'SELECT * FROM {table} WHERE {where}', tuple(uid for _ in columns))      # table and column names are the constants above
        opened = {column for t, column, _ in SEALED if t == table}
        shown = [{k: vault.unseal(v, f'{table}.{k}', uid) if k in opened else _plain(v) for k, v in dict(r).items() if k not in left_out} for r in rows]
        out[name] = shown[0] if name in ('account', 'verification') and len(shown) == 1 else shown
    return out


def erase_media(conn, uid: int) -> list[str]:
    """Removes every picture the person put into a lot or a chat, and every stored file they own. Returns the storage keys to delete from the bucket."""
    keys = [r['storage_key'] for r in conn.execute('SELECT storage_key FROM files WHERE owner_id = ?', (uid,)).fetchall()]
    conn.execute('UPDATE lots SET photo = NULL, photo_file_id = NULL WHERE user_id = ?', (uid,))
    conn.execute('UPDATE chat_messages SET image = NULL, image_file_id = NULL WHERE sender_id = ?', (uid,))
    return keys


def apply_retention(app) -> dict:
    """Deletes what has outlived its purpose: old action-log lines, and the chat text of accounts deleted long ago. Safe to run twice."""
    db, cfg, now = app.db, app.cfg, now_ms()
    audit = db.write('DELETE FROM audit_log WHERE at < ?', (now - cfg.audit_keep_days * DAY_MS,)).rowcount
    chat = db.write(
        'DELETE FROM chat_messages m WHERE m.sender_id IN (SELECT id FROM users WHERE deleted_at IS NOT NULL AND deleted_at < ?)'
        ' AND NOT EXISTS (SELECT 1 FROM chat_reports r WHERE r.conversation_id = m.conversation_id AND r.reviewed_at IS NULL)',
        (now - cfg.deleted_chat_keep_days * DAY_MS,)).rowcount
    return {'audit_log': audit, 'chat_messages': chat}

