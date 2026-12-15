"""The review queue: list held runs and resolve them."""

from base64 import b64decode, urlsafe_b64encode
from datetime import datetime
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import (
    BaseModel,
    ConfigDict,
    StrictInt,
    StringConstraints,
    model_validator,
)

from copilot.graph import (
    AlreadyResolved,
    InvalidKeep,
    NotResumable,
    NoValidCitation,
    Pipeline,
)
from copilot.questions import NO_NUL
from copilot.routes.deps import Runs, get_pipeline, require_role
from copilot.routes.runs import UNAVAILABLE, ErrorOut, link, store_errors
from copilot.runs import Run, Status
from copilot.users import User

router = APIRouter(prefix="/api", tags=["reviews"])

Reviewer = Annotated[User, Depends(require_role("reviewer"))]
MAX_TEXT = 4000
# Fixed: the exception text can quote the reply.
CANNOT_REVIEW = "This run cannot be reviewed"
NEEDS_CITATION = "A valid citation is required to release an answer"
NEEDS_KEEP = "Keep at least one valid citation from the draft"
BAD_CURSOR = "Invalid cursor"
EXCERPT = 200
MAX_ID = 2**63 - 1  # the runs id column is a bigint
INVALID_422 = {
    "anyOf": [
        {"$ref": "#/components/schemas/ErrorOut"},
        {"$ref": "#/components/schemas/HTTPValidationError"},
    ]
}
Text = Annotated[str, StringConstraints(max_length=MAX_TEXT, pattern=NO_NUL)]


class ReviewCitationOut(BaseModel):
    """A drafted citation; ``valid`` is whether its quote is in a retrieved chunk."""

    index: int
    chunk_id: int
    quote: str
    valid: bool
    directive: str | None
    edition: str | None
    section: str | None
    heading: str | None
    chunk_text: str | None
    source_url: str | None


class ReviewGradeOut(BaseModel):
    """The judge's grade; ``supported`` and ``on_topic`` are ``None`` if unasked."""

    confidence: float
    supported: bool | None
    on_topic: bool | None
    checks_ok: bool


class ReviewItemOut(BaseModel):
    """A held run as the queue shows it."""

    run_id: int
    question: str
    created_at: datetime
    answer: str
    citations: list[ReviewCitationOut]
    grade: ReviewGradeOut


class ReviewSummaryOut(BaseModel):
    """A held run as a queue row: no chunk text, a short excerpt of the draft."""

    run_id: int
    question: str
    created_at: datetime
    grade: ReviewGradeOut
    citation_count: int
    excerpt: str


class ReviewPageOut(BaseModel):
    """One page of the queue; ``next_cursor`` is ``None`` on the last page."""

    items: list[ReviewSummaryOut]
    total: int
    next_cursor: str | None


class DecisionIn(BaseModel):
    """A reviewer's decision. An edit needs text; the others forbid it."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "edit", "reject"]
    edited_answer: Text | None = None
    note: Text | None = None
    keep: list[StrictInt] | None = None

    @model_validator(mode="after")
    def _text_matches_decision(self) -> Self:
        """Require non-blank text for ``edit`` and none otherwise."""
        if self.decision == "edit":
            if not (self.edited_answer or "").strip():
                raise ValueError("an edit needs the edited answer")
        elif self.edited_answer is not None:
            raise ValueError("only an edit takes an edited answer")
        if self.decision != "edit" and self.keep is not None:
            raise ValueError("only an edit takes a keep list")
        return self


class ReviewResultOut(BaseModel):
    """What became of the run."""

    run_id: int
    status: Status


def _encode(run: Run) -> str:
    """Return the opaque cursor that resumes the queue after this run."""
    return urlsafe_b64encode(f"{run.created_at.isoformat()}|{run.id}".encode()).decode()


def _decode(cursor: str) -> tuple[datetime, int]:
    """Return the ``(created_at, id)`` key in a cursor; 422 if it is not ours."""
    try:
        # validate=True: the default silently drops characters outside the alphabet.
        raw = b64decode(cursor, altchars=b"-_", validate=True).decode()
        stamp, run_id = raw.split("|")
        when = datetime.fromisoformat(stamp)
        # A naive time would be read in the database's zone; int() takes " 5 ", "+5".
        if when.tzinfo is None or not (run_id.isascii() and run_id.isdecimal()):
            raise ValueError
        if (key := int(run_id)) > MAX_ID:
            raise ValueError
        return when, key
    except (ValueError, OverflowError):
        # UnicodeDecodeError is a ValueError; nothing from the cursor is echoed.
        raise HTTPException(status_code=422, detail=BAD_CURSOR) from None


def _grade(run: Run) -> ReviewGradeOut:
    """Return the judge's grade from the run's stored grade."""
    graded = run.grade or {}
    return ReviewGradeOut(
        confidence=graded.get("confidence", 0.0),
        supported=graded.get("supported"),
        on_topic=graded.get("on_topic"),
        checks_ok=graded.get("checks_ok", False),
    )


def _excerpt(text: str) -> str:
    """Return ``text`` if it fits ``EXCERPT``, else a word-boundary cut plus ``…``.

    At most ``EXCERPT + 1`` characters; with no whitespace in range the cut is hard.
    """
    if len(text) <= EXCERPT:
        return text
    head = text[: EXCERPT + 1]
    cut = max(head.rfind(" "), head.rfind("\n"), head.rfind("\t"))
    # Search EXCERPT + 1 so a space right after the 200th character keeps a whole word.
    return (head[:cut] if cut > 0 else text[:EXCERPT]).rstrip() + "\u2026"


def _summary(run: Run) -> ReviewSummaryOut:
    """Return the queue row of a held run."""
    draft = run.draft or {}
    return ReviewSummaryOut(
        run_id=run.id,
        question=run.question,
        created_at=run.created_at,
        grade=_grade(run),
        citation_count=len(draft.get("citations", [])),
        excerpt=_excerpt(draft.get("answer", "")),
    )


def _item(run: Run) -> ReviewItemOut:
    """Return the queue view of a held run from its stored draft and grade."""
    draft = run.draft or {}
    return ReviewItemOut(
        run_id=run.id,
        question=run.question,
        created_at=run.created_at,
        answer=draft.get("answer", ""),
        citations=[
            ReviewCitationOut(
                index=i,
                chunk_id=c["chunk_id"],
                quote=c["quote"],
                valid=c.get("valid", False),
                directive=c.get("directive"),
                edition=c.get("edition"),
                section=c.get("section"),
                heading=c.get("heading"),
                chunk_text=c.get("chunk_text"),
                source_url=link(c.get("directive")),
            )
            for i, c in enumerate(draft.get("citations", []))
        ],
        grade=_grade(run),
    )


@router.get(
    "/reviews",
    responses={
        422: {
            "description": "A malformed cursor or an out-of-range limit",
            "content": {"application/json": {"schema": INVALID_422}},
        },
        **UNAVAILABLE,
    },
)
def list_reviews(
    _: Reviewer,
    runs: Runs,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: str | None = None,
) -> ReviewPageOut:
    """Return one page of runs held for review, oldest first, with the total."""
    after = None if cursor is None else _decode(cursor)
    with store_errors():
        # One extra row tells whether another page follows.
        held = runs.pending_page(after, limit + 1)
        page = held[:limit]
        return ReviewPageOut(
            items=[_summary(run) for run in page],
            total=runs.pending_count(),
            next_cursor=_encode(page[-1]) if len(held) > limit else None,
        )


@router.get(
    "/reviews/{run_id}",
    responses={
        404: {"model": ErrorOut, "description": "Unknown run"},
        409: {"model": ErrorOut, "description": "Not waiting for a review"},
        **UNAVAILABLE,
    },
)
def review_detail(run_id: int, _: Reviewer, runs: Runs) -> ReviewItemOut:
    """Return a held run with its citations and chunk text."""
    with store_errors():
        run = runs.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Unknown run")
        if run.status != "pending_review":
            raise HTTPException(status_code=409, detail=CANNOT_REVIEW)
        return _item(run)


@router.post(
    "/reviews/{run_id}",
    responses={
        404: {"model": ErrorOut, "description": "Unknown run"},
        409: {"model": ErrorOut, "description": "Not waiting for a review"},
        422: {
            "description": "No valid citation or keep, or an invalid body",
            "content": {"application/json": {"schema": INVALID_422}},
        },
        **UNAVAILABLE,
    },
)
def review(
    run_id: int,
    body: DecisionIn,
    reviewer: Reviewer,
    # After the user: a logged-out caller learns nothing about the configuration.
    pipeline: Annotated[Pipeline, Depends(get_pipeline)],
    runs: Runs,
) -> ReviewResultOut:
    """Resume the held run with the reviewer's decision."""
    with store_errors():
        if runs.get(run_id) is None:
            raise HTTPException(status_code=404, detail="Unknown run")
        try:
            status = pipeline.review(
                run_id,
                reviewer.id,
                body.decision,
                body.edited_answer,
                body.note,
                body.keep,
            )
        except (NotResumable, AlreadyResolved):
            raise HTTPException(status_code=409, detail=CANNOT_REVIEW) from None
        except NoValidCitation:
            raise HTTPException(status_code=422, detail=NEEDS_CITATION) from None
        except InvalidKeep:
            raise HTTPException(status_code=422, detail=NEEDS_KEEP) from None
        return ReviewResultOut(run_id=run_id, status=status)
