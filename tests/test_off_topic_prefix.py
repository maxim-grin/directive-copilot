"""The web app's off-topic opening must match the graph's fixed reply."""

import re
from pathlib import Path

from copilot.graph import _OFF_TOPIC_ANSWER

ANSWER_KIND = Path(__file__).resolve().parent.parent / "web" / "src" / "answerKind.ts"


def test_web_off_topic_prefix_starts_the_graph_reply() -> None:
    """The prefix read from answerKind.ts opens the fixed off-topic reply."""
    match = re.search(r'OFF_TOPIC_PREFIX = "([^"]+)"', ANSWER_KIND.read_text())
    assert match is not None
    prefix = match.group(1).replace("\u2019", "'")
    assert _OFF_TOPIC_ANSWER.startswith(prefix)
