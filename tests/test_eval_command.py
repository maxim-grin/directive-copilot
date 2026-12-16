"""``python -m copilot.evals``: what it checks, saves, prints and returns."""

import json
import os
import subprocess
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatResult

from copilot.evals import __main__ as command
from copilot.evals.preflight import Corpus, Document, PreflightError
from copilot.judges.fake import FakeJudge
from copilot.llm import FakeChatModel
from copilot.search import Hit, Passage
from copilot.settings import Settings
from copilot.usage import Price
from copilot.wiring import Parts

ROOT = Path(__file__).parent.parent
SECRETS = ("db-host-9", "pass-word-9", "gateway-host-9", "secret-key-9")
TEXT = "Report flared gas in Petrinex as flared. See Directive 007 and Manual 011."
SECTIONS = {
    ("060", "2.5"): [TEXT],
    ("060", "6.1"): [TEXT],
    ("017", "4.3.3.1"): [TEXT],
}


class CountingModel(FakeChatModel):
    """Counts its calls; raises ``error`` instead of answering if given one."""

    calls: int = 0
    error: Any = None

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return super()._generate(messages, stop, run_manager, **kwargs)


class World:
    """The outside of the command, faked: gateway, database and git."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self.model = CountingModel()
        self.corpus = Corpus({"060": Document(date(2026, 3, 27), 2, 142)}, SECTIONS)
        self.models = {
            "chat": "openrouter/openai/gpt-6-luna",
            "judge": "openrouter/anthropic/claude-haiku-5.5",
            "embed": "ollama/nomic",
        }
        self.urls: list[str] = []
        self.asked: list[str] = []
        self.built: list[tuple[Settings, dict[str, Price]]] = []
        self.results = tmp_path / "results"
        environment = {
            "DATABASE_URL": f"postgresql+psycopg://u:{SECRETS[1]}@{SECRETS[0]}/x",
            "LLM_BASE_URL": f"http://{SECRETS[2]}:4000",
            "LLM_API_KEY": SECRETS[3],
            "LLM_PROVIDER": "openai_compatible",
            "CHAT_MODEL": "chat",
            "JUDGE": "llm",
            "JUDGE_MODEL": "judge",
            "EMBED_MODEL": "embed",
            "EMBED_MODEL_NAME": "nomic",
        }
        for name, value in environment.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setattr(command, "RESULTS", self.results)
        monkeypatch.setattr(command, "git_state", lambda: ("abc1234", False))
        monkeypatch.setattr(command, "corpus", self.read_corpus)
        monkeypatch.setattr(command, "real_models", self.look_up)
        monkeypatch.setattr(command, "build_parts", self.build)
        monkeypatch.setattr(command, "get_judge", lambda *args: FakeJudge())
        monkeypatch.setattr(
            "copilot.evals.runner.nearest",
            lambda *a: [Hit(1, "060", date(2026, 3, 27), "2.5", "H", TEXT, 0.25)],
        )

    def read_corpus(self, url: str, embed_model: str) -> Corpus:
        self.urls.append(url)
        return self.corpus

    def look_up(self, base_url: str, api_key: str, aliases: Any) -> dict[str, str]:
        self.asked = sorted(set(aliases))
        return self.models

    def build(self, settings: Settings, prices: dict[str, Price]) -> Parts:
        self.built.append((settings, prices))
        passage = Passage(1, "060", date(2026, 3, 27), "2.5", "H", TEXT, 0.5)
        return Parts(
            lambda q: [0.5],
            lambda q: [passage],
            self.model,
            FakeJudge(),
            prices,
            settings,
        )

    def saved(self) -> Any:
        [path] = self.results.iterdir()
        return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> World:
    return World(monkeypatch, tmp_path)


CASES = ["--cases", str(ROOT / "tests" / "fixtures" / "eval_cases.yaml")]


def test_a_complete_run_is_saved_printed_and_exits_0(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    assert command.main([*CASES, "--repeat", "2"]) == 0
    data = world.saved()
    assert (data["complete"], data["repeat"], len(data["attempts"])) == (True, 2, 10)
    assert data["models"] == world.models
    assert data["git_commit"] == "abc1234"
    out = capsys.readouterr().out
    assert "5 cases x 2 repeats = 10 questions" in out
    assert "[10/10] calgary-weather" in out
    assert "answer rate" in out
    [path] = world.results.iterdir()
    assert str(path) in out
    assert path.name.endswith("Z.json")


def test_the_result_file_holds_no_url_key_or_host(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    command.main(CASES)
    [path] = world.results.iterdir()
    shown = capsys.readouterr()
    for secret in SECRETS:
        assert secret not in path.read_text(encoding="utf-8")
        assert secret not in shown.out + shown.err


def test_every_setting_that_shapes_answers_is_saved(world: World) -> None:
    command.main(CASES)
    assert sorted(world.saved()["settings"]) == [
        "CHAT_MODEL",
        "CONFIDENCE_THRESHOLD",
        "EMBED_DIM",
        "EMBED_DOC_PREFIX",
        "EMBED_MODEL",
        "EMBED_MODEL_NAME",
        "EMBED_QUERY_PREFIX",
        "JUDGE",
        "JUDGE_MODEL",
        "LLM_PROVIDER",
        "PROFILE",
    ]


def test_the_run_reads_the_database_read_only(world: World) -> None:
    command.main(CASES)
    [(settings, _)] = world.built
    assert "default_transaction_read_only" in (settings.database_url or "")
    # As configured: rewritten, a stray "@" in the password is escaped, and the
    # check that keeps its rest out of an error no longer sees it.
    assert world.urls == [os.environ["DATABASE_URL"]]


def test_the_marker_is_looked_up_even_if_the_app_uses_another_judge(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    marked_by: list[str] = []

    def get_judge(settings: Settings, prices: Any) -> FakeJudge:
        marked_by.append(settings.judge_model)
        return FakeJudge()

    monkeypatch.setattr(command, "get_judge", get_judge)
    monkeypatch.setenv("JUDGE_MODEL", "judge-next")
    command.main(CASES)
    assert world.asked == ["chat", "embed", "judge", "judge-next"]
    assert marked_by == ["judge"]


def test_an_alias_priced_for_another_model_costs_unknown(world: World) -> None:
    world.models = world.models | {"chat": "openrouter/other"}
    command.main(CASES)
    [(_, prices)] = world.built
    assert "chat" not in prices
    assert "judge" in prices


def test_an_incomplete_run_exits_1_and_is_still_saved(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.model.error = KeyboardInterrupt()
    assert command.main(CASES) == 1
    assert world.saved()["stopped"] == "interrupted"
    assert "INCOMPLETE" in capsys.readouterr().out


def refused(
    world: World, capsys: pytest.CaptureFixture[str], args: list[str], named: str
) -> None:
    """Check the command stops on one line, before any paid call."""
    assert command.main(args) == 2
    error = capsys.readouterr().err
    assert named in error
    assert error.count("\n") == 1
    assert world.model.calls == 0
    assert not world.results.exists() or not list(world.results.iterdir())


def test_a_bad_case_file_stops_the_run(
    world: World, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    refused(world, capsys, ["--cases", str(tmp_path / "none.yaml")], "none.yaml")


def test_a_broken_case_file_is_reported_on_one_line(
    world: World, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("- slug: [", encoding="utf-8")
    refused(world, capsys, ["--cases", str(path)], "bad.yaml")


def test_an_offline_provider_stops_the_run(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    refused(world, capsys, CASES, "LLM_PROVIDER")


def test_an_invalid_setting_stops_the_run_without_its_value(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUTH_SECRET", "short-secret")
    refused(world, capsys, CASES, "AUTH_SECRET")
    assert "short-secret" not in capsys.readouterr().err


def test_an_expected_section_nobody_stored_stops_the_run(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.corpus = replace(world.corpus, sections={("060", "6.1"): [TEXT]})
    refused(world, capsys, CASES, "flare-legal")


def test_a_gateway_problem_stops_the_run(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def look_up(*args: Any) -> dict[str, str]:
        raise PreflightError("CHAT_MODEL is a free model")

    monkeypatch.setattr(command, "real_models", look_up)
    refused(world, capsys, CASES, "free model")


def test_a_results_folder_that_cannot_be_made_stops_the_run(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.results.write_text("a file", encoding="utf-8")
    assert command.main(CASES) == 2
    assert "results" in capsys.readouterr().err
    assert world.model.calls == 0


def test_a_read_only_results_folder_stops_the_run(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.results.mkdir()
    world.results.chmod(0o500)
    try:
        refused(world, capsys, CASES, "results")
    finally:
        world.results.chmod(0o700)


def test_a_run_that_cannot_be_saved_is_still_shown(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(*args: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(command, "write", full)
    assert command.main(CASES) == 1
    shown = capsys.readouterr()
    assert "answer rate" in shown.out
    assert "saved to" not in shown.out
    assert "not saved" in shown.err
    assert "No space left" in shown.err


def test_the_marking_hash_covers_the_matcher_scoring_and_the_judge(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert [path.name for path in command.MARKING] == [
        "matching.py",
        "scoring.py",
        "llm.py",
    ]
    command.main(CASES)
    before = world.saved()["marking_sha256"]
    [path] = world.results.iterdir()
    path.unlink()
    edited = tmp_path / "matching.py"
    edited.write_bytes(command.MARKING[0].read_bytes() + b"# edited")
    monkeypatch.setattr(command, "MARKING", (edited, *command.MARKING[1:]))
    command.main(CASES)
    assert world.saved()["marking_sha256"] != before


@pytest.mark.parametrize("repeat", ["0", "-1", "x"])
def test_a_repeat_below_one_is_refused(world: World, repeat: str) -> None:
    with pytest.raises(SystemExit) as caught:
        command.main([*CASES, "--repeat", repeat])
    assert caught.value.code == 2


def test_a_run_can_be_compared_with_an_earlier_one(
    world: World, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    command.main([*CASES, "--repeat", "1"])
    [path] = world.results.iterdir()
    earlier = path.rename(tmp_path / "earlier.json")
    capsys.readouterr()
    assert command.main([*CASES, "--repeat", "1", "--against", str(earlier)]) == 0
    assert "answer rate" in capsys.readouterr().out
    world.model.calls = 0
    # Checked first: after the run it would be too late to save the money.
    for item in list(world.results.iterdir()):
        item.unlink()
    against = [*CASES, "--repeat", "2", "--against", str(earlier)]
    refused(world, capsys, against, "repeat")


def test_compare_reads_two_files_and_calls_nothing(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    command.main(CASES)
    [path] = world.results.iterdir()
    capsys.readouterr()

    def never(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("called")

    for name in (
        "get_settings",
        "corpus",
        "real_models",
        "build_parts",
        "get_judge",
        "git_state",
        "run_cases",
    ):
        monkeypatch.setattr(command, name, never)
    for variable in ("DATABASE_URL", "LLM_BASE_URL", "LLM_API_KEY"):
        monkeypatch.delenv(variable)
    assert command.main(["--compare", str(path), str(path)]) == 0
    assert "answer rate" in capsys.readouterr().out
    assert command.main(["--compare", str(path), "missing.json"]) == 2
    assert "missing.json" in capsys.readouterr().err


def make(*args: str) -> str:
    return subprocess.run(
        ["make", "-n", *args], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout


def test_make_eval_keeps_the_prefixes_trailing_space() -> None:
    shown = make("eval")
    assert "EMBED_QUERY_PREFIX='search_query: '" in shown
    assert "EMBED_DOC_PREFIX='search_document: '" in shown
    assert "--repeat 3" in shown
    assert "--against" not in shown


def test_make_passes_its_options_on() -> None:
    assert "--repeat 5 --against 'a.json'" in make("eval", "REPEAT=5", "AGAINST=a.json")
    assert "--compare 'a.json' 'b.json'" in make(
        "eval-compare", "OLD=a.json", "NEW=b.json"
    )


def test_git_state_reports_this_checkout() -> None:
    commit, dirty = command.git_state()
    assert len(commit) == 40
    assert isinstance(dirty, bool)
