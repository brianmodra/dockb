"""Notes on words the writer may want to look at again, worked out on demand.

Each note names a range of a paragraph, its kind, and a sentence describing it. The editor marks the
range and shows the sentence, whatever the kind is, so a new kind needs only a new finder here.
Nothing is stored: the notes describe the text as it is sent, saved or not.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from spacy.language import Language
from spacy.tokens import Doc, Token

GERUND = "gerund"

# The words that take a gerund as their object. Without the list, "he stood waiting" would count,
# because the parser gives it the same structure as "he stopped waiting".
_TAKES_A_GERUND = frozenset("""
    admit avoid begin cease consider contemplate continue delay deny detest discuss dislike dread enjoy
    fancy finish forget hate imagine keep like love mind miss postpone practice practise prefer propose
    quit recall recommend regret remember resent resist resume risk start stop suggest worth
    """.split())
_SUBJECTS = frozenset({"csubj", "csubjpass", "nsubj", "nsubjpass"})
_DESCRIBING_CHILDREN = frozenset({"amod", "compound", "det", "nsubj", "poss"})


@dataclass(frozen=True)
class WordNote:
    """One note, anchored to paragraph-relative character offsets."""

    kind: str
    start: int
    end: int
    message: str


def _is_progressive(token: Token) -> bool:
    """Whether *token* belongs to a form of "be", as in "was running"."""
    return any(child.dep_ in {"aux", "auxpass"} and child.lemma_ == "be" and child.tag_ != "VBG" for child in token.children)


def _takes_a_gerund(token: Token) -> bool:
    # A verb tagged as an auxiliary keeps its inflected form as its lemma, so "enjoyed" is trimmed here.
    lemma = token.lemma_.lower()
    return not _TAKES_A_GERUND.isdisjoint({lemma, lemma.removesuffix("s"), lemma.removesuffix("d"), lemma.removesuffix("ed")})


def _object_of(token: Token) -> str:
    return f'the object of "{token.text}"'


def _noun_role(token: Token) -> str | None:  # pylint: disable=too-many-return-statements
    """The part *token* plays in its sentence as a noun, or None when it plays none it can be sure of."""
    head = token.head
    if _is_progressive(token):
        return None
    if token.dep_ == "conj":
        return _noun_role(head) if head.text.lower().endswith("ing") else None
    if token.dep_ in _SUBJECTS:
        return f'the subject of "{head.text}"' if token.i < head.i and token.tag_ != "NN" else None
    is_described = any(child.dep_ in _DESCRIBING_CHILDREN for child in token.lefts)
    if token.dep_ == "pcomp" or (token.dep_ == "pobj" and token.tag_ == "VBG" and not is_described):
        return f'the object of the preposition "{head.text}"'
    if token.dep_ in {"xcomp", "dobj"} and _takes_a_gerund(head):
        return None if token.tag_ == "NN" and is_described else _object_of(head)
    # The parser can take the governing verb for an auxiliary of the gerund, as in "she enjoyed walking".
    governing = next((child for child in token.lefts if child.dep_ == "aux" and _takes_a_gerund(child)), None)
    return _object_of(governing) if governing is not None else None


def _gerund_role(token: Token) -> str | None:
    text = token.text.lower()
    if text in {"being", "having"} and token.dep_ in {"aux", "auxpass"}:
        # "being watched": the parser hangs the role on the participle, not on the -ing word.
        return _noun_role(token.head)
    return _noun_role(token) if text.endswith("ing") and token.tag_ in {"VBG", "NN"} else None


def _gerunds(doc: Doc) -> Iterator[WordNote]:
    for token in doc:
        role = _gerund_role(token)
        if role is not None:
            message = f'"{token.text}" is a gerund: an -ing verb used as a noun. Here it is {role}.'
            yield WordNote(GERUND, token.idx, token.idx + len(token.text), message)


_FINDERS: tuple[Callable[[Doc], Iterator[WordNote]], ...] = (_gerunds,)


class WordNotesService:  # pylint: disable=too-few-public-methods
    """Finds the notes for a chapter's paragraphs with the server's English model."""

    def __init__(self, nlp: Language) -> None:
        self._nlp = nlp

    def notes(self, paragraphs: list[str], language: str) -> list[list[WordNote]]:
        """Each paragraph's notes, in the paragraphs' order; none in a language other than English."""
        if language.split("-")[0].lower() != "en":
            return [[] for _ in paragraphs]
        return [[note for find in _FINDERS for note in find(doc)] for doc in self._nlp.pipe(paragraphs, disable=["ner"])]
