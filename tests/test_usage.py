"""Prices, and the callback that turns chat calls into usage rows."""

from decimal import Decimal

import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from copilot.llm import FakeChatModel
from copilot.runs import UsageRow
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
    message = AIMessage("", response_metadata={"model_name": "m"})
    result = LLMResult(generations=[[ChatGeneration(message=message)]])
    row = tracked({"m": Price(Decimal(2), Decimal(8))}, result)
    assert row.cost_usd is None
    assert "m" in caplog.text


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
    assert prices["chat"] == Price(Decimal("0.10"), Decimal("0.50"))
    assert prices["chat-dev"] == prices["fake"] == Price(Decimal(0), Decimal(0))
    # The probed call: OpenRouter billed 0.0000329, stored to six decimals.
    assert tracked(prices, reply("chat", 104, 45)).cost_usd == Decimal("0.000033")
