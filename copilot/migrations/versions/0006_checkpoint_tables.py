"""The LangGraph checkpoint tables, so a bare ``alembic upgrade`` has them too.

Revision ID: 0006
Revises: 0005
"""

from alembic import context

from copilot.checkpoint import setup_checkpointer
from copilot.settings import get_settings

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """Create the checkpoint tables with the library's own ``setup()``."""
    url = (
        context.config.get_main_option("sqlalchemy.url") or get_settings().database_url
    )
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    # Own connection: setup() commits as it goes and cannot share this transaction.
    # The config escapes "%" as "%%"; get_main_option returns it unescaped.
    setup_checkpointer(url)


def downgrade() -> None:
    """Keep the checkpoint tables: they hold paused runs and the library owns them."""
