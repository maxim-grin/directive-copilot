"""The shape of an answer: a short first paragraph, then details."""

from copilot.evals.shape import (
    MAX_SHORT_WORDS,
    first_paragraph,
    jargon_in,
    short_words,
)


def test_a_blank_line_made_of_spaces_ends_the_first_paragraph() -> None:
    assert first_paragraph("Short.\n  \t\nDetails.") == ("Short.", True)


def test_a_windows_blank_line_ends_the_first_paragraph() -> None:
    assert first_paragraph("Short.\r\n\r\nDetails.") == ("Short.", True)


def test_an_answer_without_a_blank_line_has_no_details() -> None:
    assert first_paragraph("One line\nstill the same paragraph.") == (
        "One line\nstill the same paragraph.",
        False,
    )


def test_forty_words_are_not_over_and_forty_one_are() -> None:
    assert MAX_SHORT_WORDS == 40
    assert short_words(" ".join(["word"] * 40) + "\n\nDetails.") <= MAX_SHORT_WORDS
    assert short_words(" ".join(["word"] * 41)) > MAX_SHORT_WORDS


def test_jargon_is_found_in_the_first_paragraph_only() -> None:
    answer = "Ask the licensee about the Lahee class.\n\nThe AAAQO is 10 mol/kmol."
    assert jargon_in(answer) == ["lahee", "licensee"]


def test_jargon_matches_whatever_the_case() -> None:
    assert jargon_in("The AAAQO and MOL/KMOL.") == ["aaaqo", "mol/kmol"]


def test_a_plural_licensees_counts_and_a_volume_without_words_counts() -> None:
    assert jargon_in("Licensees flare 50 10^3 m^3 at most.") == [
        "10³ m³",
        "licensee",
    ]


def test_an_answer_with_no_jargon_has_none() -> None:
    assert jargon_in("You can call the AER field centre.") == []


def test_a_number_ending_in_10_then_3_m3_is_not_a_volume_in_thousands() -> None:
    assert jargon_in("The well is at 2103 m3 depth.") == []
