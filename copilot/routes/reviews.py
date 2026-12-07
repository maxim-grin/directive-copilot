"""The review queue: list held runs and resolve them."""

from datetime import datetime
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from copilot.graph import AlreadyResolved, NotResumable, NoValidCitation, Pipeline
from copilot.routes.deps import Runs, get_pipeline, require_role
from copilot.routes.runs import NO_NUL, UNAVAILABLE, ErrorOut, link, store_errors
from copilot.runs import Run, Status
from copilot.users import User

router = APIRouter(prefix="/api", tags=["reviews"])

Reviewer = Annotated[User, Depends(require_role("reviewer"))]
MAX_TEXT = 4000
# Fixed: the exception text can quote the reply.
CANNOT_REVIEW = "This run cannot be reviewed"
NEEDS_CITATION = "A valid citation is required to release an answer"
Text = Annotated[str, StringConstraints(max_length=MAX_TEXT, pattern=NO_NUL)]


class ReviewCitationOut(BaseModel):
    """A drafted citation; ``valid`` is whether its quote is in a retrieved chunk."""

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


class DecisionIn(BaseModel):
    """A reviewer's decision. An edit needs text; the others forbid it."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "edit", "reject"]
    edited_answer: Text | None = None
    note: Text | None = None

    @model_validator(mode="after")
    def _text_matches_decision(self) -> Self:
        """Require non-blank text for ``edit`` and none otherwise."""
        if self.decision == "edit":
            if not (self.edited_answer or "").strip():
                raise ValueError("an edit needs the edited answer")
        elif self.edited_answer is not None:
            raise ValueError("only an edit takes an edited answer")
        return self


class ReviewResultOut(BaseModel):
    """What became of the run."""

    run_id: int
    status: Status


def _item(run: Run) -> ReviewItemOut:
    """Return the queue view of a held run from its stored draft and grade."""
    draft, graded = run.draft or {}, run.grade or {}
    return ReviewItemOut(
        run_id=run.id,
        question=run.question,
        created_at=run.created_at,
        answer=draft.get("answer", ""),
        citations=[
            ReviewCitationOut(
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
            for c in draft.get("citations", [])
        ],
        grade=ReviewGradeOut(
            confidence=graded.get("confidence", 0.0),
            supported=graded.get("supported"),
            on_topic=graded.get("on_topic"),
            checks_ok=graded.get("checks_ok", False),
        ),
    )


@router.get("/reviews", responses=UNAVAILABLE)
def list_reviews(_: Reviewer, runs: Runs) -> list[ReviewItemOut]:
    """Return runs held for review, oldest first."""
    with store_errors():
        return [_item(run) for run in runs.pending()]


@router.post(
    "/reviews/{run_id}",
    responses={
        404: {"model": ErrorOut, "description": "Unknown run"},
        409: {"model": ErrorOut, "description": "Not waiting for a review"},
        422: {
            "description": "No valid citation to release, or an invalid body",
            "content": {
                "application/json": {
                    "schema": {
                        "anyOf": [
                            {"$ref": "#/components/schemas/ErrorOut"},
                            {"$ref": "#/components/schemas/HTTPValidationError"},
                        ]
                    }
                }
            },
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
                run_id, reviewer.id, body.decision, body.edited_answer, body.note
            )
        except (NotResumable, AlreadyResolved):
            raise HTTPException(status_code=409, detail=CANNOT_REVIEW) from None
        except NoValidCitation:
            raise HTTPException(status_code=422, detail=NEEDS_CITATION) from None
        return ReviewResultOut(run_id=run_id, status=status)
