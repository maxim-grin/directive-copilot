"""Fail runs left ``running`` by a process that was lost, and expire unreviewed ones."""

import asyncio
import logging
from datetime import timedelta

from copilot.db import error_summary
from copilot.runs import RunStore

logger = logging.getLogger(__name__)


async def expire_loop(
    runs: RunStore,
    database_url: str,
    review_ttl: timedelta,
    interval: float = 60.0,
) -> None:
    """Sweep stale and unreviewed runs now, then every ``interval`` seconds.

    Runs until cancelled. Each sweep fails on its own: a failure is logged
    without the password of ``database_url`` and never skips the other sweep.
    """
    while True:
        for what, sweep in (
            ("stale runs", runs.expire_stale),
            ("unreviewed runs", lambda: runs.expire_unreviewed(review_ttl)),
        ):
            try:
                await asyncio.to_thread(sweep)
            except Exception as exc:
                # No traceback: database errors can quote the URL, password included.
                logger.error(
                    "could not expire %s: %s", what, error_summary(database_url, exc)
                )
        await asyncio.sleep(interval)
