"""Tests for the save-time dialogue pipeline."""

from __future__ import annotations

import hashlib
from unittest.mock import MagicMock

from dockb.infrastructure.markdown.writer import SpeakerMark
from dockb.models.chapter import Chapter
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import POS, Token
from dockb.models.utterance import SpeakerEdge, UtteranceRecord
from dockb.services import dialogue_pipeline
from dockb.services.dialogue import CLOSING_QUOTE, OPENING_QUOTE
from dockb.services.speakers import SpeakerVerdict
from dockb.services.utterances import ManualVerdict, Utterance, UtteranceSpan, utterance_text_hash

_OWNER = "acct-1"
_DOC = "d-1"
_CHAPTER = "ch-1"


def _token(token_id: str, text: str, pos: POS, trailing_ws: str = " ", lemma: str = "") -> Token:
    return Token(id=token_id, text=text, pos=pos, trailing_ws=trailing_ws, lemma=lemma or text.lower())


def _dialogue_sentence() -> Sentence:
    return Sentence(
        id="s-1",
        tokens=[
            _token("t-0", '"', POS.PUNCT, trailing_ws=""),
            _token("t-1", "Hello", POS.INTJ, trailing_ws=""),
            _token("t-2", ",", POS.PUNCT, trailing_ws=""),
            _token("t-3", '"', POS.PUNCT, trailing_ws=" "),
            _token("t-4", "Mary", POS.PROPN),
            _token("t-5", "said", POS.VERB, trailing_ws="", lemma="say"),
            _token("t-6", ".", POS.PUNCT, trailing_ws=""),
        ],
    )


def _chapter(sentence: Sentence) -> Chapter:
    return Chapter(id=_CHAPTER, title="Opening", paragraphs=[Paragraph(sentences=[sentence])])


def _characters() -> list[Chapter]:
    return [Chapter(id="c-1", category="Character", title="Mary", first_name="Mary")]


def _repos(sentence: Sentence, characters: list[Chapter] | None = None, *, name_found: bool = True):
    chapter_repo = MagicMock()
    chapter_repo.find_document_id.return_value = _DOC
    chapter_repo.load.return_value = _chapter(sentence)
    chapter_repo.list_characters.return_value = characters if characters is not None else _characters()
    chapter_repo.find_character_by_name.return_value = {"id": "c-1", "title": "Mary"} if name_found else None
    sentence_repo = MagicMock()
    return chapter_repo, sentence_repo


def test_the_pipeline_stamps_dialogue_quote_fixes_and_the_speaker() -> None:
    sentence = _dialogue_sentence()
    chapter_repo, sentence_repo = _repos(sentence)

    dialogue_pipeline.evaluate_chapter_dialogue(_CHAPTER, owner=_OWNER, chapter_repo=chapter_repo, sentence_repo=sentence_repo)

    chapter_repo.find_document_id.assert_called_once_with(_CHAPTER, _OWNER)
    chapter_repo.list_characters.assert_called_once_with(_DOC, _OWNER)

    stamps = sentence_repo.stamp_dialogue.call_args.args[0]
    assert len(stamps) == 1
    stamp = stamps[0]
    assert stamp["sentence_id"] == "s-1"
    assert stamp["is_dialogue"] is True
    assert stamp["start_token"] == 1
    assert stamp["end_token"] == 2
    assert stamp["spans"] == [(1, 2)]
    assert stamp["checked_at"]
    assert stamp["tokens"] == [
        {"id": "t-0", "text": OPENING_QUOTE, "trailing_ws": ""},
        {"id": "t-3", "text": CLOSING_QUOTE, "trailing_ws": " "},
    ]
    assert sentence_repo.stamp_dialogue.call_args.kwargs == {"owner": _OWNER}

    assert sentence_repo.write_utterances.call_args.args[0] == _CHAPTER
    assert sentence_repo.write_utterances.call_args.kwargs == {"owner": _OWNER}
    (row,) = sentence_repo.write_utterances.call_args.args[1]
    assert row["text"] == "Hello,"
    assert row["ordinal"] == 1
    assert row["spans"] == [{"sentence_id": "s-1", "start_token": 1, "end_token": 2}]
    assert row["speaker"] == {"character_id": "c-1", "method": "name", "confidence": 1.0, "reference": "Mary"}
    assert row["checked_at"] == stamp["checked_at"]


def test_the_pipeline_keeps_an_unresolved_reference_on_the_edge() -> None:
    sentence = _dialogue_sentence()
    chapter_repo, sentence_repo = _repos(sentence, characters=[], name_found=False)

    dialogue_pipeline.evaluate_chapter_dialogue(_CHAPTER, owner=_OWNER, chapter_repo=chapter_repo, sentence_repo=sentence_repo)

    (row,) = sentence_repo.write_utterances.call_args.args[1]
    assert row["speaker"] == {"character_id": "unresolved", "method": "unresolved", "confidence": 0.0, "reference": "Mary"}


def test_the_pipeline_skips_sentences_already_checked() -> None:
    sentence = _dialogue_sentence()
    sentence.dialogue_checked_at = "2026-01-02T03:04:05+00:00"
    chapter_repo, sentence_repo = _repos(sentence)

    dialogue_pipeline.evaluate_chapter_dialogue(_CHAPTER, owner=_OWNER, chapter_repo=chapter_repo, sentence_repo=sentence_repo)

    sentence_repo.stamp_dialogue.assert_not_called()
    sentence_repo.write_utterances.assert_not_called()


def test_the_pipeline_writes_every_utterance_of_the_chapter_when_one_sentence_changed() -> None:
    checked = _dialogue_sentence()
    checked.dialogue_checked_at = "2026-01-02T03:04:05+00:00"
    changed = Sentence(
        id="s-2",
        tokens=[
            _token("u-0", '"', POS.PUNCT, trailing_ws=""),
            _token("u-1", "Bye", POS.INTJ, trailing_ws=""),
            _token("u-2", '"', POS.PUNCT, trailing_ws=""),
        ],
    )
    chapter_repo, sentence_repo = _repos(checked)
    chapter_repo.load.return_value = Chapter(
        id=_CHAPTER, title="Opening", paragraphs=[Paragraph(id="p-1", sentences=[checked]), Paragraph(id="p-2", sentences=[changed])]
    )

    dialogue_pipeline.evaluate_chapter_dialogue(_CHAPTER, owner=_OWNER, chapter_repo=chapter_repo, sentence_repo=sentence_repo)

    assert [stamp["sentence_id"] for stamp in sentence_repo.stamp_dialogue.call_args.args[0]] == ["s-2"]
    rows = sentence_repo.write_utterances.call_args.args[1]
    assert [(row["paragraph_id"], row["text"]) for row in rows] == [("p-1", "Hello,"), ("p-2", "Bye")]


def test_utterance_rows_carry_each_utterance_and_its_groups_speaker() -> None:
    utterance = Utterance(
        id="p-1:abc:1",
        paragraph_id="p-1",
        ordinal=1,
        text="Hello,",
        text_hash="abcd",
        group=3,
        spans=(UtteranceSpan("s-1", 1, 2),),
    )
    verdict = SpeakerVerdict(group=3, reference="she", character_id="c-1", method="gender", confidence=0.8)

    rows = dialogue_pipeline.utterance_rows([utterance], [verdict], {}, "2026-12-02T00:00:00+00:00")

    assert rows == [
        {
            "id": "p-1:abc:1",
            "paragraph_id": "p-1",
            "ordinal": 1,
            "text": "Hello,",
            "text_hash": "abcd",
            "checked_at": "2026-12-02T00:00:00+00:00",
            "spans": [{"sentence_id": "s-1", "start_token": 1, "end_token": 2}],
            "speaker": {"character_id": "c-1", "method": "gender", "confidence": 0.8, "reference": "she"},
            "manual": None,
        }
    ]


def test_utterance_rows_carry_the_manual_correction_applied_to_each_utterance() -> None:
    utterance = Utterance(id="u-1", paragraph_id="p-1", ordinal=1, text="Hi", text_hash="abcd", group=1, spans=())
    verdict = SpeakerVerdict(group=1, reference="", character_id="unresolved", method="unresolved", confidence=0.0)
    manual = {"u-1": ManualVerdict(character_id="c-1", text_changed=True)}

    (row,) = dialogue_pipeline.utterance_rows([utterance], [verdict], manual, "t")

    assert row["manual"] == {"character_id": "c-1", "text_changed": True, "speaker_unknown": False}


def test_the_pipeline_applies_the_paragraphs_manual_corrections() -> None:
    sentence = _dialogue_sentence()
    chapter_repo, sentence_repo = _repos(sentence, characters=[Chapter(id="c-7", category="Character", title="Jael")])
    paragraph = Paragraph(id="p-1", sentences=[sentence], manual_speakers=[f"1:jael@{utterance_text_hash('Hello,')}"])
    chapter_repo.load.return_value = Chapter(id=_CHAPTER, title="Opening", paragraphs=[paragraph])

    dialogue_pipeline.evaluate_chapter_dialogue(_CHAPTER, owner=_OWNER, chapter_repo=chapter_repo, sentence_repo=sentence_repo)

    (row,) = sentence_repo.write_utterances.call_args.args[1]
    assert row["manual"] == {"character_id": "c-7", "text_changed": False, "speaker_unknown": False}


def _expected_marks(records: list[UtteranceRecord]) -> dict[str, SpeakerMark]:
    chapter_repo = MagicMock()
    chapter_repo.list_characters.return_value = [*_characters(), Chapter(id="c-2", category="Character", title="John")]
    chapter_repo.find_character_by_name.return_value = {"id": "c-1", "title": "Mary"}
    sentence_repo = MagicMock()
    sentence_repo.list_utterances.return_value = records
    chapter = _chapter(_dialogue_sentence())
    chapter.paragraphs[0].id = "p-1"
    marks = dialogue_pipeline.expected_speaker_marks(chapter, _DOC, owner=_OWNER, chapter_repo=chapter_repo, sentence_repo=sentence_repo)
    sentence_repo.write_utterances.assert_not_called()
    sentence_repo.stamp_dialogue.assert_not_called()
    return marks


_HELLO_ID = f"p-1:{hashlib.sha256(b'Hello,').hexdigest()[:12]}:1"


def test_the_expected_marks_are_those_the_next_pass_will_store() -> None:
    mark = SpeakerMark(title="Mary", utterance_id=_HELLO_ID)

    assert _expected_marks([]) == {"t-1": mark, "t-2": mark}


def test_the_expected_marks_keep_the_models_speaker_of_an_unchanged_quote() -> None:
    john = SpeakerEdge(character_id="c-2", title="John", method="model", confidence=0.9)
    stale_name = SpeakerEdge(character_id="c-9", title="Old", method="manual", confidence=1.0)
    stored = UtteranceRecord(id=_HELLO_ID, paragraph_id="p-1", ordinal=1, text="Hello,", text_hash="x", edges=(john, stale_name))

    assert {mark.title for mark in _expected_marks([stored]).values()} == {"John"}


def test_the_stored_marks_stand_where_no_pass_will_run() -> None:
    mary = SpeakerEdge(character_id="c-1", title="Mary", method="name", confidence=1.0)
    sentence_repo = MagicMock()
    sentence_repo.list_utterances.return_value = [
        UtteranceRecord(id="stored", paragraph_id="p-1", ordinal=1, text="Hello,", text_hash="x", edges=(mary,))
    ]
    sentence_repo.utterance_tokens.return_value = {"stored": ["t-1"]}
    checked = _chapter(_dialogue_sentence())
    checked.paragraphs[0].sentences[0].dialogue_checked_at = "2026-12-01T00:00:00+00:00"
    character = _chapter(_dialogue_sentence())
    character.category = "Character"

    for chapter in (checked, character):
        marks = dialogue_pipeline.expected_speaker_marks(chapter, _DOC, owner=_OWNER, chapter_repo=MagicMock(), sentence_repo=sentence_repo)
        assert marks == {"t-1": SpeakerMark(title="Mary", utterance_id="stored")}


def _single_quoted_sentence() -> Sentence:
    sentence = _dialogue_sentence()
    for index in (0, 3):
        sentence.tokens[index].text = "'"
    return sentence


def test_the_pipeline_finds_single_quoted_dialogue_in_a_document_that_uses_it() -> None:
    chapter_repo, sentence_repo = _repos(_single_quoted_sentence())
    chapter_repo.find_dialogue_quotes.return_value = "single"

    dialogue_pipeline.evaluate_chapter_dialogue(_CHAPTER, owner=_OWNER, chapter_repo=chapter_repo, sentence_repo=sentence_repo)

    chapter_repo.find_dialogue_quotes.assert_called_once_with(_CHAPTER, _OWNER)
    (stamp,) = sentence_repo.stamp_dialogue.call_args.args[0]
    assert stamp["spans"] == [(1, 2)]
    assert [token["text"] for token in stamp["tokens"]] == ["‘", "’"]


def test_the_pipeline_ignores_single_quotes_in_a_document_that_uses_double() -> None:
    chapter_repo, sentence_repo = _repos(_single_quoted_sentence())
    chapter_repo.find_dialogue_quotes.return_value = "double"

    dialogue_pipeline.evaluate_chapter_dialogue(_CHAPTER, owner=_OWNER, chapter_repo=chapter_repo, sentence_repo=sentence_repo)

    assert sentence_repo.write_utterances.call_args.args[1] == []


def test_the_expected_marks_follow_the_documents_kind_of_quote() -> None:
    chapter_repo, sentence_repo = _repos(_single_quoted_sentence())
    chapter_repo.find_dialogue_quotes.return_value = "single"
    sentence_repo.list_utterances.return_value = []
    chapter = chapter_repo.load.return_value
    chapter.paragraphs[0].id = "p-1"

    marks = dialogue_pipeline.expected_speaker_marks(chapter, _DOC, owner=_OWNER, chapter_repo=chapter_repo, sentence_repo=sentence_repo)

    assert set(marks.values()) == {SpeakerMark(title="Mary", utterance_id=_HELLO_ID)}
