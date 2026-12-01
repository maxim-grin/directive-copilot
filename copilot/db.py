"""Database engine and readiness check."""

import logging
import re
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from functools import lru_cache

from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.exc import DBAPIError

logger = logging.getLogger(__name__)

# The connect timeout stops at login: a query to a server that has gone silent
# waits forever, so the check also runs under an overall deadline.
READY_TIMEOUT_S = 3
# One worker, so a hung server holds one thread rather than one per probe.
# shortcut: that thread also delays process exit until its socket dies; use an
# async driver with cancellation if shutdown has to be clean.
_checks = ThreadPoolExecutor(max_workers=1, thread_name_prefix="db-ready")
_check: Future[None] | None = None
_check_lock = threading.Lock()


@lru_cache
def get_engine(url: str) -> Engine:
    """Return the engine for ``url``, one per URL; connecting gives up after 2 s."""
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 2})


@lru_cache
def _readiness_engine(url: str) -> Engine:
    """Return the check's own engine, which gives up on a dead connection."""
    # Not for other work: tcp_user_timeout also fires while a live server
    # accepts no data, which would kill a bulk insert or migration on a stall.
    return create_engine(
        url,
        pool_pre_ping=True,
        connect_args={
            "connect_timeout": 2,
            # A query the server received and will never answer: by default the
            # first probe is 2 h away, and the one check thread waits for it.
            "keepalives_idle": 5,
            "keepalives_interval": 2,
            "keepalives_count": 3,
            # A query the server never received: retried for minutes otherwise.
            "tcp_user_timeout": 5000,
        },
    )


def database_ready(url: str | None) -> bool:
    """Return whether ``SELECT 1`` answers within 3 s; log why when it doesn't."""
    if not url:
        logger.warning("database not ready: DATABASE_URL is not set")
        return False
    try:
        _current_check(url).result(timeout=READY_TIMEOUT_S)
    except Exception as exc:
        logger.warning("database not ready: %s", error_summary(url, exc))
        return False
    return True


def _current_check(url: str) -> Future[None]:
    """Return the check in flight, starting one if there is none."""
    global _check
    with _check_lock:
        # A new submit per probe would queue without bound behind a hung check.
        if _check is None or _check.done():
            _check = _checks.submit(_select_one, url)
        return _check


def _select_one(url: str) -> None:
    """Run ``SELECT 1``; raise whatever stops it."""
    with _readiness_engine(url).connect() as connection:
        connection.execute(text("SELECT 1"))


def error_summary(url: str, exc: Exception) -> str:
    """Describe a database error without the password of ``url``."""
    # Only driver errors get their message logged: URL parsing errors quote
    # pieces of the URL, password included.
    if not isinstance(exc, DBAPIError):
        return type(exc).__name__
    if url.count("@") > 1:
        return _misread_url_summary(exc)
    password = make_url(url).password
    message = str(exc.orig)
    return message.replace(str(password), "***") if password else message


def _misread_url_summary(exc: DBAPIError) -> str:
    """Describe ``exc`` without any value the driver took from the URL."""
    # The password is read up to the first "@", so the rest of it becomes the
    # host or database name: masking cannot find it, but the driver quotes it.
    parts = re.split("['\"]", str(exc.orig), maxsplit=1)
    words = parts[0].strip() if len(parts) > 1 else ""
    kept = f": {words} (rest" if words else " (message"
    return (
        f"{type(exc).__name__}{kept} withheld: DATABASE_URL holds more than one "
        "'@'; write one inside the password as %40)"
    )
