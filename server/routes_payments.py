"""Paying the advance on an order (see payments.py for how it works and what it does not do)."""
import hashlib
import json

from . import payments
from .core import audit, order_dict, refuse_for_demo, route
from .util import ApiError, bad, conflict, iso, not_found, now_ms

MAX_WEBHOOK = 100_000


def _payment_dict(row):
    return {'id': row['id'], 'orderId': row['order_id'], 'amount': row['amount_paise'] / 100, 'currency': row['currency'], 'status': row['status'],
            'createdAt': iso(row['created_at']), 'paidAt': iso(row['paid_at']) if row['paid_at'] is not None else None}


def _checkout(ctx, row):
    return {'keyId': ctx.cfg.razorpay_key_id, 'orderId': row['provider_order_id'], 'amount': row['amount_paise'], 'currency': row['currency']}


@route('POST', '/api/orders/<order_id>/payments', roles=('buyer',))
def start_payment(ctx):
    """Starts (or resumes) the buyer's advance payment. Returns what Razorpay Checkout needs; the amount is the server's, never the browser's."""
    if not ctx.cfg.payments_enabled:
        raise ApiError(503, 'payments_unavailable', 'Online payment is not set up on this server.')
    refuse_for_demo(ctx, 'pay')
    now = now_ms()
    with ctx.db.transaction() as c:
        o = c.execute('SELECT * FROM orders WHERE id = ? AND buyer_id = ? AND deleted_at IS NULL FOR UPDATE', (ctx.params['order_id'], ctx.user['id'])).fetchone()
        if not o:
            raise not_found('Order')
        if o['advance_paise'] is None:
            raise conflict('This order has no advance to pay.', 'no_advance')
        if o['advance_paid_at'] is not None:
            raise conflict('The advance for this order is already paid.', 'already_paid')
        recent = c.execute("SELECT * FROM payments WHERE order_id = ? AND status = 'created' AND created_at > ? ORDER BY id DESC LIMIT 1",
                           (o['id'], now - payments.CREATED_REUSE_MS)).fetchone()
        if recent:
            return 200, {'payment': _payment_dict(recent), 'checkout': _checkout(ctx, recent)}
        try:
            provider_order = payments.create_order(ctx.cfg, o['id'], o['advance_paise'])
        except payments.RazorpayError as e:
            if not ctx.cfg.quiet:
                print(f'payment order for {o["id"]} not made: {e}')
            raise ApiError(502, 'payment_provider_error', 'The payment service did not answer. Try again in a minute.')
        row = c.execute('INSERT INTO payments(order_id, payer_id, provider_order_id, amount_paise, created_at, updated_at) VALUES (?,?,?,?,?,?) RETURNING *',
                        (o['id'], ctx.user['id'], provider_order, o['advance_paise'], now, now)).fetchone()
    audit(ctx, 'payment_start', 'order', ctx.params['order_id'])
    return 201, {'payment': _payment_dict(row), 'checkout': _checkout(ctx, row)}


@route('POST', '/api/orders/<order_id>/payments/verify', roles=('buyer',))
def verify_payment(ctx):
    """The answer Razorpay Checkout gives the browser, checked against its signature. Without a valid signature nothing changes."""
    if not ctx.cfg.payments_enabled:
        raise ApiError(503, 'payments_unavailable', 'Online payment is not set up on this server.')
    b = ctx.body()
    provider_order, provider_payment, signature = (b.get(k) for k in ('razorpayOrderId', 'razorpayPaymentId', 'razorpaySignature'))
    if not all(isinstance(v, str) and 0 < len(v) < 80 for v in (provider_order, provider_payment, signature)):
        raise bad('razorpayOrderId, razorpayPaymentId and razorpaySignature are required.')
    row = ctx.db.one('SELECT * FROM payments WHERE provider_order_id = ? AND order_id = ? AND payer_id = ?', (provider_order, ctx.params['order_id'], ctx.user['id']))
    if not row:
        raise not_found('Payment')
    if not payments.valid_checkout(ctx.cfg, provider_order, provider_payment, signature):
        raise ApiError(400, 'invalid_signature', 'The payment could not be confirmed. If money left your account it will be matched shortly; nothing is lost.')
    with ctx.db.transaction() as c:
        result = payments.mark_paid(c, row['id'], provider_payment, None)
    audit(ctx, 'payment_confirm', 'order', ctx.params['order_id'])
    return {'status': result, 'order': order_dict(ctx.db.one('SELECT * FROM orders WHERE id = ?', (ctx.params['order_id'],)))}


@route('GET', '/api/orders/<order_id>/payments', roles=('farmer', 'buyer'))
def list_payments(ctx):
    me = ctx.user['id']
    if not ctx.db.one('SELECT 1 FROM orders WHERE id = ? AND (farmer_id = ? OR buyer_id = ?) AND deleted_at IS NULL', (ctx.params['order_id'], me, me)):
        raise not_found('Order')
    rows = ctx.db.all('SELECT * FROM payments WHERE order_id = ? ORDER BY id', (ctx.params['order_id'],))
    return {'payments': [_payment_dict(r) for r in rows]}


@route('POST', '/api/payments/razorpay/webhook', auth='none')
def razorpay_webhook(ctx):
    """Razorpay tells us a payment happened. Only the exact bytes Razorpay signed are believed, and each event is acted on once."""
    cfg = ctx.cfg
    if not cfg.payments_enabled or not cfg.razorpay_webhook_secret:
        raise ApiError(503, 'webhook_unavailable', 'Payment notifications are not set up on this server.')
    raw = ctx.raw_body
    if len(raw) > MAX_WEBHOOK:
        raise ApiError(413, 'payload_too_large', 'Too large.')
    if not payments.valid_webhook(cfg, raw, ctx.headers.get('x-razorpay-signature')):
        raise ApiError(400, 'invalid_signature', 'The signature does not match.')
    event_id = ctx.headers.get('x-razorpay-event-id', '')
    if not event_id or len(event_id) > 100:
        raise bad('The event id header is missing.', 'missing_event_id')
    try:
        event = json.loads(raw)
        body = event['payload']
        kind = str(event['event'])[:60]
        paid = (body.get('payment') or {}).get('entity') or {}
        provider_order = paid.get('order_id') or ((body.get('order') or {}).get('entity') or {}).get('id')
    except (ValueError, KeyError, TypeError, AttributeError):
        raise bad('The event is not in the expected shape.', 'invalid_event')
    with ctx.db.transaction() as c:
        fresh = c.execute('INSERT INTO payment_events(provider_event_id, event_type, provider_order_id, payload_sha256, received_at) VALUES (?,?,?,?,?) ON CONFLICT DO NOTHING',
                          (event_id, kind, provider_order if isinstance(provider_order, str) else None, hashlib.sha256(raw).hexdigest(), now_ms())).rowcount
        if not fresh:
            return {'ok': True, 'duplicate': True}              # the same event again: it has been dealt with
        payment = c.execute('SELECT * FROM payments WHERE provider_order_id = ?', (provider_order,)).fetchone() if isinstance(provider_order, str) else None
        if not payment:
            outcome = 'unknown_order'                           # not ours (or not yet written): acknowledged so Razorpay stops retrying; reconcile covers a late one
        elif kind in ('payment.captured', 'order.paid'):
            outcome = payments.mark_paid(c, payment['id'], paid.get('id'), paid.get('amount') if isinstance(paid.get('amount'), int) else None)
        elif kind == 'payment.failed':
            if payment['status'] == 'created':
                c.execute('UPDATE payments SET failure = ?, updated_at = ? WHERE id = ?', (str(paid.get('error_description') or 'payment failed')[:200], now_ms(), payment['id']))
            outcome = 'failure_noted'
        else:
            outcome = 'ignored'
        c.execute('UPDATE payment_events SET outcome = ? WHERE provider_event_id = ?', (outcome, event_id))
    return {'ok': True}
