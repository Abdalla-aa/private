"""Initial schema: 36 tables, row-level security, definer functions and the four-eyes trigger.

Revision ID: 0001
Revises:
Create Date: 2026-11-14
"""

from importlib.resources import files

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql = files("rfa").joinpath("sql/0001_schema.sql").read_text(encoding="utf-8")
    # Run through the driver without parameters, so psycopg sends the script unchanged (it contains % and $$).
    dbapi = op.get_bind().connection.dbapi_connection
    assert dbapi is not None
    with dbapi.cursor() as cur:
        cur.execute(sql)


def downgrade() -> None:
    # Expand-then-contract: the initial revision is never rolled back in place; restore from backup instead (G.6).
    raise RuntimeError("0001 cannot be downgraded; restore a backup instead")
