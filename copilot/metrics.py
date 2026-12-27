"""What a run measures besides its answer: step times, failure reason, passages."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PassageRef:
    """A retrieved passage; the section is kept because a re-ingest renumbers ids."""

    rank: int
    chunk_id: int
    directive: str
    section: str


@dataclass
class RunMetrics:
    """Measurements of one run; ``None`` means the step did not run.

    ``failure_reason`` is an error type name (plus ``status N``) or a fixed word,
    never an exception message. ``passages`` empty means "keep what is stored".
    """

    search_seconds: float | None = None
    answer_seconds: float | None = None
    grade_seconds: float | None = None
    failure_reason: str | None = None
    passages: tuple[PassageRef, ...] = ()
