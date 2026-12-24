"""Consent and the person's own data: accept the current privacy notice and terms, and download everything held about them."""
from . import privacy
from .core import audit, route
from .util import ApiError, bad, now_ms


@route('POST', '/api/me/policy')
def accept_policy(ctx):
    """Records that this person read the privacy notice and terms of this version. Only the version in force is accepted."""
    version = ctx.body().get('version')
    if version != ctx.cfg.policy_version:
        raise bad('That is not the current privacy notice and terms. Reload the page.', 'policy_changed')
    ctx.db.write('UPDATE users SET policy_version = ?, policy_accepted_at = ? WHERE id = ?', (version, now_ms(), ctx.user['id']))
    audit(ctx, 'policy_accepted', 'user', str(ctx.user['id']))
    return {'ok': True, 'policyVersion': version}


@route('GET', '/api/me/export')
def export_my_data(ctx):
    """Everything the server holds about the signed-in person (see server/privacy.py for what is left out and why)."""
    wait = ctx.app.limiter.blocked_for(f'export|{ctx.user["id"]}', ctx.cfg.export_per_hour, 3600)
    if wait:
        raise ApiError(429, 'rate_limited', 'You can download your data a few times an hour. Try again later.', headers={'Retry-After': str(wait)})
    ctx.app.limiter.hit(f'export|{ctx.user["id"]}', 3600)
    data = privacy.build_export(ctx.db, ctx.user['id'], ctx.app.vault)
    audit(ctx, 'data_export', 'user', str(ctx.user['id']))
    return data
