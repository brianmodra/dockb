"""Tests for finding a quote that opens inside an open quotation of the same kind."""

from __future__ import annotations

import pytest

from dockb.services.nested_quotes import nested_double_quotes, nested_single_quotes


def _flagged(text: str) -> list[str]:
    return [text[start:end] for start, end in nested_double_quotes(text)]


@pytest.mark.parametrize(
    "text",
    [
        "He left without a word.",
        "“Go away,” she said.",
        "“Go away,” she said, “and do not come back.”",
        "“I know.” She smiled. “You do?”",
        '"Go away," she said, "and do not come back."',
        "“Wait…” he said. “…no.”",
        "“Stop!”—he raised a hand—“now.”",
        "She turned to him, “Fedele, what does ‘Caffè Della Fede’ mean?”",
        "“I am too.\nThere is a place near the Uni.”",
        "“It is a nice day.",
    ],
)
def test_dialogue_without_a_quote_inside_a_quote_is_not_flagged(text: str) -> None:
    assert not nested_double_quotes(text)


def test_double_quotes_inside_a_quotation_are_flagged_whatever_their_shape() -> None:
    text = "“I am too.\nThere is a place called ”Caffè Della Fede“ near the Uni.”"

    assert _flagged(text) == ["”Caffè Della Fede“"]


def test_correctly_shaped_double_quotes_inside_a_quotation_are_flagged() -> None:
    text = "“There is a place called “Caffè Della Fede” near the Uni.”"

    assert _flagged(text) == ["“Caffè Della Fede”"]


def test_a_quotation_left_open_before_another_opens_is_flagged() -> None:
    text = "“PNR again past half way.\nThen Beamish Depot, again, the pilot used the term, ”PNR”."

    assert _flagged(text) == ["”PNR”"]


def test_straight_double_quotes_inside_a_quotation_are_flagged() -> None:
    text = '"He said "never" to me," she said.'

    assert _flagged(text) == ['"never"']


def test_an_inner_quote_that_never_closes_flags_only_its_opening_mark() -> None:
    text = "“He said “never to me."

    assert nested_double_quotes(text) == [(9, 10)]


def test_each_quote_opened_inside_the_same_quotation_is_flagged() -> None:
    text = "“She said “yes” and then “no” to me.”"

    assert _flagged(text) == ["“yes”", "“no”"]


def test_a_quote_after_an_opening_bracket_opens() -> None:
    text = "“The sign (“Keep out”) was new.”"

    assert _flagged(text) == ["“Keep out”"]


def test_a_quote_with_space_on_both_sides_closes_an_open_quotation() -> None:
    text = "“Hello “ and then “Yes.”"

    assert not nested_double_quotes(text)


def test_a_quote_with_space_on_both_sides_opens_when_no_quotation_is_open() -> None:
    text = "He said “ and then “Yes.”"

    assert _flagged(text) == ["“Yes.”"]


@pytest.mark.parametrize(
    "text",
    [
        "He left without a word.",
        "'Go away,' she said, 'and don't come back.'",
        "‘I know.’ She smiled. ‘You do?’",
        "'The dogs' bowl is empty,' she said.",
        "'Tell 'em about the '90s,' he said.",
        "'He said \"never\" to me,' she said.",
        "The 'safe' house and the 'other' one.",
        "'It is a nice day.",
        "‘I am too.\nThere is a place near the Uni.’",
    ],
)
def test_single_quoted_dialogue_without_a_single_quote_inside_it_is_not_flagged(text: str) -> None:
    assert not nested_single_quotes(text)


@pytest.mark.parametrize(
    ("text", "flagged"),
    [
        ("'He said 'never' to me,' she said.", ["'never'"]),
        ("‘He said ‘never’ to me,’ she said.", ["‘never’"]),
        ("'She said 'yes' and then 'no' to me.'", ["'yes'"]),
        ("'She said 'yes.' and left,' he said.", ["'yes.'"]),
        ("'Go home. 'Never,' she said.", ["'Never,'"]),
        ("'He said 'never to me.", ["'"]),
        ("'He said 'no' to me,' she said. 'I said 'yes' to him.'", ["'no'", "'yes'"]),
    ],
)
def test_a_single_quote_opened_inside_single_quoted_dialogue_is_flagged(text: str, flagged: list[str]) -> None:
    assert [text[start:end] for start, end in nested_single_quotes(text)] == flagged
