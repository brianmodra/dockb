"""Tests for telling single quotation marks from apostrophes."""

from __future__ import annotations

import pytest

from dockb.services.single_quotes import QuoteRole, closing_single_quote, single_quote_roles


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("don't", [QuoteRole.APOSTROPHE]),
        ("don‘t", [QuoteRole.APOSTROPHE]),
        ("’round", [QuoteRole.APOSTROPHE]),
        ("rock 'n roll", [QuoteRole.APOSTROPHE]),
        ("'Twas", [QuoteRole.APOSTROPHE]),
        ("'Twould", [QuoteRole.APOSTROPHE]),
        ("'twere", [QuoteRole.APOSTROPHE]),
        ("'til", [QuoteRole.APOSTROPHE]),
        ("'45", [QuoteRole.APOSTROPHE]),
        ("'round", [QuoteRole.OPENING]),
        ("'nice", [QuoteRole.OPENING]),
        ("'Go,'", [QuoteRole.OPENING, QuoteRole.CLOSING]),
        ("\"'Go,'\"", [QuoteRole.OPENING, QuoteRole.CLOSING]),
        ("wait—' she", [QuoteRole.CLOSING]),
    ],
)
def test_each_mark_gets_its_role(text: str, expected: list[QuoteRole]) -> None:
    assert list(single_quote_roles(text).values()) == expected


def test_a_mark_with_space_on_both_sides_has_no_role() -> None:
    assert not single_quote_roles("one ' two")


def test_a_mark_before_closing_punctuation_does_not_open_a_quote() -> None:
    assert not single_quote_roles("one ', two")


def test_a_sentence_boundary_counts_as_a_space() -> None:
    text = "'Not now.''Go.'"

    assert single_quote_roles(text, {10}) == {
        0: QuoteRole.OPENING,
        9: QuoteRole.CLOSING,
        10: QuoteRole.OPENING,
        14: QuoteRole.CLOSING,
    }


def test_a_closing_mark_split_into_the_next_sentence_still_closes() -> None:
    assert single_quote_roles("'Go.' he said", {4})[4] is QuoteRole.CLOSING


def test_the_first_mark_after_punctuation_closes_the_quote() -> None:
    text = "'The dogs' bowl,' she said, 'is empty.'"

    assert closing_single_quote(text, single_quote_roles(text), 0) == text.index(",'") + 1


def test_a_mark_after_a_letter_closes_the_quote_when_another_quote_opens_first() -> None:
    text = "'safe' and 'sound,'"

    assert closing_single_quote(text, single_quote_roles(text), 0) == 5


def test_nothing_closes_an_unfinished_quote() -> None:
    text = "'Go home, she said."

    assert closing_single_quote(text, single_quote_roles(text), 0) is None
