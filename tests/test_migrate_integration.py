"""Migrating a real Postgres, in databases and roles each test creates and drops."""

import logging
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from conftest import execute_on_server, rows
from sqlalchemy import URL, make_url, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from copilot.db import get_engine
from copilot.migrate import alembic_config, main, migrate

pytestmark = pytest.mark.integration

ROOT = Path(__file__).parents[1]


def versions(url: str) -> list[str]:
    with get_engine(url).connect() as connection:
        return rows(connection, "SELECT version_num FROM alembic_version")


def vector_extension(url: str) -> list[str]:
    """Return the extension's oid, which changes if it is ever created again."""
    with get_engine(url).connect() as connection:
        return rows(connection, "SELECT oid FROM pg_extension WHERE extname = 'vector'")


def run_python(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Run Python in a child with this environment, giving up after 30 s."""
    return subprocess.run(
        [sys.executable, *args],
        cwd=cwd,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        capture_output=True,
        text=True,
        timeout=30,
    )


@contextmanager
def locked_version_table(url: str) -> Iterator[None]:
    """Hold the lock that stops anyone else reading the version table."""
    with get_engine(url).connect() as connection:
        connection.execute(text("LOCK TABLE alembic_version IN ACCESS EXCLUSIVE MODE"))
        yield


def lock_waiters(url: str) -> list[str]:
    with get_engine(url).connect() as connection:
        return rows(
            connection,
            "SELECT pid FROM pg_locks WHERE NOT granted AND database ="
            " (SELECT oid FROM pg_database WHERE datname = current_database())",
        )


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
    assert versions(database) == ["0008"]


def test_migrate_twice_changes_nothing(
    database: str, caplog: pytest.LogCaptureFixture
) -> None:
    migrate(database)
    before = vector_extension(database)
    with caplog.at_level(logging.INFO):
        assert migrate(database) == "upgraded"
    assert "Running upgrade" not in caplog.text
    assert vector_extension(database) == before
    assert versions(database) == ["0008"]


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


def test_the_alembic_command_line_migrates_database_url(database: str) -> None:
    # From the repository root, where alembic.ini is.
    result = run_python("-m", "alembic", "upgrade", "head", cwd=ROOT)
    assert result.returncode == 0, result.stderr
    assert versions(database) == ["0008"]


# None leaves the command its own timeout; a value set by the operator is kept.
@pytest.mark.parametrize("options", [None, "-c lock_timeout=1s"])
def test_migrate_command_fails_while_the_version_table_is_locked(
    options: str | None, database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    migrate(database)
    if options:
        monkeypatch.setenv("PGOPTIONS", options)
    with locked_version_table(database):
        started = time.monotonic()
        result = run_python("-m", "copilot.migrate")
        elapsed = time.monotonic() - started
    assert result.returncode != 0
    assert "lock timeout" in result.stderr
    if options:
        # Well short of the command's own 10 s, so the 1 s given here applied.
        assert elapsed < 8


def test_migrate_command_gives_up_at_its_deadline(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    migrate(database)
    # No lock timeout, as for a server gone silent: only the deadline ends this.
    monkeypatch.setenv(
        "PGOPTIONS", "-c lock_timeout=0 -c client_connection_check_interval=1s"
    )
    code = (
        "import sys; from copilot import migrate as m; m.DEADLINE_S = 3; "
        "sys.exit(m.main())"
    )
    with locked_version_table(database):
        result = run_python("-c", code)
        assert result.returncode != 0
        assert "Timeout (0:00:03)!" in result.stderr
        # The dead client's backend must not stay queued, blocking later readers.
        give_up = time.monotonic() + 10
        while lock_waiters(database) and time.monotonic() < give_up:
            time.sleep(0.2)
        assert lock_waiters(database) == []


@pytest.mark.parametrize("versions_directory", ["missing", "empty"])
def test_migrate_fails_when_the_image_has_no_revisions(
    versions_directory: str,
    database: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    migrate(database)
    broken = tmp_path / "migrations"
    shutil.copytree(
        ROOT / "copilot" / "migrations",
        broken,
        ignore=shutil.ignore_patterns("versions", "__pycache__"),
    )
    if versions_directory == "empty":
        (broken / "versions").mkdir()

    def broken_config(database_url: str | None = None) -> Config:
        config = alembic_config(database_url)
        config.set_main_option("script_location", str(broken))
        return config

    monkeypatch.setattr("copilot.migrate.alembic_config", broken_config)
    assert main() != 0
    assert "no migration revisions" in caplog.text
    assert versions(database) == ["0008"]


def test_migrate_fails_when_only_some_of_the_database_heads_are_known(
    database: str,
) -> None:
    migrate(database)
    with get_engine(database).begin() as connection:
        connection.execute(text("INSERT INTO alembic_version VALUES ('zzz999')"))
    assert main() != 0
    assert sorted(versions(database)) == ["0008", "zzz999"]


def test_migrate_sizes_the_embedding_column_from_embed_dim(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EMBED_DIM", "8")
    migrate(database)
    with get_engine(database).connect() as connection:
        assert rows(
            connection,
            "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
            "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'",
        ) == ["vector(8)"]


def test_deleting_a_document_deletes_its_chunks(
    database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EMBED_DIM", "8")
    migrate(database)
    with get_engine(database).begin() as connection:
        connection.execute(
            text(
                "INSERT INTO documents (directive, title, edition_date, source_url,"
                " sha256) VALUES ('001', 'Title', '2026-01-01', 'https://x.invalid',"
                " 'abc')"
            )
        )
        connection.execute(
            text(
                "INSERT INTO chunks (document_id, section, heading, text, embedding,"
                " embed_model) SELECT id, '1', 'Heading', 'Body',"
                " '[0,0,0,0,0,0,0,0]'::vector, 'embed' FROM documents"
            )
        )
        connection.execute(text("DELETE FROM documents"))
    with get_engine(database).connect() as connection:
        assert rows(connection, "SELECT count(*) FROM chunks") == ["0"]


def checkpoint_tables(url: str) -> list[str]:
    with get_engine(url).connect() as connection:
        return rows(
            connection,
            "SELECT tablename FROM pg_tables WHERE tablename LIKE 'checkpoint%'"
            " ORDER BY tablename",
        )


def test_a_bare_alembic_upgrade_creates_the_checkpoint_tables(
    database: str,
) -> None:
    result = run_python("-m", "alembic", "upgrade", "head", cwd=ROOT)
    assert result.returncode == 0, result.stderr
    assert "checkpoints" in checkpoint_tables(database)


def test_copilot_migrate_creates_them_and_a_second_run_changes_nothing(
    database: str,
) -> None:
    migrate(database)
    first = checkpoint_tables(database)
    assert {"checkpoints", "checkpoint_writes", "checkpoint_blobs"} <= set(first)
    migrate(database)
    assert checkpoint_tables(database) == first


def test_the_reviews_table_allows_one_review_per_run(database: str) -> None:
    migrate(database)
    insert = text(
        "INSERT INTO reviews (run_id, decision, reviewer_id) VALUES (1, 'approve', 1)"
    )
    with get_engine(database).begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users (username, password_hash, role)"
                " VALUES ('rev', 'x', 'reviewer')"
            )
        )
        connection.execute(text("INSERT INTO questions (text) VALUES ('q')"))
        connection.execute(
            text(
                "INSERT INTO runs (question_id, user_id, thread_id, status, profile)"
                " VALUES (1, 1, gen_random_uuid(), 'pending_review', 'p')"
            )
        )
        connection.execute(insert)
    with pytest.raises(IntegrityError), get_engine(database).begin() as connection:
        connection.execute(insert)


def test_the_migration_adds_expired_and_seen_at(database: str) -> None:
    migrate(database)
    with get_engine(database).begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users (username, password_hash, role)"
                " VALUES ('carol', 'x', 'customer')"
            )
        )
        connection.execute(text("INSERT INTO questions (text) VALUES ('q')"))
        connection.execute(
            text(
                "INSERT INTO runs (question_id, user_id, thread_id, status, profile)"
                " VALUES (1, 1, gen_random_uuid(), 'expired', 'p')"
            )
        )
        seen = connection.scalar(text("SELECT seen_at FROM runs"))
    assert seen is None
    with pytest.raises(IntegrityError), get_engine(database).begin() as connection:
        connection.execute(text("UPDATE runs SET status = 'bogus'"))


def test_downgrading_0007_turns_expired_runs_into_failed_ones(database: str) -> None:
    migrate(database)
    with get_engine(database).begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users (username, password_hash, role)"
                " VALUES ('carol', 'x', 'customer')"
            )
        )
        connection.execute(text("INSERT INTO questions (text) VALUES ('q')"))
        connection.execute(
            text(
                "INSERT INTO runs (question_id, user_id, thread_id, status, profile)"
                " VALUES (1, 1, gen_random_uuid(), 'expired', 'p')"
            )
        )
    command.downgrade(alembic_config(database), "0006")
    with get_engine(database).connect() as connection:
        assert rows(connection, "SELECT status FROM runs") == ["failed"]
        assert (
            rows(
                connection,
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_name = 'runs' AND column_name = 'seen_at'",
            )
            == []
        )


def test_upgrading_to_0007_marks_past_outcomes_seen_and_nothing_else(
    database: str,
) -> None:
    command.upgrade(alembic_config(database), "0006")
    statuses = [
        "approved",
        "edited",
        "rejected",
        "pending_review",
        "answered",
        "failed",
    ]
    with get_engine(database).begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users (username, password_hash, role)"
                " VALUES ('carol', 'x', 'customer')"
            )
        )
        connection.execute(text("INSERT INTO questions (text) VALUES ('q')"))
        for status in statuses:
            connection.execute(
                text(
                    "INSERT INTO runs (question_id, user_id, thread_id, status,"
                    " profile) VALUES (1, 1, gen_random_uuid(), :status, 'p')"
                ),
                {"status": status},
            )
    migrate(database)
    with get_engine(database).connect() as connection:
        seen = {
            row.status: row.seen_at is not None
            for row in connection.execute(text("SELECT status, seen_at FROM runs"))
        }
    assert seen == {
        "approved": True,
        "edited": True,
        "rejected": True,
        "pending_review": False,
        "answered": False,
        "failed": False,
    }
