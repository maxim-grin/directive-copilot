"""What each model call cost, priced when it happens."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from copilot.runs import UsageRow

PRICES_PATH = Path(__file__).resolve().parent.parent / "config" / "prices.yaml"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Price:
    """USD per million tokens, of the real ``model`` behind the alias if known."""

    input_per_million: Decimal
    output_per_million: Decimal
    model: str | None = None


def load_prices(path: Path = PRICES_PATH) -> dict[str, Price]:
    """Return the price of each model named in the YAML file at ``path``.

    Raises ``OSError`` if it cannot be read, ``KeyError`` if a price is missing.
    """
    entries = yaml.safe_load(path.read_text(encoding="utf-8"))
    # Through str: Decimal(0.1) would keep the float's binary error.
    return {
        alias: Price(
            Decimal(str(entry["input"])),
            Decimal(str(entry["output"])),
            entry.get("model"),
        )
        for alias, entry in entries.items()
    }


class UsageTracker(BaseCallbackHandler):
    """Collects one ``UsageRow`` in ``rows`` for each chat call the model answered."""

    def __init__(
        self, prices: Mapping[str, Price], node: str = "answer", kind: str = "chat"
    ) -> None:
        """Price calls from ``prices`` and label their rows ``node`` and ``kind``."""
        self.prices = prices
        self.node = node
        self.kind = kind
        self.rows: list[UsageRow] = []

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        """Add the call's row; its cost is ``None``, with a warning, if unknown."""
        for generations in response.generations:
            generation = generations[0]
            if not isinstance(generation, ChatGeneration):
                continue
            message = generation.message
            assert isinstance(message, AIMessage)
            model = str(message.response_metadata.get("model_name", "unknown"))
            usage = message.usage_metadata
            self._add(
                model,
                (usage["input_tokens"], usage["output_tokens"]) if usage else None,
            )

    def on_llm_error(self, error: BaseException, **kwargs: Any) -> None:
        """Add a row if the failed call got a reply; otherwise add nothing."""
        # The client raises on a reply cut off by length or the content filter,
        # which is billed all the same, so on_llm_end alone would lose it. Only
        # those errors have a ``completion``, though the filter's may be None.
        if not hasattr(error, "completion"):
            return
        completion = error.completion
        usage = getattr(completion, "usage", None)
        self._add(
            getattr(completion, "model", "unknown"),
            (usage.prompt_tokens, usage.completion_tokens) if usage else None,
        )

    def _add(self, model: str, tokens: tuple[int, int] | None) -> None:
        """Append a row for ``(input, output)`` tokens; ``None`` if not reported."""
        input_tokens, output_tokens = tokens or (0, 0)
        price = self.prices.get(model)
        cost = None
        if tokens is None:
            logger.warning("no token counts from model %r: cost unknown", model)
        elif price is None:
            logger.warning("no price for model %r: cost unknown", model)
        else:
            cost = (
                (
                    input_tokens * price.input_per_million
                    + output_tokens * price.output_per_million
                )
                / 1_000_000
            ).quantize(Decimal("0.000001"))
        self.rows.append(
            UsageRow(
                self.node,
                self.kind,
                "litellm",
                model,
                input_tokens,
                output_tokens,
                cost,
            )
        )
