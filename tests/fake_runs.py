"""In-memory ``RunStore`` for unit tests, behaving like ``SqlRunStore``."""

import math
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fake_users import FakeUserStore

from copilot.metrics import RunMetrics
from copilot.runs import (
    OUTCOME_STATUSES,
    STALE_AFTER,
    Decision,
    RateLimited,
    Run,
    Status,
    UsageRow,
)


class FakeRunStore:
    """Keeps runs in memory; ``now`` is the clock, moved by assigning to it."""

    def __init__(self, users: FakeUserStore) -> None:
        """Start with no runs; usernames come from ``users``."""
        self._users = users
        self._runs: dict[int, Run] = {}
        self._threads: dict[int, UUID] = {}
        self.reviews: dict[int, dict[str, Any]] = {}
        # What the last finish() of each run was given, for tests of the caller.
        self.metrics: dict[int, RunMetrics] = {}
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
        self._threads[run_id] = thread_id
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
        metrics: RunMetrics | None = None,
    ) -> None:
        """Set the run result and usage; keep ``metrics`` in ``self.metrics``."""
        if metrics is not None:
            self.metrics[run_id] = metrics
        run = self._runs[run_id]
        self._runs[run_id] = replace(
            run,
            status=status,
            draft=draft,
            final_answer=final_answer,
            grade=grade,
            usage=(*run.usage, *usage),
            passages=(
                tuple((p.directive, p.section) for p in metrics.passages)
                if metrics is not None and metrics.passages
                else run.passages
            ),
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

    def resolve(
        self,
        run_id: int,
        reviewer_id: int,
        decision: Decision,
        edited_answer: str | None,
        note: str | None,
        status: Status,
        final_answer: dict[str, Any] | None,
    ) -> bool:
        """Store the review and outcome; ``False`` if not pending or reviewed."""
        run = self._runs.get(run_id)
        if run is None or run.status != "pending_review" or run_id in self.reviews:
            return False
        self.reviews[run_id] = {
            "reviewer_id": reviewer_id,
            "decision": decision,
            "edited_answer": edited_answer,
            "note": note,
        }
        self._runs[run_id] = replace(run, status=status, final_answer=final_answer)
        return True

    def expire_unreviewed(self, ttl: timedelta) -> int:
        """Expire ``pending_review`` runs older than ``ttl``; return how many."""
        old = [
            run
            for run in self._runs.values()
            if run.status == "pending_review" and run.created_at < self.now - ttl
        ]
        for run in old:
            self._runs[run.id] = replace(run, status="expired")
        return len(old)

    def unseen(self, user_id: int) -> list[Run]:
        """Return the user's outcome runs not yet marked seen, newest first."""
        return [
            run
            for run in self.newest(user_id=user_id)
            if run.status in OUTCOME_STATUSES and run.seen_at is None
        ]

    def mark_seen(self, run_id: int, user_id: int) -> bool:
        """Mark the user's run seen, keeping an earlier mark."""
        run = self._runs.get(run_id)
        if run is None or run.user_id != user_id:
            return False
        if run.seen_at is None and run.status in OUTCOME_STATUSES:
            self._runs[run_id] = replace(run, seen_at=self.now)
        return True

    def pending(self) -> list[Run]:
        """Return ``pending_review`` runs, oldest first."""
        held = (run for run in self._runs.values() if run.status == "pending_review")
        return sorted(held, key=lambda run: (run.created_at, run.id))

    def pending_page(self, after: tuple[datetime, int] | None, limit: int) -> list[Run]:
        """Return up to ``limit`` held runs after the key, oldest first."""
        held = [
            run
            for run in self.pending()
            if after is None or (run.created_at, run.id) > after
        ]
        return held[:limit]

    def pending_count(self) -> int:
        """Return how many runs are ``pending_review``."""
        return len(self.pending())

    def thread_id(self, run_id: int) -> UUID | None:
        """Return the run's graph thread id, or ``None`` for an unknown run."""
        return self._threads.get(run_id)
