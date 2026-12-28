"""Which character an id, a title or a name refers to."""

from typing import Any

import pytest

from dockb.services.character_references import (
    AmbiguousCharacterError,
    UnknownCharacterError,
    characters_matching,
    characters_named,
    resolve_character,
)


def _character(character_id: str, title: str, **names: Any) -> dict[str, Any]:
    return {"id": character_id, "title": title, "first_name": "", "middle_names": [], "surname": "", "nicknames": [], **names}


_TOBIAS = _character(
    "k1", "The Detective", first_name="Tobías", middle_names=["Jan", "Emil"], surname="Karakas-Holt", nicknames=["Tobi", "Old Man"]
)
_NORA = _character("k2", "Nora", first_name="Nora", surname="Karakas-Holt")
_DIRECTORY = [_TOBIAS, _NORA]


@pytest.mark.parametrize(
    "name",
    ["tobi", "OLD MAN", "Tobias", "Tobías", "Tobias Karakas Holt", "Tobias Jan Emil Karakas-Holt", "  tobias   karakas-holt "],
)
def test_a_nickname_first_name_or_full_name_fits(name: str) -> None:
    assert characters_named(_DIRECTORY, name) == [_TOBIAS]


def test_a_surname_fits_everybody_who_has_it() -> None:
    assert characters_named(_DIRECTORY, "karakas holt") == [_TOBIAS, _NORA]


@pytest.mark.parametrize(
    "name",
    ["", "  ", "Tob", "Karakas", "Jan", "Tobias Jan", "Tobias Jan Karakas-Holt", "Holt Tobias", "The Detective"],
)
def test_part_of_a_name_or_a_title_does_not_fit(name: str) -> None:
    assert characters_named(_DIRECTORY, name) == []


def test_a_character_with_no_names_fits_nothing() -> None:
    assert characters_named([_character("k3", "Stranger")], "") == []


def test_an_id_is_tried_before_a_title_and_a_title_before_a_name() -> None:
    has_the_id = _character("nora", "Somebody")
    has_the_title = _character("k5", "Nora")
    has_the_name = _character("k6", "Someone else", first_name="Nora")

    assert resolve_character([has_the_name, has_the_title, has_the_id], "nora") is has_the_id
    assert resolve_character([has_the_name, has_the_title], "nora") is has_the_title
    assert resolve_character([has_the_name], "nora") is has_the_name


def test_a_name_that_fits_several_characters_is_refused_with_all_of_them() -> None:
    with pytest.raises(AmbiguousCharacterError) as raised:
        resolve_character(_DIRECTORY, "Karakas-Holt")

    assert raised.value.characters == [_TOBIAS, _NORA]


@pytest.mark.parametrize("reference", ["Nobody", "", " "])
def test_a_reference_to_nobody_is_refused(reference: str) -> None:
    with pytest.raises(UnknownCharacterError):
        resolve_character(_DIRECTORY, reference)


def test_a_search_answers_a_title_and_a_name_that_fit_together() -> None:
    has_the_title = _character("k5", "Nora")
    has_the_name = _character("k6", "Someone else", first_name="Nóra")
    has_neither = _character("k7", "Omar")

    assert characters_matching([has_the_name, has_neither, has_the_title], "nora") == [has_the_name, has_the_title]
    assert characters_matching([has_the_name, has_neither, has_the_title], "k7") == [has_neither]
    assert characters_matching([has_the_name, has_neither, has_the_title], "Nobody") == []


def test_a_blank_reference_is_nobody_even_when_a_character_has_no_title() -> None:
    untitled = _character("k8", "")

    assert characters_matching([untitled], "") == []
    with pytest.raises(UnknownCharacterError):
        resolve_character([untitled], "")
