"""Tells an outage from a failure of the app itself."""

from contextlib import suppress
from typing import Any

import openai
import psycopg
from sqlalchemy.exc import SQLAlchemyError

from copilot.judges.base import JudgeError
from copilot.llm import EmbeddingError


class ModelCallError(Exception):
    """The chat model's call raised; the cause is the client's error."""


def http_status(exc: BaseException) -> int | None:
    """Return the HTTP status of a failed call, or ``None`` if it has none.

    A gateway may send an error as HTTP 200; then it is the error's own code.
    """
    error = _origin(exc)
    for status in (
        getattr(exc, "status_code", None),
        getattr(error, "status_code", None),
        _code_in_reply(error),
    ):
        # Only an int: anything else may quote a secret.
        if type(status) is int and 100 <= status <= 599:
            return status
    return None


def is_infrastructure(exc: BaseException) -> bool:
    """Return whether a gateway or database error stopped the work.

    False when the model replied but the reply was unusable: cut off, filtered,
    or a judge's neither yes nor no.
    """
    error = _origin(exc)
    if isinstance(
        error, (openai.APIError, EmbeddingError, SQLAlchemyError, psycopg.Error)
    ):
        return True
    if isinstance(error, JudgeError):
        # No cause left to ask: a status means the call failed.
        return error.status_code is not None
    # A 200 that is not a completion (an error body, a proxy's web page) makes the
    # client raise whatever its parser trips over, so no list of types would do.
    return error is not exc and not isinstance(
        error,
        (openai.LengthFinishReasonError, openai.ContentFilterFinishReasonError),
    )


def _origin(exc: BaseException) -> BaseException:
    """Return the client's error behind a ``ModelCallError`` or ``JudgeError``."""
    seen: set[int] = set()
    # grade() wraps the second judge call's error in another JudgeError.
    while isinstance(exc, (ModelCallError, JudgeError)) and id(exc) not in seen:
        seen.add(id(exc))
        if exc.__cause__ is None:
            break
        exc = exc.__cause__
    return exc


def _code_in_reply(error: BaseException) -> Any:
    """Return ``error.code`` of the reply the client choked on, if there is one."""
    # Depending on the call, langchain keeps the response or raises its error dict.
    detail: Any = error.args[0] if error.args else None
    with suppress(AttributeError, KeyError, TypeError, ValueError):
        detail = error.response.json()["error"]  # type: ignore[attr-defined]
    code = detail.get("code") if isinstance(detail, dict) else None
    if isinstance(code, str) and code.isascii() and code.isdigit():
        return int(code[:4])
    return code
