"""Reading the hand-written question set."""

import hashlib
from pathlib import Path
from typing import Any

import pytest
import yaml

from copilot.evals.cases import Case, CaseError, Target, load_cases

FIXTURE = Path(__file__).parent / "fixtures" / "eval_cases.yaml"
GOOD: dict[str, Any] = {
    "slug": "good",
    "level": "curious",
    "question": "Is flaring gas legal?",
    "expected_answer": "Yes.",
    "answerable": True,
    "expected_sections": ["060 2.5"],
}
UNANSWERABLE = {"answerable": False, "expected_sections": []}


def load(tmp_path: Path, *cases: Any) -> list[Case]:
    path = tmp_path / "cases.yaml"
    path.write_text(yaml.safe_dump(list(cases)), encoding="utf-8")
    return load_cases(path)[0]


def one(tmp_path: Path, **changes: Any) -> Case:
    [case] = load(tmp_path, GOOD | changes)
    return case


def test_the_fixture_file_loads() -> None:
    cases, digest = load_cases(FIXTURE)
    assert digest == hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    assert [c.slug for c in cases] == [
        "flare-legal",
        "battery-reporting",
        "flaring-fine",
        "how-to-submit",
        "calgary-weather",
    ]
    battery = cases[1]
    assert battery.must_include == (("Petrinex",), ("flared", "flare gas"))
    assert battery.expected_sections == (
        (
            Target("060", "6.1", None),
            Target("017", "4.3.3.1", "Directive 007 and Manual 011"),
        ),
    )
    assert [c.off_topic for c in cases] == [False, False, False, False, True]


def test_a_section_may_be_an_appendix(tmp_path: Path) -> None:
    case = one(tmp_path, expected_sections=["060 Appendix 2"])
    assert case.expected_sections == ((Target("060", "Appendix 2", None),),)


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"level": "expert"}, "level"),
        ({"question": "Why?"}, "question"),
        ({"question": "x" * 501}, "question"),
        ({"question": "Est-ce que le torchage du gaz est légal ?"}, "question"),
        ({"question": 1234567890123}, "question"),
        ({"expected_answer": " "}, "expected_answer"),
        ({"answerable": "yes"}, "answerable"),
        ({"must_include": [900]}, "must_include"),
        ({"must_include": "Petrinex"}, "must_include"),
        ({"must_include": [[]]}, "must_include"),
        ({"must_include": ["  "]}, "must_include"),
        ({"must_include": [["a", "­"]]}, "must_include"),
        ({"must_not_include": [900]}, "must_not_include"),
        ({"must_not_include": "$"}, "must_not_include"),
        ({"must_not_include": [""]}, "must_not_include"),
        ({"expected_sections": ["3.3.2"]}, "expected_sections"),
        ({"expected_sections": [60.1]}, "expected_sections"),
        ({"expected_sections": [[]]}, "expected_sections"),
        ({"expected_sections": [{"section": "060 1", "has": "x"}]}, "expected_sect"),
        ({"expected_sections": [{"section": "060 1", "contains": ""}]}, "expected_s"),
        ({"expected_sections": []}, "expected_sections"),
        ({"missing_source": "Directive 007"}, "missing_source"),
        (UNANSWERABLE | {"missing_source": " "}, "missing_source"),
        ({"tags": ["off_topic"]}, "tags"),
        (UNANSWERABLE | {"missing_source": "D", "tags": ["off_topic"]}, "tags"),
        ({"tags": [1]}, "tags"),
        *[
            (UNANSWERABLE | {"tags": [tag]}, "tags")
            for tag in ("off-topic", "Off_topic", "offtopic", "off_topic ", "off topic")
        ],
        ({"must_include": ["$10,000"], "must_not_include": ["$"]}, "must_not_include"),
        ({"must_inlcude": ["x"]}, "must_inlcude"),
    ],
)
def test_a_bad_field_is_named_with_its_case(
    tmp_path: Path, changes: dict[str, Any], field: str
) -> None:
    with pytest.raises(CaseError) as caught:
        one(tmp_path, **changes)
    assert "good" in str(caught.value)
    assert field in str(caught.value)


@pytest.mark.parametrize(
    "key",
    [
        "The directives do not state it. They point to Directive 038: Noise Control.",
        "The directives do not state it and point to Manual 011.",
        "Neither of directives 017 and 060 states it.",
    ],
)
def test_a_refusal_key_may_not_name_a_document(tmp_path: Path, key: str) -> None:
    with pytest.raises(CaseError) as caught:
        one(tmp_path, **UNANSWERABLE, missing_source="Manual 011", expected_answer=key)
    assert "good" in str(caught.value)
    assert (
        "expected_answer: name the document in missing_source, not in the key, because"
        " the judge marks honest refusals wrong at random when the key has a pointer"
    ) in str(caught.value)


def test_an_answerable_key_may_name_a_document(tmp_path: Path) -> None:
    key = "Yes, when it follows Directive 060 and Manual 011."
    assert one(tmp_path, expected_answer=key).expected_answer == key


def test_an_unquoted_number_is_rejected_by_field(tmp_path: Path) -> None:
    path = tmp_path / "cases.yaml"
    text = FIXTURE.read_text(encoding="utf-8")
    path.write_text(text.replace('["Directive 060"]', "[900]"), encoding="utf-8")
    with pytest.raises(CaseError, match="flare-legal.*must_include"):
        load_cases(path)


@pytest.mark.parametrize(
    "entry", ["$10,000 fine", "$10,500 fine", "above 10,000 m3", "$10,000"]
)
def test_an_unquoted_comma_inside_a_number_is_rejected(
    tmp_path: Path, entry: str
) -> None:
    path = tmp_path / "cases.yaml"
    text = FIXTURE.read_text(encoding="utf-8")
    path.write_text(text.replace('["$"]', f"[{entry}]"), encoding="utf-8")
    with pytest.raises(CaseError, match="comma.*quotes"):
        load_cases(path)
    path.write_text(text.replace('["$"]', f'["{entry}","20"]'), encoding="utf-8")
    assert load_cases(path)[0][2].must_not_include == (entry, "20")


def test_an_impossible_date_is_a_case_error(tmp_path: Path) -> None:
    path = tmp_path / "cases.yaml"
    path.write_text("- slug: a\n  tags: [2020-02-30]\n", encoding="utf-8")
    with pytest.raises(CaseError, match=r"cases\.yaml"):
        load_cases(path)


def test_a_fact_may_have_an_allowed_wording_beside_a_forbidden_one(
    tmp_path: Path,
) -> None:
    case = one(tmp_path, must_include=[["$5", "five dollars"]], must_not_include=["$"])
    assert case.must_not_include == ("$",)


def test_answerable_and_missing_source_change_the_fingerprint(tmp_path: Path) -> None:
    plain = one(tmp_path, **UNANSWERABLE)
    sourced = one(tmp_path, **UNANSWERABLE, missing_source="Directive 007")
    answerable = one(tmp_path, answerable=True)
    unanswerable = one(tmp_path, answerable=False)
    assert plain.fingerprint != sourced.fingerprint
    assert answerable.fingerprint != unanswerable.fingerprint


def test_a_case_without_a_slug_is_named_by_position(tmp_path: Path) -> None:
    nameless = {k: v for k, v in GOOD.items() if k != "slug"}
    with pytest.raises(CaseError, match="case 2.*slug"):
        load(tmp_path, GOOD, nameless)


def test_a_repeated_slug_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(CaseError, match="good.*slug"):
        load(tmp_path, GOOD, GOOD)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "slug: good",
        "- just text",
        "- slug: [",
        "- slug: a\n  tags: [x]\n  tags: [y]",
    ],
    ids=["empty", "not a list", "not a mapping", "not YAML", "a key given twice"],
)
def test_a_file_that_is_not_a_list_of_cases_is_rejected(
    tmp_path: Path, text: str
) -> None:
    path = tmp_path / "cases.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(CaseError):
        load_cases(path)


def test_a_missing_file_is_a_case_error(tmp_path: Path) -> None:
    with pytest.raises(CaseError, match=r"cases\.yaml"):
        load_cases(tmp_path / "cases.yaml")


def test_free_tags_do_not_change_the_fingerprint(tmp_path: Path) -> None:
    plain = one(tmp_path)
    assert one(tmp_path, tags=["h2s"]).fingerprint == plain.fingerprint
    assert one(tmp_path, original_question="Legal?").fingerprint == plain.fingerprint
    assert one(tmp_path, slug="other").fingerprint == plain.fingerprint


def test_the_off_topic_tag_changes_the_fingerprint(tmp_path: Path) -> None:
    plain = one(tmp_path, **UNANSWERABLE)
    tagged = one(tmp_path, **UNANSWERABLE, tags=["off_topic"])
    assert tagged.fingerprint != plain.fingerprint


@pytest.mark.parametrize(
    "changes",
    [
        {"level": "newhire"},
        {"question": "Is venting gas legal?"},
        {"expected_answer": "No."},
        {"must_include": ["a"]},
        {"must_not_include": ["a"]},
        {"expected_sections": ["060 2.4"]},
        {"expected_sections": [{"section": "060 2.5", "contains": "a"}]},
    ],
)
def test_a_changed_key_changes_the_fingerprint(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    assert one(tmp_path, **changes).fingerprint != one(tmp_path).fingerprint
