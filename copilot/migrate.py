"""Upgrade the database to this image's newest revision.

Run as ``python -m copilot.migrate``.
"""

import faulthandler
import logging
import os
import sys
from pathlib import Path
from typing import Literal

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from copilot.checkpoint import setup_checkpointer
from copilot.db import error_summary, get_engine
from copilot.settings import get_settings

# Run as a script this module is ``__main__``, which names nothing in a log.
logger = logging.getLogger("copilot.migrate")

# Without lock_timeout a held lock stalls the command for good; without the
# check interval a killed command's backend stays in the lock queue, where it
# can block the app that is serving.
SERVER_OPTIONS = "-c lock_timeout=10s -c client_connection_check_interval=10s"
# Under the migration Job's time limit, so the log shows where it was stuck.
DEADLINE_S = 240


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

    Return ``"ahead"``, changing nothing, if the database is only at revisions
    this code does not have; raise whatever stops the upgrade, including
    ``RuntimeError`` if this code has no revisions.
    """
    config = alembic_config(database_url)
    scripts = ScriptDirectory.from_config(config)
    known = {script.revision for script in scripts.walk_revisions()}
    # A broken image would otherwise call every database "ahead" and succeed.
    if not known:
        logger.error("no migration revisions in %s", scripts.dir)
        raise RuntimeError("no migration revisions")
    with get_engine(database_url).connect() as connection:
        current = set(MigrationContext.configure(connection).get_current_heads())
    # A rolled-back image meets a newer schema; failing would block the rollback.
    # With only some heads unknown, the upgrade below fails, as it should.
    if current and current.isdisjoint(known):
        logger.warning(
            "database is at revision %s, unknown to this image; leaving it as is",
            ", ".join(sorted(current)),
        )
        return "ahead"
    command.upgrade(config, "head")
    # The library's tables follow its own versions, not Alembic's, so a new
    # library release is applied here on every run.
    setup_checkpointer(database_url)
    return "upgraded"


def main() -> int:
    """Migrate ``DATABASE_URL``; return the exit status and log any failure.

    Set ``PGOPTIONS`` for the process unless it is already set, and end the
    process with status 1 if migrating takes longer than ``DEADLINE_S``.
    """
    logging.basicConfig(
        level=logging.INFO, format="%(levelname)s %(name)s: %(message)s"
    )
    url = get_settings().database_url
    if not url:
        logger.error("DATABASE_URL is not set")
        return 1
    # Set per connection: the revision check can block before Alembic runs.
    os.environ.setdefault("PGOPTIONS", SERVER_OPTIONS)
    # No server setting ends the wait on a server that has gone silent.
    faulthandler.dump_traceback_later(DEADLINE_S, exit=True)
    try:
        result = migrate(url)
    except Exception as exc:
        # No traceback: URL parsing errors quote the URL, password included.
        logger.error("migration failed: %s", error_summary(url, exc))
        return 1
    finally:
        faulthandler.cancel_dump_traceback_later()
    logger.info("migration finished: %s", result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
