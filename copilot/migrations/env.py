"""Alembic environment: connect to the database and run the revisions."""

from alembic import context

from copilot.db import get_engine
from copilot.settings import get_settings


def run_migrations() -> None:
    """Run the pending revisions in one transaction.

    The database is the config's ``sqlalchemy.url``, else ``DATABASE_URL``;
    raise ``RuntimeError`` if neither is set.
    """
    url = (
        context.config.get_main_option("sqlalchemy.url") or get_settings().database_url
    )
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    with get_engine(url).connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
