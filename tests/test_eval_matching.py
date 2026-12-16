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
        ("500 metres away", "500 m", True),
        ("500 metre limit", "500 m", True),
        ("500 meters away", "500 m", True),
        ("500 meter limit", "500 m", True),
        ("500metres away", "500 m", True),
        ("500m away", "500 m", True),
        ("a 500-metre radius", "500 m", True),
        ("a 500‑meter radius", "500 m", True),
        ("a 500-m radius", "500 m", True),
        ("500 m away", "500 metres", True),
        ("500 m away", "500-metre", True),
        ("2 500 metres away", "2,500 m", True),
        ("500 m3", "500 m", False),
        ("500 m³", "500 m", False),
        ("500m3", "500 m", False),
        ("500 cubic metres", "500 m", False),
        ("500 m²", "500 m", False),
        ("500 square metres", "500 m", False),
        ("500 mm", "500 m", False),
        ("500 km", "500 m", False),
        ("2 500 m", "500 m", False),
        ("2 500 metres", "500 m", False),
        ("2,500-metre", "500 m", False),
        ("2 500m", "500 m", False),
        ("a gas meter", "a gas m", False),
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
        ("16 900 m³/day", "900 m3/day", False),
        ("the fine is $55 000", "$55,000", True),
        ("10,000 ppm", "10 000 ppm", True),
        ("in 2025 100 wells flared", "100 wells", True),
        ("Directive 060 500 m away", "500 m", True),
        ("10 0000 wells", "100000 wells", False),
        ("a fine of Cdn$10,000", "$", True),
        ("5-20 °C", "-20 °C", False),
        ("at -20 °C", "-20 °C", True),
        ("Petrinex™ reports", "Petrinex", True),
        ("within 1½ km", "2 km", False),
        ("within 1½ km", "1½ km", True),
    ],
)
def test_an_entry_is_found_by_meaning_not_spelling(
    text: str, entry: str, expected: bool
) -> None:
    assert contains(text, entry) is expected


def test_an_entry_with_nothing_to_look_for_is_never_found() -> None:
    assert not contains("anything", " ­ ")
