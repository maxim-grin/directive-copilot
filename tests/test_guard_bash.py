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


def _clean_env() -> dict[str, str]:
    # The suite also runs from the pre-push hook, where git exports GIT_DIR.
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def run_guard(
    command: str, root: Path, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    payload: dict[str, object] = {"tool_input": {"command": command}}
    if cwd is not None:
        payload["cwd"] = str(cwd)
    return subprocess.run(
        ["bash", str(HOOK)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env={**_clean_env(), "CLAUDE_PROJECT_DIR": str(root)},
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


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, Path]:
    """A main checkout on main, plus a worktree on feat/x."""
    root, wt = tmp_path / "root", tmp_path / "wt"
    env = {
        **_clean_env(),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }
    for args in (
        ["init", "-b", "main", str(root)],
        ["-C", str(root), "commit", "--allow-empty", "-m", "init"],
        ["-C", str(root), "worktree", "add", "-b", "feat/x", str(wt)],
    ):
        subprocess.run(["git", *args], env=env, check=True, capture_output=True)
    return root, wt


def test_commit_after_cd_into_a_feature_worktree_is_allowed(
    repo: tuple[Path, Path],
) -> None:
    root, wt = repo
    assert run_guard(f"cd {wt} && git commit -m x", root).returncode == 0


def test_commit_with_git_c_on_a_feature_worktree_is_allowed(
    repo: tuple[Path, Path],
) -> None:
    root, wt = repo
    assert run_guard(f"git -C {wt} commit -m x", root).returncode == 0


def test_commit_after_cd_into_the_main_checkout_is_blocked(
    repo: tuple[Path, Path],
) -> None:
    root, wt = repo
    result = run_guard(f"cd {root} && git commit -m x", root, cwd=wt)
    assert result.returncode == 2
    assert "you're on main" in result.stderr


def test_commit_with_git_c_on_the_main_checkout_is_blocked(
    repo: tuple[Path, Path],
) -> None:
    root, wt = repo
    assert run_guard(f"git -C {root} commit -m x", root, cwd=wt).returncode == 2


def test_commit_in_a_worktree_that_is_on_main_is_blocked(
    repo: tuple[Path, Path], tmp_path: Path
) -> None:
    root, wt = repo
    wt_main = tmp_path / "wt-main"
    # Git allows one worktree per branch: free main in the root first.
    for args in (
        ["-C", str(root), "checkout", "-q", "-b", "feat/y"],
        ["-C", str(root), "worktree", "add", str(wt_main), "main"],
    ):
        subprocess.run(
            ["git", *args], env=_clean_env(), check=True, capture_output=True
        )
    assert run_guard(f"cd {wt_main} && git commit -m x", root, cwd=wt).returncode == 2


def test_commit_without_cd_from_a_main_root_is_blocked(repo: tuple[Path, Path]) -> None:
    root, _ = repo
    assert run_guard("git commit -m x", root).returncode == 2


def test_commit_without_cd_uses_the_hook_input_cwd(repo: tuple[Path, Path]) -> None:
    root, wt = repo
    assert run_guard("git commit -m x", root, cwd=wt).returncode == 0
