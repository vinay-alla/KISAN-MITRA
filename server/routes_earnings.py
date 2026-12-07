"""The earnings dashboard (see earnings.py) and a farmer's choice to share totals with their FPO."""
from . import contracts, earnings
from .core import audit, route
from .util import bad, conflict, now_ms

VIEWS = {'farmer': earnings.farmer_view, 'buyer': earnings.buyer_view, 'fpo_operator': earnings.fpo_view}


@route('GET', '/api/earnings', roles=tuple(VIEWS))
def get_earnings(ctx):
    contracts.sweep(ctx.db)      # a delivery window that has opened is an order too
    return VIEWS[ctx.user['role']](ctx.db, ctx.user)


@route('PUT', '/api/earnings/fpo-share', roles=('farmer',))
def set_fpo_share(ctx):
    """Off until the farmer turns it on, and tied to the FPO named at that moment."""
    share = ctx.body().get('share')
    if not isinstance(share, bool):
        raise bad('share must be true or false.')
    if share and not ctx.user['fpo']:
        raise conflict('Add your FPO to your profile first.', 'no_fpo')
    with ctx.db.transaction() as c:
        c.execute('DELETE FROM fpo_shares WHERE farmer_id = ?', (ctx.user['id'],))
        if share:
            c.execute('INSERT INTO fpo_shares(farmer_id, fpo, shared_at) VALUES (?,?,?)', (ctx.user['id'], ctx.user['fpo'], now_ms()))
    audit(ctx, 'fpo_share_on' if share else 'fpo_share_off', 'user', str(ctx.user['id']))
    return {'fpo': ctx.user['fpo'], 'shared': share}
