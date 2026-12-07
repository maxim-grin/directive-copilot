"""Reviewers' decisions on runs held for review.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Create ``reviews``, at most one per run."""
    op.execute(
        """
        CREATE TABLE reviews (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          run_id bigint NOT NULL UNIQUE REFERENCES runs,
          decision text NOT NULL CHECK (decision IN ('approve', 'edit', 'reject')),
          edited_answer text,
          note text,
          reviewer_id bigint NOT NULL REFERENCES users,
          created_at timestamptz NOT NULL DEFAULT now())
        """
    )


def downgrade() -> None:
    """Drop ``reviews``."""
    op.execute("DROP TABLE reviews")
