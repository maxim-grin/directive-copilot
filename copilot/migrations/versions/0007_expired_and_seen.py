"""Runs can expire unreviewed, and record when their owner saw the outcome.

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | None = None
depends_on: str | None = None

# 0004 declared the CHECK inline, so Postgres named it; read from pg_constraint.
CHECK = "runs_status_check"
OLD = (
    "'running', 'answered', 'failed', 'pending_review',"
    " 'approved', 'edited', 'rejected'"
)


def upgrade() -> None:
    """Allow ``expired`` and add ``seen_at``."""
    op.execute(f"ALTER TABLE runs DROP CONSTRAINT {CHECK}")
    op.execute(
        f"ALTER TABLE runs ADD CONSTRAINT {CHECK} CHECK (status IN ({OLD}, 'expired'))"
    )
    op.execute("ALTER TABLE runs ADD COLUMN seen_at timestamptz")
    # Outcomes from before this column exist are history, not news: left null
    # they would all raise a notice on each customer's first load.
    op.execute(
        "UPDATE runs SET seen_at = now()"
        " WHERE status IN ('approved', 'edited', 'rejected')"
    )


def downgrade() -> None:
    """Drop ``seen_at`` and restore the old CHECK."""
    # The old CHECK would refuse the table while expired rows remain; failed is
    # the nearest old status (no answer was released).
    op.execute("UPDATE runs SET status = 'failed' WHERE status = 'expired'")
    op.execute(f"ALTER TABLE runs DROP CONSTRAINT {CHECK}")
    op.execute(f"ALTER TABLE runs ADD CONSTRAINT {CHECK} CHECK (status IN ({OLD}))")
    op.execute("ALTER TABLE runs DROP COLUMN seen_at")
