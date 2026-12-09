"""Tests for building a chapter's utterances from its dialogue spans."""

from __future__ import annotations

import hashlib
import re
from unittest.mock import MagicMock

import pytest

from dockb.infrastructure.markdown.writer import SpeakerMark
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import Token
from dockb.models.utterance import SpeakerEdge, UtteranceRecord
from dockb.services.dialogue import find_dialogue
from dockb.services.utterances import (
    ManualVerdict,
    SpeakerChoice,
    SpeakerEntry,
    Utterance,
    UtteranceSpan,
    build_utterances,
    choose_speaker,
    parse_speaker_entry,
    resolve_manual_speakers,
    speaker_marks,
    speaker_markup,
    spoken_by_chapter,
    utterance_text_hash,
    utterance_view,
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


def test_a_quote_spanning_sentences_stored_without_whitespace_between_them_reads_with_a_space() -> None:
    first = _sentence("s1", '"It is a plane.')
    second = _sentence("s2", "You would not fit.")
    third = _sentence("s3", 'Do you have a bag packed?"')

    utterances = _utterances([_paragraph("p1", first, second, third)])

    assert [utterance.text for utterance in utterances] == ["It is a plane. You would not fit. Do you have a bag packed?"]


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


def test_a_quote_keeps_its_id_and_hash_when_its_three_full_stops_become_an_ellipsis() -> None:
    dotted = _utterances([_paragraph("p1", _sentence("s1", "“Er ...”"))])[0]
    tidied = _utterances([_paragraph("p1", _sentence("s1", "“Er …”"))])[0]

    assert (tidied.id, tidied.text_hash) == (dotted.id, dotted.text_hash)
    assert tidied.text == "Er …"


def test_the_same_words_with_either_form_of_ellipsis_get_different_ids() -> None:
    utterances = _utterances([_paragraph("p1", _sentence("s1", "“Er ...” “Er …”"))])

    assert len({utterance.id for utterance in utterances}) == 2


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


def test_a_stale_correction_the_model_overrides_is_superseded_and_ranks_below_the_model() -> None:
    stale = _edge("mary", "manual", text_changed=True)
    model = _edge("john", "model", overrides_manual=True, reason="r")

    choice = choose_speaker([_edge("john", "name"), stale, model])

    assert choice.speaker == model
    assert choice.superseded_manual == stale


def test_a_superseded_correction_still_outranks_a_name_tag_in_the_other_verdicts() -> None:
    stale = _edge("mary", "manual", text_changed=True)
    choice = choose_speaker([_edge("john", "name"), stale, _edge("john", "model", overrides_manual=True)])

    assert choice.other_verdicts == (_edge("john", "name"),)


def test_a_stale_correction_the_model_does_not_override_still_wins() -> None:
    stale = _edge("mary", "manual", text_changed=True)
    choice = choose_speaker([stale, _edge("john", "model", reason="r")])

    assert choice.speaker == stale
    assert choice.superseded_manual is None
    assert choice.disputed


def test_a_current_correction_is_never_superseded() -> None:
    current = _edge("mary", "manual")

    assert choose_speaker([current, _edge("john", "model", overrides_manual=True)]).speaker == current


def test_a_superseded_correction_is_reported_apart_from_the_other_verdicts() -> None:
    superseded = _edge("mary", "manual", text_changed=True)
    choice = choose_speaker([_edge("john", "pronoun"), _edge("john", "model", overrides_manual=True), superseded])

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
    choice = choose_speaker([_edge("mary", "manual", text_changed=True), _edge("john", "model", overrides_manual=True, reason="r")])

    assert not choice.disputed


def test_the_model_disagreeing_only_with_a_pronoun_is_no_dispute() -> None:
    assert not choose_speaker([_edge("john", "pronoun"), _edge("mary", "model")]).disputed


def test_a_dispute_without_a_reason_has_none() -> None:
    choice = choose_speaker([_edge("john", "name"), _edge("mary", "model")])

    assert choice.disputed
    assert choice.dispute_reason is None


def test_an_entry_parses_into_its_ordinal_title_and_hash() -> None:
    assert parse_speaker_entry("2:Jeremiah Adams@9c01") == SpeakerEntry(ordinal=2, title="Jeremiah Adams", text_hash="9c01")


def test_the_hash_follows_the_last_at_sign() -> None:
    assert parse_speaker_entry("1:Ann@Home@3fa2") == SpeakerEntry(ordinal=1, title="Ann@Home", text_hash="3fa2")


def test_malformed_entries_do_not_parse() -> None:
    for entry in ("x:Mary@3fa2", "1:Mary", "1:@3fa2", "0:Mary@3fa2", "1:Mary@3fa", "1:Mary@3FA2"):
        assert parse_speaker_entry(entry) is None, entry


_CAST = {"mary": "c-mary", "john": "c-john"}


def _resolve(paragraphs: list[Paragraph]) -> dict[str, ManualVerdict]:
    texts = [[sentence.get_text() for sentence in paragraph.sentences] for paragraph in paragraphs]
    return resolve_manual_speakers(paragraphs, build_utterances(paragraphs, find_dialogue(texts).spans), _CAST)


def _exchange(*entries: str, first: str = "Come here,", second: str = "Why?") -> Paragraph:
    paragraph = _paragraph("p1", _sentence("s1", f'"{first}" she said. '), _sentence("s2", f'"{second}" he asked.'))
    paragraph.manual_speakers = list(entries)
    return paragraph


def _id(text: str, n: int = 1, paragraph_id: str = "p1") -> str:
    return f"{paragraph_id}:{_digest(text)[:12]}:{n}"


def _h(text: str) -> str:
    return _digest(text)[:4]


def test_a_current_correction_applies_to_its_ordinal() -> None:
    verdicts = _resolve([_exchange(f"2:Mary@{_h('Why?')}")])

    assert verdicts == {_id("Why?"): ManualVerdict(character_id="c-mary", text_changed=False)}


def test_titles_match_without_regard_to_case() -> None:
    assert _resolve([_exchange(f"1:MARY@{_h('Come here,')}")])[_id("Come here,")].character_id == "c-mary"


def test_a_correction_whose_quote_moved_is_rehomed_by_its_hash() -> None:
    verdicts = _resolve([_exchange(f"1:John@{_h('Why?')}")])

    assert verdicts == {_id("Why?"): ManualVerdict(character_id="c-john", text_changed=False)}


def test_a_correction_whose_words_changed_applies_to_its_ordinal_as_stale() -> None:
    verdicts = _resolve([_exchange(f"2:John@{_h('Why not?')}")])

    assert verdicts == {_id("Why?"): ManualVerdict(character_id="c-john", text_changed=True)}


def test_rehoming_never_displaces_a_current_correction() -> None:
    verdicts = _resolve([_exchange(f"1:Mary@{_h('Come here,')}", f"2:John@{_h('Come here,')}")])

    assert verdicts[_id("Come here,")].character_id == "c-mary"
    assert verdicts[_id("Why?")] == ManualVerdict(character_id="c-john", text_changed=True)


def test_rehoming_needs_exactly_one_utterance_with_the_hash() -> None:
    paragraph = _exchange(f"1:John@{_h('No.')}", first="Stop.", second="No.")
    paragraph.sentences.append(_sentence("s3", ' "No."'))

    verdicts = _resolve([paragraph])

    assert verdicts == {_id("Stop."): ManualVerdict(character_id="c-john", text_changed=True)}


def test_a_rehomed_correction_beats_a_stale_one_on_the_same_utterance() -> None:
    verdicts = _resolve([_exchange("2:John@zzzz", f"1:Mary@{_h('Why?')}")])

    assert verdicts == {_id("Why?"): ManualVerdict(character_id="c-mary", text_changed=False)}


def test_the_later_of_two_equal_corrections_wins() -> None:
    verdicts = _resolve([_exchange(f"1:Mary@{_h('Come here,')}", f"1:John@{_h('Come here,')}")])

    assert verdicts[_id("Come here,")].character_id == "c-john"


def test_corrections_that_cannot_apply_are_left_out() -> None:
    verdicts = _resolve([_exchange("5:Mary@zzzz", f"1:Nobody@{_h('Come here,')}", "garbled")])

    assert not verdicts


def test_corrections_apply_only_to_utterances_starting_in_their_paragraph() -> None:
    opening = _paragraph("p1", _sentence("s1", '"It was late. '))
    continuation = _paragraph("p2", _sentence("s2", '"We left." '), _sentence("s3", '"Good," he said.'))
    continuation.manual_speakers = [f"1:Mary@{_h('Good,')}"]

    verdicts = _resolve([opening, continuation])

    assert verdicts == {_id("Good,", paragraph_id="p2"): ManualVerdict(character_id="c-mary", text_changed=False)}


def _record(utterance_id: str, *edges: SpeakerEdge) -> UtteranceRecord:
    return UtteranceRecord(id=utterance_id, paragraph_id="p1", ordinal=1, text="Hi", text_hash="abcd", edges=edges)


def test_each_quoted_token_is_marked_with_its_utterances_chosen_speaker() -> None:
    records = [_record("u-1", _edge("john", "name"), _edge("mary", "model")), _record("u-2", _edge("john", "pronoun"))]

    marks = speaker_marks(records, {"u-1": ["t1", "t2"], "u-2": ["t5"]})

    assert marks == {
        "t1": SpeakerMark(title="Mary", utterance_id="u-1"),
        "t2": SpeakerMark(title="Mary", utterance_id="u-1"),
        "t5": SpeakerMark(title="John", utterance_id="u-2"),
    }


def test_an_unresolved_or_unjudged_quote_is_marked_with_an_empty_title() -> None:
    unresolved = SpeakerEdge(character_id="unresolved", title=None, method="unresolved", confidence=0.0)

    marks = speaker_marks([_record("u-1", unresolved), _record("u-2")], {"u-1": ["t1"], "u-2": ["t2"]})

    assert marks == {"t1": SpeakerMark(title="", utterance_id="u-1"), "t2": SpeakerMark(title="", utterance_id="u-2")}


def test_an_utterance_without_tokens_marks_nothing() -> None:
    assert not speaker_marks([_record("u-1", _edge("mary", "name"))], {})


def test_a_chapters_speaker_markup_comes_from_its_stored_utterances_and_their_tokens() -> None:
    sentence_repo = MagicMock()
    sentence_repo.list_utterances.return_value = [_record("u-1", _edge("mary", "manual"))]
    sentence_repo.utterance_tokens.return_value = {"u-1": ["t1"]}

    marks = speaker_markup("c1", owner="acct-1", sentence_repo=sentence_repo)

    assert marks == {"t1": SpeakerMark(title="Mary", utterance_id="u-1")}
    sentence_repo.list_utterances.assert_called_once_with("c1", owner="acct-1")
    sentence_repo.utterance_tokens.assert_called_once_with("c1", owner="acct-1")


def test_without_a_sentence_repository_there_is_no_speaker_markup() -> None:
    assert not speaker_markup("c1", owner="acct-1", sentence_repo=None)


def test_the_view_of_an_overridden_correction_matches_the_specified_record() -> None:
    record = UtteranceRecord(
        id="p-42:9b3e07c51a2d:1",
        paragraph_id="p-42",
        ordinal=2,
        text="Why?",
        text_hash="e07c",
        edges=(
            SpeakerEdge(
                character_id="c-john",
                title="John",
                method="model",
                confidence=0.95,
                overrides_manual=True,
                reason="John answers Mary's order",
            ),
            SpeakerEdge(character_id="c-mary", title="Mary", method="manual", confidence=1.0, text_changed=True),
            SpeakerEdge(character_id="c-john", title="John", method="pronoun", confidence=0.8, reference="he"),
        ),
    )

    assert utterance_view(record) == {
        "id": "p-42:9b3e07c51a2d:1",
        "paragraph_id": "p-42",
        "ordinal": 2,
        "text": "Why?",
        "text_hash": "e07c",
        "speaker": {
            "character_id": "c-john",
            "title": "John",
            "method": "model",
            "confidence": 0.95,
            "overrides_manual": True,
            "reason": "John answers Mary's order",
        },
        "superseded_manual": {"character_id": "c-mary", "title": "Mary"},
        "other_verdicts": [{"character_id": "c-john", "title": "John", "method": "pronoun", "confidence": 0.8, "reference": "he"}],
        "disputed": False,
        "dispute_reason": None,
    }


def test_the_view_of_a_disputed_name_tag_reports_the_dispute() -> None:
    record = _record("u-1", _edge("john", "name", reference="John"), _edge("mary", "model", reason="Mary gives the order"))

    view = utterance_view(record)

    assert view["speaker"] == {
        "character_id": "mary",
        "title": "Mary",
        "method": "model",
        "confidence": 0.9,
        "reason": "Mary gives the order",
    }
    assert view["other_verdicts"] == [{"character_id": "john", "title": "John", "method": "name", "confidence": 1.0, "reference": "John"}]
    assert view["superseded_manual"] is None
    assert view["disputed"] is True
    assert view["dispute_reason"] == "Mary gives the order"


def test_the_view_of_an_unresolved_quote_has_no_title() -> None:
    unresolved = SpeakerEdge(character_id="unresolved", title=None, method="unresolved", confidence=0.0, reference="she")

    assert utterance_view(_record("u-1", unresolved))["speaker"] == {
        "character_id": "unresolved",
        "title": None,
        "method": "unresolved",
        "confidence": 0.0,
        "reference": "she",
    }


def test_the_view_of_an_unjudged_quote_has_no_speaker() -> None:
    view = utterance_view(_record("u-1"))

    assert view["speaker"] is None
    assert view["other_verdicts"] == []


def test_spoken_by_chapter_counts_only_the_chosen_speaker() -> None:
    utterance = _record("u-1", _edge("john", "pronoun"), _edge("mary", "manual"))

    assert spoken_by_chapter({"c-1": [utterance]}) == {"c-1": ["mary"]}


def test_spoken_by_chapter_follows_a_model_verdict_that_supersedes_a_stale_manual_one() -> None:
    stale = _edge("mary", "manual", text_changed=True)
    utterance = _record("u-1", stale, _edge("john", "model", overrides_manual=True))

    assert spoken_by_chapter({"c-1": [utterance]}) == {"c-1": ["john"]}


def test_spoken_by_chapter_lists_each_speaker_once_sorted() -> None:
    utterances = [_record("u-1", _edge("mary", "name")), _record("u-2", _edge("john", "name")), _record("u-3", _edge("mary", "model"))]

    assert spoken_by_chapter({"c-1": utterances}) == {"c-1": ["john", "mary"]}


def test_spoken_by_chapter_skips_unresolved_and_unattributed_utterances() -> None:
    unresolved = SpeakerEdge(character_id="unresolved", title=None, method="unresolved", confidence=0.0)

    assert spoken_by_chapter({"c-1": [_record("u-1", unresolved), _record("u-2")]}) == {"c-1": []}


def test_a_not_dialogue_entry_gives_its_quote_to_nobody() -> None:
    verdicts = _resolve([_exchange(f"2:-@{_h('Why?')}")])

    assert verdicts == {_id("Why?"): ManualVerdict(character_id="unresolved", text_changed=False)}


def test_a_not_dialogue_entry_still_applies_after_its_words_change() -> None:
    verdicts = _resolve([_exchange("2:-@0000")])

    assert verdicts == {_id("Why?"): ManualVerdict(character_id="unresolved", text_changed=True)}


def test_an_unknown_speaker_entry_gives_its_quote_to_nobody_and_says_it_is_dialogue() -> None:
    verdicts = _resolve([_exchange(f"2:?@{_h('Why?')}")])

    assert verdicts == {_id("Why?"): ManualVerdict(character_id="unresolved", text_changed=False, speaker_unknown=True)}


def test_the_dialogs_view_tells_an_unknown_speaker_from_not_dialogue() -> None:
    unknown = SpeakerEdge(character_id="unresolved", title=None, method="manual", confidence=1.0, speaker_unknown=True)
    not_dialogue = SpeakerEdge(character_id="unresolved", title=None, method="manual", confidence=1.0)

    assert utterance_view(_record("u-1", unknown))["speaker"]["speaker_unknown"] is True
    assert "speaker_unknown" not in utterance_view(_record("u-1", not_dialogue))["speaker"]


@pytest.mark.parametrize("speaker_unknown", [False, True])
def test_the_model_never_supersedes_or_disputes_a_quote_the_writer_gave_to_nobody(speaker_unknown: bool) -> None:
    for text_changed in (False, True):
        nobody = SpeakerEdge(
            character_id="unresolved",
            title=None,
            method="manual",
            confidence=1.0,
            text_changed=text_changed,
            speaker_unknown=speaker_unknown,
        )
        choice = choose_speaker([_edge("mary", "name"), nobody, _edge("john", "model", overrides_manual=True, reason="r")])

        assert choice.speaker == nobody
        assert choice.superseded_manual is None
        assert not choice.disputed
        assert choice.dispute_reason is None


def test_a_not_dialogue_quote_is_marked_with_an_empty_title_and_counts_for_nobody() -> None:
    nobody = SpeakerEdge(character_id="unresolved", title=None, method="manual", confidence=1.0)
    record = _record("u-1", nobody, _edge("john", "model"))

    assert speaker_marks([record], {"u-1": ["t1"]}) == {"t1": SpeakerMark(title="", utterance_id="u-1")}
    assert spoken_by_chapter({"c1": [record]}) == {"c1": []}
