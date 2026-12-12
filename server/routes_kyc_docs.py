"""Documents (a scan or photo of a PAN card, a GST certificate, ...) attached to a KYC application.

Kept in the database for now (at most `kyc_max_bytes` each, JPEG, PNG or PDF, checked by their first bytes, not by what the caller
says they are); object storage replaces this in P7. Only the owner and an admin can read one, and an admin reading one is
written to the admin audit log like an action. Nothing here is ever shown to another user.
"""
import base64
import binascii
import hashlib
import re

from .core import audit, route, sensitive
from .routes_admin import KYC_ROLES
from .schema import KYC_DOCUMENT_KINDS
from .util import ApiError, bad, conflict, iso, not_found, now_ms

MAGIC = (('image/jpeg', b'\xff\xd8\xff'), ('image/png', b'\x89PNG\r\n\x1a\n'), ('application/pdf', b'%PDF-'))


def _meta(row):
    return {'id': row['id'], 'kind': row['kind'], 'filename': row['filename'], 'contentType': row['content_type'], 'size': row['size'],
            'uploadedAt': iso(row['uploaded_at'])}


def _doc_id(ctx):
    try:
        value = int(ctx.params['doc_id'])
    except (ValueError, OverflowError):
        raise not_found('Document')
    if not 0 < value < 2 ** 62:
        raise not_found('Document')
    return value


def _filename(value):
    name = re.sub(r'[^\w. \-]', '', str(value or '').replace('\\', '/').rsplit('/', 1)[-1]).strip()[:80]
    return name or 'document'


def sniff(data: bytes):
    return next((kind for kind, magic in MAGIC if data.startswith(magic)), None)


@route('GET', '/api/kyc/documents', roles=KYC_ROLES)
def list_documents(ctx):
    rows = ctx.db.all('SELECT id, kind, filename, content_type, size, uploaded_at FROM kyc_documents WHERE user_id = ? ORDER BY id', (ctx.user['id'],))
    return {'documents': [_meta(r) for r in rows], 'maxBytes': ctx.cfg.kyc_max_bytes, 'maxDocuments': ctx.cfg.kyc_max_documents}


@route('POST', '/api/kyc/documents', roles=KYC_ROLES)
def upload_document(ctx):
    if ctx.user['is_demo']:
        raise ApiError(403, 'demo_locked', 'This is a shared demo account, so it cannot send personal documents. Create your own account to try it.')
    b = ctx.body()
    kind = b.get('kind')
    if kind not in KYC_DOCUMENT_KINDS:
        raise bad('kind must be one of: ' + ', '.join(KYC_DOCUMENT_KINDS))
    encoded = b.get('data')
    if not isinstance(encoded, str) or not encoded:
        raise bad('data (the file, base64) is required.')
    if len(encoded) > ctx.cfg.kyc_max_bytes * 4 // 3 + 8:
        raise ApiError(413, 'document_too_large', f'A document can be at most {ctx.cfg.kyc_max_bytes // 1000} KB. Photograph it closer or scan it smaller.')
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise bad('data must be base64.', 'invalid_document')
    if not data or len(data) > ctx.cfg.kyc_max_bytes:
        raise ApiError(413, 'document_too_large', f'A document can be at most {ctx.cfg.kyc_max_bytes // 1000} KB. Photograph it closer or scan it smaller.')
    content_type = sniff(data)
    if not content_type:
        raise ApiError(415, 'unsupported_document', 'Send a JPEG or PNG photo, or a PDF.')
    digest = hashlib.sha256(data).hexdigest()
    with ctx.db.transaction() as c:
        c.execute('SELECT pg_advisory_xact_lock(?)', (ctx.user['id'],))
        have = c.execute('SELECT COUNT(*) AS n FROM kyc_documents WHERE user_id = ?', (ctx.user['id'],)).fetchone()['n']
        if have >= ctx.cfg.kyc_max_documents:
            raise conflict(f'You can attach at most {ctx.cfg.kyc_max_documents} documents. Remove one first.', 'too_many_documents')
        if c.execute('SELECT 1 FROM kyc_documents WHERE user_id = ? AND sha256 = ?', (ctx.user['id'], digest)).fetchone():
            raise conflict('This file is already attached.', 'duplicate_document')
        app_row = c.execute('SELECT status FROM kyc_applications WHERE user_id = ?', (ctx.user['id'],)).fetchone()
        if app_row and app_row['status'] == 'approved':
            raise conflict('Your application is approved. Change your details to start a new check before adding documents.', 'kyc_locked')
        row = c.execute('INSERT INTO kyc_documents(user_id, kind, filename, content_type, size, sha256, data, uploaded_at) VALUES (?,?,?,?,?,?,?,?)'
                        ' RETURNING id, kind, filename, content_type, size, uploaded_at',
                        (ctx.user['id'], kind, _filename(b.get('filename')), content_type, len(data), digest, data, now_ms())).fetchone()
    audit(ctx, 'kyc_document_add', 'kyc_document', str(row['id']))
    return 201, {'document': _meta(row)}


def _with_data(row):
    return {'document': _meta(row), 'data': base64.b64encode(bytes(row['data'])).decode()}


@route('GET', '/api/kyc/documents/<doc_id>', roles=KYC_ROLES)
def read_document(ctx):
    row = ctx.db.one('SELECT * FROM kyc_documents WHERE id = ? AND user_id = ?', (_doc_id(ctx), ctx.user['id']))
    if not row:
        raise not_found('Document')
    return _with_data(row)


@route('DELETE', '/api/kyc/documents/<doc_id>', roles=KYC_ROLES)
def delete_document(ctx):
    with ctx.db.transaction() as c:
        row = c.execute('SELECT id FROM kyc_documents WHERE id = ? AND user_id = ?', (_doc_id(ctx), ctx.user['id'])).fetchone()
        if not row:
            raise not_found('Document')
        app_row = c.execute('SELECT status FROM kyc_applications WHERE user_id = ?', (ctx.user['id'],)).fetchone()
        if app_row and app_row['status'] == 'approved':
            raise conflict('Your application is approved, so its documents stay on record.', 'kyc_locked')
        c.execute('DELETE FROM kyc_documents WHERE id = ?', (row['id'],))
    audit(ctx, 'kyc_document_remove', 'kyc_document', str(row['id']))
    return {'ok': True}


@route('GET', '/api/admin/kyc/<uid>/documents', auth='admin')
@sensitive
def admin_list_documents(ctx):
    try:
        uid = int(ctx.params['uid'])
    except (ValueError, OverflowError):
        raise not_found('Application')
    if not 0 < uid < 2 ** 62:
        raise not_found('Application')
    ctx.admin_note = {'entity': 'kyc', 'note': f'documents of user {uid}'}
    rows = ctx.db.all('SELECT id, kind, filename, content_type, size, uploaded_at FROM kyc_documents WHERE user_id = ? ORDER BY id', (uid,))
    return {'documents': [_meta(r) for r in rows]}


@route('GET', '/api/admin/kyc/documents/<doc_id>', auth='admin')
@sensitive
def admin_read_document(ctx):
    row = ctx.db.one('SELECT * FROM kyc_documents WHERE id = ?', (_doc_id(ctx),))
    if not row:
        raise not_found('Document')
    ctx.admin_note = {'entity': 'kyc_document', 'note': f"{row['kind']} of user {row['user_id']}"}
    return _with_data(row)
