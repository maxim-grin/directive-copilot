"""Enable pgvector.

Revision ID: 0001
Revises:
"""

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Create the ``vector`` extension unless it is already there."""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    """Drop the ``vector`` extension if it is there."""
    op.execute("DROP EXTENSION IF EXISTS vector")
