"""Store the forecast file (server/forecasts.json) in the database, if it is new.

    python scripts/import_forecasts.py [path]

Uses KM_DATABASE_URL like the server. The server does the same when it starts and the worker every few hours; this is
for a deploy where you want it there before the first request.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server import forecasts  # noqa: E402
from server.config import Config  # noqa: E402
from server.db import Database  # noqa: E402


def main(argv):
    cfg = Config()
    if not cfg.database_url:
        raise SystemExit('KM_DATABASE_URL is not set. Use the same value as the server.')
    db = Database(cfg.database_url, schema=cfg.db_schema)
    try:
        result = forecasts.import_file(db, argv[0] if argv else cfg.forecast_path)
    finally:
        db.close()
    print(json.dumps(result))
    return 0 if result['reason'] in ('stored', 'already_stored') else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
