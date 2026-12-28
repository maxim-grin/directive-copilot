"""Asked questions and their runs: the hourly cap, results and model usage."""

import json
import logging
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from copilot.db import get_engine
from copilot.metrics import RunMetrics

logger = logging.getLogger(__name__)

Status = Literal[
    "running",
    "answered",
    "failed",
    "pending_review",
    "approved",
    "edited",
    "rejected",
    "expired",
]
# Statuses a run reaches by leaving review; a customer is told of each once.
OUTCOME_STATUSES: tuple[Status, ...] = ("approved", "edited", "rejected", "expired")
Decision = Literal["approve", "edit", "reject"]
# A run still "running" after this long lost its process and will not finish.
STALE_AFTER = timedelta(minutes=10)


@dataclass(frozen=True)
class UsageRow:
    """One model call's tokens; ``cost_usd`` is ``None`` when the price is unknown."""

    node: str
    kind: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal | None


@dataclass(frozen=True)
class Run:
    """One asked question and what became of it."""

    id: int
    user_id: int
    username: str
    question: str
    status: Status
    draft: dict[str, Any] | None
    final_answer: dict[str, Any] | None
    created_at: datetime
    usage: tuple[UsageRow, ...]
    grade: dict[str, Any] | None = None
    seen_at: datetime | None = None
    # (directive, section) in rank order; chunk ids stay in the store.
    passages: tuple[tuple[str, str], ...] = ()

    @property
    def cost_usd(self) -> Decimal | None:
        """Return the summed cost, or ``None`` with no usage or any unknown cost."""
        # A partial sum would pass for the whole price of the run.
        costs = [row.cost_usd for row in self.usage if row.cost_usd is not None]
        if not costs or len(costs) != len(self.usage):
            return None
        return sum(costs, Decimal(0))


class RateLimited(Exception):
    """The hourly cap is reached; ``retry_after`` is whole seconds, at least 1."""

    def __init__(self, retry_after: int) -> None:
        """Remember how long until a new run is allowed."""
        super().__init__(f"hourly cap reached; retry in {retry_after} s")
        self.retry_after = retry_after


class PipelineRuns(Protocol):
    """The part of a run store the pipeline needs."""

    def start(
        self, user_id: int, question: str, thread_id: UUID, profile: str, per_hour: int
    ) -> int:
        """Store a ``running`` run and return its id.

        Raise ``RateLimited``, storing nothing, when ``per_hour`` runs of any user
        and status were already started in the last hour.
        """
        ...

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
        """Set the run's result and add its usage rows, all or nothing.

        ``metrics`` is saved apart and best effort: its failure never loses the result.
        """
        ...

    def get(self, run_id: int) -> Run | None:
        """Return the run with this id, or ``None``."""
        ...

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
        """Store the review and the run's outcome together.

        Return ``False``, writing nothing, when the run is not ``pending_review``
        or already has a review.
        """
        ...

    def thread_id(self, run_id: int) -> UUID | None:
        """Return the run's graph thread id, or ``None`` for an unknown run."""
        ...


class RunStore(PipelineRuns, Protocol):
    """Where runs live."""

    def newest(
        self, user_id: int | None = None, username: str | None = None
    ) -> list[Run]:
        """Return runs newest first, narrowed by each filter that is not ``None``."""
        ...

    def expire_stale(self) -> int:
        """Fail runs ``running`` longer than ``STALE_AFTER``; return how many."""
        ...

    def expire_unreviewed(self, ttl: timedelta) -> int:
        """Expire ``pending_review`` runs older than ``ttl``; return how many."""
        ...

    def pending(self) -> list[Run]:
        """Return ``pending_review`` runs, oldest first."""
        ...

    def pending_page(self, after: tuple[datetime, int] | None, limit: int) -> list[Run]:
        """Return up to ``limit`` ``pending_review`` runs after the key, oldest first.

        The key is a run's ``(created_at, id)``; ``None`` starts at the oldest.
        """
        ...

    def pending_count(self) -> int:
        """Return how many runs are ``pending_review``."""
        ...

    def unseen(self, user_id: int) -> list[Run]:
        """Return the user's outcome runs not yet marked seen, newest first."""
        ...

    def mark_seen(self, run_id: int, user_id: int) -> bool:
        """Mark the user's run seen, keeping an earlier mark.

        Return ``False`` only for an unknown run or another user's.
        """
        ...


class SqlRunStore:
    """``RunStore`` backed by Postgres at ``database_url``."""

    def __init__(self, database_url: str) -> None:
        """Remember the database; connections are made per call."""
        self._url = database_url

    def start(
        self, user_id: int, question: str, thread_id: UUID, profile: str, per_hour: int
    ) -> int:
        """Store a ``running`` run and return its id.

        Raise ``RateLimited``, storing nothing, when ``per_hour`` runs of any user
        and status were already started in the last hour.
        """
        with get_engine(self._url).begin() as connection:
            # Held until commit: without it parallel asks all count the same rows
            # and pass the cap together.
            connection.execute(
                text("SELECT pg_advisory_xact_lock(hashtext('copilot.asks'))")
            )
            wait = connection.scalar(
                text(
                    "SELECT CEIL(EXTRACT(EPOCH FROM"
                    " created_at + interval '1 hour' - now()))"
                    " FROM runs WHERE created_at > now() - interval '1 hour'"
                    " ORDER BY created_at DESC OFFSET :per_hour - 1 LIMIT 1"
                ),
                {"per_hour": per_hour},
            )
            if wait is not None:
                raise RateLimited(max(int(wait), 1))
            question_id = connection.scalar(
                text("INSERT INTO questions (text) VALUES (:question) RETURNING id"),
                {"question": question},
            )
            run_id = connection.scalar(
                text(
                    "INSERT INTO runs (question_id, user_id, thread_id, status,"
                    " profile) VALUES (:question_id, :user_id, :thread_id,"
                    " 'running', :profile) RETURNING id"
                ),
                {
                    "question_id": question_id,
                    "user_id": user_id,
                    "thread_id": thread_id,
                    "profile": profile,
                },
            )
        return int(run_id)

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
        """Set the run's result and add its usage rows, all or nothing.

        ``metrics`` is saved apart and best effort: its failure never loses the result.
        """
        with get_engine(self._url).begin() as connection:
            # No status guard: a run that outlived the cleaner keeps its real result.
            connection.execute(
                text(
                    "UPDATE runs SET status = :status,"
                    " draft = CAST(:draft AS jsonb),"
                    " final_answer = CAST(:final_answer AS jsonb),"
                    " grade = CAST(:grade AS jsonb)"
                    " WHERE id = :run_id"
                ),
                {
                    "status": status,
                    "draft": _json(draft),
                    "final_answer": _json(final_answer),
                    "grade": _json(grade),
                    "run_id": run_id,
                },
            )
            if usage:
                connection.execute(
                    text(
                        "INSERT INTO llm_usage (run_id, node, kind, provider, model,"
                        " input_tokens, output_tokens, cost_usd) VALUES (:run_id,"
                        " :node, :kind, :provider, :model, :input_tokens,"
                        " :output_tokens, :cost_usd)"
                    ),
                    [{"run_id": run_id, **asdict(row)} for row in usage],
                )
        if metrics is not None:
            self._save_metrics(run_id, metrics)

    def _save_metrics(self, run_id: int, metrics: RunMetrics) -> None:
        """Store the run's measurements in their own transaction; never raise.

        A bad measurement must not cost the customer an answer already stored.
        Only the error type is logged: a message can carry a connection string.
        """
        try:
            with get_engine(self._url).begin() as connection:
                # COALESCE: finish() can run twice (hold, then _fail); the first
                # finished_at and step times stay, and a reason is never erased.
                connection.execute(
                    text(
                        "UPDATE runs SET finished_at = COALESCE(finished_at, now()),"
                        " search_seconds = COALESCE(search_seconds, :search),"
                        " answer_seconds = COALESCE(answer_seconds, :answer),"
                        " grade_seconds = COALESCE(grade_seconds, :grade),"
                        " failure_reason = COALESCE(failure_reason, :reason)"
                        " WHERE id = :run_id"
                    ),
                    {
                        "search": metrics.search_seconds,
                        "answer": metrics.answer_seconds,
                        "grade": metrics.grade_seconds,
                        "reason": metrics.failure_reason,
                        "run_id": run_id,
                    },
                )
                if metrics.passages:
                    connection.execute(
                        text("DELETE FROM run_passages WHERE run_id = :run_id"),
                        {"run_id": run_id},
                    )
                    connection.execute(
                        text(
                            "INSERT INTO run_passages (run_id, rank, chunk_id,"
                            " directive, section) VALUES (:run_id, :rank,"
                            " :chunk_id, :directive, :section)"
                        ),
                        [{"run_id": run_id, **asdict(p)} for p in metrics.passages],
                    )
        except Exception as exc:
            logger.error("run metrics not saved: %s", type(exc).__name__)

    def get(self, run_id: int) -> Run | None:
        """Return the run with this id, or ``None``."""
        runs = self._select(["r.id = :run_id"], {"run_id": run_id})
        return runs[0] if runs else None

    def newest(
        self, user_id: int | None = None, username: str | None = None
    ) -> list[Run]:
        """Return runs newest first, narrowed by each filter that is not ``None``."""
        # shortcut: returns every matching run; add a limit or paging when the
        # list grows past what one response should carry.
        conditions: list[str] = []
        params: dict[str, object] = {}
        if user_id is not None:
            conditions.append("r.user_id = :user_id")
            params["user_id"] = user_id
        if username is not None:
            conditions.append("u.username = :username")
            params["username"] = username
        return self._select(conditions, params)

    def expire_stale(self) -> int:
        """Fail runs ``running`` longer than ``STALE_AFTER``; return how many."""
        with get_engine(self._url).begin() as connection:
            result = connection.execute(
                text(
                    "UPDATE runs SET status = 'failed', failure_reason = 'StaleRun'"
                    " WHERE status = 'running' AND created_at < now() - :stale_after"
                ),
                {"stale_after": STALE_AFTER},
            )
        return result.rowcount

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
        """Store the review and the run's outcome together.

        Return ``False``, writing nothing, when the run is not ``pending_review``
        or already has a review.
        """
        try:
            with get_engine(self._url).begin() as connection:
                # The status guard makes a second resolver wait on the row lock,
                # then match nothing; the unique reviews.run_id is the backstop.
                updated = connection.execute(
                    text(
                        "UPDATE runs SET status = :status,"
                        " final_answer = CAST(:final_answer AS jsonb),"
                        " resolved_at = now()"
                        " WHERE id = :run_id AND status = 'pending_review'"
                    ),
                    {
                        "status": status,
                        "final_answer": _json(final_answer),
                        "run_id": run_id,
                    },
                )
                if updated.rowcount == 0:
                    return False
                connection.execute(
                    text(
                        "INSERT INTO reviews (run_id, decision, edited_answer,"
                        " note, reviewer_id) VALUES (:run_id, :decision,"
                        " :edited_answer, :note, :reviewer_id)"
                    ),
                    {
                        "run_id": run_id,
                        "decision": decision,
                        "edited_answer": edited_answer,
                        "note": note,
                        "reviewer_id": reviewer_id,
                    },
                )
        except IntegrityError as error:
            # SQLSTATE, not message text: the text carries bound parameters (the
            # reviewer's note), and a bad reviewer_id (23503) must still raise.
            if getattr(error.orig, "sqlstate", None) != "23505":
                raise
            return False
        return True

    def expire_unreviewed(self, ttl: timedelta) -> int:
        """Expire ``pending_review`` runs older than ``ttl``; return how many."""
        with get_engine(self._url).begin() as connection:
            # Same guard as resolve: a reviewer and the sweep cannot both win.
            result = connection.execute(
                text(
                    "UPDATE runs SET status = 'expired', resolved_at = now()"
                    " WHERE status = 'pending_review'"
                    " AND created_at < now() - :ttl"
                ),
                {"ttl": ttl},
            )
        return result.rowcount

    def pending(self) -> list[Run]:
        """Return ``pending_review`` runs, oldest first."""
        return self._select(["r.status = 'pending_review'"], {}, "r.created_at, r.id")

    def pending_page(self, after: tuple[datetime, int] | None, limit: int) -> list[Run]:
        """Return up to ``limit`` ``pending_review`` runs after the key, oldest first.

        The key is a run's ``(created_at, id)``; ``None`` starts at the oldest.
        """
        conditions = ["r.status = 'pending_review'"]
        params: dict[str, object] = {"limit": limit}
        if after is not None:
            # Row-value comparison keeps the page stable when earlier runs resolve.
            conditions.append("(r.created_at, r.id) > (:after_created_at, :after_id)")
            params |= {"after_created_at": after[0], "after_id": after[1]}
        return self._select(conditions, params, "r.created_at, r.id", "LIMIT :limit")

    def pending_count(self) -> int:
        """Return how many runs are ``pending_review``."""
        with get_engine(self._url).connect() as connection:
            return int(
                connection.scalar(
                    text("SELECT count(*) FROM runs WHERE status = 'pending_review'")
                )
                or 0
            )

    def unseen(self, user_id: int) -> list[Run]:
        """Return the user's outcome runs not yet marked seen, newest first."""
        return self._select(
            ["r.user_id = :user_id", "r.status = ANY(:statuses)", "r.seen_at IS NULL"],
            {"user_id": user_id, "statuses": list(OUTCOME_STATUSES)},
        )

    def mark_seen(self, run_id: int, user_id: int) -> bool:
        """Mark the user's run seen, keeping an earlier mark.

        Return ``False`` only for an unknown run or another user's.
        """
        with get_engine(self._url).begin() as connection:
            # COALESCE keeps the first mark on a repeat. Only outcomes get one: a
            # mark on a held run would hide its later outcome from the notice.
            marked = connection.execute(
                text(
                    "UPDATE runs SET seen_at = COALESCE(seen_at, now())"
                    " WHERE id = :run_id AND user_id = :user_id"
                    " AND status = ANY(:statuses)"
                ),
                {
                    "run_id": run_id,
                    "user_id": user_id,
                    "statuses": list(OUTCOME_STATUSES),
                },
            )
            if marked.rowcount:
                return True
            owned = connection.scalar(
                text("SELECT 1 FROM runs WHERE id = :run_id AND user_id = :user_id"),
                {"run_id": run_id, "user_id": user_id},
            )
        return owned is not None

    def thread_id(self, run_id: int) -> UUID | None:
        """Return the run's graph thread id, or ``None`` for an unknown run."""
        with get_engine(self._url).connect() as connection:
            found: UUID | None = connection.scalar(
                text("SELECT thread_id FROM runs WHERE id = :run_id"),
                {"run_id": run_id},
            )
        return found

    def _select(
        self,
        conditions: list[str],
        params: dict[str, object],
        order: str = "r.created_at DESC, r.id DESC",
        tail: str = "",
    ) -> list[Run]:
        """Return the runs matching every condition, with usage, in ``order``.

        ``tail`` is appended after ORDER BY (a LIMIT); newest first by default.
        """
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        with get_engine(self._url).connect() as connection:
            runs = (
                connection.execute(
                    text(
                        "SELECT r.id, r.user_id, u.username, q.text AS question,"
                        " r.status, r.draft, r.final_answer, r.created_at, r.grade,"
                        " r.seen_at"
                        " FROM runs r JOIN users u ON u.id = r.user_id"
                        " JOIN questions q ON q.id = r.question_id"
                        f"{where} ORDER BY {order} {tail}"
                    ),
                    params,
                )
                .mappings()
                .all()
            )
            usage: dict[int, list[UsageRow]] = {run["id"]: [] for run in runs}
            rows = connection.execute(
                text(
                    "SELECT run_id, node, kind, provider, model, input_tokens,"
                    " output_tokens, cost_usd FROM llm_usage"
                    " WHERE run_id = ANY(:ids) ORDER BY id"
                ),
                {"ids": list(usage)},
            ).mappings()
            for row in rows:
                fields = dict(row)
                usage[fields.pop("run_id")].append(UsageRow(**fields))
            passages: dict[int, list[tuple[str, str]]] = {run["id"]: [] for run in runs}
            for found in connection.execute(
                text(
                    "SELECT run_id, directive, section FROM run_passages"
                    " WHERE run_id = ANY(:ids) ORDER BY run_id, rank"
                ),
                {"ids": list(passages)},
            ):
                passages[found.run_id].append((found.directive, found.section))
        return [
            Run(
                **run,
                usage=tuple(usage[run["id"]]),
                passages=tuple(passages[run["id"]]),
            )
            for run in runs
        ]


def _json(value: dict[str, Any] | None) -> str | None:
    """Serialise for a jsonb parameter, keeping ``None`` as SQL NULL."""
    return None if value is None else json.dumps(value)
