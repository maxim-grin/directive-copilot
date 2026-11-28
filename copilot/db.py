"""Database engine and readiness check."""

import logging
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

logger = logging.getLogger(__name__)

# The connect timeout stops at login: a query to a server that has gone silent
# waits forever, so the check also runs under an overall deadline.
READY_TIMEOUT_S = 3
# One worker, so a hung server holds one thread rather than one per probe.
# shortcut: that thread also delays process exit until its socket dies; use an
# async driver with cancellation if shutdown has to be clean.
_checks = ThreadPoolExecutor(max_workers=1, thread_name_prefix="db-ready")


@lru_cache
def get_engine(url: str) -> Engine:
    """Return the engine for ``url``, one per URL; connecting gives up after 2 s."""
    return create_engine(
        url,
        pool_pre_ping=True,
        # tcp_user_timeout: without it, a pooled connection to a server that
        # vanished is retried by the kernel for minutes after it is back.
        connect_args={"connect_timeout": 2, "tcp_user_timeout": 5000},
    )


def database_ready(url: str | None) -> bool:
    """Return whether ``SELECT 1`` answers within 3 s; log why when it doesn't."""
    if not url:
        logger.warning("database not ready: DATABASE_URL is not set")
        return False
    check = _checks.submit(_select_one, url)
    try:
        check.result(timeout=READY_TIMEOUT_S)
    except Exception as exc:
        check.cancel()  # drop it if it is still queued behind a hung check
        logger.warning("database not ready: %s", _reason(url, exc))
        return False
    return True


def _select_one(url: str) -> None:
    """Run ``SELECT 1``; raise whatever stops it."""
    with get_engine(url).connect() as connection:
        connection.execute(text("SELECT 1"))


def _reason(url: str, exc: Exception) -> str:
    """Describe a failed check without the password."""
    # Only driver errors get their message logged: URL parsing errors quote
    # pieces of the URL, password included.
    if not isinstance(exc, DBAPIError):
        return type(exc).__name__
    password = get_engine(url).url.password
    message = str(exc.orig)
    return message.replace(str(password), "***") if password else message
