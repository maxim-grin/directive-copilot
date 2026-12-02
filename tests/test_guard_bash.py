"""The Bash guard hook: which git push commands it blocks."""

import json
import os
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).parents[1] / ".claude" / "hooks" / "guard-bash.sh"

BLOCKED = [
    "git push origin main",
    "git push -u origin HEAD:main",
    "git push --force origin main",
    "git push origin feat/x:main",
    "git push origin HEAD:refs/heads/main",
    "git push origin +main",
    "cd /tmp && git push origin main",
]

ALLOWED = [
    "git push -u origin feat/accounts",
    # The word after the separator belongs to another command.
    "git push -q origin feat/x 2>&1 | tail -3; gh pr create --draft --base main",
    "git push origin feat/x && git checkout main",
    "git push origin feat/x\ngh pr create --base main",
    "git push -u origin feat/main-menu",
    "git push origin feat/main",
]


def run_guard(command: str, root: Path) -> subprocess.CompletedProcess[str]:
    # The suite also runs from the pre-push hook, where git exports GIT_DIR.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["bash", str(HOOK)],
        input=json.dumps({"tool_input": {"command": command}}),
        capture_output=True,
        text=True,
        env={**env, "CLAUDE_PROJECT_DIR": str(root)},
        check=False,
    )


@pytest.mark.parametrize("command", BLOCKED)
def test_a_push_that_updates_main_is_blocked(command: str, tmp_path: Path) -> None:
    result = run_guard(command, tmp_path)
    assert result.returncode == 2
    assert "don't push to main" in result.stderr


@pytest.mark.parametrize("command", ALLOWED)
def test_a_push_of_another_branch_is_not_blocked(command: str, tmp_path: Path) -> None:
    result = run_guard(command, tmp_path)
    assert result.returncode == 0, result.stderr
