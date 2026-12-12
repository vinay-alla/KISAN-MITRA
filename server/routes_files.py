"""Showing a stored picture. The address carries its own proof (see files.FileStore.url), so a plain <img> tag works with a
cookie session, a Bearer token or neither; it stops working after about an hour, and a new one comes with the next response
that mentions the picture. KYC documents are not served here at all."""
import time

from .core import route
from .files import SERVABLE
from .util import not_found


@route('GET', '/api/files/<file_id>', auth='none')
def show_file(ctx):
    store = ctx.app.files
    q = ctx.query
    expires, sig = (q.get('e') or [''])[0], (q.get('s') or [''])[0]
    if not store or not store.check(ctx.params['file_id'], expires, sig):
        raise not_found('File')
    found = store.read(ctx.db, ctx.params['file_id'])
    if not found or found[0]['kind'] not in SERVABLE:
        raise not_found('File')
    row, data = found
    left = max(0, int(expires) - time.time())
    return 200, ('blob', data, row['content_type'], {
        'Cache-Control': f'private, max-age={min(int(left), 3600)}', 'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "default-src 'none'; sandbox", 'Content-Disposition': 'inline'})
