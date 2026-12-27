"""Shared fixtures: a real Postgres database per test, created and dropped by it."""

from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import URL, Connection, create_engine, make_url, text

from copilot.db import get_engine
from copilot.settings import get_settings


def execute_on_server(server: URL, statement: str) -> None:
    """Run a statement that Postgres refuses inside a transaction."""
    engine = create_engine(server, isolation_level="AUTOCOMMIT")
    with engine.connect() as connection:
        connection.execute(text(statement))
    engine.dispose()


def rows(connection: Connection, query: str) -> list[str]:
    return [str(value) for value in connection.execute(text(query)).scalars()]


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
        # main() sets this for its process; setting it first gets it undone.
        monkeypatch.setenv("PGOPTIONS", "")
        monkeypatch.delenv("PGOPTIONS")
        monkeypatch.chdir(tmp_path)
        yield url
    finally:
        get_engine(url).dispose()
        execute_on_server(server, f'DROP DATABASE "{name}" WITH (FORCE)')


def role_can_login(server: URL) -> bool:
    """Return whether the role exists with LOGIN."""
    with get_engine(server).connect() as connection:
        return rows(
            connection,
            "SELECT rolcanlogin FROM pg_roles WHERE rolname = 'metrics_reader'",
        ) == ["True"]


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
