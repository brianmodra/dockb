"""Tests for tidying ellipses."""

from __future__ import annotations

import pytest

from dockb.models.formatting import FormatRun, Style
from dockb.services.ellipses import tidy_ellipses


@pytest.mark.parametrize(
    ("text", "tidied"),
    [
        ("to get away ... fuel", "to get away … fuel"),
        ("did not see it...a plane", "did not see it … a plane"),
        ("Unless... they hid.", "Unless … they hid."),
        ("one   ...   two", "one … two"),
        ("one…two", "one … two"),
        ("one .. two .... three", "one .. two .... three"),
        ("one ... ... two", "one … … two"),
        ("one … ... two", "one … … two"),
        ("The end ...", "The end …"),
        ("... child of Italy", "… child of Italy"),
        ("“Er ...” he said", "“Er …” he said"),
        ("“Er... ” he said", "“Er …” he said"),
        ('"Er ... " he said', '"Er …" he said'),
        ('He paused ... "Er', 'He paused … "Er'),
        ("He paused...“Er.”", "He paused … “Er.”"),
        ("“No.”... He left", "“No.” … He left"),
        ("“...and then", "“… and then"),
        ('"... and then"', '"… and then"'),
        ("“He said ‘wait...’ twice”", "“He said ‘wait …’ twice”"),
        ("and ...’twas", "and … ’twas"),
        ("‘...wait’", "‘… wait’"),
        ("'Er... ' he said", "'Er …' he said"),
        ("He paused...'Er.'", "He paused … 'Er.'"),
        ("the dogs'...and", "the dogs' … and"),
        ("She called—'...wait!'", "She called—'… wait!'"),
        ("He left ('...bye')", "He left ('… bye')"),
        ("Mordecai ...?", "Mordecai …?"),
        ("(and so on ...)", "(and so on …)"),
        ("He left ...\nShe stayed.", "He left …\nShe stayed."),
        ("He left.\n...She stayed.", "He left.\n… She stayed."),
        ("He left ...\\\nShe stayed.", "He left …\\\nShe stayed."),
    ],
)
def test_an_ellipsis_is_one_character_spaced_by_what_is_beside_it(text: str, tidied: str) -> None:
    assert tidy_ellipses(text, [])[0] == tidied
    assert tidy_ellipses(tidied, [])[0] == tidied


@pytest.mark.parametrize(
    ("text", "formatted", "still_formatted"),
    [
        ("it...a plane", "it", "it"),
        ("it...a plane", "...a", "… a"),
        ("it...a plane", "a plane", "a plane"),
        ("How ... did he ... go", "go", "go"),
        ("it ... go", "it ... go", "it … go"),
    ],
)
def test_formatting_stays_on_the_same_words(text: str, formatted: str, still_formatted: str) -> None:
    start = text.index(formatted)

    tidied, runs = tidy_ellipses(text, [FormatRun(start, start + len(formatted), Style.ITALIC)])

    assert [(tidied[run.start : run.end], run.style) for run in runs] == [(still_formatted, Style.ITALIC)]


def test_formatting_of_dropped_whitespace_alone_is_dropped() -> None:
    assert tidy_ellipses("one   ... two", [FormatRun(4, 5, Style.ITALIC)]) == ("one … two", [])


def test_formatting_beside_a_tidy_ellipsis_is_untouched() -> None:
    runs = [FormatRun(0, 4, Style.ITALIC)]

    assert tidy_ellipses("one … two", runs) == ("one … two", runs)
