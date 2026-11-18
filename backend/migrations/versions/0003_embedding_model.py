"""Record the embedding model of every stored vector, so a model change re-embeds instead of mixing vector spaces.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-18
"""

from importlib.resources import files

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add ``embed_model`` to the card, staging and document-chunk tables (see sql/0003_embedding_model.sql)."""
    sql = files("rfa").joinpath("sql/0003_embedding_model.sql").read_text(encoding="utf-8")
    dbapi = op.get_bind().connection.dbapi_connection
    assert dbapi is not None
    with dbapi.cursor() as cur:
        cur.execute(sql)


def downgrade() -> None:
    """Drop the columns again; vectors stay, only the record of their model is lost."""
    for table in ("document_chunk", "evidence_item_staging", "evidence_item"):
        op.execute(f"ALTER TABLE {table} DROP COLUMN embed_model")
