"""Tests for the count of paragraphs each character is in."""

from dockb.models.chapter import Chapter
from dockb.models.utterance import SpeakerEdge, UtteranceRecord
from dockb.services.character_presence import CharacterPresence, count_presence

_MARY = Chapter(id="mary", title="Mary", category="Character")
_JOHN = Chapter(id="john", title="John", category="Character")


def _edge(character_id: str, method: str = "name") -> SpeakerEdge:
    title = None if character_id == "unresolved" else character_id.title()
    return SpeakerEdge(character_id=character_id, title=title, method=method, confidence=1.0)


def _utterance(utterance_id: str, paragraph_id: str, *edges: SpeakerEdge) -> UtteranceRecord:
    return UtteranceRecord(id=utterance_id, paragraph_id=paragraph_id, ordinal=1, text="Hi", text_hash="abcd", edges=edges)


def test_a_paragraph_that_mentions_and_is_spoken_by_a_character_counts_once() -> None:
    utterances = [_utterance("u1", "p1", _edge("mary")), _utterance("u2", "p2", _edge("mary"))]
    rows = count_presence([_MARY], {"p1": ["mary"], "p3": ["mary"]}, utterances, {"p1": ["u1"], "p2": ["u2"], "p3": []})
    assert rows == [CharacterPresence("mary", "Mary", paragraphs=3, mentioned=2, speaks=2)]


def test_two_quotes_in_one_paragraph_count_once() -> None:
    utterances = [_utterance("u1", "p1", _edge("mary")), _utterance("u2", "p1", _edge("mary"))]
    assert count_presence([_MARY], {}, utterances, {"p1": ["u1", "u2"]}) == [CharacterPresence("mary", "Mary", 1, 0, 1)]


def test_a_quote_counts_in_every_paragraph_it_runs_through() -> None:
    rows = count_presence([_MARY], {}, [_utterance("u1", "p1", _edge("mary"))], {"p1": ["u1"], "p2": ["u1"]})
    assert rows == [CharacterPresence("mary", "Mary", 2, 0, 2)]


def test_a_quote_without_spans_counts_in_the_paragraph_it_starts_in() -> None:
    assert count_presence([_MARY], {}, [_utterance("u1", "p1", _edge("mary"))], {"p1": []})[0].speaks == 1


def test_only_the_chosen_speaker_speaks() -> None:
    utterances = [_utterance("u1", "p1", _edge("john"), _edge("mary", "manual"))]
    assert count_presence([_MARY, _JOHN], {}, utterances, {"p1": ["u1"]}) == [
        CharacterPresence("mary", "Mary", 1, 0, 1),
        CharacterPresence("john", "John", 0, 0, 0),
    ]


def test_an_unresolved_or_unattributed_quote_counts_for_nobody() -> None:
    utterances = [_utterance("u1", "p1", _edge("unresolved", "unresolved")), _utterance("u2", "p1")]
    assert count_presence([_MARY], {}, utterances, {"p1": ["u1", "u2"]}) == [CharacterPresence("mary", "Mary", 0, 0, 0)]


def test_paragraphs_outside_the_manuscript_are_left_out() -> None:
    utterances = [_utterance("u1", "sheet", _edge("mary"))]
    assert count_presence([_MARY], {"sheet": ["mary"]}, utterances, {"p1": []}) == [CharacterPresence("mary", "Mary", 0, 0, 0)]


def test_most_paragraphs_come_first_and_then_the_titles_in_order() -> None:
    ann = Chapter(id="ann", title="ann", category="Character")
    rows = count_presence([_MARY, _JOHN, ann], {"p1": ["mary"]}, [], {"p1": []})
    assert [row.title for row in rows] == ["Mary", "ann", "John"]
