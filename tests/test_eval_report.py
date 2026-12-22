"""The terminal table, the result file and the comparison of two of them."""

import json
import re
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from copilot.evals.cases import Case
from copilot.evals.preflight import Document
from copilot.evals.report import Meta, NotComparable, compare, load, table, write
from copilot.evals.runner import Attempt, RunResult
from copilot.evals.scoring import Checks, Outcome

META = Meta(
    repeat=2,
    started_at=datetime(2026, 12, 16, 9, 30, tzinfo=UTC),
    git_commit="abc1234def",
    git_dirty=False,
    cases_sha256="f" * 64,
    marking_sha256="e" * 64,
    models={"chat": "o/gpt", "judge": "o/haiku"},
    settings={"CHAT_MODEL": "chat", "CONFIDENCE_THRESHOLD": 0.5},
    corpus={"060": Document(date(2026, 3, 27), 2, 142)},
)
GOOD = Checks(1, 1, True, True, True, True)
WRONG = Checks(0, 1, True, False, False, False)


def case(slug: str = "legal", **changes: Any) -> Case:
    values: dict[str, Any] = {
        "slug": slug,
        "level": "curious",
        "question": "Is flaring gas legal?",
        "expected_answer": "Yes.",
        "answerable": True,
        "expected_sections": ["060 2.5"],
    }
    return Case.model_validate(values | changes)


def unanswerable(slug: str, **changes: Any) -> Case:
    return case(slug, **{"answerable": False, "expected_sections": []} | changes)


def attempt(
    slug: str = "legal",
    number: int = 1,
    checks: Checks = GOOD,
    outcome: Outcome = "answered",
    cost: Decimal | None = Decimal("0.001"),
    latency: float = 2.0,
) -> Attempt:
    return Attempt(
        slug=slug,
        number=number,
        outcome=outcome,
        error_kind=None,
        error_status=None,
        answer="Yes, over 900 m³.",
        citations=[],
        retrieved=["060 2.5"],
        grade=None,
        judge_calls=[],
        checks=checks,
        cost_usd=cost,
        latency_s=latency,
        closest_distance=0.25,
    )


def twice(slug: str = "legal", *checks: Checks, outcome: Outcome = "answered") -> Any:
    pair = checks or (GOOD, GOOD)
    return [attempt(slug, n, c, outcome) for n, c in enumerate(pair, 1)]


def saved(
    path: Path,
    cases: list[Case] | None = None,
    attempts: list[Attempt] | None = None,
    complete: bool = True,
    **meta: Any,
) -> Path:
    result = RunResult(attempts or twice(), complete, None)
    write(path, result, cases or [case()], replace(META, **meta))
    return path


def lines(text: str) -> list[str]:
    """Return the lines with each run of spaces as one."""
    return [" ".join(line.split()) for line in text.splitlines()]


def test_the_file_holds_the_run_and_what_produced_it(tmp_path: Path) -> None:
    path = saved(tmp_path / "new" / "run.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert {k: data[k] for k in ("version", "complete", "stopped", "repeat")} == {
        "version": 1,
        "complete": True,
        "stopped": None,
        "repeat": 2,
    }
    assert data["started_at"] == "2026-12-16T09:30:00+00:00"
    assert (data["git_commit"], data["git_dirty"]) == ("abc1234def", False)
    assert data["corpus"] == {
        "060": {"edition": "2026-03-27", "normalizer_version": 2, "chunks": 142}
    }
    assert data["cases"] == [
        {
            "slug": "legal",
            "fingerprint": case().fingerprint,
            "level": "curious",
            "question": "Is flaring gas legal?",
            "missing_source": None,
            "answerable": True,
            "off_topic": False,
        }
    ]
    assert data["attempts"][0]["cost_usd"] == "0.001"
    assert data["attempts"][0]["checks"]["passed"] is True
    assert data["totals"]["all"]["answers"] == [2, 2]
    assert data["totals"]["curious"]["cost_usd"] == "0.002"
    assert load(path).attempts == twice()


def test_an_answer_that_is_not_valid_unicode_is_saved(tmp_path: Path) -> None:
    broken = replace(attempt(), answer="hi \ud83d")
    path = saved(tmp_path / "run.json", attempts=[broken])
    assert load(path).attempts == [broken]


def test_the_table_counts_each_check_and_totals_each_level() -> None:
    cases = [case(), case("permit", level="newhire"), case("h2s", level="professional")]
    attempts = [
        attempt(),
        replace(attempt(number=2, checks=WRONG, outcome="held"), latency_s=4.0),
        *twice("permit"),
        *twice("h2s"),
    ]
    shown = lines(table(RunResult(attempts, True, None), cases))
    assert "case search quotes facts correct passed outcome" in shown
    assert "legal 1/2 2/2 1/2 1/2 1/2 answered 1, held 1" in shown
    assert "permit 2/2 2/2 2/2 2/2 2/2 answered 2" in shown
    groups = [x for x in shown if x in ("curious", "newhire", "professional", "all")]
    assert groups == ["curious", "newhire", "professional", "all"]
    assert [x for x in shown if x.startswith("answer rate")] == [
        "answer rate 1/2 (50%)",
        "answer rate 2/2 (100%)",
        "answer rate 2/2 (100%)",
        "answer rate 5/6 (83%)",
    ]
    assert [x for x in shown if x.startswith("median latency")][0] == (
        "median latency 3.0 s"
    )
    assert "cost $0.0060" in shown


def test_the_table_shows_off_topic_refusals_on_their_own_line() -> None:
    cases = [unanswerable("fine"), unanswerable("weather", tags=["off_topic"])]
    attempts = [
        attempt("fine", checks=WRONG),
        attempt("weather", outcome="refused"),
    ]
    shown = lines(table(RunResult(attempts, True, None), cases))
    assert "refusal rate 0/1 (0%)" in shown
    assert "off-topic refusal rate 1/1 (100%)" in shown
    assert "answer rate n/a" in shown


def test_an_unknown_cost_is_not_shown_as_the_whole_cost() -> None:
    attempts = [attempt(), attempt(number=2, cost=None)]
    shown = lines(table(RunResult(attempts, True, None), [case()]))
    assert "cost unknown, at least $0.0010" in shown


def test_the_table_of_a_stopped_run_says_so() -> None:
    text = table(RunResult([attempt()], False, "HTTP 402"), [case()])
    assert "INCOMPLETE" in text
    assert "HTTP 402" in text


def test_the_table_of_a_run_without_attempts_can_be_shown() -> None:
    assert "INCOMPLETE" in table(RunResult([], False, "interrupted"), [case()])


def test_the_comparison_shows_totals_and_counts_that_moved(tmp_path: Path) -> None:
    cases = [case(), case("same")]
    old = saved(tmp_path / "a", cases, twice("legal", GOOD, WRONG) + twice("same"))
    new = saved(tmp_path / "b", cases, twice() + twice("same"))
    shown = lines(compare(old, new))
    assert "answer rate 3/4 (75%) -> 4/4 (100%)" in shown
    assert "legal passed 1/2 -> 2/2" in shown
    assert "legal search 1/2 -> 2/2" in shown
    assert not [x for x in shown if x.startswith("same ")]
    assert not [x for x in shown if "WARNING" in x]


def test_a_changed_outcome_is_listed(tmp_path: Path) -> None:
    old = saved(tmp_path / "a", attempts=twice(outcome="held"))
    shown = lines(compare(old, saved(tmp_path / "b")))
    assert "legal outcome held 2 -> answered 2" in shown


def test_the_comparison_passes_no_verdict(tmp_path: Path) -> None:
    old = saved(tmp_path / "a", attempts=twice("legal", WRONG, WRONG))
    for pair in ((old, saved(tmp_path / "b")), (tmp_path / "b", old)):
        text = compare(*pair).lower()
        assert not re.search(r"better|worse|improve|regress", text)


@pytest.mark.parametrize("which", ["old", "new"])
def test_an_incomplete_run_is_refused_by_the_comparison(
    tmp_path: Path, which: str
) -> None:
    old = saved(tmp_path / "old", complete=which != "old")
    new = saved(tmp_path / "new", complete=which != "new")
    with pytest.raises(NotComparable, match=rf"{which}.*incomplete"):
        compare(old, new)


def test_different_repeat_counts_are_refused(tmp_path: Path) -> None:
    old = saved(tmp_path / "a", repeat=3)
    with pytest.raises(NotComparable, match="3.*2"):
        compare(old, saved(tmp_path / "b"))


@pytest.mark.parametrize(
    "text", [None, "not JSON", "[]", "{}", '{"version": 2}', '{"version": 1}']
)
def test_a_file_that_is_not_a_known_run_is_refused(
    tmp_path: Path, text: str | None
) -> None:
    old = tmp_path / "old.json"
    if text is not None:
        old.write_text(text, encoding="utf-8")
    with pytest.raises(NotComparable, match=r"old\.json"):
        compare(old, saved(tmp_path / "b"))


def test_a_changed_case_is_listed_and_left_out_of_the_totals(tmp_path: Path) -> None:
    old = saved(
        tmp_path / "a",
        [case(), case("edited"), case("gone")],
        twice() + twice("edited", WRONG, WRONG) + twice("gone"),
    )
    new = saved(
        tmp_path / "b",
        [case(), case("edited", must_include=["yes"]), case("fresh")],
        twice() + twice("edited") + twice("fresh"),
    )
    shown = lines(compare(old, new))
    assert "answer rate 2/2 (100%) -> 2/2 (100%)" in shown
    assert "changed: edited" in shown
    assert "added: fresh" in shown
    assert "removed: gone" in shown
    assert not [x for x in shown if x.startswith("edited ")]


def test_a_case_that_lost_its_missing_source_is_newly_covered(tmp_path: Path) -> None:
    before = unanswerable("submit", missing_source="Manual 011")
    old = saved(tmp_path / "a", [before], twice("submit", outcome="refused"))
    new = saved(tmp_path / "b", [case("submit")], twice("submit", GOOD, WRONG))
    shown = lines(compare(old, new))
    assert "newly covered: submit (passed 1/2)" in shown
    assert not [x for x in shown if x.startswith("changed")]


def test_different_models_print_a_warning(tmp_path: Path) -> None:
    new = saved(tmp_path / "b", models={"chat": "o/new", "judge": "o/haiku"})
    text = compare(saved(tmp_path / "a"), new)
    assert "WARNING: model chat: o/gpt -> o/new" in text
    assert "judge" not in text


def test_a_change_in_the_marking_prints_a_warning(tmp_path: Path) -> None:
    new = saved(tmp_path / "b", marking_sha256="d" * 64)
    text = compare(saved(tmp_path / "a"), new)
    assert "WARNING: the code that marks answers differs" in text


def test_a_different_setting_prints_a_warning(tmp_path: Path) -> None:
    new = saved(tmp_path / "b", settings=META.settings | {"CONFIDENCE_THRESHOLD": 0.7})
    text = compare(saved(tmp_path / "a"), new)
    assert "WARNING: setting CONFIDENCE_THRESHOLD: 0.5 -> 0.7" in text


@pytest.mark.parametrize(
    ("document", "line"),
    [
        (Document(date(2027, 1, 2), 2, 142), "edition: 2026-03-27 -> 2027-01-02"),
        (Document(date(2026, 3, 27), 3, 142), "normalizer_version: 2 -> 3"),
        (Document(date(2026, 3, 27), 2, 150), "chunks: 142 -> 150"),
    ],
)
def test_a_different_corpus_prints_a_warning(
    tmp_path: Path, document: Document, line: str
) -> None:
    new = saved(tmp_path / "b", corpus={"060": document})
    text = compare(saved(tmp_path / "a"), new)
    assert [x for x in text.splitlines() if "WARNING" in x] == [
        f"WARNING: directive 060 {line}"
    ]


def test_an_added_directive_prints_a_warning(tmp_path: Path) -> None:
    more = META.corpus | {"007": Document(date(2025, 1, 2), 2, 10)}
    text = compare(saved(tmp_path / "a"), saved(tmp_path / "b", corpus=more))
    assert "WARNING: directive 007 chunks: none -> 10" in text


def test_the_summary_reports_answers_and_refusals_apart_per_level() -> None:
    long_head = " ".join(["word"] * 45) + "\n\nDetails."
    cases = [case(), unanswerable("nothing"), case("h2s", level="professional")]
    attempts = [
        replace(attempt("legal", 1), answer=long_head),
        replace(attempt("legal", 2), answer="Ask the licensee."),
        # Held: neither an answer nor a refusal, so it is left out.
        replace(attempt("legal", 3, outcome="held"), answer=long_head),
        replace(
            attempt("nothing", 1, outcome="refused"),
            answer="I couldn't find that in the directives.",
        ),
        replace(
            attempt("nothing", 2, outcome="refused"),
            answer=" ".join(["licensee"] * 41),
        ),
        replace(attempt("h2s", 1), answer="Yes.\n\nSee 060."),
    ]
    shown = lines(table(RunResult(attempts, True, None), cases))
    assert [x for x in shown if x.startswith("answers: short")] == [
        "answers: short answer over 40 words 1/2 (50%)",
        "answers: short answer over 40 words 0/1 (0%)",
        "answers: short answer over 40 words 1/3 (33%)",
    ]
    assert [x for x in shown if x.startswith("answers: jargon")] == [
        "answers: jargon in short answer 1/2 (50%)",
        "answers: jargon in short answer 0/1 (0%)",
        "answers: jargon in short answer 1/3 (33%)",
    ]
    assert [x for x in shown if x.startswith("answers: has")] == [
        "answers: has details 1/2 (50%)",
        "answers: has details 1/1 (100%)",
        "answers: has details 2/3 (67%)",
    ]
    assert [x for x in shown if x.startswith("refusals: short")] == [
        "refusals: short answer over 40 words 1/2 (50%)",
        "refusals: short answer over 40 words n/a",
        "refusals: short answer over 40 words 1/2 (50%)",
    ]
    assert [x for x in shown if x.startswith("refusals: jargon")] == [
        "refusals: jargon in short answer 1/2 (50%)",
        "refusals: jargon in short answer n/a",
        "refusals: jargon in short answer 1/2 (50%)",
    ]
