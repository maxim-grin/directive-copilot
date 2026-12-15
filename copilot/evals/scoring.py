"""Scores one attempt at a case, and adds attempts up."""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from copilot.evals.cases import Case, Target
from copilot.evals.matching import contains
from copilot.grading import JudgeInput, citation_is_valid
from copilot.graph import Draft
from copilot.search import Passage

Outcome = Literal["answered", "held", "refused", "failed", "error"]
Rate = tuple[int, int]

CORRECT_Q = (
    "Does the answer agree with the expected answer? Extra true detail is fine. "
    "A contradiction, or a missing main point of the expected answer, is not."
)


class Scored(Protocol):
    """What the totals need of a case, whether loaded or read from a result."""

    @property
    def slug(self) -> str:
        """The case's unique name."""
        ...

    @property
    def answerable(self) -> bool:
        """Whether the directives state an answer."""
        ...

    @property
    def missing_source(self) -> str | None:
        """The document that would answer it, if a known one would."""
        ...

    @property
    def off_topic(self) -> bool:
        """Whether the question is not about the directives' subject."""
        ...


@dataclass(frozen=True)
class Checks:
    """What each check says; ``None`` where it does not apply or is not known."""

    search_found: int | None
    search_total: int | None
    quotes: bool | None
    facts: bool | None
    correct: bool | None
    passed: bool | None


@dataclass(frozen=True)
class Totals:
    """Rates as ``(hits, attempts)``; ``coverage`` counts cases."""

    answers: Rate
    refusals: Rate
    off_topic: Rate
    search: Rate
    quotes: Rate
    coverage: Rate
    outcomes: dict[Outcome, int]


def correct_input(case: Case, draft: Draft) -> JudgeInput:
    """Return the question that asks a judge whether ``draft`` matches the key."""
    return JudgeInput(
        "correct",
        CORRECT_Q,
        {
            "question": case.question,
            "expected answer": case.expected_answer,
            "answer": draft.answer,
        },
    )


def score(
    case: Case,
    outcome: Outcome,
    draft: Draft | None,
    chunks: list[Passage],
    correct: bool | None,
) -> Checks:
    """Score an attempt; ``correct`` is the judge's verdict, ``None`` if unknown."""
    if outcome == "error":
        # An outage says nothing about the answer.
        return Checks(None, None, None, None, None, None)
    found = total = None
    if case.expected_sections:
        total = len(case.expected_sections)
        found = sum(
            any(_holds(target, chunk) for target in entry for chunk in chunks)
            for entry in case.expected_sections
        )
    if draft is None or outcome == "failed":
        return Checks(found, total, None, None, None, False)
    quotes = None
    if outcome != "refused":
        quotes = bool(draft.citations) and all(
            citation_is_valid(citation, chunks) for citation in draft.citations
        )
    facts = None
    if case.must_include or case.must_not_include:
        facts = all(
            any(contains(draft.answer, form) for form in entry)
            for entry in case.must_include
        ) and not any(contains(draft.answer, entry) for entry in case.must_not_include)
    right_outcome = outcome == ("answered" if case.answerable else "refused")
    # Search and quotes explain a failure; they do not decide one.
    passed = correct if right_outcome and facts is not False else False
    return Checks(found, total, quotes, facts, correct, passed)


def _holds(target: Target, chunk: Passage) -> bool:
    """Return whether ``chunk`` is of the target's section and has its phrase."""
    return (chunk.directive, chunk.section) == (target.directive, target.section) and (
        target.contains is None or contains(chunk.text, target.contains)
    )


def totals(results: Sequence[tuple[Scored, Outcome, Checks]]) -> Totals:
    """Add up attempts; each rate leaves out those its check says nothing about."""
    on_topic = {case.slug: case for case, _, _ in results if not case.off_topic}
    covered = [case for case in on_topic.values() if case.missing_source is None]
    return Totals(
        answers=_rate(k.passed for case, _, k in results if case.answerable),
        refusals=_rate(
            k.passed
            for case, _, k in results
            if not case.answerable and not case.off_topic
        ),
        off_topic=_rate(k.passed for case, _, k in results if case.off_topic),
        search=_rate(
            None if k.search_total is None else k.search_found == k.search_total
            for _, _, k in results
        ),
        quotes=_rate(k.quotes for _, _, k in results),
        coverage=(len(covered), len(on_topic)),
        outcomes=dict(Counter(outcome for _, outcome, _ in results)),
    )


def _rate(verdicts: Iterable[bool | None]) -> Rate:
    """Return how many verdicts are yes, out of those known."""
    known = [verdict for verdict in verdicts if verdict is not None]
    return sum(known), len(known)
