"""The migrate command's failures, and the shape of the revision history."""

import logging
import subprocess
import sys
from pathlib import Path

import pytest
from alembic.script import ScriptDirectory

from copilot import migrate

PASSWORD = "0ddba11cafe"


def url_for(port: int | str) -> str:
    return f"postgresql+psycopg://copilot:{PASSWORD}@127.0.0.1:{port}/copilot"


@pytest.fixture(autouse=True)
def no_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a developer's own database out of reach."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    # main() sets this for its process; setting it first gets it undone.
    monkeypatch.setenv("PGOPTIONS", "")
    monkeypatch.delenv("PGOPTIONS")


def test_main_fails_naming_database_url_when_unset(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert migrate.main() != 0
    assert "DATABASE_URL" in caplog.text


# An unparsable port makes the URL parser quote parts of the URL in its error.
@pytest.mark.parametrize("url", [url_for(1), url_for(f"{PASSWORD}x")])
def test_main_fails_when_the_database_is_unreachable(
    url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("DATABASE_URL", url)
    with caplog.at_level(logging.DEBUG):
        assert migrate.main() != 0
    assert "migration failed" in caplog.text
    assert PASSWORD not in caplog.text


def test_the_deadline_is_cancelled_once_main_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", url_for(1))
    # In a child process: a deadline left running ends the process it is in.
    code = (
        "import sys, time; from copilot import migrate as m; m.DEADLINE_S = 1; "
        "status = m.main(); time.sleep(2); sys.exit(10 + status)"
    )
    assert subprocess.run([sys.executable, "-c", code], timeout=30).returncode == 11


def test_there_is_exactly_one_migration_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The image's working directory holds no alembic.ini to point the way.
    monkeypatch.chdir(tmp_path)
    scripts = ScriptDirectory.from_config(migrate.alembic_config())
    assert len(scripts.get_heads()) == 1
