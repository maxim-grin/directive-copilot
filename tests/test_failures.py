"""Telling an outage from an answer the app got wrong."""

import httpx2
import openai
import psycopg
import pytest
from openai.types.chat import ChatCompletion
from psycopg_pool import PoolTimeout
from sqlalchemy.exc import OperationalError, TimeoutError

from copilot.failures import http_status, is_infrastructure
from copilot.judges.base import JudgeError
from copilot.llm import EmbeddingError

REQUEST = httpx2.Request("POST", "http://gateway/v1/chat/completions")


def status_error(code: int) -> openai.APIStatusError:
    response = httpx2.Response(code, request=REQUEST)
    return openai.APIStatusError("refused", response=response, body=None)


def judge_error(cause: Exception | None, status: int | None = None) -> JudgeError:
    error = JudgeError("judge call failed", (), status)
    error.__cause__ = cause
    return error


COMPLETION = ChatCompletion(
    id="1", choices=[], created=0, model="chat", object="chat.completion"
)

OUTAGES = [
    openai.APIConnectionError(request=REQUEST),
    openai.APITimeoutError(REQUEST),
    *(status_error(code) for code in (400, 401, 402, 403, 404, 429, 500, 503)),
    EmbeddingError("embedding request failed: timed out"),
    EmbeddingError("embedding request failed: HTTP 500", 500),
    OperationalError("SELECT 1", {}, Exception("server closed the connection")),
    TimeoutError("pool exhausted"),
    psycopg.OperationalError("server closed the connection"),
    PoolTimeout("no connection after 30 s"),
    judge_error(status_error(429), 429),
    judge_error(openai.APIConnectionError(request=REQUEST)),
    # grade() wraps the second judge call's error in another one.
    judge_error(judge_error(openai.APIConnectionError(request=REQUEST))),
]
WRONG_ANSWERS = [
    openai.LengthFinishReasonError(completion=COMPLETION),
    openai.ContentFilterFinishReasonError(),
    judge_error(None),
    LookupError("no passages retrieved"),
    RuntimeError("a bug"),
]


@pytest.mark.parametrize("error", OUTAGES, ids=repr)
def test_an_outage_is_infrastructure(error: Exception) -> None:
    assert is_infrastructure(error)


@pytest.mark.parametrize("error", WRONG_ANSWERS, ids=repr)
def test_a_reply_the_app_could_not_use_is_not(error: Exception) -> None:
    assert not is_infrastructure(error)


def test_an_exception_that_causes_itself_does_not_hang() -> None:
    error = judge_error(None)
    error.__cause__ = judge_error(error)
    assert not is_infrastructure(error)


def test_the_status_is_an_int_or_nothing() -> None:
    assert http_status(status_error(402)) == 402
    assert http_status(EmbeddingError("HTTP 401", 401)) == 401
    assert http_status(EmbeddingError("timed out")) is None
    odd = RuntimeError()
    odd.status_code = "secret"  # type: ignore[attr-defined]
    assert http_status(odd) is None
