"""Asking a question and reading run history."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from copilot import language
from copilot.graph import AskFailed, Pipeline
from copilot.parse import source_url
from copilot.questions import NO_NUL, Question
from copilot.routes.deps import Runs, get_pipeline, require_role
from copilot.runs import OUTCOME_STATUSES, RateLimited, Run, Status
from copilot.users import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["runs"])

Customer = Annotated[User, Depends(require_role("customer"))]
Reader = Annotated[User, Depends(require_role("customer", "admin"))]
# A string detail, unlike FastAPI's validation list, so clients can show it as is.
NOT_UNDERSTOOD = (
    "Sorry, I couldn't understand your question. Could you please rephrase it?"
)


class AskIn(BaseModel):
    """A question. Requiring JSON keeps a plain HTML form POST out."""

    model_config = ConfigDict(extra="forbid")

    question: Question


class CitationOut(BaseModel):
    """A quote and where it is from; ``None`` for a chunk that was not retrieved."""

    quote: str
    directive: str | None
    edition: str | None
    section: str | None
    source_url: str | None


class CostOut(BaseModel):
    """A run's model usage; ``usd`` is ``None`` when the cost is unknown."""

    usd: float | None
    input_tokens: int
    output_tokens: int


class AskOut(BaseModel):
    """The answer to a question."""

    run_id: int
    status: Status
    answer: str
    answerable: bool
    citations: list[CitationOut]
    cost: CostOut


class HeldOut(BaseModel):
    """An ask held for review: no answer is released."""

    run_id: int
    status: Literal["pending_review"]


class UsageOut(BaseModel):
    """One model call; ``cost_usd`` is ``None`` when the price is unknown."""

    node: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float | None


class RunSummary(BaseModel):
    """A run as the history lists it."""

    id: int
    question: str
    status: Status
    created_at: datetime
    username: str
    cost_usd: float | None
    # A review outcome the owner has not yet opened or dismissed.
    unseen: bool


class SectionOut(BaseModel):
    """A directive section search found; no chunk text or id."""

    directive: str
    section: str


class RunOut(RunSummary):
    """A run in full; the answer fields are empty unless an answer was released."""

    answer: str | None
    answerable: bool | None
    citations: list[CitationOut]
    cost: CostOut
    usage: list[UsageOut]
    # Admins only: left unset, the key is absent from a customer's reply.
    sections: list[SectionOut] | None = None


class ErrorOut(BaseModel):
    """Why a request was refused."""

    detail: str


class AskFailedOut(ErrorOut):
    """No answer came of the ask; ``run_id`` names the stored run."""

    run_id: int


UNAVAILABLE: dict[int | str, dict[str, Any]] = {
    503: {"model": ErrorOut, "description": "Not configured"}
}


@contextmanager
def store_errors() -> Iterator[None]:
    """Turn an unexpected error into a bare 500, logged by type only."""
    try:
        yield
    except (HTTPException, RateLimited, AskFailed):
        raise
    except Exception as exc:
        # Unhandled, the server logs its traceback, which can quote the database URL.
        logger.error("run request failed: %s", type(exc).__name__)
        raise HTTPException(status_code=500, detail="Internal Server Error") from None


def _usd(run: Run) -> float | None:
    """Return the run's cost for JSON, keeping unknown as ``None``."""
    cost = run.cost_usd
    return None if cost is None else float(cost)


def _cost(run: Run) -> CostOut:
    """Return the run's total cost and tokens."""
    return CostOut(
        usd=_usd(run),
        input_tokens=sum(row.input_tokens for row in run.usage),
        output_tokens=sum(row.output_tokens for row in run.usage),
    )


def _summary(run: Run) -> RunSummary:
    """Return the list view of ``run``."""
    return RunSummary(
        id=run.id,
        question=run.question,
        status=run.status,
        created_at=run.created_at,
        username=run.username,
        cost_usd=_usd(run),
        unseen=run.seen_at is None and run.status in OUTCOME_STATUSES,
    )


def link(directive: object) -> str | None:
    """Return the AER PDF link for a directive, or ``None`` without a valid one."""
    if not isinstance(directive, str):
        return None
    try:
        return source_url(directive)
    except ValueError:
        return None


def _linked(citations: list[dict[str, Any]]) -> list[CitationOut]:
    """Return stored citations with a ``source_url`` added to each."""
    return [
        CitationOut(**{**c, "source_url": link(c.get("directive"))}) for c in citations
    ]


def _detail(run: Run, admin: bool = False) -> RunOut:
    """Return the full view of ``run``; ``sections`` are set only for an admin."""
    # Any other status may hold an answer nobody has cleared for the asker.
    released = run.status in ("answered", "approved", "edited")
    answer = (run.final_answer if released else None) or {}
    out = RunOut(
        **_summary(run).model_dump(),
        answer=answer.get("answer"),
        answerable=answer.get("answerable"),
        citations=_linked(answer.get("citations", [])),
        cost=_cost(run),
        usage=[
            UsageOut(
                node=row.node,
                model=row.model,
                input_tokens=row.input_tokens,
                output_tokens=row.output_tokens,
                cost_usd=None if row.cost_usd is None else float(row.cost_usd),
            )
            for row in run.usage
        ],
    )
    if admin:
        out.sections = [SectionOut(directive=d, section=s) for d, s in run.passages]
    return out


# def, here and below: the model and the database must not block the event loop.
@router.post(
    "/ask",
    response_model=AskOut | HeldOut,
    responses={
        429: {
            "model": ErrorOut,
            "description": "Hourly limit reached",
            "headers": {"Retry-After": {"schema": {"type": "integer"}}},
        },
        502: {"model": AskFailedOut, "description": "Ask failed"},
        **UNAVAILABLE,
    },
)
def ask(
    body: AskIn,
    user: Customer,
    # After the user: a logged-out caller learns nothing about the configuration.
    pipeline: Annotated[Pipeline, Depends(get_pipeline)],
    runs: Runs,
) -> AskOut | HeldOut | JSONResponse:
    """Answer a question from the directives and store the run."""
    # Before the pipeline: a refused question must store no run and spend no
    # hourly cap, and the embedder and model must not run for it.
    if language.is_foreign(body.question):
        raise HTTPException(status_code=422, detail=NOT_UNDERSTOOD)
    try:
        with store_errors():
            run = runs.get(pipeline.ask(user.id, body.question))
            assert run is not None
            if run.status == "pending_review":
                # Held for review: the draft is not released.
                return HeldOut(run_id=run.id, status=run.status)
            assert run.final_answer is not None
            return AskOut(
                run_id=run.id,
                status=run.status,
                cost=_cost(run),
                **{
                    **run.final_answer,
                    "citations": _linked(run.final_answer.get("citations", [])),
                },
            )
    except RateLimited as limit:
        raise HTTPException(
            status_code=429,
            detail="Hourly limit reached",
            headers={"Retry-After": str(limit.retry_after)},
        ) from None
    except AskFailed as failure:
        body_out = AskFailedOut(detail="Ask failed", run_id=failure.run_id)
        return JSONResponse(body_out.model_dump(), status_code=502)


@router.get("/runs", responses=UNAVAILABLE)
def list_runs(
    caller: Reader,
    runs: Runs,
    user: Annotated[str | None, Query(max_length=256, pattern=NO_NUL)] = None,
    unseen: bool = False,
) -> list[RunSummary]:
    """Return runs newest first: a customer's own; for an admin all, or ``user``'s.

    With ``unseen``, only the customer's own unseen review outcomes; an admin has none.
    """
    with store_errors():
        if unseen:
            found = [] if caller.role == "admin" else runs.unseen(caller.id)
        elif caller.role == "admin":
            found = runs.newest(username=user)
        else:
            found = runs.newest(user_id=caller.id)
        return [_summary(run) for run in found]


@router.get(
    "/runs/{run_id}",
    # Unset, not None, drops ``sections`` for a customer and keeps null answers.
    response_model_exclude_unset=True,
    responses={404: {"model": ErrorOut, "description": "Unknown run"}, **UNAVAILABLE},
)
def get_run(run_id: int, caller: Reader, runs: Runs) -> RunOut:
    """Return one run; to a customer another's id looks like a missing one."""
    with store_errors():
        run = runs.get(run_id)
        if run is None or (caller.role != "admin" and run.user_id != caller.id):
            raise HTTPException(status_code=404, detail="Unknown run")
        return _detail(run, admin=caller.role == "admin")


@router.post(
    "/runs/{run_id}/seen",
    status_code=204,
    responses={404: {"model": ErrorOut, "description": "Unknown run"}, **UNAVAILABLE},
)
def mark_seen(run_id: int, caller: Reader, runs: Runs) -> Response:
    """Mark the caller's own run seen; repeating it changes nothing."""
    with store_errors():
        if not runs.mark_seen(run_id, caller.id):
            raise HTTPException(status_code=404, detail="Unknown run")
    return Response(status_code=204)
