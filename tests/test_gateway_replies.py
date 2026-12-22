"""What a misbehaving gateway looks like through the real chat client."""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from fake_runs import FakeRunStore
from fake_users import FakeUserStore
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import SecretStr
from test_graph import PASSAGE, PRICES, QUESTION, reply, stored

from copilot.graph import AskFailed, Pipeline
from copilot.judges.base import Judge
from copilot.judges.fake import FakeJudge
from copilot.judges.llm import LLMJudge
from copilot.llm import FakeChatModel
from copilot.runs import Run


def completion(content: str, finish: str = "stop") -> dict[str, Any]:
    message = {"role": "assistant", "content": content}
    return {
        "id": "1",
        "object": "chat.completion",
        "created": 0,
        "model": "chat",
        "choices": [{"index": 0, "finish_reason": finish, "message": message}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


class Gateway(ThreadingHTTPServer):
    """Answers every request with HTTP 200 and ``body``."""

    body: bytes = b""


class Handler(BaseHTTPRequestHandler):
    server: Gateway

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.server.body)))
        self.end_headers()
        self.wfile.write(self.server.body)

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def gateway() -> Iterator[Gateway]:
    server = Gateway(("127.0.0.1", 0), Handler)
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    ).start()
    yield server
    server.shutdown()
    server.server_close()


def ask(gateway: Gateway, body: Any, judging: bool) -> Run:
    """Ask with the gateway behind the judge or the chat model, whichever is tested."""
    gateway.body = body if isinstance(body, bytes) else json.dumps(body).encode()
    model = ChatOpenAI(
        model="chat",
        base_url=f"http://127.0.0.1:{gateway.server_port}/v1",
        api_key=SecretStr("key"),
        max_retries=0,
    )
    users = FakeUserStore()
    users.create("ann", "customer", "hash")
    judge: Judge = LLMJudge(model, PRICES) if judging else FakeJudge()
    runs = FakeRunStore(users)
    asking = Pipeline(
        runs,
        lambda question: [PASSAGE],
        FakeChatModel(replies=[reply()]) if judging else model,
        PRICES,
        "test",
        60,
        judge,
        0.5,
        InMemorySaver(),
    )
    return stored(runs, asking.ask(1, QUESTION))


def failure(gateway: Gateway, body: Any, judging: bool) -> AskFailed:
    """Return how the ask fails."""
    with pytest.raises(AskFailed) as caught:
        ask(gateway, body, judging)
    return caught.value


NOT_A_REPLY = {
    "null choices": completion("") | {"choices": None},
    "no choices": {"id": "1"},
    "empty choices": completion("") | {"choices": []},
    "a web page": b"<html>Bad gateway</html>",
    "broken JSON": b'{"choices": [',
}


@pytest.mark.parametrize("judging", [False, True], ids=["answer", "judge"])
@pytest.mark.parametrize("code", [402, "402"])
def test_an_error_sent_as_http_200_is_infrastructure_with_its_code(
    gateway: Gateway, code: int | str, judging: bool
) -> None:
    body = {"error": {"code": code, "message": "no credits for secret-key-123"}}
    error = failure(gateway, body, judging)
    assert (error.infrastructure, error.status) == (True, 402)
    assert "secret" not in f"{error} {vars(error)}"


@pytest.mark.parametrize("judging", [False, True], ids=["answer", "judge"])
@pytest.mark.parametrize(
    "code", [None, "insufficient_quota", True, 7, {"a": 1}], ids=repr
)
def test_an_odd_error_code_is_not_passed_on(
    gateway: Gateway, code: Any, judging: bool
) -> None:
    error = failure(gateway, {"error": {"code": code}}, judging)
    assert (error.infrastructure, error.status) == (True, None)


@pytest.mark.parametrize("judging", [False, True], ids=["answer", "judge"])
@pytest.mark.parametrize("body", NOT_A_REPLY.values(), ids=NOT_A_REPLY.keys())
def test_http_200_without_a_reply_is_infrastructure(
    gateway: Gateway, body: Any, judging: bool
) -> None:
    error = failure(gateway, body, judging)
    assert (error.infrastructure, error.status) == (True, None)


@pytest.mark.parametrize("finish", ["length", "content_filter"])
def test_a_reply_cut_off_or_filtered_is_not_infrastructure(
    gateway: Gateway, finish: str
) -> None:
    assert not failure(gateway, completion("{", finish), False).infrastructure


@pytest.mark.parametrize(
    ("text", "finish"), [("perhaps", "stop"), ("", "length"), ("", "content_filter")]
)
def test_a_judge_reply_without_a_verdict_holds_the_answer(
    gateway: Gateway, text: str, finish: str
) -> None:
    assert ask(gateway, completion(text, finish), True).status == "pending_review"


def test_a_judge_call_the_provider_gave_up_on_fails_the_run(gateway: Gateway) -> None:
    failure(gateway, completion("", "error"), True)
