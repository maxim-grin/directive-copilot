"""The LangGraph checkpointer's database setup."""

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import Connection
from psycopg.rows import dict_row


def checkpoint_url(database_url: str) -> str:
    """Return ``database_url`` without ``+psycopg``, the form psycopg accepts."""
    return database_url.replace("+psycopg", "", 1)


def setup_checkpointer(database_url: str) -> None:
    """Create or update the checkpoint tables; safe to repeat.

    Uses its own autocommit connection: ``setup()`` runs ``CREATE INDEX
    CONCURRENTLY``, which Postgres refuses inside a transaction.
    """
    with Connection.connect(
        checkpoint_url(database_url), autocommit=True, row_factory=dict_row
    ) as conn:
        PostgresSaver(conn).setup()
