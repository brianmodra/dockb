"""The names of a document, counted and grouped by character, as README_word_frequency.md specifies."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import pairwise

from dockb.models.chapter import Chapter, Gender, folded_name_words
from dockb.models.token import POS
from dockb.services.word_frequency import (
    ABBREVIATED_TITLES,
    LIST_LENGTH,
    MINIMUM_COUNT,
    Entry,
    Word,
    is_capitalised,
    usually_capitalised,
    word_key,
)

_TITLE_GENDERS: dict[str, Gender] = {
    **dict.fromkeys(("mr", "sir", "lord", "uncle", "father", "brother", "king", "prince"), "male"),
    **dict.fromkeys(("mrs", "ms", "miss", "madam", "lady", "aunt", "auntie", "aunty", "mother", "sister", "queen", "princess"), "female"),
}
_TITLES_OF_ANY_GENDER = frozenset("""
    doctor professor captain sergeant constable officer detective inspector superintendent lieutenant major colonel general
    corporal private agent judge reverend
""".split())
_TITLES = _TITLE_GENDERS.keys() | _TITLES_OF_ANY_GENDER | ABBREVIATED_TITLES
_DATES = frozenset("""
    monday tuesday wednesday thursday friday saturday sunday
    january february march april may june july august september october november december
""".split())
_SMALL_NICKNAME_WORDS = frozenset({"a", "an", "the", "of"})


@dataclass(frozen=True)
class NameRow:
    """One character, or one name that belongs to no character, with the forms the text uses."""

    name: str
    count: int
    character_id: str | None
    forms: list[Entry]


def mark_names(sentences: Sequence[Sequence[Word]], characters: Sequence[Chapter]) -> None:
    """Set ``is_name`` on every word that is part of a name."""
    words = [word for sentence in sentences for word in sentence]
    usual = usually_capitalised(words, _name_key)
    document_names = _document_names(words, usual)
    sheet_words = {word for character in characters for word in _sheet_words(character)}
    for word in words:
        key = _name_key(word)
        word.is_name = is_capitalised(word) and (
            key in document_names or (_folded(key) in sheet_words and (key in usual or _is_used_as_a_name(word)))
        )
    for sentence in sentences:
        for title, following in reversed(list(pairwise(sentence))):
            if following.is_name and _is_title_before(title, following):
                title.is_name = True


def _name_key(word: Word) -> str:
    return word.key.removesuffix("'s")


@lru_cache(maxsize=4096)
def _folded(name: str) -> str:
    """*name* as the POV match compares it, with either kind of apostrophe."""
    return " ".join(folded_name_words(word_key(name)))


def _document_names(words: Iterable[Word], usual: set[str]) -> set[str]:
    """The usually capitalised words that the document uses as proper nouns."""
    uses: Counter[str] = Counter()
    uses_as_name: Counter[str] = Counter()
    for word in words:
        key = _name_key(word)
        if key in usual and is_capitalised(word):
            uses[key] += 1
            uses_as_name[key] += not word.text.isupper() and (word.token.pos == POS.PROPN.value or "'" in key)
    not_names = _DATES | _TITLES
    return {key for key, count in uses.items() if uses_as_name[key] * 2 > count and key not in not_names and not key.startswith("i'")}


def _sheet_words(character: Chapter) -> set[str]:
    """Every word of the character's names; of a nickname, only the words that carry it."""
    nickname_words = [
        word
        for nickname in character.nicknames
        for word in nickname.split()
        if word[0].isupper() and word.casefold() not in _SMALL_NICKNAME_WORDS
    ]
    names = " ".join([character.first_name, *character.middle_names, character.surname]).split()
    whole_words = {_folded(word) for word in [*names, *nickname_words]}
    return whole_words | {piece for word in whole_words for piece in word.split()}


def _is_used_as_a_name(word: Word) -> bool:
    """Whether a capitalised word that could be a character's name is one here."""
    if word.token.character_id is not None or word.token.pos == POS.PROPN.value:
        return True
    is_shouted = len(word.text) > 1 and word.text.isupper()
    return not word.starts_sentence and not is_shouted


def _is_title_before(word: Word, following: Word) -> bool:
    separators = ("", ".") if word.key in ABBREVIATED_TITLES else ("",)
    return is_capitalised(word) and word.key in _TITLES and following.gap.strip() in separators


@dataclass
class _Name:
    """Name words in a row, and the title before them."""

    words: list[Word]
    title: Word | None = None

    @property
    def text(self) -> str:
        """The name as written, without the possessive."""
        text = " ".join(word.text for word in self.words)
        return text[:-2] if self.words[-1].key.endswith("'s") else text

    @property
    def titled_text(self) -> str:
        """The name as written, with its title."""
        return self.text if self.title is None else self.title.text + self.words[0].gap + self.text

    @property
    def linked_character_ids(self) -> set[str]:
        """The characters the mentions pipeline says these words name."""
        return {word.token.character_id for word in self.words if word.token.character_id is not None}


@dataclass
class _Row:
    character: Chapter | None
    forms: dict[str, Counter[str]] = field(default_factory=lambda: defaultdict(Counter))


def count_names(sentences: Sequence[Sequence[Word]], characters: Sequence[Chapter]) -> list[NameRow]:
    """The most frequent names, from words :func:`mark_names` has marked."""
    cast = _Cast(characters)
    rows: dict[tuple[str, str], _Row] = {}
    for sentence in sentences:
        for name in _read_names(sentence):
            character, form = cast.owner(name)
            row_key = ("character", character.id) if character else ("name", _folded(form))
            row = rows.setdefault(row_key, _Row(character))
            row.forms[word_key(form)][form] += 1
    counted = [_name_row(row) for row in rows.values()]
    repeated = [row for row in counted if row.count >= MINIMUM_COUNT]
    return sorted(repeated, key=lambda row: (-row.count, row.name.casefold()))[:LIST_LENGTH]


def _name_row(row: _Row) -> NameRow:
    forms = [Entry(spellings.most_common(1)[0][0], spellings.total()) for spellings in row.forms.values()]
    forms.sort(key=lambda form: (-form.count, form.text.casefold()))
    return NameRow(
        name=row.character.title if row.character else forms[0].text,
        count=sum(form.count for form in forms),
        character_id=row.character.id if row.character else None,
        forms=forms,
    )


def _read_names(sentence: Sequence[Word]) -> list[_Name]:
    names: list[_Name] = []
    title: Word | None = None
    previous: Word | None = None
    for index, word in enumerate(sentence):
        if not word.is_name:
            title = previous = None
            continue
        following = sentence[index + 1] if index + 1 < len(sentence) else None
        if following is not None and following.is_name and _is_title_before(word, following):
            title, previous = word, None
            continue
        if previous is not None and not word.gap.strip() and not previous.key.endswith("'s"):
            names[-1].words.append(word)
        else:
            names.append(_Name([word], title))
        title, previous = None, word
    return names


class _Cast:  # pylint: disable=too-few-public-methods
    """The document's characters, by each way the text can name them."""

    def __init__(self, characters: Sequence[Chapter]) -> None:
        self._given_name_and_surname = _index(characters, _given_names_with_surname)
        self._surname = _index(characters, lambda character: [character.surname])
        self._by_pov_precedence = [
            _index(characters, _nicknames),
            _index(characters, lambda character: [character.first_name]),
            self._surname,
            _index(characters, lambda character: [" ".join([character.first_name, *character.middle_names, character.surname])]),
        ]

    def owner(self, name: _Name) -> tuple[Chapter | None, str]:
        """The character *name* belongs to, if any, and the form it is counted as."""
        key = _folded(name.text)
        with_surname = self._given_name_and_surname.get(key)
        if with_surname:
            return _only_one(with_surname, name), name.text
        gender = _TITLE_GENDERS.get(name.title.key) if name.title else None
        relatives = self._surname.get(key)
        if gender and relatives:
            fitting = [character for character in relatives if character.gender in (gender, None)]
            character = _only_one(fitting, name)
            return character, name.titled_text if character or not fitting else name.text
        matches = next((index[key] for index in self._by_pov_precedence if key in index), [])
        return _only_one(matches, name), name.text


def _only_one(characters: Sequence[Chapter], name: _Name) -> Chapter | None:
    """The one character of *characters*, or the one among several that the stored link picks."""
    if len(characters) > 1:
        characters = [character for character in characters if character.id in name.linked_character_ids]
    return characters[0] if len(characters) == 1 else None


def _index(characters: Sequence[Chapter], names_of: Callable[[Chapter], list[str]]) -> dict[str, list[Chapter]]:
    """The characters by the names *names_of* gives them."""
    index: dict[str, list[Chapter]] = {}
    for character in characters:
        for key in {_folded(name) for name in names_of(character)} - {""}:
            index.setdefault(key, []).append(character)
    return index


def _nicknames(character: Chapter) -> list[str]:
    """The nicknames, each also without its leading article."""
    split = [nickname.strip().partition(" ") for nickname in character.nicknames]
    without_article = [rest for first, _space, rest in split if first.casefold() in ("the", "a", "an")]
    return [*character.nicknames, *without_article]


def _given_names_with_surname(character: Chapter) -> list[str]:
    if not character.surname:
        return []
    first_and_middle = " ".join([character.first_name, *character.middle_names])
    given_names = [character.first_name, *character.middle_names, *character.nicknames, first_and_middle]
    return [f"{given} {character.surname}" for given in given_names if given.strip()]
