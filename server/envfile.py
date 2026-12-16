"""Reads a `.env` file (KEY=value lines) into the process environment, for running the server, worker or scheduler by hand.

Docker Compose reads `.env` itself; this is for `python devserver.py` and the like. Settings already in the environment win over the file, so a real
deployment's variables are never overridden. Values are never printed or logged. The file is git-ignored: keys belong there and nowhere else in the repository."""
import os
from pathlib import Path

DEFAULT = Path(__file__).resolve().parent.parent / '.env'


def parse(text: str) -> dict:
    found = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        if line.startswith('export '):
            line = line[7:].lstrip()
        key, _, value = line.partition('=')
        key, value = key.strip(), value.strip()
        if not key.replace('_', '').isalnum() or key[0].isdigit():
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        elif ' #' in value:
            value = value.split(' #', 1)[0].rstrip()          # a trailing comment on an unquoted value
        found[key] = value
    return found


def load(path=None) -> list:
    """Puts the file's settings in os.environ unless already set, ignoring empty values. Returns the names it set (never the values)."""
    path = Path(path) if path else DEFAULT
    try:
        text = path.read_text(encoding='utf-8-sig')
    except OSError:
        return []
    names = []
    for key, value in parse(text).items():
        if value != '' and key not in os.environ:
            os.environ[key] = value
            names.append(key)
    return names
