"""Tier 2 of the mention pipeline: the model judges the ambiguous candidates."""

import logging
from unittest.mock import MagicMock

import pytest

from dockb.infrastructure.accounts.model_usage import UsagePurpose
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import POS, Token
from dockb.services import mentions as mentions_module
from dockb.services.mentions import judge_ambiguous
from dockb.services.openai_usage import UsageContext


def _candidate(key: str, sentence: str, character_title: str, names: list[str]) -> dict:
    return {"key": key, "sentence": sentence, "character_title": character_title, "names": names}


def test_one_call_judges_every_candidate_and_returns_the_verdicts() -> None:
    calls = []

    def complete(prompt: str) -> str:
        calls.append(prompt)
        return '{"1": true, "2": false}'

    verdicts = judge_ambiguous(
        [
            _candidate("p1:k1", "Adams entered the study.", "Jeremiah", ["Jeremiah", "Adams"]),
            _candidate("p2:k2", "Mordecai waited outside.", "Tobias", ["Tobias", "Mordecai"]),
        ],
        complete=complete,
    )

    assert verdicts == {"p1:k1": True, "p2:k2": False}
    assert len(calls) == 1
    assert "1. Adams entered the study." in calls[0]
    assert "Jeremiah" in calls[0]
    assert "2. Mordecai waited outside." in calls[0]


def test_a_fenced_json_answer_is_accepted() -> None:
    answer = '```json\n{"1": true, "2": false}\n```'

    verdicts = judge_ambiguous(
        [
            _candidate("p1:k1", "Adams entered the study.", "Jeremiah", ["Jeremiah", "Adams"]),
            _candidate("p2:k2", "Mordecai waited outside.", "Tobias", ["Tobias", "Mordecai"]),
        ],
        complete=lambda prompt: answer,
    )

    assert verdicts == {"p1:k1": True, "p2:k2": False}


def test_a_model_or_network_failure_is_benign() -> None:
    def complete(prompt: str) -> str:
        raise RuntimeError("the model is down")

    verdicts = judge_ambiguous(
        [_candidate("p1:k1", "Adams entered.", "Jeremiah", ["Adams"])],
        complete=complete,
    )

    assert verdicts == {"p1:k1": None}  # unresolved, not false


def test_an_unparseable_answer_is_benign() -> None:
    verdicts = judge_ambiguous(
        [_candidate("p1:k1", "Adams entered.", "Jeremiah", ["Adams"])],
        complete=lambda prompt: "I cannot help with that.",
    )

    assert verdicts == {"p1:k1": None}


def test_an_unparseable_answer_is_reported_without_its_text(caplog: pytest.LogCaptureFixture) -> None:
    raw_answer = "I cannot help with that."

    with caplog.at_level(logging.WARNING, logger="dockb.services.mentions"):
        verdicts = judge_ambiguous(
            [_candidate("p1:k1", "Adams entered.", "Jeremiah", ["Adams"])],
            complete=lambda prompt: raw_answer,
        )

    assert verdicts == {"p1:k1": None}
    assert "The mention judge's answer was not a JSON verdict object" in caplog.text
    assert raw_answer not in caplog.text


def test_no_candidates_makes_no_call() -> None:
    def complete(prompt: str) -> str:
        raise AssertionError("the model must not be called")

    assert judge_ambiguous([], complete=complete) == {}


def _paragraph(par_id: str, words_and_pos: list[tuple[str, POS]]) -> Paragraph:
    paragraph = Paragraph(id=par_id, state=DataState.SYNC)
    sentence = Sentence(state=DataState.SYNC)
    for text, pos in words_and_pos:
        sentence.tokens.append(Token(text=text, trailing_ws=" ", pos=pos, state=DataState.SYNC))
    paragraph.sentences.append(sentence)
    return paragraph


def _ambiguity_fixture(monkeypatch):
    """A document whose 'Adams' is ambiguous between Jeremiah and Jael."""

    chapter = Chapter(id="c1", title="Opening 1", state=DataState.SYNC)
    chapter.paragraphs.append(_paragraph("p1", [("Adams", POS.PROPN), ("waited", POS.VERB)]))
    jeremiah = Chapter(id="k1", title="Jeremiah", category="Character", state=DataState.SYNC)
    jeremiah.first_name = "Jeremiah"
    jeremiah.surname = "Adams"
    jeremiah.nicknames = ["Adams"]
    jael = Chapter(id="k2", title="Jael", category="Character", state=DataState.SYNC)
    jael.first_name = "Jael"
    jael.surname = "Adams"
    jael.nicknames = ["Adams"]

    mentions_repo = MagicMock()
    mentions_repo.paragraph_states.return_value = [{"id": "p1", "state": 1}]
    chapter_repo = MagicMock()
    chapter_repo.load.return_value = chapter
    chapter_repo.find_document_id.return_value = "d1"
    chapter_repo.list_characters.return_value = [jeremiah, jael]

    monkeypatch.setenv("OPENAI_API_KEY", "key-test")
    return mentions_repo, chapter_repo


def test_a_true_verdict_stamps_the_paragraph_as_a_mention(monkeypatch) -> None:
    from dockb.services.mentions import evaluate_chapter_tier2

    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)

    evaluate_chapter_tier2(
        "c1",
        owner="acct-1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        complete=lambda prompt: '{"1": true, "2": false}',
    )

    stamped = mentions_repo.stamp_many.call_args
    assert stamped is not None
    stamps = stamped.args[0]
    assert stamps[0]["paragraph_id"] == "p1"
    assert stamps[0]["checked_at"]
    assert stamps[0]["verdicts"] == [{"character_id": "k1", "method": "model", "confidence": 1.0}]


def test_a_false_verdict_stamps_the_paragraph_as_mentioning_nobody(monkeypatch) -> None:
    from dockb.services.mentions import evaluate_chapter_tier2

    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)

    evaluate_chapter_tier2(
        "c1",
        owner="acct-1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        complete=lambda prompt: '{"1": false, "2": false}',
    )

    stamped = mentions_repo.stamp_many.call_args
    assert stamped is not None
    stamps = stamped.args[0]
    assert stamps[0]["verdicts"] == []
    assert stamps[0]["checked_at"]


def test_no_ai_skips_the_model_with_a_warning(monkeypatch, caplog) -> None:
    from dockb.services.mentions import evaluate_chapter_tier2

    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)
    complete = MagicMock(side_effect=AssertionError("no-ai must not call"))

    with caplog.at_level("WARNING"):
        evaluate_chapter_tier2(
            "c1",
            owner="acct-1",
            mentions_repo=mentions_repo,
            chapter_repo=chapter_repo,
            complete=complete,
            no_ai=True,
        )

    complete.assert_not_called()
    mentions_repo.stamp_many.assert_not_called()
    assert any("no-ai" in record.message or "no_ai" in record.message or "prevented" in record.message for record in caplog.records)


def test_an_unresolved_candidate_leaves_the_paragraph_unstamped(monkeypatch) -> None:
    from dockb.services.mentions import evaluate_chapter_tier2

    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)

    evaluate_chapter_tier2(
        "c1",
        owner="acct-1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        complete=lambda prompt: "no thanks",
    )

    mentions_repo.stamp_many.assert_not_called()


def test_a_missing_api_key_makes_no_call(monkeypatch) -> None:
    from dockb.services.mentions import evaluate_chapter_tier2

    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    complete = MagicMock(side_effect=AssertionError("no key, no call"))

    evaluate_chapter_tier2(
        "c1",
        owner="acct-1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        complete=complete,
    )

    complete.assert_not_called()
    mentions_repo.stamp_many.assert_not_called()


class _Span:  # pylint: disable=too-few-public-methods
    """One entity span of the fake spaCy doc."""

    def __init__(self, text: str, label: str) -> None:
        self.text = text
        self.label_ = label


class _FakeDoc:  # pylint: disable=too-few-public-methods
    """A spaCy doc stand-in carrying only its entity spans."""

    def __init__(self, spans: list[_Span]) -> None:
        self.ents = spans


def _fake_nlp(spans: list[_Span]):
    """A spaCy model stand-in that always returns *spans* as the doc's entities."""

    def nlp(_text: str) -> _FakeDoc:
        return _FakeDoc(spans)

    return nlp


def _ner_fixture(monkeypatch):
    """'Adams waited.' is pending; the fake NER sees a full-name PERSON span."""
    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)
    nlp = _fake_nlp([_Span("Jeremiah Adams", "PERSON")])
    return mentions_repo, chapter_repo, nlp


def test_a_person_span_matching_one_candidate_resolves_it_without_the_model(monkeypatch) -> None:
    from dockb.services.mentions import evaluate_chapter_tier2

    mentions_repo, chapter_repo, nlp = _ner_fixture(monkeypatch)
    # the model is only asked about k2 (Jael): the span named Jeremiah exactly
    complete = MagicMock(return_value='{"1": false}')

    evaluate_chapter_tier2(
        "c1",
        owner="acct-1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        complete=complete,
        nlp=nlp,
    )

    assert complete.call_count == 1
    stamped = mentions_repo.stamp_many.call_args
    assert stamped is not None
    stamps = stamped.args[0]
    assert stamps[0]["paragraph_id"] == "p1"
    assert stamps[0]["checked_at"]
    assert [v["character_id"] for v in stamps[0]["verdicts"]] == ["k1"]
    assert all(v["method"] == "name" for v in stamps[0]["verdicts"])


def test_a_person_span_two_candidates_claim_does_not_resolve(monkeypatch) -> None:
    from dockb.services.mentions import evaluate_chapter_tier2

    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)
    nlp = _fake_nlp([_Span("Adams", "PERSON")])

    evaluate_chapter_tier2(
        "c1",
        owner="acct-1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        complete=lambda prompt: '{"1": true, "2": false}',
        nlp=nlp,
    )

    stamped = mentions_repo.stamp_many.call_args
    assert stamped is not None
    stamps = stamped.args[0]
    assert stamps[0]["checked_at"]  # the model settled it
    assert [v["method"] for v in stamps[0]["verdicts"]] == ["model"]


def test_no_nlp_goes_straight_to_the_model(monkeypatch) -> None:
    from dockb.services.mentions import evaluate_chapter_tier2

    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)

    evaluate_chapter_tier2(
        "c1",
        owner="acct-1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        complete=lambda prompt: '{"1": true, "2": false}',
        nlp=None,
    )

    stamped = mentions_repo.stamp_many.call_args
    assert stamped is not None and stamped.args[0][0]["checked_at"]


def test_a_cancelled_job_never_calls_the_model(monkeypatch) -> None:
    import threading

    from dockb.services.mentions import evaluate_chapter_tier2

    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)

    evaluate_chapter_tier2(
        "c1",
        owner="acct-1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        cancel=threading.Event(),
    )

    mentions_repo.stamp_many.assert_not_called()


def test_a_cancel_after_the_model_answers_stamps_nothing(monkeypatch) -> None:
    """The verdicts an already-flying batch returns are discarded, not stamped."""
    import threading

    from dockb.services.mentions import evaluate_chapter_tier2

    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)
    cancel = threading.Event()

    def answer_then_cancel(_prompt: str) -> str:
        cancel.set()
        return '{"1": true, "2": false}'

    evaluate_chapter_tier2(
        "c1",
        owner="acct-1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        complete=answer_then_cancel,
        cancel=cancel,
    )

    mentions_repo.stamp_many.assert_not_called()


def test_the_default_judges_usage_belongs_to_the_owner_and_the_chapter(monkeypatch) -> None:
    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)
    monkeypatch.setenv("DOCKB_MENTION_JUDGE_MODEL", "gpt-judge")
    calls: list[dict[str, object]] = []

    def fake_complete(_prompt: str, **options: object) -> str:
        calls.append(options)
        return '{"1": true, "2": false}'

    monkeypatch.setattr(mentions_module, "_openai_complete", fake_complete)

    mentions_module.evaluate_chapter_tier2("c1", owner="acct-1", mentions_repo=mentions_repo, chapter_repo=chapter_repo)

    context = UsageContext(account_id="acct-1", purpose=UsagePurpose.MENTION_JUDGE, document_id="d1", chapter_id="c1")
    assert calls == [{"usage_context": context, "model": "gpt-judge"}]


def _forbid_the_model(monkeypatch) -> MagicMock:
    complete = MagicMock(side_effect=AssertionError("a save must not call the model"))
    monkeypatch.setattr(mentions_module, "_openai_complete", complete)
    return complete


def test_a_saved_chapters_job_keeps_what_ner_settled_and_calls_no_model(monkeypatch) -> None:
    mentions_repo, chapter_repo, nlp = _ner_fixture(monkeypatch)
    complete = _forbid_the_model(monkeypatch)

    mentions_module.MentionsJob(chapter_id="c1", mentions_repo=mentions_repo, chapter_repo=chapter_repo, owner="acct-1", nlp=nlp).run()

    complete.assert_not_called()
    (stamp,) = mentions_repo.stamp_many.call_args.args[0]
    assert [verdict["character_id"] for verdict in stamp["verdicts"]] == ["k1"]
    assert stamp["checked_at"] is None  # Jael is still undecided, so the paragraph stays pending


def test_a_renamed_characters_document_job_calls_no_model(monkeypatch) -> None:
    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)
    chapter_repo.list_by_document.return_value = [{"id": "c1", "category": "Chapter"}]
    complete = _forbid_the_model(monkeypatch)

    mentions_module.DocumentMentionsJob(document_id="d1", mentions_repo=mentions_repo, chapter_repo=chapter_repo, owner="acct-1").run()

    complete.assert_not_called()


@pytest.mark.parametrize("recheck", [True, False])
def test_a_document_job_outdates_the_dialogue_before_any_chapter_only_when_asked(monkeypatch, recheck) -> None:
    order = MagicMock()
    monkeypatch.setattr(mentions_module, "_evaluate_chapter", order.evaluate)
    chapter_repo = MagicMock()
    chapter_repo.list_by_document.return_value = [{"id": "c1", "category": "Chapter"}]

    mentions_module.DocumentMentionsJob(
        document_id="d1",
        mentions_repo=MagicMock(),
        chapter_repo=chapter_repo,
        sentence_repo=order.sentence_repo,
        owner="acct-1",
        recheck_dialogue=recheck,
    ).run()

    names = [call[0] for call in order.mock_calls]
    assert names == (["sentence_repo.outdate_document_dialogue", "evaluate"] if recheck else ["evaluate"])
    if recheck:
        order.sentence_repo.outdate_document_dialogue.assert_called_once_with("d1", owner="acct-1")


def test_judging_a_document_asks_the_model_only_about_manuscript_chapters_with_pending_paragraphs(monkeypatch) -> None:
    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)
    chapter_repo.list_by_document.return_value = [
        {"id": "settled", "category": "Chapter"},
        {"id": "k1", "category": "Character"},
        {"id": "c1", "category": "Chapter"},
    ]
    mentions_repo.paragraph_states.side_effect = lambda owner, *, chapter_id: [
        {"id": "p1", "state": 2 if chapter_id == "settled" else 4, "mentions": []}
    ]
    complete = MagicMock(return_value='{"1": true, "2": false}')
    monkeypatch.setattr(mentions_module, "_openai_complete", complete)
    refreshed: list[str] = []

    mentions_module.judge_document_mentions(
        "d1", owner="acct-1", mentions_repo=mentions_repo, chapter_repo=chapter_repo, refresh_markup=refreshed.append
    )

    assert complete.call_count == 1
    (stamp,) = mentions_repo.stamp_many.call_args.args[0]
    assert stamp["checked_at"]
    assert [verdict["method"] for verdict in stamp["verdicts"]] == ["model"]
    assert refreshed == ["c1"]


def test_one_chapter_that_fails_does_not_stop_the_documents_judging(monkeypatch) -> None:
    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)
    chapter_repo.list_by_document.return_value = [{"id": "broken", "category": "Chapter"}, {"id": "c1", "category": "Chapter"}]
    judged: list[str] = []

    def evaluate(chapter_id: str, **_kwargs: object) -> None:
        if chapter_id == "broken":
            raise ValueError("boom")
        judged.append(chapter_id)

    monkeypatch.setattr(mentions_module, "evaluate_chapter_tier2", evaluate)

    mentions_module.judge_document_mentions("d1", owner="acct-1", mentions_repo=mentions_repo, chapter_repo=chapter_repo)

    assert judged == ["c1"]


def _judge_while(change, mentions_repo, chapter_repo) -> None:
    """Judge chapter c1 with a model call during which *change* happens."""

    def complete(_prompt: str) -> str:
        change()
        return '{"1": true, "2": false, "3": true, "4": false}'

    mentions_module.evaluate_chapter_tier2("c1", owner="acct-1", mentions_repo=mentions_repo, chapter_repo=chapter_repo, complete=complete)


def _two_ambiguous_paragraphs(monkeypatch):
    mentions_repo, chapter_repo = _ambiguity_fixture(monkeypatch)
    chapter_repo.load.return_value.paragraphs.append(_paragraph("p2", [("Adams", POS.PROPN), ("left", POS.VERB)]))
    mentions_repo.paragraph_states.return_value = [{"id": "p1", "state": 1, "mentions": []}, {"id": "p2", "state": 1, "mentions": []}]
    return mentions_repo, chapter_repo


def test_the_verdict_for_a_paragraph_edited_during_the_call_is_discarded(monkeypatch) -> None:
    mentions_repo, chapter_repo = _two_ambiguous_paragraphs(monkeypatch)
    edited = Chapter(id="c1", title="Opening 1", state=DataState.SYNC)
    edited.paragraphs.append(_paragraph("p1", [("Nobody", POS.PRON), ("waited", POS.VERB)]))
    edited.paragraphs.append(_paragraph("p2", [("Adams", POS.PROPN), ("left", POS.VERB)]))

    _judge_while(lambda: setattr(chapter_repo.load, "return_value", edited), mentions_repo, chapter_repo)

    assert [stamp["paragraph_id"] for stamp in mentions_repo.stamp_many.call_args.args[0]] == ["p2"]


def test_the_verdict_for_a_paragraph_settled_during_the_call_is_discarded(monkeypatch) -> None:
    mentions_repo, chapter_repo = _two_ambiguous_paragraphs(monkeypatch)
    settled = [{"id": "p1", "state": 2, "mentions": []}, {"id": "p2", "state": 1, "mentions": []}]

    _judge_while(lambda: setattr(mentions_repo.paragraph_states, "return_value", settled), mentions_repo, chapter_repo)

    assert [stamp["paragraph_id"] for stamp in mentions_repo.stamp_many.call_args.args[0]] == ["p2"]


def test_every_verdict_is_discarded_when_a_character_is_renamed_during_the_call(monkeypatch) -> None:
    mentions_repo, chapter_repo = _two_ambiguous_paragraphs(monkeypatch)
    jeremiah, jael = chapter_repo.list_characters.return_value
    renamed = jael.model_copy(deep=True)
    renamed.nicknames = []

    _judge_while(lambda: setattr(chapter_repo.list_characters, "return_value", [jeremiah, renamed]), mentions_repo, chapter_repo)

    mentions_repo.stamp_many.assert_not_called()
