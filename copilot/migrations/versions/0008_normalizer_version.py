"""Documents record which text normalizer produced their chunks.

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Add ``normalizer_version``; stored rows get 0, so ingest redoes them."""
    op.execute(
        "ALTER TABLE documents ADD COLUMN normalizer_version integer NOT NULL DEFAULT 0"
    )


def downgrade() -> None:
    """Drop ``normalizer_version``."""
    op.execute("ALTER TABLE documents DROP COLUMN normalizer_version")
