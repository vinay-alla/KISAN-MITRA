"""Price forecast endpoint (public: it contains no user data)."""
from . import forecasts
from .core import route
from .util import bad


@route('GET', '/api/forecast', auth='none')
def get_forecast(ctx):
    crop, mandi = ctx.q('crop'), ctx.q('mandi')
    if len(crop or '') > 40 or len(mandi or '') > 60:
        raise bad('crop or mandi is too long.')
    return forecasts.snapshot(ctx.db.conn(), ctx.cfg, crop, mandi)
