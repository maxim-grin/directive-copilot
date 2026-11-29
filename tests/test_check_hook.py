import os
import subprocess
from pathlib import Path

HOOK = Path(__file__).parents[1] / ".claude" / "hooks" / "check.sh"
PLAN = "plans/feature.md"


def section(number: int, *boxes: str) -> str:
    steps = "".join(f"- [{box}] **Step:** do it\n" for box in boxes)
    return f"### Task {number}: part {number}\n\n{steps}\n"


def finish_line(number: int) -> str:
    return f"Task {number}: complete (review clean)\n"


def start_line(number: int) -> str:
    return f"Task {number}: BASE abc\n"


def finding(number: int) -> str:
    return f"{PLAN}: task {number} "


def invoke(root: Path) -> subprocess.CompletedProcess[str]:
    # The suite also runs from the pre-push hook, where git exports GIT_DIR: the
    # script would then see this repository's files as changed in the temp dir.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(
        ["bash", str(HOOK)],
        input="{}",
        capture_output=True,
        text=True,
        env={**env, "CLAUDE_PROJECT_DIR": str(root)},
        check=False,
    )


def run_hook(root: Path, plan: str, ledger: str) -> subprocess.CompletedProcess[str]:
    (root / "plans").mkdir(parents=True, exist_ok=True)
    (root / PLAN).write_text(plan)
    workspace = root / ".superpowers" / "sdd" / "feature"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "progress.md").write_text(f"# SDD ledger — plan: {PLAN}\n{ledger}")
    return invoke(root)


def test_finished_task_with_an_unticked_step_blocks_the_stop(tmp_path: Path) -> None:
    result = run_hook(tmp_path, section(1, "x", " "), finish_line(1))

    assert result.returncode == 2
    assert finding(1) in result.stderr


def test_finished_task_with_every_step_ticked_passes(tmp_path: Path) -> None:
    result = run_hook(tmp_path, section(1, "x", "x"), finish_line(1))

    assert result.returncode == 0, result.stderr


def test_unfinished_task_may_stay_unticked(tmp_path: Path) -> None:
    plan = section(1, "x") + section(2, " ")

    result = run_hook(tmp_path, plan, finish_line(1) + start_line(2))

    assert result.returncode == 0, result.stderr


def test_task_one_is_not_confused_with_task_ten(tmp_path: Path) -> None:
    plan = section(1, "x") + section(10, " ")

    assert run_hook(tmp_path, plan, finish_line(1)).returncode == 0
    assert run_hook(tmp_path, plan, finish_line(10)).returncode == 2


def test_ledger_naming_a_missing_plan_is_ignored(tmp_path: Path) -> None:
    run_hook(tmp_path, section(1, " "), finish_line(1))
    (tmp_path / PLAN).unlink()

    result = invoke(tmp_path)

    assert result.returncode == 0, result.stderr
