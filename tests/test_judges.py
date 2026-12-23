"""Judges: verdict parsing, logprob probabilities, quoting and usage rows."""

import json
import math
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest
import yaml
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_openai import ChatOpenAI
from pydantic import SecretStr, ValidationError

from copilot.judges.base import Decision, JudgeError, UnreadableReply
from copilot.judges.fake import FakeJudge
from copilot.judges.llm import LLMJudge
from copilot.llm import JUDGE_MAX_OUTPUT_TOKENS, get_judge
from copilot.settings import Settings
from copilot.usage import Price


class GatewayModel(BaseChatModel):
    """Replies like the gateway: text, optional logprobs, and what it was sent."""

    reply: str = "yes"
    finish: str | None = None
    error: Exception | None = None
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
        if self.error:
            raise self.error
        meta: dict[str, Any] = {"model_name": "judge-model"}
        if self.finish:
            meta["finish_reason"] = self.finish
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


@pytest.mark.parametrize(
    ("reply", "finish", "reason"),
    [
        ("maybe", "stop", "stop"),
        ("", "length", "length"),
        ("", "content_filter", "content_filter"),
        ("maybe", "maybe, said the question", "other"),
        ("maybe", None, "other"),
    ],
)
def test_an_unreadable_reply_says_its_length_and_finish_reason_only(
    reply: str, finish: str | None, reason: str
) -> None:
    with pytest.raises(UnreadableReply) as err:
        judge(reply=reply, finish=finish)[0].decide("Q?", {})
    assert str(err.value) == (
        f"neither yes nor no: {len(reply)} characters, finish reason {reason}"
    )


@pytest.mark.parametrize(
    "broken", [{"error": RuntimeError("secret")}, {"reply": "", "finish": "error"}]
)
def test_a_failed_call_is_not_an_unreadable_reply(broken: dict[str, Any]) -> None:
    with pytest.raises(JudgeError) as err:
        judge(**broken)[0].decide("Q?", {})
    assert not isinstance(err.value, UnreadableReply)
    assert "secret" not in str(err.value)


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


def test_a_judge_error_carries_the_paid_calls_usage_rows() -> None:
    with pytest.raises(JudgeError) as err:
        judge(reply="maybe")[0].decide("Q?", {})
    assert len(err.value.usage) == 1


REPLIES = yaml.safe_load(
    (Path(__file__).parent / "fixtures/judge_replies.yaml").read_text(encoding="utf-8")
)


@pytest.mark.parametrize("saved", REPLIES, ids=lambda r: r["item"])
def test_the_replies_the_replay_could_not_read(saved: dict[str, Any]) -> None:
    asked, _ = judge(reply=saved["text"], finish=saved["finish_reason"])
    if saved["verdict"] is None:
        with pytest.raises(UnreadableReply):
            asked.decide("Q?", {})
    else:
        assert asked.decide("Q?", {}).p_yes == (saved["verdict"] == "yes")


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("__No__", 0.0),
        ("`yes`", 1.0),
        ("It fits.\n\n**Yes.**\n", 1.0),
        ("**No.** It says two years.\n\nYes", 0.0),
    ],
)
def test_markdown_and_a_verdict_on_the_last_line(reply: str, expected: float) -> None:
    assert judge(reply=reply)[0].decide("Q?", {}).p_yes == expected


@pytest.mark.parametrize(
    "reply",
    [
        "**Not supported.**",
        "**",
        "The answer is yes",
        "It fits.\n\nSo yes",
        "It fits.\n\nYes, mostly",
        "It fits.\n\nYes or no",
        "Yes\u200b-ish\n\nUnclear",
        "It says:\n\nyes\n\nbut not for this case",
    ],
)
def test_anything_else_stays_unreadable(reply: str) -> None:
    with pytest.raises(UnreadableReply):
        judge(reply=reply)[0].decide("Q?", {})


def test_a_last_line_of_only_no_is_a_verdict_unless_the_reply_was_cut_off() -> None:
    reply = "It covers flares.\n\nno"
    assert judge(reply=reply, finish="stop")[0].decide("Q?", {}).p_yes == 0.0
    with pytest.raises(UnreadableReply):
        judge(reply=reply, finish="length")[0].decide("Q?", {})


def test_a_call_that_raises_gives_a_message_of_the_exception_type_only() -> None:
    boom = RuntimeError("key sk-fake-secret-123 rejected")
    with pytest.raises(JudgeError) as err:
        judge(error=boom)[0].decide("Q?", {})
    assert str(err.value) == "judge call failed: RuntimeError"
    assert "sk-fake-secret-123" not in str(err.value)


def test_a_reply_that_ended_in_error_is_a_judge_error_with_its_usage_row() -> None:
    with pytest.raises(JudgeError) as err:
        judge(reply="maybe", finish="error")[0].decide("Q?", {})
    assert type(err.value) is JudgeError
    assert str(err.value) == "judge call failed: finish reason error"
    assert len(err.value.usage) == 1


def test_a_last_line_that_was_cut_off_is_not_a_verdict() -> None:
    with pytest.raises(UnreadableReply):
        judge(reply="It covers flares.\n\nNo", finish="length")[0].decide("Q?", {})


@pytest.mark.parametrize("reply", ["**Yes**", "It fits.\n\nYes"])
def test_logprobs_count_only_when_the_verdict_comes_first(reply: str) -> None:
    # They belong to the first token, which is not the verdict here.
    lp = top_logprobs({"token": "no", "logprob": -0.1})
    assert judge(reply=reply, logprobs=lp)[0].decide("Q?", {}).p_yes == 1.0


def top_logprobs(*entries: Any) -> dict[str, Any]:
    """Wrap ``entries`` the way the gateway nests a first token's top logprobs."""
    return {"content": [{"top_logprobs": list(entries)}]}


def test_a_space_and_capital_token_counts_as_yes() -> None:
    lp = top_logprobs({"token": " Yes", "logprob": math.log(0.6)})
    assert judge(reply="no", logprobs=lp)[0].decide("Q?", {}).p_yes == 1.0


def test_logprobs_with_no_yes_or_no_mass_fall_back_to_the_verdict() -> None:
    lp = top_logprobs({"token": "maybe", "logprob": -0.1})
    assert judge(reply="yes", logprobs=lp)[0].decide("Q?", {}).p_yes == 1.0


@pytest.mark.parametrize(
    "entry",
    [{"token": "yes"}, {"logprob": -0.1}, {"token": "yes", "logprob": math.nan}],
)
def test_malformed_or_nan_logprob_entries_fall_back_to_the_verdict(
    entry: dict[str, Any],
) -> None:
    lp = top_logprobs(entry, {"token": "no", "logprob": -0.1})
    assert judge(reply="yes", logprobs=lp)[0].decide("Q?", {}).p_yes == 1.0


def test_get_judge_builds_a_low_effort_capped_client_for_the_judge_model() -> None:
    settings = Settings(
        judge="llm",
        judge_model="my-judge",
        llm_base_url="http://gw",
        llm_api_key=SecretStr("k"),
    )
    built = get_judge(settings, {})
    assert isinstance(built, LLMJudge)
    client = cast(ChatOpenAI, built._model.bound)
    assert client.model_name == "my-judge"
    assert client.reasoning_effort == "low"
    assert client.max_tokens == JUDGE_MAX_OUTPUT_TOKENS
    assert client.max_retries == 0
