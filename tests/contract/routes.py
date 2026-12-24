"""Every API route and who may call it, as the current server enforces it.

'public' needs no sign-in, 'user' any signed-in account, 'admin' the admin role or X-Admin-Key, and a tuple
lists the roles allowed. 'ticket' is the event stream, which takes a short-lived ticket in the query string.
"""
F, B, O = 'farmer', 'buyer', 'fpo_operator'
ROLES = (F, B, O)
FB = (F, B)

ROUTES = {
    # accounts
    'GET /api/health': 'public', 'GET /api/catalog': 'public', 'POST /api/auth/register': 'public', 'POST /api/auth/login': 'public',
    'POST /api/auth/logout': 'user', 'POST /api/auth/logout-all': 'user', 'GET /api/auth/me': 'user', 'PATCH /api/me': 'user',
    'POST /api/me/password': 'user', 'DELETE /api/me': 'user', 'GET /api/sync': 'user',
    'POST /api/auth/otp/request': 'public', 'POST /api/auth/otp/verify': 'public', 'POST /api/auth/password/reset': 'public',
    'GET /api/me/export': 'user', 'POST /api/me/policy': 'user',
    'POST /api/me/onboarding': 'user', 'POST /api/me/phone/request': 'user', 'POST /api/me/phone/verify': 'user',
    'POST /api/me/email/request': 'user', 'POST /api/me/email/verify': 'user', 'DELETE /api/me/email': 'user',
    'POST /api/stream/ticket': 'user', 'GET /api/stream': 'ticket',
    # marketplace
    'GET /api/lots': (F,), 'POST /api/lots': (F,), 'GET /api/lots/{id}': 'user', 'PATCH /api/lots/{id}': (F,), 'DELETE /api/lots/{id}': (F,),
    'GET /api/market/lots': 'user', 'POST /api/demands': (B,), 'GET /api/demands': ROLES,
    'POST /api/demands/{id}/respond': (F,), 'POST /api/demands/{id}/close': (B,),
    'POST /api/offers': (B,), 'GET /api/offers': FB, 'POST /api/offers/{id}/withdraw': (B,), 'POST /api/offers/{id}/decline': (F,),
    'POST /api/lots/{id}/accept': (F,), 'POST /api/lots/{id}/cancel-accept': (F,),
    'POST /api/orders/{id}/rating': FB, 'GET /api/users/{id}/reputation': 'user',
    'GET /api/orders': FB, 'GET /api/orders/{id}': FB, 'POST /api/orders/{id}/stage': FB,
    # community
    'POST /api/grievances': 'user', 'GET /api/grievances': 'user', 'GET /api/grievances/{id}': 'user', 'POST /api/grievances/{id}/advance': 'user',
    'GET /api/pools': 'user', 'PUT /api/pools/{id}/contribution': (F,), 'DELETE /api/pools/{id}/contribution': (F,),
    'GET /api/trips': 'user', 'POST /api/trips/{id}/book': (F, O), 'DELETE /api/trips/{id}/book': (F, O),
    'POST /api/bookings': 'user', 'GET /api/bookings': 'user', 'DELETE /api/bookings/{id}': 'user',
    'GET /api/notifications': 'user', 'POST /api/notifications/read': 'user',
    'POST /api/price-reports': (F, O), 'GET /api/price-reports': 'user', 'POST /api/feedback': 'user',
    'GET /api/mandi': 'public', 'GET /api/mandi/trend': 'public', 'GET /api/forecast': 'public', 'GET /api/prices': 'public',
    # KYC and admin
    'GET /api/kyc': (B, O), 'PUT /api/kyc': (B, O),
    'GET /api/kyc/documents': (B, O), 'POST /api/kyc/documents': (B, O), 'GET /api/kyc/documents/{id}': (B, O), 'DELETE /api/kyc/documents/{id}': (B, O),
    'GET /api/admin/kyc/{id}/documents': 'admin', 'GET /api/admin/kyc/documents/{id}': 'admin',
    'GET /api/admin/2fa': 'admin', 'POST /api/admin/2fa/setup': 'admin', 'POST /api/admin/2fa/confirm': 'admin',      # signed in, second step or not
    'POST /api/admin/2fa/verify': 'admin', 'POST /api/admin/2fa/recovery': 'admin',
    'GET /api/admin/stats': 'admin', 'GET /api/admin/ingestion': 'admin', 'GET /api/admin/feedback': 'admin', 'GET /api/admin/kyc': 'admin',
    'POST /api/admin/kyc/{id}/decision': 'admin', 'GET /api/admin/grievances': 'admin',
    'POST /api/admin/grievances/{id}/assign': 'admin', 'POST /api/admin/grievances/{id}/escalate': 'admin',
    'POST /api/admin/grievances/{id}/resolve': 'admin', 'POST /api/admin/grievances/{id}/advance': 'admin',
    'GET /api/admin/contract-claims': 'admin', 'POST /api/admin/contract-claims/{id}/decide': 'admin',
    'GET /api/admin/chat-reports': 'admin', 'GET /api/admin/chat-reports/{id}': 'admin', 'POST /api/admin/chat-reports/{id}/review': 'admin',
    'GET /api/admin/users': 'admin', 'POST /api/admin/users/{id}/suspend': 'admin', 'POST /api/admin/users/{id}/unsuspend': 'admin',
    'GET /api/admin/metrics': 'admin', 'GET /api/admin/audit': 'admin', 'POST /api/admin/mandi-prices': 'admin',
    # chat
    'POST /api/chats': FB, 'GET /api/chats': FB, 'GET /api/chats/{id}': FB, 'POST /api/chats/{id}/read': FB,
    'POST /api/chats/{id}/messages': FB, 'POST /api/chats/{id}/report': FB, 'POST /api/chats/{id}/block': FB, 'DELETE /api/chats/{id}/block': FB,
    # AI and crop health
    'GET /api/ai/status': 'user', 'POST /api/ai/chat': 'user', 'POST /api/ai/grade': (F, O), 'POST /api/ai/parse-lot': (F,),
    'POST /api/crop-health': (F,), 'GET /api/crop-health': (F,), 'DELETE /api/crop-health/{id}': (F,),
    # alerts and push
    'GET /api/alerts': (F,), 'GET /api/alerts/places': 'user', 'POST /api/alerts': (F,), 'PATCH /api/alerts/{id}': (F,), 'DELETE /api/alerts/{id}': (F,),
    'GET /api/push/key': 'user', 'POST /api/push/subscription': 'user', 'DELETE /api/push/subscription': 'user',
    # forward contracts
    'GET /api/contract-markets': FB, 'POST /api/contracts': (B,), 'GET /api/contracts': FB, 'GET /api/contracts/{id}': FB,
    'POST /api/contracts/{id}/accept': FB, 'POST /api/contracts/{id}/counter': FB, 'POST /api/contracts/{id}/decline': FB,
    'POST /api/contracts/{id}/withdraw': FB, 'POST /api/contracts/{id}/cancel': FB,
    'POST /api/contracts/{id}/claim-default': FB, 'POST /api/contracts/{id}/dispute': FB,
    # pictures, advance payments, delivery queue (P7)
    'GET /api/files/{id}': 'public', 'POST /api/orders/{id}/payments': (B,), 'POST /api/orders/{id}/payments/verify': (B,),
    'GET /api/orders/{id}/payments': FB, 'POST /api/payments/razorpay/webhook': 'public',
    'GET /api/admin/outbox': 'admin', 'POST /api/admin/outbox/{id}/retry': 'admin',
    # earnings
    'GET /api/earnings': ROLES, 'PUT /api/earnings/fpo-share': (F,),
}
