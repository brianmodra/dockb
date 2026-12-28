"""The most frequent words and phrases of a document, as README_word_frequency.md specifies."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import accumulate, pairwise
from operator import attrgetter

from dockb.services.titles import ABBREVIATED_TITLES

LIST_LENGTH = 100
MINIMUM_COUNT = 2
LONGEST_PHRASE = 5
CLOSE_PARAGRAPHS = 3
_LONGEST_PHRASE_WITHOUT_GRAMMAR = 2

_WORD = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*")
# A capital after one of these is the writer's choice; after any other
# punctuation it may only mark the start of a sentence.
_GAPS_INSIDE_A_SENTENCE = frozenset({"", ",", ";"})

_ARTICLES = "a an the"
_PRONOUNS = """
    i me my mine myself you your yours yourself yourselves he him his himself she her hers herself it its itself
    we us our ours ourselves they them their theirs themselves this that these those who whom whose which what
    someone somebody something anyone anybody anything everyone everybody everything nobody nothing
"""
_CONJUNCTIONS = "and but or nor so yet if because although though unless while whereas whether than as when where until since once"
_PREPOSITIONS = """
    about above across after against along alongside among amid around at before behind below beneath beside besides
    between beyond by despite down during except for from in inside into near of off on onto out outside over past per
    through throughout to toward towards under underneath up upon via with within without
"""
_HELPER_VERBS = """
    be am is are was were been being have has had having do does did doing done
    will would shall should can could may might must ought cannot not there
    isn't aren't wasn't weren't ain't haven't hasn't hadn't don't doesn't didn't
    won't wouldn't shan't shouldn't can't couldn't mightn't mustn't
"""
_GRAMMAR_WORDS = frozenset(" ".join([_ARTICLES, _PRONOUNS, _CONJUNCTIONS, _PREPOSITIONS, _HELPER_VERBS]).split())
_GRAMMAR_CONTRACTION = re.compile(r"(?:i|you|he|she|it|we|they|that|who|what|there|this|where|when)'(?:s|d|ll|re|ve|m)")


@dataclass(frozen=True)
class FrequencyToken:
    """A stored token, with the id of the character its NAMES link points at."""

    text: str
    trailing_ws: str = ""
    pos: str = ""
    character_id: str | None = None


@dataclass
class Word:
    """One word of a sentence, with what separates it from the word before."""

    text: str
    key: str
    gap: str
    starts_sentence: bool
    token: FrequencyToken
    is_name: bool = False


@dataclass(frozen=True)
class Entry:
    """A word or phrase and how often it occurs."""

    text: str
    count: int


def read_words(tokens: Sequence[FrequencyToken]) -> list[Word]:
    """The words of one sentence."""
    text = "".join(token.text + token.trailing_ws for token in tokens)
    token_starts = list(accumulate((len(token.text + token.trailing_ws) for token in tokens), initial=0))
    words: list[Word] = []
    previous_end = 0
    for match in _WORD.finditer(text):
        gap = text[previous_end : match.start()]
        follows_title = bool(words) and gap.strip() == "." and words[-1].key in ABBREVIATED_TITLES
        words.append(
            Word(
                text=match.group(),
                key=word_key(match.group()),
                gap=gap,
                starts_sentence=not words or not (follows_title or gap.strip() in _GAPS_INSIDE_A_SENTENCE),
                token=tokens[bisect_right(token_starts, match.start()) - 1],
            )
        )
        previous_end = match.end()
    return words


def word_key(text: str) -> str:
    """What two spellings of one word share: case and the kind of apostrophe are ignored."""
    return text.replace("’", "'").casefold()


def is_capitalised(word: Word) -> bool:
    """Whether this use of the word starts with a capital, wherever it stands."""
    return word.text[0].isupper()


def usually_capitalised(words: Iterable[Word], key_of: Callable[[Word], str] = attrgetter("key")) -> set[str]:
    """The keys of the words capitalised inside sentences, with at most one lower-case use to every four of those."""
    chosen_capitals: Counter[str] = Counter()
    lower_case: Counter[str] = Counter()
    for word in words:
        if not is_capitalised(word):
            lower_case[key_of(word)] += 1
        elif not word.starts_sentence:
            chosen_capitals[key_of(word)] += 1
    return {key for key, count in chosen_capitals.items() if count >= 2 and lower_case[key] * 4 <= count}


def top_entries(counts: Counter[str]) -> list[Entry]:
    """The entries of one list, most frequent first and ties in alphabetical order."""
    repeated = [Entry(text, count) for text, count in counts.items() if count >= MINIMUM_COUNT]
    return sorted(repeated, key=lambda entry: (-entry.count, entry.text.casefold(), entry.text))[:LIST_LENGTH]


def count_phrases(sentences: Sequence[Sequence[Word]]) -> dict[int, list[Entry]]:
    """The most frequent phrases of the document, by their number of words from one to five."""
    spellings = _Spellings([word for sentence in sentences for word in sentence])
    counts: dict[int, Counter[str]] = {size: Counter() for size in range(1, LONGEST_PHRASE + 1)}
    for sentence in sentences:
        for run in _unbroken_runs(sentence):
            shown = [spellings.shown(word) for word in run]
            in_short_lists = [_is_in_short_lists(word) for word in run]
            for size, size_counts in counts.items():
                for start in range(len(run) - size + 1):
                    if size > _LONGEST_PHRASE_WITHOUT_GRAMMAR or all(in_short_lists[start : start + size]):
                        size_counts[" ".join(shown[start : start + size])] += 1
    return {size: top_entries(size_counts) for size, size_counts in counts.items()}


def count_close_repeats(chapters: Sequence[Sequence[Sequence[Word]]]) -> list[Entry]:
    """The words used again within ``CLOSE_PARAGRAPHS`` paragraphs, with the number of uses that have another that close.

    Each chapter is given as the words of its paragraphs, in reading order.
    """
    spellings = _Spellings([word for chapter in chapters for paragraph in chapter for word in paragraph])
    counts: Counter[str] = Counter()
    for chapter in chapters:
        places: dict[str, list[int]] = defaultdict(list)
        for number, paragraph in enumerate(chapter):
            for word in paragraph:
                if _is_in_short_lists(word):
                    places[spellings.shown(word)].append(number)
        for text, numbers in places.items():
            counts[text] += _uses_close_to_another(numbers)
    return top_entries(counts)


def _uses_close_to_another(paragraph_numbers: Sequence[int]) -> int:
    """How many of a word's uses, given in reading order, have the use before or after them close by."""
    close_to_next = [following - number <= CLOSE_PARAGRAPHS for number, following in pairwise(paragraph_numbers)]
    return sum(before or after for before, after in zip([False, *close_to_next], [*close_to_next, False], strict=True))


def _is_in_short_lists(word: Word) -> bool:
    return not word.is_name and not _is_grammar(word.key)


def _unbroken_runs(sentence: Sequence[Word]) -> list[list[Word]]:
    """The sentence's words, split wherever something other than whitespace separates two of them."""
    runs: list[list[Word]] = []
    for word in sentence:
        if not runs or word.gap.strip():
            runs.append([])
        runs[-1].append(word)
    return runs


def _is_grammar(key: str) -> bool:
    return key in _GRAMMAR_WORDS or _GRAMMAR_CONTRACTION.fullmatch(key) is not None


class _Spellings:  # pylint: disable=too-few-public-methods
    """How each word of the document is shown."""

    def __init__(self, words: Sequence[Word]) -> None:
        self._capitalised_keys = usually_capitalised(words)
        uses: dict[tuple[str, bool], Counter[str]] = defaultdict(Counter)
        for word in words:
            keeps_capitals = self._keeps_capitals(word)
            if keeps_capitals and not is_capitalised(word):
                continue
            uses[word.key, keeps_capitals][word.text if keeps_capitals else word.text.lower()] += 1
        self._commonest = {use: spellings.most_common(1)[0][0] for use, spellings in uses.items()}

    def shown(self, word: Word) -> str:
        """The commonest spelling of *word*, with its capitals when it is a name, "I", or usually capitalised."""
        return self._commonest.get((word.key, self._keeps_capitals(word)), word.text)

    def _keeps_capitals(self, word: Word) -> bool:
        return word.is_name or word.key == "i" or word.key.startswith("i'") or word.key in self._capitalised_keys
