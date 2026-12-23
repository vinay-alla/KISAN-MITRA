"""Asks for one setting (typed or pasted with the input hidden) and writes it into the git-ignored .env.

    python scripts/set_env_key.py ANTHROPIC_API_KEY
    python scripts/set_env_key.py DATA_GOV_IN_API_KEY

The value is never printed or logged; only whether the line is now filled in, and how long it is. An existing line is replaced, a missing one is added."""
import getpass
import re
import sys
from pathlib import Path

ENV = Path(__file__).resolve().parent.parent / '.env'
ALLOWED = {'ANTHROPIC_API_KEY', 'DATA_GOV_IN_API_KEY', 'MSG91_AUTH_KEY', 'KM_RAZORPAY_KEY_ID', 'KM_RAZORPAY_KEY_SECRET', 'KM_RAZORPAY_WEBHOOK_SECRET',
           'MSG91_TEMPLATE_ID', 'KM_SMTP_PASSWORD', 'KM_S3_ACCESS_KEY', 'KM_S3_SECRET_KEY'}


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ALLOWED:
        raise SystemExit('usage: python scripts/set_env_key.py NAME   where NAME is one of: ' + ', '.join(sorted(ALLOWED)))
    name = sys.argv[1]
    value = getpass.getpass(f'{name} (hidden as you type or paste, then Enter): ').strip().strip('"\'')
    if not value:
        raise SystemExit('Nothing entered; .env was not changed.')
    if any(c.isspace() for c in value):
        raise SystemExit('A key has no spaces; check what was pasted. .env was not changed.')
    lines = ENV.read_text(encoding='utf-8').splitlines() if ENV.exists() else []
    pattern = re.compile(rf'^\s*#?\s*{re.escape(name)}\s*=')
    done = False
    for i, line in enumerate(lines):
        if pattern.match(line):
            lines[i] = f'{name}={value}'
            done = True
            break
    if not done:
        lines.append(f'{name}={value}')
    ENV.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    print(f'{name} is now set in .env ({len(value)} characters). The value was not shown anywhere.')


if __name__ == '__main__':
    main()
