"""Keyword retrieval (BM25) over the plain-text scheme notes in server/knowledge/. Standard library only.

Each note starts with "Title:", "Source:" and "Retrieved:" lines; the rest is split into paragraphs,
which are what gets ranked. A "Keywords:" paragraph (terms in the app's Indian languages) is searched with every
paragraph of its note but never returned itself.
"""
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

NOTES_DIR = Path(__file__).with_name('knowledge')
# Split on spaces and punctuation. (\w+ would break Devanagari words apart at their vowel signs.)
_SPLIT = re.compile(r'[\s.,;:!?()\[\]{}"\'`|/\\<>=+*&%#@~^_\-–—।॥“”‘’₹]+')
_STOP = {'the', 'a', 'an', 'of', 'to', 'and', 'or', 'for', 'in', 'on', 'is', 'are', 'be', 'by', 'with', 'what', 'which', 'how', 'do', 'i', 'my', 'me',
         'का', 'की', 'के', 'है', 'हैं', 'में', 'से', 'को', 'और', 'क्या', 'मुझे', 'आहे', 'आणि', 'च्या', 'ला', 'मला', 'काय',
         'এর', 'কি', 'কী', 'আমি', 'আমার', 'এবং', 'জন্য', 'কীভাবে', 'నా', 'నాకు', 'ఏమిటి', 'మరియు', 'ఎలా', 'కోసం', 'గురించి',
         'என்', 'எனக்கு', 'என்ன', 'மற்றும்', 'எப்படி', 'பற்றி'}


def tokens(text):
    # Invisible joiners vary between keyboards, so they must not make two spellings differ.
    text = text.replace('‌', '').replace('‍', '')
    return [w for w in (t.lower() for t in _SPLIT.split(text)) if w and w not in _STOP]


@lru_cache(maxsize=4)
def load(directory=NOTES_DIR):
    chunks = []
    for path in sorted(Path(directory).glob('*.txt')):
        head, _, body = path.read_text(encoding='utf-8').partition('\n\n')
        meta = dict(line.split(':', 1) for line in head.splitlines() if ':' in line)
        paragraphs = [p.strip() for p in body.split('\n\n') if p.strip()]
        keywords = ' '.join(p for p in paragraphs if p.startswith('Keywords:'))
        title = meta.get('Title', path.stem).strip()
        for text in paragraphs:
            if text.startswith('Keywords:'):
                continue
            chunks.append({'note': path.stem, 'title': title, 'url': meta.get('Source', '').strip(), 'retrieved': meta.get('Retrieved', '').strip(),
                           'text': text, 'terms': Counter(tokens(f'{title} {text} {keywords}'))})
    df = Counter(term for c in chunks for term in c['terms'])
    average = sum(sum(c['terms'].values()) for c in chunks) / max(1, len(chunks))
    return chunks, df, average


def search(query, limit=3, directory=NOTES_DIR, k1=1.5, b=0.75):
    chunks, df, average = load(directory)
    scored = []
    for c in chunks:
        length = sum(c['terms'].values())
        score = 0.0
        for term in set(tokens(str(query))):
            tf = c['terms'].get(term)
            if tf:
                idf = math.log(1 + (len(chunks) - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / average))
        if score > 0:
            scored.append((score, c))
    scored.sort(key=lambda s: -s[0])
    return [{k: c[k] for k in ('note', 'title', 'url', 'retrieved', 'text')} for _, c in scored[:limit]]
