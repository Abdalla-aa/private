"""Database access: one connection pool per role and transaction helpers that set the unit scope.

Every transaction that touches unit data starts with ``set_config('rfa.unit_ids', ..., true)`` (the SQL form of
``SET LOCAL``), which row-level security reads. A transaction opened without a scope sees no unit rows at all.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

log = logging.getLogger(__name__)

Conn = psycopg.Connection[dict[str, Any]]


class DatabaseUnavailable(RuntimeError):
    """The pool could not hand out a working connection in time."""


class Database:
    """A small wrapper around a psycopg connection pool for one database role."""

    def __init__(self, dsn: str, *, name: str, min_size: int = 1, max_size: int = 10, timeout_s: float = 5.0) -> None:
        self.name = name
        self.pool: ConnectionPool[Conn] = ConnectionPool(
            dsn,
            min_size=min_size,
            max_size=max_size,
            timeout=timeout_s,
            open=False,
            kwargs={"row_factory": dict_row, "autocommit": False},
            name=f"rfa-{name}",
            check=ConnectionPool.check_connection,
        )

    def open(self, wait: bool = True) -> None:
        """Open the connection pool; with ``wait`` false the process starts even if the database is not up yet."""
        self.pool.open(wait=wait, timeout=10)

    def close(self) -> None:
        """Close the connection pool."""
        self.pool.close()

    @contextmanager
    def tx(self, units: Iterable[str] | None = None) -> Iterator[Conn]:
        """Run a block in one transaction. ``units`` sets the RLS scope; ``None`` means no unit rows are visible."""
        try:
            with self.pool.connection() as conn, conn.transaction():
                if units is not None:
                    conn.execute("SELECT set_config('rfa.unit_ids', %s, true)", (",".join(sorted(set(units))),))
                yield conn
        except PoolTimeout as exc:
            raise DatabaseUnavailable(f"no {self.name} database connection available") from exc
        except psycopg.OperationalError as exc:
            raise DatabaseUnavailable(str(exc)) from exc

    @contextmanager
    def advisory_lock(self, key: int) -> Iterator[bool]:
        """Try to take a session-level advisory lock for the whole block; yields whether it was taken.

        The lock lives on its own pooled connection, so the block may run as many transactions as it needs. It is
        released when the block ends, or by PostgreSQL if the process dies; nobody waits for it.
        """
        try:
            with self.pool.connection() as conn:
                row = conn.execute("SELECT pg_try_advisory_lock(%s) AS taken", (key,)).fetchone()
                conn.commit()  # end the implicit transaction; a session-level lock outlives it
                taken = bool(row and row["taken"])
                try:
                    yield taken
                finally:
                    if taken:
                        conn.execute("SELECT pg_advisory_unlock(%s)", (key,))
                        conn.commit()
        except PoolTimeout as exc:
            raise DatabaseUnavailable(f"no {self.name} database connection available") from exc

    def ping(self) -> bool:
        """Whether the database answers a trivial query."""
        try:
            with self.tx() as conn:
                conn.execute("SELECT 1")
            return True
        except Exception:  # noqa: BLE001 - health checks report, they never raise
            log.warning("database ping failed", extra={"pool": self.name})
            return False
