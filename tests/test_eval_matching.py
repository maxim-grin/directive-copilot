"""Finding a fact in an answer whatever way its number or unit is written."""

import pytest

from copilot.evals.matching import contains


@pytest.mark.parametrize(
    ("text", "entry", "expected"),
    [
        ("over 15% H2S", "5%", False),
        ("over 1.5% H2S", "5%", False),
        ("over 5% H2S", "5%", True),
        ("over 5 per cent H₂S", "5% H2S", True),
        ("over 5 percent", "5 %", True),
        ("a percentage", "%", False),
        ("a fine of $10,000", "$", True),
        ("a fine of $10,000", "$10000", True),
        ("a fine of $10,000", "$10", False),
        ("a fine of $1,234,567", "1234567", True),
        ("2 000 m³ a month", "2,000 m3", True),
        ("2 000 m³ a month", "2000 m3", True),
        ("900 cubic metres", "900 m3", True),
        ("one cubic meter", "one m3", True),
        ("900m3", "900 m3", True),
        ("within 3 kilometres", "3 km", True),
        ("1900 m3", "900 m3", False),
        ("1,900 m3", "900 m3", False),
        ("900 m3", "900 m", False),
        ("10^3 m^3", "10³ m³", True),
        ("see 3.3.2.1", "3.3.2", False),
        ("see 3.3.2.", "3.3.2", True),
        ("Directives 017,060", "017", True),
        ("call 1-800-222-6514.", "1-800-222-6514", True),
        ("call 1‑800‑222‑6514", "1-800-222-6514", True),
        ("24–72 hours", "24-72 hours", True),
        ("−­Cdn$55 000", "-Cdn$55 000", True),
        ("the licensee’s permit", "licensee's permit", True),
        ("“good neighbour”", '"good neighbour"', True),
        ("the\n AER  Field Centre", "AER field centre", True),
        ("no permits needed", "permit", False),
        ("", "permit", False),
    ],
)
def test_an_entry_is_found_by_meaning_not_spelling(
    text: str, entry: str, expected: bool
) -> None:
    assert contains(text, entry) is expected


def test_an_entry_with_nothing_to_look_for_is_never_found() -> None:
    assert not contains("anything", " ­ ")
