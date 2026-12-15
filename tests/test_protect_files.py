"""The hook that keeps agents from writing files that are not theirs to write."""

import json
import os
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).parents[1] / ".claude" / "hooks" / "protect-files.sh"


def write(root: Path, path: str, **env: str) -> subprocess.CompletedProcess[str]:
    """Give the hook an agent's ``Write`` to ``path`` in the project ``root``."""
    request = {"tool_name": "Write", "tool_input": {"file_path": str(root / path)}}
    inherited = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_") and k != "DC_ALLOW_CASES"
    }
    return subprocess.run(
        ["bash", str(HOOK)],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        env={**inherited, "CLAUDE_PROJECT_DIR": str(root), **env},
        check=False,
    )


@pytest.mark.parametrize("exists", [False, True])
def test_an_agent_cannot_create_the_case_file(tmp_path: Path, exists: bool) -> None:
    if exists:
        (tmp_path / "evals").mkdir()
        (tmp_path / "evals" / "cases.yaml").touch()
    result = write(tmp_path, "evals/cases.yaml")
    assert result.returncode == 2
    assert "hand-written" in result.stderr


def test_the_owner_override_still_allows_it(tmp_path: Path) -> None:
    assert write(tmp_path, "evals/cases.yaml", DC_ALLOW_CASES="1").returncode == 0


def test_other_files_are_allowed(tmp_path: Path) -> None:
    assert write(tmp_path, "tests/fixtures/eval_cases.yaml").returncode == 0
