"""Alembic's entry point. Run from the project folder:

    KM_DATABASE_URL=postgresql+psycopg://user@host/dbname  alembic upgrade head

`alembic upgrade head --sql` prints the SQL instead and needs no database.
"""
import os

from alembic import context
from sqlalchemy import create_engine, pool

from server.config import database_url
from server.schema import metadata

url = database_url(os.environ.get('KM_DATABASE_URL', ''))

if context.is_offline_mode():
    context.configure(url=url or 'postgresql+psycopg://', target_metadata=metadata, literal_binds=True,
                      dialect_opts={'paramstyle': 'named'})
    with context.begin_transaction():
        context.run_migrations()
else:
    if not url:
        raise SystemExit('Set KM_DATABASE_URL to the database to migrate, for example '
                         'postgresql+psycopg://user@localhost/kisan_mitra')
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
