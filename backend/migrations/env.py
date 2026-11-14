"""Alembic environment: migrations are plain SQL executed as role rfa_migrator."""

from __future__ import annotations

import psycopg
from alembic import context
from sqlalchemy import create_engine, pool

from rfa.config import get_settings


def run_migrations_online() -> None:
    settings = get_settings()
    dsn = settings.dsn("migrator")
    engine = create_engine("postgresql+psycopg://", creator=lambda: psycopg.connect(dsn), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, transaction_per_migration=True)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
