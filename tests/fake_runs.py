"""In-memory ``RunStore`` for unit tests, behaving like ``SqlRunStore``."""

import math
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fake_users import FakeUserStore

from copilot.runs import STALE_AFTER, RateLimited, Run, Status, UsageRow


class FakeRunStore:
    """Keeps runs in memory; ``now`` is the clock, moved by assigning to it."""

    def __init__(self, users: FakeUserStore) -> None:
        """Start with no runs; usernames come from ``users``."""
        self._users = users
        self._runs: dict[int, Run] = {}
        self.now = datetime.now(UTC)

    def start(
        self, user_id: int, question: str, thread_id: UUID, profile: str, per_hour: int
    ) -> int:
        """Store a ``running`` run and return its id; raise RateLimited at the cap."""
        hour = timedelta(hours=1)
        recent = sorted(
            (
                run.created_at
                for run in self._runs.values()
                if run.created_at > self.now - hour
            ),
            reverse=True,
        )
        if len(recent) >= per_hour:
            wait = (recent[per_hour - 1] + hour - self.now).total_seconds()
            raise RateLimited(max(math.ceil(wait), 1))
        user = self._users.by_id(user_id)
        assert user is not None, f"no user {user_id}"
        run_id = len(self._runs) + 1
        self._runs[run_id] = Run(
            id=run_id,
            user_id=user_id,
            username=user.username,
            question=question,
            status="running",
            draft=None,
            final_answer=None,
            created_at=self.now,
            usage=(),
        )
        return run_id

    def finish(
        self,
        run_id: int,
        status: Status,
        draft: dict[str, Any] | None,
        final_answer: dict[str, Any] | None,
        usage: Sequence[UsageRow],
        grade: dict[str, Any] | None = None,
    ) -> None:
        """Set the run's result and add its usage rows."""
        run = self._runs[run_id]
        self._runs[run_id] = replace(
            run,
            status=status,
            draft=draft,
            final_answer=final_answer,
            grade=grade,
            usage=(*run.usage, *usage),
        )

    def get(self, run_id: int) -> Run | None:
        """Return the run with this id, or ``None``."""
        return self._runs.get(run_id)

    def newest(
        self, user_id: int | None = None, username: str | None = None
    ) -> list[Run]:
        """Return runs newest first, narrowed by each filter that is not ``None``."""
        matching = (
            run
            for run in self._runs.values()
            if user_id in (None, run.user_id) and username in (None, run.username)
        )
        return sorted(matching, key=lambda run: (run.created_at, run.id), reverse=True)

    def expire_stale(self) -> int:
        """Fail runs ``running`` longer than ``STALE_AFTER``; return how many."""
        stale = [
            run
            for run in self._runs.values()
            if run.status == "running" and run.created_at < self.now - STALE_AFTER
        ]
        for run in stale:
            self._runs[run.id] = replace(run, status="failed")
        return len(stale)
