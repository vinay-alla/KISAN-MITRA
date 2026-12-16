"""Chat between one farmer and one buyer about one lot or order.

Messages are stored in PostgreSQL and announced on the existing event stream (the event carries only the chat
id; the client re-reads, so a message is never pushed to anyone who could not fetch it). Phone numbers are
shared only once an order exists: until then the other side's number is withheld and numbers typed into a
message are masked.
"""
import re

from . import messages
from .ai import IMAGE_RE
from .core import audit, notify, route, suspension
from .events import queue_event
from .util import ApiError, bad, client_id, conflict, iso, new_id, not_found, now_ms, text

QUICK_REPLIES = {
    'price_final': {'en': 'Price is final', 'hi': 'भाव अंतिम है', 'mr': 'भाव अंतिम आहे', 'bn': 'দাম চূড়ান্ত', 'te': 'ఇదే చివరి ధర', 'ta': 'விலை இறுதியானது'},
    'tomorrow': {'en': 'Can deliver tomorrow', 'hi': 'कल पहुँचा सकता हूँ', 'mr': 'उद्या पोहोचवू शकतो', 'bn': 'কাল পৌঁছে দিতে পারব', 'te': 'రేపు డెలివరీ చేయగలను', 'ta': 'நாளை டெலிவரி செய்ய முடியும்'},
    'send_photo': {'en': 'Send photo', 'hi': 'फ़ोटो भेजें', 'mr': 'फोटो पाठवा', 'bn': 'ছবি পাঠান', 'te': 'ఫోటో పంపండి', 'ta': 'படம் அனுப்புங்கள்'},
}
MAX_BODY = 1000
MAX_IMAGE_CHARS = 450_000
PER_MINUTE = 40
PHOTOS_PER_DAY = 30       # photos are stored in the database, so they are capped per sender
CLIENT_ID_RE = re.compile(r'^[A-Za-z0-9_-]{6,40}$')
# An Indian mobile number however it is spaced, in any script's digits, with or without +91 / 0.
_PHONE = re.compile(r'(?<!\d)(?:(?:\+|00)?(?:91|९१|৯১|౯౧|௯௧)[\s.\-]{0,2}|[0०০౦௦][\s.\-]?)?\d(?:[\s.\-()]{0,2}\d){9}(?!\d)')

messages.add({
    'chat.new.title': {'en': 'New message from {name}', 'hi': '{name} का नया संदेश', 'mr': '{name} कडून नवीन संदेश', 'bn': '{name}-এর নতুন বার্তা', 'te': '{name} నుండి కొత్త సందేశం', 'ta': '{name} அனுப்பிய புதிய செய்தி'},
    'chat.photo': {'en': 'Photo', 'hi': 'फ़ोटो', 'mr': 'फोटो', 'bn': 'ছবি', 'te': 'ఫోటో', 'ta': 'படம்'},
})


def mask_phones(body: str):
    """(masked text, whether anything was hidden). A deterrent: numbers written out in words get through."""
    def hide(match):
        digits = [int(c) for c in match.group() if c.isdecimal()]
        return '••••••••••' if digits[-10] >= 6 else match.group()
    out = _PHONE.sub(hide, body)
    return out, out != body


def _order_between(conn, chat):
    """The accepted order that lets these two see each other's number, or None."""
    column = 'id' if chat['kind'] == 'order' else 'lot_id'
    return conn.execute(f'SELECT id FROM orders WHERE {column} = ? AND farmer_id = ? AND buyer_id = ? AND deleted_at IS NULL',
                        (chat['ref'], chat['farmer_id'], chat['buyer_id'])).fetchone()


def _other(chat, user_id):
    return chat['buyer_id'] if user_id == chat['farmer_id'] else chat['farmer_id']


def _blocked(conn, a, b):
    return conn.execute('SELECT blocker_id FROM chat_blocks WHERE (blocker_id = ? AND blocked_id = ?) OR (blocker_id = ? AND blocked_id = ?)',
                        (a, b, b, a)).fetchall()


def _own_chat(ctx, conn):
    try:
        cid = int(ctx.params['cid'])
    except (ValueError, OverflowError):
        raise not_found('Chat')
    row = conn.execute('SELECT * FROM conversations WHERE id = ? AND (farmer_id = ? OR buyer_id = ?)',
                       (cid, ctx.user['id'], ctx.user['id'])).fetchone() if 0 < cid < 2 ** 62 else None
    if not row:
        raise not_found('Chat')
    return row


def _display_name(row):
    return (row['company'] if row['role'] == 'buyer' else None) or row['full_name']


def _chat_dict(conn, chat, me):
    other = conn.execute('SELECT id, role, full_name, company, phone_display FROM users WHERE id = ?', (_other(chat, me),)).fetchone()
    last = conn.execute('SELECT * FROM chat_messages WHERE conversation_id = ? ORDER BY id DESC LIMIT 1', (chat['id'],)).fetchone()
    unread = conn.execute('SELECT COUNT(*) AS n FROM chat_messages WHERE conversation_id = ? AND sender_id != ? AND read_at IS NULL', (chat['id'], me)).fetchone()['n']
    blocks = {r['blocker_id'] for r in _blocked(conn, me, other['id'])}
    out = {'id': chat['id'], 'kind': chat['kind'], 'ref': chat['ref'], 'crop': chat['crop'], 'with': _display_name(other), 'unread': unread,
           'blocked': bool(blocks), 'blockedByMe': me in blocks,
           'readUpTo': conn.execute('SELECT COALESCE(MAX(id), 0) AS n FROM chat_messages WHERE conversation_id = ? AND sender_id = ? AND read_at IS NOT NULL', (chat['id'], me)).fetchone()['n'],
           'phone': other['phone_display'] if _order_between(conn, chat) and not blocks else None,
           'last': None, 'lastAt': iso(chat['last_at'])}
    if last:
        out['last'] = {'body': last['body'][:80], 'quick': last['quick'], 'image': bool(last['image'] or last['image_file_id']), 'mine': last['sender_id'] == me, 'at': iso(last['created_at'])}
    return out


def _message_dict(row, me, file_url=None):
    image = (file_url(row['image_file_id']) if file_url else None) or row['image']
    return {'id': row['id'], 'mine': row['sender_id'] == me, 'body': row['body'], 'quick': row['quick'], 'image': image,
            'clientId': row['client_id'] if row['sender_id'] == me else None, 'at': iso(row['created_at']), 'read': row['read_at'] is not None}


def unread_total(db, user_id) -> int:
    return db.one('SELECT COUNT(*) AS n FROM chat_messages m JOIN conversations c ON c.id = m.conversation_id'
                  ' WHERE (c.farmer_id = ? OR c.buyer_id = ?) AND m.sender_id != ? AND m.read_at IS NULL', (user_id, user_id, user_id))['n']


# ------------------------------------------------------------------ opening a chat

def _context(ctx, conn, b):
    """(farmer_id, buyer_id, kind, ref, crop) for a request to talk about an order, a bid or a lot."""
    me = ctx.user['id']
    if b.get('orderId'):
        o = conn.execute('SELECT * FROM orders WHERE id = ? AND (farmer_id = ? OR buyer_id = ?) AND deleted_at IS NULL', (str(b['orderId'])[:24], me, me)).fetchone()
        if not o:
            raise not_found('Order')
        if not o['buyer_id']:
            raise conflict('This order has no registered buyer to chat with.', 'no_counterparty')
        return o['farmer_id'], o['buyer_id'], 'order', o['id'], o['crop']
    if b.get('offerId'):
        o = conn.execute('SELECT * FROM offers WHERE id = ? AND (farmer_id = ? OR buyer_id = ?)', (str(b['offerId'])[:24], me, me)).fetchone()
        if not o:
            raise not_found('Offer')
        if not o['farmer_id'] or not o['lot_id']:
            raise conflict('This is a sample listing, so there is no one to chat with.', 'no_counterparty')
        return o['farmer_id'], o['buyer_id'], 'lot', o['lot_id'], o['crop']
    if b.get('lotId'):
        if ctx.user['role'] != 'buyer':
            raise ApiError(403, 'forbidden', 'Farmers start a chat from a bid or an order.')
        lot = conn.execute('SELECT * FROM lots WHERE id = ? AND deleted_at IS NULL', (str(b['lotId'])[:24],)).fetchone()
        involved = lot and conn.execute('SELECT 1 FROM offers WHERE lot_id = ? AND buyer_id = ?', (lot['id'], me)).fetchone()
        if not lot or (lot['status'] in ('Offer Accepted', 'Pending Pickup', 'Payment Received', 'Sold') and not involved):
            raise not_found('Lot')
        return lot['user_id'], me, 'lot', lot['id'], lot['crop']
    raise bad('Say what the chat is about: orderId, offerId or lotId.')


@route('POST', '/api/chats', roles=('farmer', 'buyer'))
def open_chat(ctx):
    b = ctx.body()
    now = now_ms()
    with ctx.db.transaction() as c:
        farmer_id, buyer_id, kind, ref, crop = _context(ctx, c, b)
        if farmer_id == buyer_id:
            raise conflict('You cannot chat with yourself.', 'no_counterparty')
        demo = {r['is_demo'] for r in c.execute('SELECT is_demo FROM users WHERE id IN (?, ?)', (farmer_id, buyer_id))}
        if len(demo) > 1:       # whatever a visitor types on a shared account must never reach a real person
            raise ApiError(403, 'demo_locked', 'Demo accounts can only chat with other demo accounts.')
        row = c.execute('SELECT * FROM conversations WHERE farmer_id = ? AND buyer_id = ? AND kind = ? AND ref = ?', (farmer_id, buyer_id, kind, ref)).fetchone()
        if not row:
            if _blocked(c, farmer_id, buyer_id) or suspension(c, farmer_id) or suspension(c, buyer_id):
                raise ApiError(403, 'chat_blocked', "You can't send messages in this chat.")
            row = c.execute('INSERT INTO conversations(farmer_id, buyer_id, kind, ref, crop, created_at, last_at) VALUES (?,?,?,?,?,?,?) RETURNING *',
                            (farmer_id, buyer_id, kind, ref, crop, now, now)).fetchone()
        out = _chat_dict(c, row, ctx.user['id'])
    return 201, {'chat': out}


@route('GET', '/api/chats', roles=('farmer', 'buyer'))
def list_chats(ctx):
    me = ctx.user['id']
    conn = ctx.db.conn()
    rows = ctx.db.all('SELECT * FROM conversations WHERE farmer_id = ? OR buyer_id = ? ORDER BY last_at DESC LIMIT 100', (me, me))
    return {'chats': [_chat_dict(conn, r, me) for r in rows], 'unread': unread_total(ctx.db, me)}


@route('GET', '/api/chats/<cid>', roles=('farmer', 'buyer'))
def read_chat(ctx):
    me = ctx.user['id']
    conn = ctx.db.conn()
    chat = _own_chat(ctx, conn)
    after = ctx.q_int('after', 0, 0, 2 ** 62)
    # The newest 100, oldest first.
    rows = ctx.db.all('SELECT * FROM chat_messages WHERE conversation_id = ? AND id > ? ORDER BY id DESC LIMIT 100', (chat['id'], after))
    return {'chat': _chat_dict(conn, chat, me), 'messages': [_message_dict(r, me, ctx.file_url) for r in reversed(rows)]}


@route('POST', '/api/chats/<cid>/read', roles=('farmer', 'buyer'))
def mark_chat_read(ctx):
    me = ctx.user['id']
    with ctx.db.transaction() as c:
        chat = _own_chat(ctx, c)
        changed = c.execute('UPDATE chat_messages SET read_at = ? WHERE conversation_id = ? AND sender_id != ? AND read_at IS NULL',
                            (now_ms(), chat['id'], me)).rowcount
        c.execute("UPDATE notifications SET read_at = ? WHERE user_id = ? AND link = ? AND read_at IS NULL", (now_ms(), me, f"#/chats/{chat['id']}"))
        if changed:
            queue_event('chat', {'chatId': chat['id'], 'read': True}, user_id=_other(chat, me))
    return {'ok': True, 'unread': unread_total(ctx.db, me)}


@route('POST', '/api/chats/<cid>/messages', roles=('farmer', 'buyer'))
def send_message(ctx):
    b = ctx.body()
    me = ctx.user['id']
    cid_key = b.get('clientId')
    if not isinstance(cid_key, str) or not CLIENT_ID_RE.match(cid_key):
        raise bad('clientId (6-40 letters, digits, - or _) is required so a retry cannot send twice.')
    quick, image = b.get('quick') or None, b.get('image') or None
    if quick is not None and (not isinstance(quick, str) or quick not in QUICK_REPLIES):
        raise bad('Unknown quick reply.')
    body = text(b.get('body'), 'Message', max_len=MAX_BODY, required=False, collapse=False)
    if image is not None:
        if not isinstance(image, str) or len(image) > MAX_IMAGE_CHARS or not IMAGE_RE.match(image):
            raise bad('image must be a JPEG, PNG or WebP data URL under about 330 KB.', 'invalid_image')
        if ctx.user['is_demo']:
            raise ApiError(403, 'demo_locked', 'Shared demo accounts cannot send photos.')
    if not (body or quick or image):
        raise bad('Write a message, pick a quick reply or attach a photo.', 'empty_message')
    wait = ctx.app.limiter.blocked_for(f'chat|{me}', PER_MINUTE, 60)
    if wait:
        raise ApiError(429, 'rate_limited', 'You are sending messages very quickly. Wait a moment.', headers={'Retry-After': str(wait)})
    now = now_ms()
    with ctx.db.transaction() as c:
        chat = _own_chat(ctx, c)
        c.execute('SELECT id FROM users WHERE id = ? FOR NO KEY UPDATE', (me,))     # one send at a time per person: a retry, the photo limit and "first unread" all depend on it
        old = c.execute('SELECT * FROM chat_messages WHERE sender_id = ? AND client_id = ?', (me, cid_key)).fetchone()
        if old:                          # the first try got through and only the reply was lost
            return 200, {'message': _message_dict(old, me, ctx.file_url), 'masked': False}
        other = _other(chat, me)
        if image and c.execute('SELECT COUNT(*) AS n FROM chat_messages WHERE sender_id = ? AND (image IS NOT NULL OR image_file_id IS NOT NULL) AND created_at > ?', (me, now - 86_400_000)).fetchone()['n'] >= PHOTOS_PER_DAY:
            raise ApiError(429, 'photo_limit', 'You have sent the most photos allowed in one day.')
        if _blocked(c, me, other) or suspension(c, other):
            raise ApiError(403, 'chat_blocked', "You can't send messages in this chat.")
        masked = False
        if body and not _order_between(c, chat):
            body, masked = mask_phones(body)
        first_unread = not c.execute('SELECT 1 FROM chat_messages WHERE conversation_id = ? AND sender_id = ? AND read_at IS NULL', (chat['id'], me)).fetchone()
        image_file_id = None
        if image and ctx.app.files:          # object storage: the picture goes to the bucket, the row keeps its id
            image_file_id, image = ctx.app.files.save_data_url(c, me, 'chat_image', image), None
        message_id = c.execute('INSERT INTO chat_messages(conversation_id, sender_id, body, quick, image, image_file_id, client_id, created_at) VALUES (?,?,?,?,?,?,?,?) RETURNING id',
                               (chat['id'], me, body, quick, image, image_file_id, cid_key, now)).fetchone()['id']
        c.execute('UPDATE conversations SET last_at = ? WHERE id = ?', (now, chat['id']))
        for uid in (other, me):          # me: my other open tabs
            queue_event('chat', {'chatId': chat['id']}, user_id=uid)
        if first_unread:                 # one notification per burst, not one per message
            language = messages.language_of(c, other)
            sender = c.execute('SELECT role, full_name, company FROM users WHERE id = ?', (me,)).fetchone()
            preview = body or (QUICK_REPLIES[quick][messages.code(language)] if quick else messages.msg(language, 'chat.photo'))
            notify(c, other, 'chat', messages.msg(language, 'chat.new.title', name=_display_name(sender)), preview[:120], f"#/chats/{chat['id']}")
        row = c.execute('SELECT * FROM chat_messages WHERE id = ?', (message_id,)).fetchone()
    ctx.app.limiter.hit(f'chat|{me}', 60)
    return 201, {'message': _message_dict(row, me, ctx.file_url), 'masked': masked}


# ------------------------------------------------------------------ report and block

@route('POST', '/api/chats/<cid>/report', roles=('farmer', 'buyer'))
def report_chat(ctx):
    """Opens a grievance and flags the chat for review; optionally blocks the other person."""
    b = ctx.body()
    reason = text(b.get('reason'), 'Reason', min_len=10, max_len=1000, collapse=False)
    block = b.get('block', False)
    if not isinstance(block, bool):
        raise bad('block must be true or false.')
    me, now = ctx.user['id'], now_ms()
    with ctx.db.transaction() as c:
        chat = _own_chat(ctx, c)
        if c.execute('SELECT 1 FROM chat_reports WHERE conversation_id = ? AND reporter_id = ? AND reviewed_at IS NULL', (chat['id'], me)).fetchone():
            if not block:
                raise conflict('You have already reported this chat. It is waiting for review.', 'already_reported')
            gid = None
        else:
            gid = client_id(b.get('grievanceId'), 'GR')
            if gid and c.execute('SELECT 1 FROM grievances WHERE id = ?', (gid,)).fetchone():
                gid = None
            while not gid:
                candidate = new_id('GR')
                gid = candidate if not c.execute('SELECT 1 FROM grievances WHERE id = ?', (candidate,)).fetchone() else None
            ref = chat['ref'] if chat['kind'] == 'order' else ''
            c.execute('INSERT INTO grievances(id, user_id, type, description, ref, created_at) VALUES (?,?,?,?,?,?)', (gid, me, 'Chat report', reason, ref, now))
            c.execute("INSERT INTO grievance_events(grievance_id, status, at, by_user) VALUES (?, 'Submitted', ?, ?)", (gid, now, me))
            c.execute('INSERT INTO chat_reports(conversation_id, reporter_id, reason, grievance_id, created_at) VALUES (?,?,?,?,?)',
                      (chat['id'], me, reason, gid, now))
        if block:
            c.execute('INSERT INTO chat_blocks(blocker_id, blocked_id, created_at) VALUES (?,?,?) ON CONFLICT DO NOTHING', (me, _other(chat, me), now))
            queue_event('chat', {'chatId': chat['id']}, user_id=_other(chat, me))
        out = _chat_dict(c, chat, me)
    audit(ctx, 'chat_report', 'chat', str(out['id']))
    return 201, {'grievanceId': gid, 'chat': out}


@route('POST', '/api/chats/<cid>/block', roles=('farmer', 'buyer'))
def block_chat(ctx):
    me = ctx.user['id']
    with ctx.db.transaction() as c:
        chat = _own_chat(ctx, c)
        c.execute('INSERT INTO chat_blocks(blocker_id, blocked_id, created_at) VALUES (?,?,?) ON CONFLICT DO NOTHING', (me, _other(chat, me), now_ms()))
        queue_event('chat', {'chatId': chat['id']}, user_id=_other(chat, me))
        return {'chat': _chat_dict(c, chat, me)}


@route('DELETE', '/api/chats/<cid>/block', roles=('farmer', 'buyer'))
def unblock_chat(ctx):
    me = ctx.user['id']
    with ctx.db.transaction() as c:
        chat = _own_chat(ctx, c)
        c.execute('DELETE FROM chat_blocks WHERE blocker_id = ? AND blocked_id = ?', (me, _other(chat, me)))
        queue_event('chat', {'chatId': chat['id']}, user_id=_other(chat, me))
        return {'chat': _chat_dict(c, chat, me)}
