"""Crop health checks and each farmer's history of them (see crop_health.py)."""
import json

from . import ai, crop_health
from .core import audit, route
from .routes_ai import _quota
from .util import ApiError, bad, iso, not_found, now_ms

HISTORY_KEPT = 50
MAX_THUMB = 40_000


def _check_dict(row, file_url=None):
    thumbnail = (file_url(row['thumbnail_file_id']) if file_url else None) or row['thumbnail']
    return {'id': row['id'], 'crop': row['crop'], 'source': row['source'], 'thumbnail': thumbnail,
            'result': json.loads(row['result_json']), 'at': iso(row['created_at'])}


@route('POST', '/api/crop-health', roles=('farmer',))
def check_crop_health(ctx):
    """`image` is sent to Claude and not kept; only the small `thumbnail` is stored with the history."""
    b = ctx.body()
    crop, image, thumbnail = b.get('crop'), b.get('image'), b.get('thumbnail')
    if not isinstance(crop, str) or crop not in crop_health.CROPS:
        raise bad('crop must be one of: ' + ', '.join(crop_health.CROPS))
    m = ai.IMAGE_RE.match(image) if isinstance(image, str) and len(image) <= ai.MAX_IMAGE_B64 + 40 else None
    if not m:
        raise bad('image must be a JPEG, PNG or WebP data URL (resize photos to about 1000px first).', 'invalid_image')
    if thumbnail is not None and not (isinstance(thumbnail, str) and len(thumbnail) <= MAX_THUMB and ai.IMAGE_RE.match(thumbnail)):
        raise bad('thumbnail must be a small image data URL.', 'invalid_image')
    if ctx.user['is_demo']:
        thumbnail = None        # no visitor-uploaded pictures on a shared account
    language = ctx.user['language']
    if ctx.cfg.ai_key:
        _quota(ctx, cost=2)
        result, source = crop_health.analyse(ctx.cfg, m.group(1), m.group(2), crop, language), 'claude'
    elif ctx.cfg.demo_mode:
        _limit_demo(ctx)
        result, source = crop_health.demo_result(language), 'demo'
    else:
        raise ApiError(503, 'ai_unavailable', 'Crop health checks need the AI service, which is not set up on this server.')
    with ctx.db.transaction() as c:
        thumbnail_file_id = None
        if thumbnail and ctx.app.files:
            thumbnail_file_id, thumbnail = ctx.app.files.save_data_url(c, ctx.user['id'], 'crop_thumbnail', thumbnail, max_edge=160), None
        row = c.execute('INSERT INTO crop_checks(user_id, crop, source, result_json, thumbnail, thumbnail_file_id, created_at) VALUES (?,?,?,?,?,?,?) RETURNING *',
                        (ctx.user['id'], crop, source, json.dumps(result, ensure_ascii=False), thumbnail, thumbnail_file_id, now_ms())).fetchone()
        c.execute('DELETE FROM crop_checks WHERE user_id = ? AND id NOT IN (SELECT id FROM crop_checks WHERE user_id = ? ORDER BY id DESC LIMIT ?)',
                  (ctx.user['id'], ctx.user['id'], HISTORY_KEPT))
        check = _check_dict(row, ctx.file_url)
    audit(ctx, 'crop_health', 'crop_check', str(check['id']))
    return 201, {'check': check}


def _limit_demo(ctx):
    key = f"crop-demo|{ctx.user['id']}"
    wait = ctx.app.limiter.blocked_for(key, 20, 3600)
    if wait:
        raise ApiError(429, 'rate_limited', 'Too many checks. Try again later.', headers={'Retry-After': str(wait)})
    ctx.app.limiter.hit(key, 3600)


@route('GET', '/api/crop-health', roles=('farmer',))
def crop_health_history(ctx):
    rows = ctx.db.all('SELECT * FROM crop_checks WHERE user_id = ? ORDER BY id DESC LIMIT ?', (ctx.user['id'], HISTORY_KEPT))
    return {'checks': [_check_dict(r, ctx.file_url) for r in rows]}


@route('DELETE', '/api/crop-health/<hid>', roles=('farmer',))
def delete_crop_check(ctx):
    hid = ctx.params['hid']
    with ctx.db.transaction() as c:
        done = hid.isdecimal() and len(hid) < 15 and c.execute('DELETE FROM crop_checks WHERE id = ? AND user_id = ?', (int(hid), ctx.user['id'])).rowcount
    if not done:
        raise not_found('Check')
    return {'ok': True}
