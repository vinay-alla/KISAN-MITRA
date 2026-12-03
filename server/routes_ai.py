"""AI endpoints: assistant chat, photo grading and reading a spoken lot (see ai.py)."""
from . import ai, tools
from .alerts import today_ist
from .core import audit, route
from .routes_chat import mask_phones
from .util import ApiError, bad, text

CHAT_MAX = 800


def _quota(ctx, cost=1):
    key = f"ai|{ctx.user['id']}"
    wait = ctx.app.limiter.blocked_for(key, ctx.cfg.ai_per_hour, 3600)
    if wait:
        raise ApiError(429, 'ai_quota', f'You have reached the hourly AI limit ({ctx.cfg.ai_per_hour}). Try again later.', headers={'Retry-After': str(wait)})
    for _ in range(cost):
        ctx.app.limiter.hit(key, 3600)


@route('GET', '/api/ai/status')
def ai_status(ctx):
    return {'enabled': bool(ctx.cfg.ai_key), 'model': ctx.cfg.ai_model if ctx.cfg.ai_key else None, 'perHour': ctx.cfg.ai_per_hour}


@route('POST', '/api/ai/chat')
def ai_chat(ctx):
    if not ctx.cfg.ai_key:
        raise ApiError(503, 'ai_disabled', 'The AI assistant is not enabled on this server.')
    b = ctx.body()
    message = text(b.get('message'), 'Message', min_len=1, max_len=CHAT_MAX, collapse=False)
    language = ctx.user['language']
    _quota(ctx)
    messages = ai.clean_history(b.get('history')) + [{'role': 'user', 'content': message}]
    reply, used = ai.run_agent(ctx.cfg, system=ai.system_prompt(language, ctx.user), messages=messages,
                               tools=tools.specs_for(ctx.user['role']), execute=lambda name, args: tools.execute(ctx, name, args))
    drafts = [u.pop('draft') for u in used if 'draft' in u]
    sources = list({s['url']: s for u in used for s in u.pop('sources', [])}.values())
    audit(ctx, 'ai_chat', 'ai', None)
    return {'reply': reply, 'source': 'claude', 'model': ctx.cfg.ai_model, 'tools': used, 'drafts': drafts[-1:], 'sources': sources[:4]}


@route('POST', '/api/ai/grade', roles=('farmer', 'fpo_operator'))
def ai_grade(ctx):
    if not ctx.cfg.ai_key:
        raise ApiError(503, 'ai_disabled', 'AI grading is not enabled on this server.')
    b = ctx.body()
    image = b.get('image')
    m = ai.IMAGE_RE.match(image) if isinstance(image, str) and len(image) <= ai.MAX_IMAGE_B64 + 40 else None
    if not m:
        raise bad('image must be a JPEG, PNG or WebP data URL (resize photos to about 1000px first).', 'invalid_image')
    _quota(ctx, cost=2)
    crop = b['crop'].strip() if isinstance(b.get('crop'), str) else None
    result = ai.grade_photo(ctx.cfg, m.group(1), m.group(2), crop, ctx.user['language'])
    audit(ctx, 'ai_grade', 'ai', None)
    return {**result, 'source': 'claude', 'model': ctx.cfg.ai_model}


@route('POST', '/api/ai/parse-lot', roles=('farmer',))
def ai_parse_lot(ctx):
    """Reads a spoken sentence into lot fields. Nothing is saved: the farmer confirms on screen first."""
    if not ctx.cfg.ai_key:
        raise ApiError(503, 'ai_disabled', 'Reading a spoken lot with Claude is not enabled on this server.')
    sentence = text(ctx.body().get('text'), 'Sentence', min_len=3, max_len=300)
    _quota(ctx)
    sentence, _ = mask_phones(sentence)         # a phone number is never part of a lot
    fields = ai.parse_lot(ctx.cfg, sentence, today_ist())
    audit(ctx, 'ai_parse_lot', 'ai', None)
    return {'fields': fields, 'source': 'claude', 'model': ctx.cfg.ai_model}
