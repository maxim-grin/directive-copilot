"""The judge contract."""

from typing import Protocol

from pydantic import BaseModel, Field

from copilot.runs import UsageRow


class JudgeError(Exception):
    """The judge gave no usable verdict; the message never quotes the reply.

    ``usage`` holds the rows of any paid call made before failing.
    """

    def __init__(
        self,
        message: str,
        usage: tuple[UsageRow, ...] = (),
        status_code: int | None = None,
    ) -> None:
        """Keep ``usage`` so the caller can still store the cost.

        ``status_code`` is the HTTP status of a failed call, for logging.
        """
        super().__init__(message)
        self.usage = usage
        self.status_code = status_code


class UnreadableReply(JudgeError):
    """The judge replied, but with neither yes nor no."""


class Decision(BaseModel):
    """A judge's answer to one yes/no question."""

    p_yes: float = Field(ge=0, le=1)
    reason: str | None = None
    usage: tuple[UsageRow, ...] = ()


class Judge(Protocol):
    """Answers a yes/no question about quoted data."""

    name: str

    def decide(self, question: str, fields: dict[str, str]) -> Decision:
        """Return P(yes) for ``question`` over ``fields``; ``JudgeError`` if none."""
        ...
