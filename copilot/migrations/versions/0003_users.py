"""User accounts: login name, password hash, role and disabled marker.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Create ``users``; the CHECKs keep usernames lower-case and roles known."""
    # The CHECKs hold even for writes that skip the Python store.
    op.execute(
        """
        CREATE TABLE users (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          username text NOT NULL UNIQUE
            CHECK (username = lower(username)
                   AND username ~ '^[a-z0-9][a-z0-9._-]{2,63}$'),
          password_hash text NOT NULL,
          role text NOT NULL CHECK (role IN ('customer', 'reviewer', 'admin')),
          disabled_at timestamptz,
          created_at timestamptz NOT NULL DEFAULT now())
        """
    )


def downgrade() -> None:
    """Drop ``users``."""
    op.execute("DROP TABLE users")
