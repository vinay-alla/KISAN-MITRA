"""Give an account the admin role, or take it away. Run this on the server itself: no API route can do it.

    python scripts/make_admin.py 9876543210
    python scripts/make_admin.py 9876543210 --revoke
    python scripts/make_admin.py 9876543210 --reset-2fa      # lost phone and no recovery codes: they set it up again

The person registers in the app first. Uses the same database as the server (KM_DATABASE_URL).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.config import Config          # noqa: E402
from server.db import Database            # noqa: E402
from server.util import now_ms, phone_key  # noqa: E402


def set_admin(db, phone, revoke=False, reset_2fa=False) -> str:
    """Returns the account's name. Raises ValueError when the change cannot be made."""
    with db.transaction() as c:
        user = c.execute('SELECT * FROM users WHERE phone = ?', (phone_key(phone),)).fetchone()
        if not user:
            raise ValueError('No account has that phone number. Register it in the app first.')
        if revoke or reset_2fa:
            c.execute('DELETE FROM admin_totp WHERE user_id = ?', (user['id'],))
            c.execute('DELETE FROM admin_recovery_codes WHERE user_id = ?', (user['id'],))
            c.execute('UPDATE sessions SET second_factor_at = NULL WHERE user_id = ?', (user['id'],))
        if reset_2fa:
            if not c.execute('SELECT 1 FROM admins WHERE user_id = ?', (user['id'],)).fetchone():
                raise ValueError('That account is not an admin.')
        elif revoke:
            if not c.execute('DELETE FROM admins WHERE user_id = ?', (user['id'],)).rowcount:
                raise ValueError('That account is not an admin.')
        else:
            if user['is_demo']:
                raise ValueError('The shared demo accounts can never be admins: anyone can sign in to them.')
            if c.execute('SELECT 1 FROM suspensions WHERE user_id = ? AND lifted_at IS NULL', (user['id'],)).fetchone():
                raise ValueError('That account is suspended.')
            c.execute('INSERT INTO admins(user_id, granted_at) VALUES (?,?) ON CONFLICT DO NOTHING', (user['id'], now_ms()))
        c.execute('INSERT INTO admin_audit(at, admin_name, action, method, path, entity, entity_id, outcome) VALUES (?,?,?,?,?,?,?,?)',
                  (now_ms(), 'server console', 'reset_second_factor' if reset_2fa else 'revoke_admin' if revoke else 'grant_admin', 'CLI', 'scripts/make_admin.py',
                   'user', str(user['id']), 'ok'))
    return user['full_name']


def main(argv=None):
    sys.stdout.reconfigure(errors='replace') if hasattr(sys.stdout, 'reconfigure') else None      # a console that cannot show a Hindi name must not turn success into an error
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('phone', help='phone number the account signs in with')
    parser.add_argument('--revoke', action='store_true', help='take the admin role away')
    parser.add_argument('--reset-2fa', action='store_true', help='forget their authenticator app and recovery codes')
    args = parser.parse_args(argv)
    cfg = Config()
    if not cfg.database_url:
        print('KM_DATABASE_URL is not set. Use the same value as the server.', file=sys.stderr)
        return 1
    try:
        db = Database(cfg.database_url, schema=cfg.db_schema, pool_size=1, max_overflow=0)
    except Exception as e:
        print(f'Cannot use the database: {e}', file=sys.stderr)
        return 1
    try:
        name = set_admin(db, args.phone, args.revoke, args.reset_2fa)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    finally:
        db.close()
    if args.reset_2fa:
        print(f'{name} must set up two-step sign-in again.')
        return 0
    print(f"{name} {'is no longer' if args.revoke else 'is now'} an admin.")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
