"""The metrics_reader role: one file for restores, one migration, same result."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from conftest import execute_on_server, rows
from sqlalchemy import URL, text

from copilot.db import get_engine
from copilot.migrate import alembic_config

pytestmark = pytest.mark.integration

ROLE_FILE = Path(__file__).parents[1] / "copilot" / "metrics_role.sql"
SETTINGS = ["default_transaction_read_only=on", "statement_timeout=10s"]


def role_state(server: URL) -> list[str]:
    """Return the role's settings, login flag and superuser flag."""
    with get_engine(server).connect() as connection:
        return rows(
            connection,
            "SELECT rolconfig::text || rolcanlogin || rolsuper"
            " FROM pg_roles WHERE rolname = 'metrics_reader'",
        )


def role_can_login(server: URL) -> bool:
    """Return whether the role exists with LOGIN."""
    with get_engine(server).connect() as connection:
        return rows(
            connection,
            "SELECT rolcanlogin FROM pg_roles WHERE rolname = 'metrics_reader'",
        ) == ["True"]


def run_role_file(server: URL) -> None:
    """Run the role file, statement by statement as psql would."""
    engine = get_engine(server)
    with engine.begin() as connection:
        # The file is one DO block and two ALTERs; psycopg takes them as one string.
        connection.exec_driver_sql(ROLE_FILE.read_text())


def migrate_to_0009(database: str) -> None:
    """Run revision 0009, stepping back first if the database is already there."""
    config = alembic_config(database)
    command.upgrade(config, "0009")
    command.downgrade(config, "0008")
    command.upgrade(config, "0009")


@pytest.fixture
def role(server: URL) -> Iterator[None]:
    """Guard the cluster-wide role: refuse a live one, restore it afterwards."""
    if role_can_login(server):
        pytest.fail("metrics_reader can log in on this server; refusing to touch it")
    try:
        yield
    finally:
        # A test may have given it LOGIN and a password, so reset by hand.
        execute_on_server(
            server,
            "DO $$ BEGIN IF EXISTS (SELECT FROM pg_roles"
            " WHERE rolname = 'metrics_reader') THEN"
            " ALTER ROLE metrics_reader NOLOGIN PASSWORD NULL; END IF; END $$",
        )


def test_role_file_and_migration_give_the_same_role_settings(
    server: URL, database: str, role: None
) -> None:
    execute_on_server(server, "DROP ROLE IF EXISTS metrics_reader")
    run_role_file(server)
    run_role_file(server)
    from_file = role_state(server)
    execute_on_server(server, "DROP ROLE metrics_reader")
    migrate_to_0009(database)
    assert role_state(server) == from_file
    assert from_file == [f"{{{','.join(SETTINGS)}}}falsefalse"]


def test_role_file_and_migration_keep_login_and_password_on_an_existing_role(
    server: URL, database: str, role: None
) -> None:
    execute_on_server(server, "DROP ROLE IF EXISTS metrics_reader")
    run_role_file(server)
    execute_on_server(server, "ALTER ROLE metrics_reader LOGIN PASSWORD 'secret-pw'")
    run_role_file(server)
    migrate_to_0009(database)
    as_role = server.set(username="metrics_reader", password="secret-pw")
    with get_engine(as_role).connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar() == 1
    assert role_can_login(server)
