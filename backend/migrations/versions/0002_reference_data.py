"""Reference data: units U01-U50, the probe unit U99, source aliases and the default threshold.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-14
"""

from importlib.resources import files

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql = files("rfa").joinpath("sql/0002_reference_data.sql").read_text(encoding="utf-8")
    dbapi = op.get_bind().connection.dbapi_connection
    assert dbapi is not None
    with dbapi.cursor() as cur:
        cur.execute(sql)


def downgrade() -> None:
    op.execute("DELETE FROM threshold_config WHERE unit_id IS NULL")
    op.execute("DELETE FROM unit_alias")
    op.execute("DELETE FROM unit")
