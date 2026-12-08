"""Tests for building the AER directive PDF link."""

import pytest

from copilot.parse import source_url


def test_source_url_builds_the_aer_pdf_link_for_directive_060() -> None:
    assert source_url("060") == (
        "https://static.aer.ca/prd/documents/directives/Directive060.pdf"
    )


def test_source_url_builds_the_aer_pdf_link_for_directive_017() -> None:
    assert source_url("017") == (
        "https://static.aer.ca/prd/documents/directives/Directive017.pdf"
    )


@pytest.mark.parametrize("bad", ["", "   "])
def test_source_url_rejects_a_blank_directive(bad: str) -> None:
    with pytest.raises(ValueError):
        source_url(bad)


@pytest.mark.parametrize("bad", ["060/../x", "06 0", "060\n", "０６０"])
def test_source_url_rejects_a_directive_with_a_slash_or_space(bad: str) -> None:
    with pytest.raises(ValueError):
        source_url(bad)
