"""Migrating a real Postgres, in databases and roles each test creates and drops."""

import logging
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import URL, Connection, create_engine, make_url, text
from sqlalchemy.exc import ProgrammingError

from copilot.db import get_engine
from copilot.migrate import main, migrate
from copilot.settings import get_settings

pytestmark = pytest.mark.integration


def execute_on_server(server: URL, statement: str) -> None:
    """Run a statement that Postgres refuses inside a transaction."""
    engine = create_engine(server, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text(statement))
    engine.dispose()


def rows(connection: Connection, query: str) -> list[str]:
    return [str(value) for value in connection.execute(text(query)).scalars()]


def versions(url: str) -> list[str]:
    with get_engine(url).connect() as connection:
        return rows(connection, "SELECT version_num FROM alembic_version")


def vector_extension(url: str) -> list[str]:
    """Return the extension's oid, which changes if it is ever created again."""
    with get_engine(url).connect() as connection:
        return rows(connection, "SELECT oid FROM pg_extension WHERE extname = 'vector'")


@pytest.fixture
def server() -> URL:
    url = get_settings().database_url
    if not url:
        pytest.fail("integration tests need DATABASE_URL")
    return make_url(url)


@pytest.fixture
def database(
    server: URL, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """A new empty database, the only one the test may touch; ``DATABASE_URL``."""
    # DATABASE_URL may be a port-forward to a live database, so nothing in the
    # database it names is ever read or changed.
    name = f"test_migrate_{uuid4().hex}"
    url = server.set(database=name).render_as_string(hide_password=False)
    # template0: a server's template1 may already carry the extension.
    execute_on_server(server, f'CREATE DATABASE "{name}" TEMPLATE template0')
    try:
        # A dbname in the URL's query string would override the name set above.
        with get_engine(url).connect() as connection:
            assert rows(connection, "SELECT current_database()") == [name]
        monkeypatch.setenv("DATABASE_URL", url)
        monkeypatch.chdir(tmp_path)
        yield url
    finally:
        get_engine(url).dispose()
        execute_on_server(server, f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.fixture
def powerless_url(server: URL, database: str) -> Iterator[str]:
    """The test database as a new role that may not create extensions."""
    role = f"test_role_{uuid4().hex}"
    # "@" and "%" are percent-encoded in a URL, which Alembic's config would
    # read as interpolation.
    password = f"{uuid4().hex}@%"
    execute_on_server(server, f"CREATE ROLE {role} LOGIN PASSWORD '{password}'")
    url = make_url(database).set(username=role, password=password)
    rendered = url.render_as_string(hide_password=False)
    try:
        # Enough to create the version table, so the extension is what fails.
        with get_engine(database).begin() as connection:
            connection.execute(text(f"GRANT CREATE ON SCHEMA public TO {role}"))
        yield rendered
    finally:
        get_engine(rendered).dispose()
        with get_engine(database).begin() as connection:
            connection.execute(text(f"DROP OWNED BY {role}"))
        execute_on_server(server, f"DROP ROLE {role}")


def test_migrate_on_an_empty_database_creates_the_vector_extension(
    database: str,
) -> None:
    assert vector_extension(database) == []
    assert migrate(database) == "upgraded"
    assert len(vector_extension(database)) == 1
    assert versions(database) == ["0001"]


def test_migrate_twice_changes_nothing(
    database: str, caplog: pytest.LogCaptureFixture
) -> None:
    migrate(database)
    before = vector_extension(database)
    with caplog.at_level(logging.INFO):
        assert migrate(database) == "upgraded"
    assert "Running upgrade" not in caplog.text
    assert vector_extension(database) == before
    assert versions(database) == ["0001"]


def test_migrate_exits_zero_and_warns_when_the_database_is_ahead(
    database: str, caplog: pytest.LogCaptureFixture
) -> None:
    migrate(database)
    with get_engine(database).begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num = 'zzz999'"))
    assert migrate(database) == "ahead"
    caplog.clear()
    assert main() == 0
    assert [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "zzz999" in caplog.text
    assert versions(database) == ["zzz999"]


def test_migrate_fails_when_a_migration_fails(
    database: str,
    powerless_url: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    refusal = 'permission denied to create extension "vector"'
    with pytest.raises(ProgrammingError, match=refusal):
        migrate(powerless_url)
    monkeypatch.setenv("DATABASE_URL", powerless_url)
    assert main() != 0
    assert refusal in caplog.text
    assert str(make_url(powerless_url).password) not in caplog.text
    assert vector_extension(database) == []
    # The failed upgrade left nothing behind, so the next run starts clean.
    with get_engine(database).connect() as connection:
        assert rows(connection, "SELECT to_regclass('alembic_version')") == ["None"]
