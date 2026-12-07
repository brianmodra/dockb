"""Tests for the word frequency report's names: what is one, and whose it is."""

import pytest

from dockb.models.chapter import Chapter, Gender
from dockb.services.name_frequency import NameRow, count_names, mark_names
from dockb.services.word_frequency import FrequencyToken, Word, read_words


def _character(  # pylint: disable=too-many-arguments
    title: str,
    first: str = "",
    last: str = "",
    *,
    nicknames: tuple[str, ...] = (),
    middle: tuple[str, ...] = (),
    gender: Gender | None = None,
) -> Chapter:
    return Chapter(
        id=title.lower(),
        title=title,
        category="Character",
        first_name=first,
        surname=last,
        nicknames=list(nicknames),
        middle_names=list(middle),
        gender=gender,
    )


NORA = _character("Nora", "Nora", "Finch", gender="female")
OWEN = _character("Owen", "Owen", "Finch", middle=("Rhys",), nicknames=("Wren",), gender="male")
HUGO = _character("Hugo", "Hugo", "Finch", gender="male")
WILL = _character("Will", "Will", "Marsh", gender="male")


def _read(text: str, tags: dict[str, str], links: dict[str, str]) -> list[Word]:
    """*text* as one token per space-separated piece; a capitalised piece is a proper noun unless *tags* says otherwise."""
    tokens = []
    for piece in text.split(" "):
        bare = piece.strip(".,!?“”")
        tag = tags.get(bare, "PROPN" if bare[:1].isupper() else "NOUN")
        tokens.append(FrequencyToken(piece, " ", tag, links.get(bare)))
    return read_words(tokens)


def _names(text: str, *characters: Chapter, tags: dict[str, str] | None = None) -> list[str]:
    sentences = [_read(sentence, tags or {}, {}) for sentence in text.split("|")]
    mark_names(sentences, characters)
    return [word.text for sentence in sentences for word in sentence if word.is_name]


def _rows(text: str, *characters: Chapter, links: dict[str, str] | None = None) -> list[NameRow]:
    """The rows of a document that says *text* twice."""
    sentences = [_read(text, {}, links or {}) for _ in range(2)]
    mark_names(sentences, characters)
    return count_names(sentences, characters)


def _owners(text: str, *characters: Chapter, links: dict[str, str] | None = None) -> list[tuple[str, str | None]]:
    return [(row.name, row.character_id) for row in _rows(text, *characters, links=links)]


class TestMarkNames:
    """Which words are names."""

    def test_finds_a_characters_names_however_rare(self) -> None:
        assert _names("then Nora met Wren and Rhys and Marsh", NORA, OWEN, WILL) == ["Nora", "Wren", "Rhys", "Marsh"]

    def test_finds_people_and_places_without_any_character_sheet(self) -> None:
        assert _names("then Grimes left|to Grimes in Oslo|from Oslo|Grimes ran") == ["Grimes", "Grimes", "Oslo", "Oslo", "Grimes"]

    def test_the_full_stop_of_a_title_does_not_start_a_sentence(self) -> None:
        assert _names("saw Mr. Grimes|saw Mr. Grimes") == ["Mr", "Grimes", "Mr", "Grimes"]

    def test_one_capital_is_not_enough_without_a_sheet(self) -> None:
        assert not _names("then Grimes left")

    def test_a_word_also_written_in_lower_case_is_not_a_name(self) -> None:
        assert not _names("my Dad|my Dad|my dad|my dad")

    def test_a_capitalised_word_that_is_not_a_proper_noun_is_not_a_name(self) -> None:
        assert not _names("an Italian car|an Italian car", tags={"Italian": "ADJ"})

    def test_the_tag_of_a_word_with_an_apostrophe_is_not_asked(self) -> None:
        assert _names("then O’Shea|then O’Shea", tags={"O’Shea": "NOUN"}) == ["O’Shea", "O’Shea"]

    @pytest.mark.parametrize("word", ["GPS", "Tuesday", "March", "I", "I’m"])
    def test_abbreviations_dates_and_i_are_not_names(self, word: str) -> None:
        assert not _names(f"then {word} went|then {word} went")

    def test_a_possessive_is_the_name(self) -> None:
        assert _names("then Nora’s hat", NORA) == ["Nora’s"]

    def test_a_name_that_is_a_word_needs_its_capital(self) -> None:
        assert _names("then Will said he will go", WILL) == ["Will"]

    def test_at_a_sentence_start_the_tag_tells_the_name_from_the_word(self) -> None:
        text = "Will you go|they will|we will"
        assert not _names(text, WILL, tags={"Will": "AUX"})
        assert _names(text, WILL) == ["Will"]

    def test_a_shouted_word_is_not_the_name(self) -> None:
        assert not _names("you WILL go|they will", WILL, tags={"WILL": "AUX"})

    def test_the_small_words_of_a_nickname_are_not_names(self) -> None:
        boss = _character("Boss", "Ann", "Lee", nicknames=("The Duke of York",))
        assert _names("then The Duke Of York", boss) == ["Duke", "York"]

    def test_a_title_is_part_of_the_name_after_it(self) -> None:
        assert _names("then Mr. Finch saw Uncle Owen", OWEN) == ["Mr", "Finch", "Uncle", "Owen"]
        assert not _names("my Uncle left|my Uncle left", OWEN)


class TestCountNames:
    """Whose each name is."""

    def test_groups_every_name_of_a_character(self) -> None:
        (row,) = _rows("then Wren, Owen, Owen Finch, Owen Rhys Finch and Owen", OWEN, NORA)
        assert (row.name, row.character_id, row.count) == ("Owen", "owen", 10)
        assert {form.text: form.count for form in row.forms} == {"Owen": 4, "Owen Finch": 2, "Owen Rhys Finch": 2, "Wren": 2}

    @pytest.mark.parametrize("name", ["Owen Finch", "Wren Finch", "Rhys Finch", "Owen Rhys Finch"])
    def test_a_given_name_with_the_surname_is_that_character(self, name: str) -> None:
        finch = _character("Other", "Ada", "Stone", nicknames=("Finch",))
        assert _owners(f"then {name} left", finch, NORA, OWEN) == [("Owen", "owen")]

    def test_the_article_of_a_nickname_may_be_left_out(self) -> None:
        boss = _character("Boss", "Ann", "Lee", nicknames=("The Duke", "The "))
        assert _owners("then the Duke left", boss) == [("Boss", "boss")]

    def test_a_surname_after_an_unknown_first_name_is_somebody_else(self) -> None:
        assert _owners("then Zelda Finch left", OWEN) == [("Zelda Finch", None)]

    @pytest.mark.parametrize(
        ("title", "owner"), [("Miss", "nora"), ("Mrs.", "nora"), ("Ms", "nora"), ("Mr", "owen"), ("Mr.", "owen"), ("Uncle", "owen")]
    )
    def test_a_title_picks_the_gender_even_over_a_nickname(self, title: str, owner: str) -> None:
        owen = _character("Owen", "Owen", "Finch", nicknames=("Finch",), gender="male")
        (row,) = _rows(f"then {title} Finch left", owen, NORA)
        assert row.character_id == owner
        assert row.forms[0].text == f"{title} Finch"

    def test_a_title_no_character_fits_is_somebody_else(self) -> None:
        assert _owners("then Miss Marsh left", WILL) == [("Miss Marsh", None)]

    def test_a_title_cannot_decide_without_the_gender(self) -> None:
        unknown = _character("Ezra", "Ezra", "Finch")
        assert _owners("then Mr Finch left", unknown, NORA) == [("Ezra", "ezra")]
        assert _owners("then Mr Finch left", unknown, OWEN) == [("Finch", None)]

    def test_a_title_before_a_first_name_changes_nothing(self) -> None:
        (row,) = _rows("then Miss Nora left", NORA)
        assert (row.character_id, row.forms[0].text) == ("nora", "Nora")

    def test_a_nickname_wins_over_a_surname(self) -> None:
        owen = _character("Owen", "Owen", "Finch", nicknames=("Finch",))
        assert _owners("then Finch left", NORA, owen) == [("Owen", "owen")]

    def test_a_shared_surname_goes_where_the_stored_link_points(self) -> None:
        assert _owners("then Finch left", NORA, OWEN, links={"Finch": "owen"}) == [("Owen", "owen")]

    def test_a_shared_surname_without_a_link_has_its_own_row(self) -> None:
        assert _owners("then Finch left", NORA, OWEN) == [("Finch", None)]

    def test_a_link_cannot_undo_what_the_title_ruled_out(self) -> None:
        assert _owners("then Mr Finch left", NORA, OWEN, HUGO, links={"Finch": "nora"}) == [("Finch", None)]
        assert _owners("then Mr Finch left", NORA, OWEN, HUGO, links={"Finch": "hugo"}) == [("Hugo", "hugo")]

    def test_ignores_accents_hyphens_and_the_kind_of_apostrophe(self) -> None:
        jon = _character("Jón", "Jón", "O'Shea", nicknames=("Jo-jo",))
        assert _owners("then Jon met O’Shea and Jo-jo and Jón O’Shea", jon) == [("Jón", "jón")]

    def test_a_possessive_counts_as_the_name_and_ends_it(self) -> None:
        nora, owen = sorted(_rows("then Nora’s Owen left", NORA, OWEN), key=lambda row: row.name)
        assert (nora.forms[0].text, owen.forms[0].text) == ("Nora", "Owen")

    def test_names_between_commas_are_two_names(self) -> None:
        assert sorted(_owners("then Nora, Finch left", NORA)) == [("Nora", "nora")]
        assert _rows("then Nora, Finch left", NORA)[0].count == 4

    def test_without_character_sheets_each_name_is_its_own_row(self) -> None:
        assert _owners("then Kiral met Grimes") == [("Grimes", None), ("Kiral", None)]

    def test_lists_the_most_frequent_first_and_leaves_out_what_occurs_once(self) -> None:
        sentences = [_read(text, {}, {}) for text in ("then Nora", "then Will", "then Will", "then Hugo", "then Hugo", "then Hugo")]
        mark_names(sentences, [NORA, WILL, HUGO])
        assert [(row.name, row.count) for row in count_names(sentences, [NORA, WILL, HUGO])] == [("Hugo", 3), ("Will", 2)]
