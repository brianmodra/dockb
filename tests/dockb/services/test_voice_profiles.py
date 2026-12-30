"""Tests for the words that scores are turned into, and for which lines are said to waver."""

from __future__ import annotations

import re

import pytest

from dockb.services.voice_profiles import CastVoices, ScoredLine
from dockb.services.voice_qualities import QUALITIES
from dockb.services.voice_scoring import SpokenLine


def _lines(who: str, count: int, text: str = "Come over here now", **scores: int) -> list[ScoredLine]:
    values = tuple(scores.get(quality, 0) for quality in QUALITIES)
    return [ScoredLine(SpokenLine(f"{who}-{id(values)}-{n}", text, "c1", "p1", who, who.title()), values) for n in range(count)]


def _plain_cast() -> list[ScoredLine]:
    return _lines("oke", 100) + _lines("ida", 100)


def _describe(lines: list[ScoredLine], who: str = "mara") -> str:
    return CastVoices(lines).describe(who, who.title())


def _wavering(lines: list[ScoredLine]) -> list[str]:
    return [found.note for found in CastVoices(lines).wavering_lines("mara")]


@pytest.mark.parametrize(("score", "words"), [(5, "far more polite"), (2, "far more polite"), (1, " more polite")])
def test_the_size_of_a_gap_is_put_into_words(score: int, words: str) -> None:
    assert words in _describe(_plain_cast() + _lines("mara", 100, polite=score))


def test_a_small_gap_is_a_little() -> None:
    mara = _lines("mara", 95) + _lines("mara", 5, polite=1)

    assert "a little more polite" in _describe(_plain_cast() + mara)


def test_a_few_strong_lines_make_a_voice_that_an_average_would_hide() -> None:
    mara = _lines("mara", 90) + _lines("mara", 10, joking=5)

    assert "far more joking" in _describe(_plain_cast() + mara)


def test_one_odd_line_does_not_make_a_voice() -> None:
    assert "joking" not in _describe(_plain_cast() + _lines("mara", 99) + _lines("mara", 1, joking=5))


def test_what_a_character_shows_less_than_the_others_is_said() -> None:
    others = _lines("oke", 100, slangy=2) + _lines("ida", 100, slangy=2)

    assert "far less slangy" in _describe(others + _lines("mara", 100))


def test_every_character_has_one_vote_however_much_they_speak() -> None:
    cast = _lines("oke", 5_000, polite=4) + _lines("ida", 100) + _lines("una", 100) + _lines("tam", 100)

    assert " more polite" in _describe(cast + _lines("mara", 100, polite=2))


def test_a_minor_character_does_not_set_the_standard() -> None:
    cast = _plain_cast() + _lines("tam", 79, polite=5)

    assert "far more polite" in _describe(cast + _lines("mara", 100, polite=2))


def test_the_whole_sentence_puts_the_largest_differences_first() -> None:
    others = [line for who in ("oke", "ida") for line in _lines(who, 100, slangy=1, regional=2)]

    assert _describe(others + _lines("mara", 100, polite=1, commanding=4)) == (
        "Compared with the other main characters, Mara is far more commanding, more polite, but far less regional, less slangy."
    )


def test_a_voice_like_the_others_is_said_to_be_so() -> None:
    assert _describe(_plain_cast() + _lines("mara", 100)) == "Mara speaks much like the other main characters."


@pytest.mark.parametrize("who", ["mara", "oke"])
def test_a_description_holds_no_numbers(who: str) -> None:
    text = _describe(_plain_cast() + _lines("mara", 70, foreign=4, blunt=3) + _lines("mara", 60), who)

    assert not re.search(r"\d", text)


def test_a_style_that_comes_and_goes_is_said_to_waver() -> None:
    mara = _lines("mara", 30, foreign=4) + _lines("mara", 70)

    assert "The voice wavers: foreign in many lines, and not at all in most." in _describe(_plain_cast() + mara)


def test_a_style_that_is_always_there_does_not_waver() -> None:
    assert "wavers" not in _describe(_plain_cast() + _lines("mara", 100, foreign=4))


def test_manner_may_come_and_go() -> None:
    mara = _lines("mara", 30, commanding=4) + _lines("mara", 70)

    assert "wavers" not in _describe(_plain_cast() + mara)


def test_long_words_are_counted_without_names() -> None:
    others = _lines("oke", 100, "A long word is something") + _lines("ida", 100, "A long word is something")
    names = _lines("mara", 100, "The Wellington Stephanie are here")

    assert "Mara uses more long words." in _describe(others + _lines("mara", 100, "The recognised recipients are here"))
    assert "more long words" not in _describe(_plain_cast() + names)


@pytest.mark.parametrize("apostrophe", ["'", "’"])
def test_a_character_who_seldom_contracts_is_told_from_one_who_does(apostrophe: str) -> None:
    contracting = [line for who in ("oke", "ida") for line in _lines(who, 100, f"We don{apostrophe}t know him")]

    assert "Mara rarely contracts words." in _describe(contracting + _lines("mara", 100, "We do not know him"))
    assert "contracts" not in _describe(contracting + _lines("mara", 100, f"We don{apostrophe}t know him"))


def test_a_character_with_no_chance_to_contract_is_not_said_to_avoid_it() -> None:
    assert "contracts" not in _describe(_plain_cast() + _lines("mara", 100))


def test_without_two_others_to_compare_with_the_voice_is_described_on_its_own() -> None:
    mara = _lines("mara", 40, commanding=4) + _lines("mara", 20, polite=3) + _lines("mara", 40)

    assert _describe(_lines("oke", 100) + mara) == (
        "Too few characters have been analysed to compare Mara with. On their own, their lines are often commanding and sometimes polite."
    )


def test_a_character_with_too_few_lines_to_compare_is_described_on_their_own() -> None:
    assert _describe(_plain_cast() + _lines("mara", 79, polite=3)) == (
        "Mara has too few lines to compare with the other characters. On their own, their lines are usually polite."
    )


def test_a_voice_on_its_own_with_nothing_to_say_about_it() -> None:
    assert _describe(_lines("mara", 40)).endswith("On their own, no quality stands out in their lines.")


@pytest.mark.parametrize("count", [0, 29])
def test_a_character_with_hardly_any_lines_is_not_described(count: int) -> None:
    assert _describe(_plain_cast() + _lines("mara", count, polite=5)) == "Mara has too few lines to describe."


@pytest.mark.parametrize(("rare", "marked"), [(2, 2), (3, 0)])
def test_a_line_wavers_when_at_most_two_in_a_hundred_show_its_quality(rare: int, marked: int) -> None:
    assert len(_wavering(_lines("mara", 100 - rare) + _lines("mara", rare, slangy=3))) == marked


@pytest.mark.parametrize(("others", "marked"), [(49, 1), (48, 0)])
def test_a_single_line_wavers_only_among_fifty(others: int, marked: int) -> None:
    assert len(_wavering(_lines("mara", others) + _lines("mara", 1, slangy=5))) == marked


def test_a_score_of_two_does_not_show_a_quality() -> None:
    assert not _wavering(_lines("mara", 99) + _lines("mara", 1, slangy=2))


@pytest.mark.parametrize("quality", QUALITIES)
def test_only_the_qualities_that_can_mark_a_line_do(quality: str) -> None:
    marked = _wavering(_lines("mara", 99) + _lines("mara", 1, **{quality: 5}))

    assert len(marked) == (0 if quality in ("active", "joking", "blunt") else 1)


def test_the_note_names_every_quality_that_is_rare_and_no_other() -> None:
    lines = _lines("mara", 99, polite=4) + _lines("mara", 1, polite=4, slangy=3, regional=5, joking=5)

    assert _wavering(lines) == ["More slangy and regional than Mara almost ever is."]


def test_the_marked_line_is_the_one_found_and_not_another_speakers() -> None:
    odd = _lines("mara", 1, formal=4)
    found = CastVoices(_lines("mara", 99) + odd + _lines("oke", 99) + _lines("oke", 1, formal=4)).wavering_lines("mara")

    assert [waver.line for waver in found] == [odd[0].line]


def test_a_character_nobody_knows_has_no_wavering_lines() -> None:
    assert not CastVoices([]).wavering_lines("mara")
