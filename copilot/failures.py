"""Tells an outage from a failure of the app itself."""

import openai
from sqlalchemy.exc import SQLAlchemyError

from copilot.judges.base import JudgeError
from copilot.llm import EmbeddingError


def http_status(exc: BaseException) -> int | None:
    """Return the HTTP status of a failed call, or ``None`` if it has none."""
    # Only an int: anything else may quote a secret.
    status = getattr(exc, "status_code", None)
    return status if isinstance(status, int) else None


def is_infrastructure(exc: BaseException) -> bool:
    """Return whether a gateway or database error stopped the work.

    False when the model replied but the reply was unusable: cut off, filtered,
    or a judge's neither yes nor no.
    """
    seen: set[int] = set()
    error: BaseException | None = exc
    # A JudgeError says why only through its cause, and grade() wraps it again.
    while isinstance(error, JudgeError) and id(error) not in seen:
        if error.status_code is not None:
            return True
        seen.add(id(error))
        error = error.__cause__
    return isinstance(error, (openai.APIError, EmbeddingError, SQLAlchemyError))
