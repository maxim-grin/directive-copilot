"""The metrics_reader role, and the views it reads for Grafana.

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Create the ``metrics_reader`` role if the cluster has none.

    The statements repeat ``copilot/metrics_role.sql`` on purpose: a migration
    must not depend on a file that may change later.
    """
    op.execute(
        """
        DO $$
        BEGIN
          IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'metrics_reader') THEN
            CREATE ROLE metrics_reader NOLOGIN;
          END IF;
        END $$
        """
    )
    op.execute("ALTER ROLE metrics_reader SET default_transaction_read_only = on")
    op.execute("ALTER ROLE metrics_reader SET statement_timeout = '10s'")


def downgrade() -> None:
    """Drop what the migration made, except the role.

    Roles belong to the cluster, and other databases may use this one.
    """
