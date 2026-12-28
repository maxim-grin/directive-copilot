"""Asks every case through the real pipeline and scores what comes back."""

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from langgraph.checkpoint.memory import InMemorySaver
from langsmith import tracing_context

from copilot.evals.cases import Case
from copilot.evals.scoring import Checks, Outcome, correct_input, score
from copilot.failures import http_status
from copilot.grading import JudgeInput, citation_is_valid, judge_inputs
from copilot.graph import AskFailed, Draft, Pipeline
from copilot.judges.base import Judge, JudgeError
from copilot.metrics import RunMetrics
from copilot.runs import Decision, Run, Status, UsageRow
from copilot.search import Passage, nearest
from copilot.wiring import Parts

# A bad key, no credits, refused: a retry cannot help.
FATAL = (401, 402, 403)
ERRORS_IN_A_ROW = 3
TRIES = 2
# Without it both tries meet the same rate limit.
RETRY_WAIT_S = 5.0

logger = logging.getLogger(__name__)


class MemoryRuns:
    """Keeps runs in memory, without an hourly cap or reviews."""

    def __init__(self) -> None:
        """Start with no runs."""
        self._runs: dict[int, Run] = {}
        self._threads: dict[int, UUID] = {}

    def start(
        self, user_id: int, question: str, thread_id: UUID, profile: str, per_hour: int
    ) -> int:
        """Store a ``running`` run and return its id; ``per_hour`` is ignored."""
        run_id = len(self._runs) + 1
        self._threads[run_id] = thread_id
        self._runs[run_id] = Run(
            run_id,
            user_id,
            "evals",
            question,
            "running",
            None,
            None,
            datetime.now(UTC),
            (),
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
        """Set the run's result and add its usage rows; ``metrics`` is ignored."""
        run = self._runs[run_id]
        self._runs[run_id] = replace(
            run,
            status=status,
            draft=draft,
            final_answer=final_answer,
            usage=(*run.usage, *usage),
            grade=grade,
        )

    def get(self, run_id: int) -> Run | None:
        """Return the run with this id, or ``None``."""
        return self._runs.get(run_id)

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
        """Raise: nobody reviews an eval."""
        raise NotImplementedError

    def thread_id(self, run_id: int) -> UUID | None:
        """Return the run's graph thread id, or ``None`` for an unknown run."""
        return self._threads.get(run_id)


@dataclass(frozen=True)
class Attempt:
    """One ask of one case: what came back, what it scored and what it cost.

    ``cost_usd`` covers every try and the marking, ``None`` if any part is unknown.
    ``latency_s`` is the last try alone. ``closest_distance`` is for information.
    """

    slug: str
    number: int
    outcome: Outcome
    error_kind: str | None
    error_status: int | None
    answer: str | None
    citations: list[dict[str, Any]]
    retrieved: list[str]
    grade: dict[str, Any] | None
    judge_calls: list[dict[str, Any]]
    checks: Checks
    cost_usd: Decimal | None
    latency_s: float
    closest_distance: float | None


@dataclass(frozen=True)
class RunResult:
    """The attempts made; ``complete`` when none is missing, an outage or unmarked.

    ``stopped`` is why the run ended early, if it did.
    """

    attempts: list[Attempt]
    complete: bool
    stopped: str | None


def run_cases(
    cases: Sequence[Case],
    parts: Parts,
    marker: Judge,
    repeat: int,
    progress: Callable[[Attempt], None],
) -> RunResult:
    """Ask each case ``repeat`` times; ``marker`` compares answers with the key.

    ``progress`` is called with each finished attempt. An interrupt or a crash
    returns the attempts so far.
    """
    asker = _Asker(parts, marker)
    attempts: list[Attempt] = []
    stopped = None
    errors = 0
    try:
        for case in cases:
            distance = _closest_distance(parts, case.question)
            for number in range(1, repeat + 1):
                attempt, fatal = asker.attempt(case, number, distance)
                attempts.append(attempt)
                progress(attempt)
                errors = errors + 1 if attempt.outcome == "error" else 0
                if fatal is not None:
                    stopped = f"HTTP {fatal}"
                elif errors == ERRORS_IN_A_ROW:
                    stopped = f"{errors} attempts in a row ended in an error"
                if stopped:
                    return RunResult(attempts, False, stopped)
    except KeyboardInterrupt:
        return RunResult(attempts, False, "interrupted")
    except Exception as error:
        # The attempts so far are paid for; the text may quote a secret.
        return RunResult(attempts, False, type(error).__name__)
    complete = not any(
        a.outcome == "error" or (a.answer is not None and a.checks.correct is None)
        for a in attempts
    )
    return RunResult(attempts, complete, None)


def _closest_distance(parts: Parts, question: str) -> float | None:
    """Return the cosine distance to the closest chunk, or ``None`` if unknown."""
    settings = parts.settings
    try:
        vector = parts.embed_query(question)
        assert settings.database_url and settings.embed_model_name
        hits = nearest(settings.database_url, vector, 1, settings.embed_model_name)
    except Exception as error:
        # Not worth a failed run: nothing scores it.
        logger.warning("no closest distance: %s", type(error).__name__)
        return None
    return hits[0].distance if hits else None


class _Asker:
    """Asks one question at a time and remembers what search found for it."""

    def __init__(self, parts: Parts, marker: Judge) -> None:
        """Build a pipeline that stores nothing outside this process."""
        self._parts = parts
        self._marker = marker
        self._runs = MemoryRuns()
        self._chunks: list[Passage] = []
        self._pipeline: Pipeline = replace(parts, retrieve=self._retrieve).pipeline(
            self._runs, InMemorySaver(), per_hour=0
        )

    def _retrieve(self, question: str) -> list[Passage]:
        """Search as the app does, keeping the result: a run does not store it."""
        self._chunks = self._parts.retrieve(question)
        return self._chunks

    def attempt(
        self, case: Case, number: int, distance: float | None
    ) -> tuple[Attempt, int | None]:
        """Return the scored attempt, and the HTTP status that must stop the run."""
        usage: list[UsageRow] = []
        run, failure, latency = self._ask(case.question, usage)
        fatal = failure.status if failure and failure.status in FATAL else None
        outcome: Outcome
        draft = grade = correct = None
        calls: list[dict[str, Any]] = []
        if failure is not None:
            outcome = "error" if failure.infrastructure else "failed"
        else:
            draft, grade = Draft.model_validate(run.draft), run.grade
            if not draft.answerable:
                outcome = "refused"
            else:
                outcome = "held" if run.status == "pending_review" else "answered"
                for asked in judge_inputs(case.question, draft, self._chunks):
                    calls.append(_call(asked, (grade or {}).get(asked.name)))
            asked = correct_input(case, draft)
            p_yes, fatal = self._mark(asked, usage)
            calls.append(_call(asked, p_yes))
            correct = None if p_yes is None else p_yes >= 0.5
        costs = [row.cost_usd for row in usage if row.cost_usd is not None]
        attempt = Attempt(
            slug=case.slug,
            number=number,
            outcome=outcome,
            error_kind=failure.kind if failure else None,
            error_status=failure.status if failure else None,
            answer=draft.answer if draft else None,
            citations=_citations(draft, self._chunks) if draft else [],
            retrieved=[f"{c.directive} {c.section}" for c in self._chunks],
            grade=grade,
            judge_calls=calls,
            checks=score(case, outcome, draft, self._chunks, correct),
            cost_usd=sum(costs, Decimal(0)) if len(costs) == len(usage) else None,
            latency_s=latency,
            closest_distance=distance,
        )
        return attempt, fatal

    def _ask(
        self, question: str, usage: list[UsageRow]
    ) -> tuple[Run, AskFailed | None, float]:
        """Ask, once more after an outage a retry may cure; add to ``usage``."""
        for tried in range(1, TRIES + 1):
            if tried > 1:
                time.sleep(RETRY_WAIT_S)
            self._chunks = []
            failure = None
            started = time.perf_counter()
            try:
                run_id = self._pipeline.ask(0, question)
            except AskFailed as failed:
                run_id, failure = failed.run_id, failed
            latency = time.perf_counter() - started
            found = self._runs.get(run_id)
            assert found is not None
            run = found
            usage += run.usage
            if (
                failure is None
                or not failure.infrastructure
                or failure.status in FATAL
                or tried == TRIES
            ):
                break
        return run, failure, latency

    def _mark(
        self, asked: JudgeInput, usage: list[UsageRow]
    ) -> tuple[float | None, int | None]:
        """Return the marker's P(yes), and the status that must stop the run."""
        for tried in range(1, TRIES + 1):
            if tried > 1:
                time.sleep(RETRY_WAIT_S)
            try:
                # As in Pipeline.ask: tracing would send the answer elsewhere.
                with tracing_context(enabled=False):
                    decision = self._marker.decide(asked.question, asked.fields)
            except Exception as error:
                # Any of them: the paid answer must survive a broken marker.
                if isinstance(error, JudgeError):
                    usage += error.usage
                status = http_status(error)
                logger.warning(
                    "marking failed: %s status %s", type(error).__name__, status
                )
                if status in FATAL:
                    return None, status
            else:
                usage += decision.usage
                return decision.p_yes, None
        return None, None


def _call(asked: JudgeInput, reply: float | None) -> dict[str, Any]:
    """Return a judge's question with its P(yes), to ask another judge later."""
    return {**asdict(asked), "reply": reply}


def _citations(draft: Draft, chunks: list[Passage]) -> list[dict[str, Any]]:
    """Return each citation with its source and whether the app would accept it."""
    sources = {chunk.chunk_id: chunk for chunk in chunks}
    return [
        {
            "quote": cited.quote,
            "chunk_id": cited.chunk_id,
            "directive": source.directive if source else None,
            "section": source.section if source else None,
            "valid": citation_is_valid(cited, chunks),
        }
        for cited in draft.citations
        for source in [sources.get(cited.chunk_id)]
    ]
