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

# The parts of a sentence that show an -ing word acting on something of its own, as in "his approaching the door".
# Without one, an owned -ing word is usually a sound or a habit that reads naturally, as in "his breathing slowed".
_OWN_OBJECTS = frozenset({"acomp", "attr", "ccomp", "dative", "dobj", "oprd", "xcomp"})

# Abstract nouns that make an action into a thing when "of" and an -ing word follow them. Other nouns are left out
# because "the smell of cooking" and "a tool for taking corks out" read naturally.
_ABSTRACT_NOUNS = frozenset("""
    act habit idea likelihood manner means method notion possibility practice process prospect thought way
    """.split())
# The abstract noun must be the subject, because as an object it reads naturally: "he could not bear the thought of leaving".
_SUBJECTS = frozenset({"nsubj", "nsubjpass"})

_PERSONAL_PRONOUNS = {"his": "he", "her": "she", "their": "they", "its": "it", "my": "I", "our": "we", "your": "you"}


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


def _owner(token: Token) -> Token | None:
    """The possessive word in front of *token*, such as "his" or "Tom's"."""
    # The parser can label the owner as the subject of the -ing word, so the word itself is looked at, not its label.
    return next(
        (child for child in token.lefts if child.tag_ == "PRP$" or any(part.tag_ == "POS" for part in child.children)),
        None,
    )


def _one_who_acts(owner: Token) -> str:
    return _PERSONAL_PRONOUNS.get(owner.lower_, owner.text)


def _note(doc: Doc, first: Token, last: Token, explanation: str) -> WordNote:
    words = doc[first.i : last.i + 1]
    message = f'"{words.text}" turns an action into a thing. {explanation}'
    return WordNote(GERUND, words.start_char, words.end_char, message)


def _owned_action(doc: Doc, token: Token) -> WordNote | None:
    owner = _owner(token)
    if owner is None or not any(child.dep_ in _OWN_OBJECTS for child in token.rights):
        return None
    explanation = f'It is usually more direct with "{_one_who_acts(owner)}" as the one who acts and "{token.lemma_}" as the verb.'
    return _note(doc, owner, token, explanation)


def _abstract_subject(doc: Doc, token: Token) -> WordNote | None:
    preposition = token.head
    noun = preposition.head
    if token.dep_ not in {"pcomp", "pobj"} or preposition.lower_ != "of" or preposition.dep_ != "prep":
        return None
    if noun.lemma_.lower() not in _ABSTRACT_NOUNS or noun.dep_ not in _SUBJECTS:
        return None
    explanation = f'It is usually more direct to say who would "{token.lemma_}", with "{token.lemma_}" as the verb.'
    return _note(doc, noun, token, explanation)


def _actions_made_things(doc: Doc) -> Iterator[WordNote]:
    for token in doc:
        if not token.lower_.endswith("ing") or token.tag_ not in {"VBG", "NN"} or _is_progressive(token):
            continue
        note = _owned_action(doc, token) or _abstract_subject(doc, token)
        if note is not None:
            yield note


_FINDERS: tuple[Callable[[Doc], Iterator[WordNote]], ...] = (_actions_made_things,)


class WordNotesService:  # pylint: disable=too-few-public-methods
    """Finds the notes for a chapter's paragraphs with the server's English model."""

    def __init__(self, nlp: Language) -> None:
        self._nlp = nlp

    def notes(self, paragraphs: list[str], language: str) -> list[list[WordNote]]:
        """Each paragraph's notes, in the paragraphs' order; none in a language other than English."""
        if language.split("-")[0].lower() != "en":
            return [[] for _ in paragraphs]
        return [[note for find in _FINDERS for note in find(doc)] for doc in self._nlp.pipe(paragraphs, disable=["ner"])]
