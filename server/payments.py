"""The buyer's advance on an order, paid through Razorpay.

TEST MODE ONLY unless KM_RAZORPAY_LIVE=1 (live keys are otherwise ignored). The calls below were written from Razorpay's public
documentation and have not been run against Razorpay itself: they are tested against a local stand-in (server/tests/razorpay_standin.py).

How an advance works
  1. When an order is made and online payment is on, `orders.advance_paise` is set to KM_ADVANCE_PERCENT of its amount.
     Orders made before that (or with no amount, or with a shared demo account) have none and behave exactly as before.
  2. The buyer asks for a payment (`POST /api/orders/<id>/payments`): the server creates a Razorpay order for exactly that amount and
     returns what Razorpay Checkout needs. The browser never chooses the amount.
  3. Money is only recorded as received after a signature has been checked: the checkout answer (signed with the key secret), the
     webhook (signed with the webhook secret, each event processed once by its event id), or Razorpay's own record, fetched by the
     reconciliation job for payments whose webhook never came. The browser saying "I paid" proves nothing and changes nothing.
  4. Until the advance is received the order cannot move from "Offer Accepted" to "Picked Up".

Not built: refunds (a payment made twice, or an order cancelled after payment, is flagged for a person to refund in Razorpay's
dashboard), payouts to farmers (the advance goes to the platform's Razorpay account; settling it to the farmer is outside the
app), and anything for live money. Holding money that belongs to someone else may need a payments licence: see docs/PRODUCTION_PLAN.md.
"""
import base64
import hashlib
import hmac
import json
import urllib.error
import urllib.request

from .util import now_ms

MIN_PAISE = 100                       # Razorpay does not take less than one rupee
CREATED_REUSE_MS = 30 * 60_000        # a payment started this recently is offered again instead of making a second Razorpay order
EXPIRE_AFTER_MS = 24 * 3600_000       # a payment still unpaid after this long is closed
RECONCILE_AFTER_MS = 5 * 60_000       # give the webhook this long before asking Razorpay
RECONCILE_WINDOW_MS = 7 * 24 * 3600_000


class RazorpayError(Exception):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


def advance_for(cfg, amount_rupees):
    """The advance in paise for an order of this amount, or None when online payment is off or there is nothing to pay."""
    if not cfg.payments_enabled or not amount_rupees or amount_rupees <= 0 or cfg.advance_percent <= 0:
        return None
    paise = round(amount_rupees * 100 * min(cfg.advance_percent, 100) / 100)
    return max(MIN_PAISE, paise) if paise >= 1 else None


def _request(cfg, method, path, body=None, timeout=10):
    token = base64.b64encode(f'{cfg.razorpay_key_id}:{cfg.razorpay_key_secret}'.encode()).decode()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(cfg.razorpay_base_url + path, data=data, method=method,
                                 headers={'Authorization': f'Basic {token}', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310
            return json.loads(r.read() or b'{}')
    except urllib.error.HTTPError as e:
        detail = ''
        try:
            detail = (json.loads(e.read()).get('error') or {}).get('description', '')
        except Exception:
            pass
        raise RazorpayError(f'Razorpay answered {e.code}: {detail}'[:200], e.code)
    except Exception as e:
        raise RazorpayError(f'Razorpay could not be reached ({type(e).__name__})')


def create_order(cfg, order_id, amount_paise):
    made = _request(cfg, 'POST', '/v1/orders', {'amount': amount_paise, 'currency': 'INR', 'receipt': f'km-{order_id}'[:40], 'notes': {'orderId': order_id}})
    if not isinstance(made.get('id'), str) or made.get('amount') != amount_paise:
        raise RazorpayError('Razorpay answered with an unexpected order')
    return made['id']


def payments_of(cfg, provider_order_id):
    return _request(cfg, 'GET', f'/v1/orders/{provider_order_id}/payments').get('items') or []


# ------------------------------------------------------------------ signatures

def _hex_hmac(secret, message: bytes):
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def checkout_signature(cfg, provider_order_id, provider_payment_id):
    return _hex_hmac(cfg.razorpay_key_secret, f'{provider_order_id}|{provider_payment_id}'.encode())


def valid_checkout(cfg, provider_order_id, provider_payment_id, signature):
    return isinstance(signature, str) and hmac.compare_digest(checkout_signature(cfg, provider_order_id, provider_payment_id), signature)


def valid_webhook(cfg, raw_body: bytes, signature):
    return bool(cfg.razorpay_webhook_secret) and isinstance(signature, str) and hmac.compare_digest(_hex_hmac(cfg.razorpay_webhook_secret, raw_body), signature)


# ------------------------------------------------------------------ recording what happened

def mark_paid(conn, payment_id, provider_payment_id, amount_paise):
    """Records the advance as received. Safe to call any number of times and from any path: only the first call changes anything.
    Returns 'paid', 'already_paid', 'amount_mismatch', 'duplicate_needs_refund' or 'not_found'."""
    from .core import notify
    row = conn.execute('SELECT * FROM payments WHERE id = ? FOR UPDATE', (payment_id,)).fetchone()
    if not row:
        return 'not_found'
    if row['status'] == 'paid':
        return 'already_paid'
    if amount_paise is not None and amount_paise != row['amount_paise']:
        conn.execute("UPDATE payments SET failure = ?, updated_at = ? WHERE id = ?", (f'amount received {amount_paise} does not match {row["amount_paise"]}', now_ms(), row['id']))
        return 'amount_mismatch'
    order = conn.execute('SELECT * FROM orders WHERE id = ? FOR UPDATE', (row['order_id'],)).fetchone()
    if order['advance_paid_at'] is not None:               # another payment for this order was recorded first: this one is a second charge
        conn.execute("UPDATE payments SET status = 'failed', failure = ?, updated_at = ?, provider_payment_id = COALESCE(provider_payment_id, ?) WHERE id = ?",
                     ('second payment for an order whose advance was already paid: refund it in Razorpay', now_ms(), provider_payment_id, row['id']))
        return 'duplicate_needs_refund'
    now = now_ms()
    conn.execute("UPDATE payments SET status = 'paid', paid_at = ?, updated_at = ?, failure = NULL, provider_payment_id = ? WHERE id = ?", (now, now, provider_payment_id, row['id']))
    conn.execute('UPDATE orders SET advance_paid_at = ?, updated_at = ? WHERE id = ?', (now, now, order['id']))
    rupees = f"{row['amount_paise'] / 100:,.2f}".rstrip('0').rstrip('.')
    notify(conn, order['farmer_id'], 'order', f"Advance of ₹{rupees} received for order {order['id']}", f"{order['crop']} · {order['quantity']:g} qtl: you can start the pickup.", '#/orders')
    if order['buyer_id']:
        notify(conn, order['buyer_id'], 'order', f"Advance of ₹{rupees} paid for order {order['id']}", f"{order['crop']} · {order['quantity']:g} qtl", '#/offers')
    return 'paid'


def advance_dict(row):
    """What an order shows about its advance (None when it has none)."""
    from .util import iso
    if row['advance_paise'] is None:
        return None
    return {'amount': row['advance_paise'] / 100, 'status': 'paid' if row['advance_paid_at'] is not None else 'due',
            'paidAt': iso(row['advance_paid_at']) if row['advance_paid_at'] is not None else None}


def reconcile(app, limit=100):
    """Asks Razorpay about payments whose webhook never arrived. Returns {'paid': n, 'expired': n, 'checked': n}."""
    cfg, db = app.cfg, app.db
    out = {'paid': 0, 'expired': 0, 'checked': 0}
    if not cfg.payments_enabled:
        return out
    now = now_ms()
    rows = db.all("SELECT * FROM payments WHERE status = 'created' AND created_at < ? AND created_at > ? ORDER BY id LIMIT ?",
                  (now - RECONCILE_AFTER_MS, now - RECONCILE_WINDOW_MS, limit))
    for row in rows:
        out['checked'] += 1
        try:
            items = payments_of(cfg, row['provider_order_id'])
        except RazorpayError:
            continue                                   # try again at the next run
        done = next((p for p in items if p.get('status') == 'captured' and p.get('amount') == row['amount_paise']), None)
        if done:
            with db.transaction() as c:
                if mark_paid(c, row['id'], done.get('id'), done.get('amount')) == 'paid':
                    out['paid'] += 1
        elif row['created_at'] < now - EXPIRE_AFTER_MS:
            out['expired'] += db.write("UPDATE payments SET status = 'expired', updated_at = ? WHERE id = ? AND status = 'created'", (now, row['id'])).rowcount
    # a payment older than the window that is still open can no longer be checked: close it so it is not shown as pending forever
    db.write("UPDATE payments SET status = 'expired', updated_at = ? WHERE status = 'created' AND created_at < ?", (now, now - RECONCILE_WINDOW_MS))
    return out
