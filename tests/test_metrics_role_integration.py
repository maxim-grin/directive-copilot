"""The metrics_reader role: one file for restores, one migration, same result."""

from pathlib import Path

import pytest
from alembic import command
from conftest import execute_on_server, role_can_login, rows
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


def run_role_file(server: URL) -> None:
    """Run the role file, sent as one multi-statement string."""
    engine = get_engine(server)
    with engine.begin() as connection:
        connection.exec_driver_sql(ROLE_FILE.read_text())


def migrate_to_0009(database: str) -> None:
    """Run revision 0009, stepping back first if the database is already there."""
    config = alembic_config(database)
    command.upgrade(config, "0009")
    command.downgrade(config, "0008")
    command.upgrade(config, "0009")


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
