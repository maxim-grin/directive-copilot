"""Fail runs left ``running`` by a process that was lost."""

import asyncio
import logging

from copilot.db import error_summary
from copilot.runs import RunStore

logger = logging.getLogger(__name__)


async def expire_loop(
    runs: RunStore, database_url: str, interval: float = 60.0
) -> None:
    """Expire stale runs now, then every ``interval`` seconds, until cancelled.

    A failure is logged without the password of ``database_url``, and the loop
    goes on.
    """
    while True:
        try:
            await asyncio.to_thread(runs.expire_stale)
        except Exception as exc:
            # No traceback: database errors can quote the URL, password included.
            logger.error(
                "could not expire stale runs: %s", error_summary(database_url, exc)
            )
        await asyncio.sleep(interval)
