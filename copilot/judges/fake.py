"""An offline judge for tests and the fake deployment."""

from collections.abc import Callable

from copilot.judges.base import Decision


class FakeJudge:
    """Returns a fixed P(yes), or what ``p_yes(question)`` says."""

    name = "fake"

    def __init__(self, p_yes: float | Callable[[str], float] = 1.0) -> None:
        """Answer every question with ``p_yes``, or with the callable's result."""
        self._p_yes = p_yes

    def decide(self, question: str, fields: dict[str, str]) -> Decision:
        """Return the configured P(yes); makes no call and records no usage."""
        p = self._p_yes(question) if callable(self._p_yes) else self._p_yes
        return Decision(p_yes=p)
