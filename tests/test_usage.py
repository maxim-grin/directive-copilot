"""Prices, and the callback that turns chat calls into usage rows."""

import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from openai import (
    APIStatusError,
    ContentFilterFinishReasonError,
    LengthFinishReasonError,
)
from pydantic import SecretStr

from copilot.llm import FakeChatModel, get_chat_model
from copilot.runs import UsageRow
from copilot.settings import Settings
from copilot.usage import Price, UsageTracker, load_prices


def reply(model: str, input_tokens: int, output_tokens: int) -> LLMResult:
    message = AIMessage(
        "",
        usage_metadata={
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        },
        response_metadata={"model_name": model},
    )
    return LLMResult(generations=[[ChatGeneration(message=message)]])


def tracked(prices: dict[str, Price], result: LLMResult) -> UsageRow:
    tracker = UsageTracker(prices)
    tracker.on_llm_end(result)
    [row] = tracker.rows
    return row


def test_the_tracker_records_tokens_model_and_cost() -> None:
    prices = {"m": Price(Decimal(2), Decimal(8))}
    row = tracked(prices, reply("m", 1_000_000, 500_000))
    assert row == UsageRow(
        "answer", "chat", "litellm", "m", 1_000_000, 500_000, Decimal("6")
    )


def test_an_unknown_model_gets_null_cost_and_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    row = tracked({}, reply("mystery", 10, 5))
    assert row.cost_usd is None
    assert (row.input_tokens, row.output_tokens) == (10, 5)
    assert "mystery" in caplog.text


def test_a_reply_without_token_counts_gets_null_cost_and_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    message = AIMessage("", response_metadata={"model_name": "mystery"})
    result = LLMResult(generations=[[ChatGeneration(message=message)]])
    row = tracked({"mystery": Price(Decimal(2), Decimal(8))}, result)
    assert row.cost_usd is None
    assert "mystery" in caplog.text


def test_a_free_model_costs_zero() -> None:
    row = tracked({"free": Price(Decimal(0), Decimal(0))}, reply("free", 100, 50))
    assert row.cost_usd == Decimal(0)


def test_the_tracker_hears_every_call_of_a_model() -> None:
    tracker = UsageTracker(load_prices(), node="n", kind="k")
    model = FakeChatModel(replies=["a", "b"])
    for _ in range(2):
        model.invoke("q", config={"callbacks": [tracker]})
    assert (
        tracker.rows == [UsageRow("n", "k", "litellm", "fake", 10, 5, Decimal(0))] * 2
    )


def test_the_shipped_price_file_loads_and_prices_the_chat_model_from_the_probe() -> (
    None
):
    prices = load_prices()
    assert prices["chat"] == Price(
        Decimal("0.10"), Decimal("0.50"), "openrouter/openai/gpt-6-luna"
    )
    assert prices["judge"].model == "openrouter/anthropic/claude-haiku-5.5"
    assert prices["chat-dev"] == prices["fake"] == Price(Decimal(0), Decimal(0))
    # The probed call: OpenRouter billed 0.0000329, stored to six decimals.
    assert tracked(prices, reply("chat", 104, 45)).cost_usd == Decimal("0.000033")


@dataclass
class Gateway:
    """What the stub gateway replies with."""

    url: str = ""
    status: int = 200
    content: str = "{}"
    finish_reason: str = "stop"
    usage: bool = True


@pytest.fixture
def gateway() -> Iterator[Gateway]:
    stub = Gateway()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            reply: dict[str, Any] = {
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "chat",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": stub.finish_reason,
                        "message": {"role": "assistant", "content": stub.content},
                    }
                ],
            }
            if stub.usage:
                reply["usage"] = {
                    "prompt_tokens": 104,
                    "completion_tokens": 45,
                    "total_tokens": 149,
                }
            body = json.dumps(reply).encode()
            self.send_response(stub.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    ).start()
    stub.url = f"http://127.0.0.1:{server.server_port}"
    yield stub
    server.shutdown()
    server.server_close()


def ask(gateway: Gateway, tracker: UsageTracker) -> dict[str, Any]:
    model = get_chat_model(
        Settings(
            llm_provider="openai_compatible",
            llm_base_url=gateway.url,
            llm_api_key=SecretStr("k"),
            chat_model="chat",
        )
    )
    schema = {
        "name": "Draft",
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {"answer": {"type": "string"}},
            "required": ["answer"],
            "additionalProperties": False,
        },
    }
    structured = model.with_structured_output(
        schema, method="json_schema", include_raw=True, strict=True
    )
    result = structured.invoke("q", config={"callbacks": [tracker]})
    assert isinstance(result, dict)
    return result


BILLED = UsageRow("answer", "chat", "litellm", "chat", 104, 45, Decimal("0.000033"))


def test_a_structured_reply_that_fails_to_parse_still_gives_one_row(
    gateway: Gateway,
) -> None:
    gateway.content = "nope"
    tracker = UsageTracker(load_prices())
    assert ask(gateway, tracker)["parsing_error"] is not None
    assert tracker.rows == [BILLED]


@pytest.mark.parametrize(
    ("finish_reason", "error"),
    [
        ("length", LengthFinishReasonError),
        ("content_filter", ContentFilterFinishReasonError),
    ],
)
def test_a_billed_reply_the_client_raises_on_still_gives_one_row(
    gateway: Gateway, finish_reason: str, error: type[Exception]
) -> None:
    gateway.finish_reason = finish_reason
    tracker = UsageTracker(load_prices())
    with pytest.raises(error):
        ask(gateway, tracker)
    assert tracker.rows == [BILLED]


def test_a_cut_off_reply_without_token_counts_gets_null_cost_and_a_warning(
    gateway: Gateway, caplog: pytest.LogCaptureFixture
) -> None:
    gateway.finish_reason, gateway.usage = "length", False
    tracker = UsageTracker(load_prices())
    with pytest.raises(LengthFinishReasonError):
        ask(gateway, tracker)
    assert tracker.rows == [UsageRow("answer", "chat", "litellm", "chat", 0, 0, None)]
    assert "cost unknown" in caplog.text


def test_a_filtered_reply_the_error_does_not_carry_gets_null_cost_and_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    tracker = UsageTracker(load_prices())
    tracker.on_llm_error(ContentFilterFinishReasonError())
    assert tracker.rows == [
        UsageRow("answer", "chat", "litellm", "unknown", 0, 0, None)
    ]
    assert "cost unknown" in caplog.text


@pytest.mark.parametrize("status", [429, 500])
def test_a_refused_request_adds_no_row(gateway: Gateway, status: int) -> None:
    gateway.status = status
    tracker = UsageTracker(load_prices())
    with pytest.raises(APIStatusError):
        ask(gateway, tracker)
    assert tracker.rows == []


def test_a_timed_out_request_adds_no_row() -> None:
    tracker = UsageTracker(load_prices())
    tracker.on_llm_error(TimeoutError())
    assert tracker.rows == []
