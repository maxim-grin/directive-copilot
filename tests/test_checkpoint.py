"""The checkpointer's connection string."""

from copilot.checkpoint import checkpoint_url


def test_the_psycopg_driver_suffix_is_removed_from_the_url() -> None:
    url = "postgresql+psycopg://u:p%40ss@host:5432/db?sslmode=require"
    assert checkpoint_url(url) == "postgresql://u:p%40ss@host:5432/db?sslmode=require"
