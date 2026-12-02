"""Tests for building a chapter's utterances from its dialogue spans."""

from __future__ import annotations

import hashlib
import re

from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import Token
from dockb.models.utterance import SpeakerEdge
from dockb.services.dialogue import find_dialogue
from dockb.services.utterances import (
    SpeakerChoice,
    Utterance,
    UtteranceSpan,
    build_utterances,
    choose_speaker,
    utterance_text_hash,
)

_TOKEN = re.compile(r"(\w+|[^\w\s])(\s*)")


def _sentence(sentence_id: str, text: str) -> Sentence:
    tokens = [Token(text=match.group(1), trailing_ws=match.group(2)) for match in _TOKEN.finditer(text)]
    return Sentence(id=sentence_id, tokens=tokens)


def _paragraph(paragraph_id: str, *sentences: Sentence) -> Paragraph:
    return Paragraph(id=paragraph_id, sentences=list(sentences))


def _utterances(paragraphs: list[Paragraph]) -> list[Utterance]:
    texts = [[sentence.get_text() for sentence in paragraph.sentences] for paragraph in paragraphs]
    return build_utterances(paragraphs, find_dialogue(texts).spans)


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_the_text_hash_is_the_first_four_hex_digits_of_the_sha256() -> None:
    assert utterance_text_hash("Come here,") == _digest("Come here,")[:4]


def test_a_quote_in_one_sentence_is_one_utterance_of_its_paragraph() -> None:
    sentence = _sentence("s1", '"Come here," Mary told John.')

    utterances = _utterances([_paragraph("p1", sentence)])

    assert utterances == [
        Utterance(
            id=f"p1:{_digest('Come here,')[:12]}:1",
            paragraph_id="p1",
            ordinal=1,
            text="Come here,",
            text_hash=_digest("Come here,")[:4],
            group=1,
            spans=(UtteranceSpan("s1", 1, 3),),
        )
    ]


def test_quotes_in_a_paragraph_are_numbered_in_reading_order() -> None:
    first = _sentence("s1", '"Come here," Mary told John. ')
    second = _sentence("s2", '"Why?" he asked.')

    utterances = _utterances([_paragraph("p1", first, second)])

    assert [(utterance.ordinal, utterance.text, utterance.group) for utterance in utterances] == [
        (1, "Come here,", 1),
        (2, "Why?", 2),
    ]
    assert utterances[1].spans == (UtteranceSpan("s2", 1, 2),)


def test_the_same_words_twice_in_a_paragraph_get_different_ids() -> None:
    first = _sentence("s1", '"No." ')
    second = _sentence("s2", '"No."')

    utterances = _utterances([_paragraph("p1", first, second)])

    digest = _digest("No.")[:12]
    assert [utterance.id for utterance in utterances] == [f"p1:{digest}:1", f"p1:{digest}:2"]


def test_a_quote_spanning_sentences_is_one_utterance_with_a_span_in_each() -> None:
    first = _sentence("s1", '"Wait. ')
    second = _sentence("s2", 'Not yet," she said.')

    utterances = _utterances([_paragraph("p1", first, second)])

    assert len(utterances) == 1
    assert utterances[0].text == "Wait. Not yet,"
    assert utterances[0].spans == (UtteranceSpan("s1", 1, 2), UtteranceSpan("s2", 0, 2))


def test_a_continued_quote_belongs_to_the_paragraph_where_it_starts() -> None:
    opening = _paragraph("p1", _sentence("s1", '"It was late. '))
    continuation = _paragraph("p2", _sentence("s2", '"We left at dawn." '), _sentence("s3", '"Good," he said.'))

    utterances = _utterances([opening, continuation])

    assert [(utterance.paragraph_id, utterance.ordinal, utterance.text) for utterance in utterances] == [
        ("p1", 1, "It was late. We left at dawn."),
        ("p2", 1, "Good,"),
    ]
    assert utterances[0].id == f"p1:{_digest('It was late. We left at dawn.')[:12]}:1"
    assert [span.sentence_id for span in utterances[0].spans] == ["s1", "s2"]


def test_an_unchanged_quote_keeps_its_id_when_its_paragraph_is_split_again() -> None:
    before = _utterances([_paragraph("p1", _sentence("s1", '"Come here," Mary told John.'))])
    after = _utterances([_paragraph("p1", _sentence("s9", '"Come here," Mary told Jack.'))])

    assert before[0].id == after[0].id
    assert after[0].spans == (UtteranceSpan("s9", 1, 3),)


def test_an_edited_quote_gets_a_new_id() -> None:
    before = _utterances([_paragraph("p1", _sentence("s1", '"Come here," Mary said.'))])
    after = _utterances([_paragraph("p1", _sentence("s1", '"Come over here," Mary said.'))])

    assert before[0].id != after[0].id


def test_a_paragraph_without_dialogue_has_no_utterances() -> None:
    assert not _utterances([_paragraph("p1", _sentence("s1", "Mary left."))])


def test_the_same_words_in_different_paragraphs_are_each_the_first_of_their_paragraph() -> None:
    utterances = _utterances([_paragraph("p1", _sentence("s1", '"No."')), _paragraph("p2", _sentence("s2", '"No."'))])

    digest = _digest("No.")[:12]
    assert [utterance.id for utterance in utterances] == [f"p1:{digest}:1", f"p2:{digest}:1"]


def test_whitespace_inside_the_quote_marks_is_not_part_of_the_text() -> None:
    utterances = _utterances([_paragraph("p1", _sentence("s1", '" Hello there " she said.'))])

    assert utterances[0].text == "Hello there"
    assert utterances[0].text_hash == _digest("Hello there")[:4]


def test_a_sentence_holding_only_whitespace_of_the_quote_gets_no_span() -> None:
    first = _sentence("s1", 'He said " ')
    second = _sentence("s2", 'Hi."')

    utterances = _utterances([_paragraph("p1", first, second)])

    assert utterances[0].text == "Hi."
    assert utterances[0].spans == (UtteranceSpan("s2", 0, 1),)


def _edge(character_id: str, method: str, **fields) -> SpeakerEdge:
    confidence = {"name": 1.0, "pronoun": 0.8, "gender": 0.8, "unresolved": 0.0, "manual": 1.0}.get(method, 0.9)
    return SpeakerEdge(character_id=character_id, title=character_id.title(), method=method, confidence=confidence, **fields)


def test_a_manual_verdict_outranks_every_other_method() -> None:
    manual = _edge("mary", "manual")
    choice = choose_speaker([_edge("john", "name"), _edge("john", "model"), manual, _edge("john", "pronoun")])

    assert choice.speaker == manual


def test_the_model_outranks_a_name_tag() -> None:
    model = _edge("mary", "model")
    choice = choose_speaker([_edge("john", "name"), model])

    assert choice.speaker == model


def test_a_superseded_correction_ranks_between_the_model_and_a_name_tag() -> None:
    superseded = _edge("mary", "manual", superseded=True)
    name = _edge("john", "name")

    assert choose_speaker([name, superseded, _edge("john", "model")]).speaker.method == "model"
    assert choose_speaker([name, superseded]).speaker == superseded


def test_a_superseded_correction_is_reported_apart_from_the_other_verdicts() -> None:
    superseded = _edge("mary", "manual", superseded=True)
    choice = choose_speaker([_edge("john", "pronoun"), _edge("john", "model"), superseded])

    assert choice.superseded_manual == superseded
    assert choice.other_verdicts == (_edge("john", "pronoun"),)


def test_the_other_verdicts_follow_method_order() -> None:
    choice = choose_speaker([_edge("x", "unresolved"), _edge("john", "pronoun"), _edge("mary", "manual"), _edge("john", "model")])

    assert [edge.method for edge in choice.other_verdicts] == ["model", "pronoun", "unresolved"]


def test_an_utterance_without_verdicts_has_no_speaker_and_no_dispute() -> None:
    assert choose_speaker([]) == SpeakerChoice(speaker=None, superseded_manual=None, other_verdicts=(), disputed=False, dispute_reason=None)


def test_the_model_disagreeing_with_a_name_tag_is_a_dispute_with_its_reason() -> None:
    choice = choose_speaker([_edge("john", "name"), _edge("mary", "model", reason="Mary gives the order")])

    assert choice.disputed
    assert choice.dispute_reason == "Mary gives the order"


def test_the_model_agreeing_with_a_name_tag_is_no_dispute() -> None:
    assert not choose_speaker([_edge("mary", "name"), _edge("mary", "model")]).disputed


def test_the_model_disagreeing_with_a_current_correction_is_a_dispute_the_correction_wins() -> None:
    choice = choose_speaker([_edge("mary", "manual"), _edge("john", "model", reason="John answers")])

    assert choice.speaker.method == "manual"
    assert choice.disputed
    assert choice.dispute_reason == "John answers"


def test_the_model_overriding_a_superseded_correction_is_no_dispute() -> None:
    choice = choose_speaker([_edge("mary", "manual", superseded=True), _edge("john", "model", overrides_manual=True, reason="r")])

    assert not choice.disputed


def test_the_model_disagreeing_only_with_a_pronoun_is_no_dispute() -> None:
    assert not choose_speaker([_edge("john", "pronoun"), _edge("mary", "model")]).disputed


def test_a_dispute_without_a_reason_has_none() -> None:
    choice = choose_speaker([_edge("john", "name"), _edge("mary", "model")])

    assert choice.disputed
    assert choice.dispute_reason is None
