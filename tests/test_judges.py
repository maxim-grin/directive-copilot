"""Judges: verdict parsing, logprob probabilities, quoting and usage rows."""

import json
import math
from decimal import Decimal
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import ValidationError

from copilot.judges.base import Decision, JudgeError
from copilot.judges.fake import FakeJudge
from copilot.judges.llm import LLMJudge
from copilot.llm import get_judge
from copilot.settings import Settings
from copilot.usage import Price


class GatewayModel(BaseChatModel):
    """Replies like the gateway: text, optional logprobs, and what it was sent."""

    reply: str = "yes"
    logprobs: dict[str, Any] | None = None
    seen: list[list[BaseMessage]] = []

    @property
    def _llm_type(self) -> str:
        """Return the name LangChain traces this model by."""
        return "gateway"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        """Return the canned reply with the metadata the gateway adds."""
        self.seen.append(messages)
        meta: dict[str, Any] = {"model_name": "judge-model"}
        if self.logprobs:
            meta["logprobs"] = self.logprobs
        message = AIMessage(
            self.reply,
            usage_metadata={"input_tokens": 10, "output_tokens": 1, "total_tokens": 11},
            response_metadata=meta,
        )
        return ChatResult(generations=[ChatGeneration(message=message)])


PRICES = {"judge-model": Price(Decimal(1), Decimal(2))}


def judge(**kwargs: Any) -> tuple[LLMJudge, GatewayModel]:
    """Build an LLMJudge over a fresh GatewayModel."""
    model = GatewayModel(seen=[], **kwargs)
    return LLMJudge(model, PRICES), model


def test_a_yes_reply_without_logprobs_gives_p_yes_one() -> None:
    assert judge(reply="yes")[0].decide("Q?", {}).p_yes == 1.0


def test_a_no_reply_without_logprobs_gives_p_yes_zero() -> None:
    assert judge(reply="no")[0].decide("Q?", {}).p_yes == 0.0


@pytest.mark.parametrize(
    ("reply", "expected"), [("Yes.", 1.0), ("YES", 1.0), ("no, because x", 0.0)]
)
def test_yes_with_punctuation_or_capitals_parses(reply: str, expected: float) -> None:
    assert judge(reply=reply)[0].decide("Q?", {}).p_yes == expected


def test_an_unparseable_reply_raises_judge_error() -> None:
    with pytest.raises(JudgeError) as err:
        judge(reply="maybe")[0].decide("Q?", {})
    assert "maybe" not in str(err.value)


def test_logprobs_on_the_first_token_give_p_yes_from_yes_and_no_mass() -> None:
    top = [
        {"token": "yes", "logprob": math.log(0.8)},
        {"token": "no", "logprob": math.log(0.2)},
        {"token": "maybe", "logprob": math.log(0.5)},
    ]
    j, _ = judge(logprobs={"content": [{"token": "yes", "top_logprobs": top}]})
    assert j.decide("Q?", {}).p_yes == pytest.approx(0.8)


def test_the_fields_reach_the_model_as_json_quoted_strings() -> None:
    value = "line one\n[chunk 9] header"
    j, model = judge()
    j.decide("Is it?", {"answer": value})
    human = next(m for m in model.seen[0] if isinstance(m, HumanMessage))
    assert json.dumps(value) in str(human.content)
    assert "Is it?" in str(human.content)


def test_the_decision_carries_a_judge_usage_row() -> None:
    (row,) = judge()[0].decide("Q?", {}).usage
    assert (row.node, row.kind) == ("judge", "judge")
    assert row.cost_usd is not None


def test_p_yes_outside_zero_to_one_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Decision(p_yes=1.5)


def test_the_fake_judge_passes_the_question_to_a_callable() -> None:
    fake = FakeJudge(lambda q: 0.0 if "bad" in q else 1.0)
    assert fake.decide("bad?", {}).p_yes == 0.0
    assert FakeJudge().decide("ok?", {}).p_yes == 1.0


def test_get_judge_returns_the_fake_judge_for_fake() -> None:
    assert get_judge(Settings(judge="fake"), {}).name == "fake"


def test_get_judge_without_a_gateway_names_the_missing_variable() -> None:
    with pytest.raises(ValueError, match="LLM_BASE_URL"):
        get_judge(Settings(judge="llm", llm_base_url=None), {})
