"""Upgrade the database to this image's newest revision.

Run as ``python -m copilot.migrate``.
"""

import logging
import sys
from pathlib import Path
from typing import Literal

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from copilot.db import error_summary, get_engine
from copilot.settings import get_settings

# Run as a script this module is ``__main__``, which names nothing in a log.
logger = logging.getLogger("copilot.migrate")


def alembic_config(database_url: str | None = None) -> Config:
    """Return a config for the packaged revisions, needing no ``alembic.ini``."""
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    if database_url:
        # The config reads "%" as interpolation, and encoded passwords hold it.
        config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


def migrate(database_url: str) -> Literal["upgraded", "ahead"]:
    """Upgrade the database to the newest revision this code has.

    Return ``"ahead"``, changing nothing, if the database is at a revision this
    code does not have; raise whatever stops the upgrade.
    """
    config = alembic_config(database_url)
    scripts = ScriptDirectory.from_config(config)
    known = {script.revision for script in scripts.walk_revisions()}
    with get_engine(database_url).connect() as connection:
        current = set(MigrationContext.configure(connection).get_current_heads())
    # A rolled-back image meets a newer schema; failing would block the rollback.
    if unknown := current - known:
        logger.warning(
            "database is at revision %s, unknown to this image; leaving it as is",
            ", ".join(sorted(unknown)),
        )
        return "ahead"
    command.upgrade(config, "head")
    return "upgraded"


def main() -> int:
    """Migrate ``DATABASE_URL``; return the exit status and log any failure."""
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    url = get_settings().database_url
    if not url:
        logger.error("DATABASE_URL is not set")
        return 1
    try:
        result = migrate(url)
    except Exception as exc:
        # No traceback: URL parsing errors quote the URL, password included.
        logger.error("migration failed: %s", error_summary(url, exc))
        return 1
    logger.info("migration finished: %s", result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
