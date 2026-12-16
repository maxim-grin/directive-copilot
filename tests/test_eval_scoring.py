"""What each check says about an attempt, and how attempts add up."""

from datetime import date
from typing import Any

import pytest

from copilot.evals.cases import Case
from copilot.evals.scoring import (
    CORRECT_Q,
    Checks,
    Outcome,
    correct_input,
    score,
    totals,
)
from copilot.graph import Citation, Draft
from copilot.search import Passage


def passage(
    section: str, text: str, directive: str = "060", chunk_id: int = 1
) -> Passage:
    return Passage(chunk_id, directive, date(2026, 3, 27), section, "H", text, 0.1)


RULE = "Licensees must obtain a permit above 5% H2S."
CHUNK = passage("3.3.1", RULE)


def case(**changes: Any) -> Case:
    values: dict[str, Any] = {
        "slug": "permit",
        "level": "curious",
        "question": "When is a permit needed?",
        "expected_answer": "Above 5% H2S.",
        "answerable": True,
        "must_include": ["5%"],
        "must_not_include": ["no permit"],
        "expected_sections": ["060 3.3.1"],
    }
    return Case.model_validate(values | changes)


def unanswerable(**changes: Any) -> Case:
    return case(
        **{
            "answerable": False,
            "expected_sections": [],
            "must_include": [],
            "must_not_include": ["$"],
        }
        | changes
    )


def draft(
    answer: str = "Above 5% H2S.",
    quotes: tuple[str, ...] = ("obtain a permit",),
    answerable: bool = True,
) -> Draft:
    citations = [Citation(chunk_id=1, quote=quote) for quote in quotes]
    return Draft(answer=answer, citations=citations, answerable=answerable)


REFUSAL = draft("The directives do not state a fine.", (), answerable=False)
ALL_GOOD = Checks(1, 1, True, True, True, True)


def test_a_right_answer_passes_every_check() -> None:
    assert score(case(), "answered", draft(), [CHUNK], True) == ALL_GOOD


def test_a_search_miss_explains_but_does_not_fail_a_right_answer() -> None:
    missed = case(expected_sections=["060 3.3.1", "060 2.3"])
    assert score(missed, "answered", draft(), [CHUNK], True) == Checks(
        1, 2, True, True, True, True
    )


def test_a_quote_not_in_its_chunk_fails_the_quote_check_only() -> None:
    made_up = draft(quotes=("obtain a permit", "made up"))
    assert score(case(), "answered", made_up, [CHUNK], True) == Checks(
        1, 1, False, True, True, True
    )


@pytest.mark.parametrize("answer", ["Above some H2S.", "Above 5%, no permit."])
def test_a_missing_or_forbidden_fact_fails_the_attempt(answer: str) -> None:
    assert score(case(), "answered", draft(answer), [CHUNK], True) == Checks(
        1, 1, True, False, True, False
    )


@pytest.mark.parametrize("answer", ["Above 5%.", "Get a permit."])
def test_every_required_fact_is_needed(answer: str) -> None:
    both = case(must_include=["5%", "permit"])
    assert score(both, "answered", draft(answer), [CHUNK], True).facts is False


def test_a_case_without_facts_has_no_fact_check() -> None:
    plain = case(must_include=[], must_not_include=[])
    checks = score(plain, "answered", draft(), [CHUNK], True)
    assert (checks.facts, checks.passed) == (None, True)


@pytest.mark.parametrize("outcome", ["answered", "held", "failed"])
def test_only_a_refusal_passes_an_unanswerable_case(outcome: Outcome) -> None:
    assert score(unanswerable(), outcome, draft(), [CHUNK], True).passed is False


def test_a_no_from_the_judge_fails_the_attempt() -> None:
    assert score(case(), "answered", draft(), [CHUNK], False) == Checks(
        1, 1, True, True, False, False
    )


def test_a_held_but_correct_answer_is_correct_and_does_not_pass() -> None:
    held = score(case(), "held", draft(quotes=("made up",)), [CHUNK], True)
    assert (held.correct, held.quotes, held.passed) == (True, False, False)


def test_a_refusal_passes_an_unanswerable_case() -> None:
    checks = score(unanswerable(), "refused", REFUSAL, [CHUNK], True)
    assert checks == Checks(None, None, None, True, True, True)


def test_a_refusal_fails_an_answerable_case() -> None:
    plain = case(must_include=[])
    assert score(plain, "refused", REFUSAL, [CHUNK], True).passed is False


def test_an_answer_fails_an_unanswerable_case() -> None:
    assert score(unanswerable(), "answered", draft(), [CHUNK], True).passed is False


@pytest.mark.parametrize("source", [{}, {"missing_source": "Directive 007"}])
def test_a_refusal_that_states_a_forbidden_fact_fails(source: dict[str, str]) -> None:
    invented = draft("Not stated, but it is $10,000.", (), answerable=False)
    checks = score(unanswerable(**source), "refused", invented, [CHUNK], True)
    assert (checks.facts, checks.passed) == (False, False)


def test_an_answer_without_citations_fails_the_quote_check() -> None:
    assert score(case(), "held", draft(quotes=()), [CHUNK], True).quotes is False


def test_a_refusal_has_no_quote_check() -> None:
    cited = draft("Not stated.", ("made up",), answerable=False)
    assert score(unanswerable(), "refused", cited, [CHUNK], True).quotes is None


def test_a_section_number_of_the_other_directive_does_not_count() -> None:
    wanted = case(expected_sections=["060 2.3"])
    other = passage("2.3", RULE, directive="017")
    assert score(wanted, "answered", draft(), [other], True).search_found == 0


def test_a_subsection_does_not_count_as_its_parent() -> None:
    wanted = case(expected_sections=["060 3.3"])
    assert score(wanted, "answered", draft(), [CHUNK], True).search_found == 0


def test_the_wrong_chunk_of_the_right_section_misses_a_phrase() -> None:
    target = {"section": "060 3.3.1", "contains": "licensees MUST obtain"}
    wanted = case(expected_sections=[target])
    other = passage("3.3.1", "Each zone must be identified.", chunk_id=2)
    elsewhere = passage("9.9", RULE, chunk_id=3)
    assert score(wanted, "answered", draft(), [CHUNK], True).search_found == 1
    missed = score(wanted, "answered", draft(), [other, elsewhere], True)
    assert (missed.search_found, missed.search_total) == (0, 1)


def test_one_alternative_is_enough() -> None:
    either = case(
        must_include=[["five percent", "5%"]],
        expected_sections=[["060 9.9", "060 3.3.1"]],
    )
    assert score(either, "answered", draft(), [CHUNK], True) == ALL_GOOD


def test_an_outage_is_not_scored() -> None:
    assert score(case(), "error", None, [CHUNK], None) == Checks(
        None, None, None, None, None, None
    )


def test_a_failed_attempt_fails_and_keeps_only_its_search_check() -> None:
    assert score(case(), "failed", None, [CHUNK], None) == Checks(
        1, 1, None, None, None, False
    )


def test_a_failed_attempt_ignores_a_draft() -> None:
    assert score(case(), "failed", draft(), [CHUNK], True) == Checks(
        1, 1, None, None, None, False
    )


def test_an_unknown_verdict_is_unknown_unless_something_else_failed() -> None:
    assert score(case(), "answered", draft(), [CHUNK], None).passed is None
    assert score(case(), "held", draft(), [CHUNK], None).passed is False
    wrong = draft("Above some H2S.")
    assert score(case(), "answered", wrong, [CHUNK], None).passed is False


def test_the_correct_question_gives_the_judge_the_key_and_the_answer() -> None:
    asked = correct_input(case(), draft())
    assert (asked.name, asked.question) == ("correct", CORRECT_Q)
    assert asked.fields == {
        "question": "When is a permit needed?",
        "expected answer": "Above 5% H2S.",
        "answer": "Above 5% H2S.",
    }


def checks(passed: bool | None, **changes: Any) -> Checks:
    values: dict[str, Any] = dict.fromkeys(
        ("search_found", "search_total", "quotes", "facts", "correct")
    )
    return Checks(**values | changes, passed=passed)


PERMIT = case()
FINE = unanswerable(slug="fine")
MANUAL = unanswerable(slug="manual", missing_source="Manual 011")
WEATHER = unanswerable(slug="weather", tags=["off_topic"])
Result = tuple[Case, Outcome, Checks]


def test_each_rate_counts_only_its_own_attempts() -> None:
    results: list[Result] = [
        (PERMIT, "answered", checks(True, search_found=1, search_total=1, quotes=True)),
        (PERMIT, "held", checks(False, search_found=1, search_total=2, quotes=False)),
        (PERMIT, "error", checks(None)),
        (FINE, "refused", checks(True)),
    ]
    summed = totals(results)
    assert (summed.answers, summed.refusals, summed.off_topic) == (
        (1, 2),
        (1, 1),
        (0, 0),
    )
    assert (summed.search, summed.quotes, summed.coverage) == ((1, 2), (1, 2), (2, 2))
    assert summed.outcomes == {"answered": 1, "held": 1, "refused": 1, "error": 1}


def test_a_missing_source_case_counts_in_refusals_and_lowers_coverage() -> None:
    results: list[Result] = [
        (PERMIT, "answered", checks(True)),
        (FINE, "refused", checks(True)),
        (MANUAL, "answered", checks(False)),
        (MANUAL, "refused", checks(True)),
    ]
    summed = totals(results)
    assert (summed.refusals, summed.coverage) == ((2, 3), (2, 3))


def test_off_topic_cases_count_only_in_their_own_refusal_rate() -> None:
    results: list[Result] = [
        (PERMIT, "answered", checks(True)),
        (FINE, "refused", checks(False)),
        (MANUAL, "refused", checks(True)),
    ]
    before = totals(results)
    after = totals(
        [
            *results,
            (WEATHER, "refused", checks(True)),
            (WEATHER, "answered", checks(False)),
        ]
    )
    assert after.off_topic == (1, 2)
    assert (after.answers, after.refusals, after.coverage) == (
        before.answers,
        before.refusals,
        before.coverage,
    )
