"""A character's changed names or gender re-check the paragraphs they could affect, and keep what they could not."""

from unittest.mock import MagicMock

import pytest

from dockb.infrastructure.document_store.factory import DocumentStoreFactory
from dockb.infrastructure.document_store.store import DocumentStore
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import POS, Token
from dockb.services.crud_services import ChapterService
from dockb.services.mention_rechecks import mark_character_mentions_outdated
from dockb.services.mentions import evaluate_chapter_tier1, evaluate_chapter_tier2

_OWNER = "acct-1"


def _character(character_id: str, title: str, **attributes) -> Chapter:
    return Chapter(id=character_id, title=title, category="Character", state=DataState.SYNC, **attributes)


def _cast() -> list[Chapter]:
    return [
        _character("jael", "Jael", first_name="Jael", surname="Adams"),
        _character("jeremiah", "Jeremiah", first_name="Jeremiah", surname="Adams"),
        _character("karakas", "Karakas", first_name="Kiral", surname="Karakas"),
    ]


def _marked(names: list[str], *, gender_changed: bool = False) -> dict:
    mentions_repo, chapter_repo = MagicMock(), MagicMock()
    chapter_repo.list_characters.return_value = _cast()
    mark_character_mentions_outdated(
        "d1", "jael", names, gender_changed=gender_changed, owner=_OWNER, mentions_repo=mentions_repo, chapter_repo=chapter_repo
    )
    mentions_repo.mark_names_stale.assert_called_once()
    assert mentions_repo.mark_names_stale.call_args.args == ("d1",)
    kwargs: dict = mentions_repo.mark_names_stale.call_args.kwargs
    assert kwargs["owner"] == _OWNER
    return kwargs


def test_a_shared_name_outdates_every_character_who_has_it() -> None:
    assert _marked(["Adams"])["names"] == [{"words": ["adams"], "character_ids": ["jael", "jeremiah"]}]


def test_a_name_nobody_has_any_more_outdates_the_character_who_had_it() -> None:
    assert _marked(["Jae-bee"])["names"] == [{"words": ["jae", "bee"], "character_ids": ["jael"]}]


def test_a_name_kept_by_the_change_is_looked_for_once() -> None:
    assert [name["words"] for name in _marked(["Jael", "Adams", "jael", "Smith"])["names"]] == [["jael"], ["adams"], ["smith"]]


@pytest.mark.parametrize("gender_changed", [True, False])
def test_the_pronoun_verdicts_are_outdated_only_by_a_changed_gender(gender_changed) -> None:
    assert _marked(["Jael"], gender_changed=gender_changed)["pronouns"] is gender_changed


def _pending_chapter(words: list[tuple[str, POS]], stored: list[dict], cast: list[Chapter]) -> tuple[MagicMock, MagicMock]:
    paragraph = Paragraph(id="p1", state=DataState.SYNC)
    sentence = Sentence(state=DataState.SYNC)
    for text, pos in words:
        sentence.tokens.append(Token(text=text, trailing_ws=" ", pos=pos, state=DataState.SYNC))
    paragraph.sentences.append(sentence)
    chapter = Chapter(id="c1", title="Opening 1", state=DataState.SYNC)
    chapter.paragraphs.append(paragraph)
    mentions_repo, chapter_repo = MagicMock(), MagicMock()
    mentions_repo.paragraph_states.return_value = [{"id": "p1", "state": 4, "mentions": []}]
    mentions_repo.paragraph_verdicts.return_value = {"p1": stored}
    chapter_repo.load.return_value = chapter
    chapter_repo.find_document_id.return_value = "d1"
    chapter_repo.list_characters.return_value = cast
    return mentions_repo, chapter_repo


def _verdict(character_id: str, method: str, confidence: float) -> dict:
    return {"character_id": character_id, "method": method, "confidence": confidence}


_JAEL_WAITED = [("Jael", POS.PROPN), ("waited", POS.VERB)]
_ADAMS_WAITED = [("Adams", POS.PROPN), ("waited", POS.VERB)]


@pytest.mark.parametrize("evaluate", [evaluate_chapter_tier1, evaluate_chapter_tier2])
def test_a_recheck_keeps_the_models_still_valid_verdict_on_an_unnamed_character(evaluate) -> None:
    mentions_repo, chapter_repo = _pending_chapter(_JAEL_WAITED, [_verdict("karakas", "model", 0.9)], _cast())

    evaluate("c1", owner=_OWNER, mentions_repo=mentions_repo, chapter_repo=chapter_repo)

    [stamp] = mentions_repo.stamp_many.call_args.args[0]
    assert stamp["verdicts"] == [_verdict("jael", "name", 1.0), _verdict("karakas", "model", 0.9)]
    assert stamp["checked_at"]


@pytest.mark.parametrize("method", ["name", "pronoun"])
def test_a_recheck_works_out_name_and_pronoun_verdicts_afresh(method) -> None:
    mentions_repo, chapter_repo = _pending_chapter(_JAEL_WAITED, [_verdict("karakas", method, 1.0)], _cast())

    evaluate_chapter_tier1("c1", owner=_OWNER, mentions_repo=mentions_repo, chapter_repo=chapter_repo)

    [stamp] = mentions_repo.stamp_many.call_args.args[0]
    assert stamp["verdicts"] == [_verdict("jael", "name", 1.0)]


def test_the_judges_rejection_of_an_ambiguous_name_beats_the_models_earlier_verdict(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    cast = [_character("jael", "Jael", nicknames=["Adams"]), _character("jeremiah", "Jeremiah", nicknames=["Adams"])]
    mentions_repo, chapter_repo = _pending_chapter(_ADAMS_WAITED, [_verdict("jeremiah", "model", 0.9)], cast)

    evaluate_chapter_tier2(
        "c1", owner=_OWNER, mentions_repo=mentions_repo, chapter_repo=chapter_repo, complete=lambda _prompt: '{"1": true, "2": false}'
    )

    [stamp] = mentions_repo.stamp_many.call_args.args[0]
    assert stamp["verdicts"] == [_verdict("jael", "model", 1.0)]


def _save_character(tmp_path, nlp, front_matter: str) -> tuple[MagicMock, MagicMock]:
    """Save Jael Adams, who has no gender, with *front_matter* as her attributes."""
    calls = MagicMock()
    jael = _character("jael", "Jael", first_name="Jael", surname="Adams")
    document = Document(id="d1", title="T", author="A", owner=_OWNER, state=DataState.SYNC)
    document.chapters.append(jael)
    chapter_repo, document_repo = MagicMock(), MagicMock()
    chapter_repo.load.return_value = jael
    chapter_repo.find_document_id.return_value = "d1"
    chapter_repo.list_characters.return_value = [jael]
    document_repo.load_shell.return_value = document
    store = DocumentStore(base_dir=tmp_path, account_id=_OWNER)
    store.write_chapter("T", jael.act, jael.title, "body", "Character")
    service = ChapterService(
        uow_factory=MagicMock(),
        chapter_repo=chapter_repo,
        document_repo=document_repo,
        document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        nlp=nlp,
        mentions_repo=calls.mentions_repo,
        mentions_scheduler=calls.scheduler,
        attribution_scheduler=MagicMock(),
    )
    service.save_document("jael", f"---\nid: jael\ntitle: Jael\ncategory: Character\n{front_matter}---\n\nBody.", owner=_OWNER)
    return calls, calls.mentions_repo.mark_names_stale


def test_a_saved_surname_rechecks_the_old_and_the_new_names_before_the_evaluation_is_queued(tmp_path, nlp) -> None:
    calls, mark = _save_character(tmp_path, nlp, "first_name: Jael\nsurname: Smith\n")

    words = [name["words"] for name in mark.call_args.kwargs["names"]]
    assert words == [["jael"], ["adams"], ["jael", "adams"], ["smith"], ["jael", "smith"]]
    assert mark.call_args.kwargs["pronouns"] is False
    order = [name for name, _args, _kwargs in calls.mock_calls if name in ("mentions_repo.mark_names_stale", "scheduler.schedule")]
    assert order == ["mentions_repo.mark_names_stale", "scheduler.schedule"]


def test_a_saved_gender_rechecks_the_names_and_the_pronouns(tmp_path, nlp) -> None:
    _calls, mark = _save_character(tmp_path, nlp, "first_name: Jael\nsurname: Adams\ngender: female\n")

    assert ["adams"] in [name["words"] for name in mark.call_args.kwargs["names"]]
    assert mark.call_args.kwargs["pronouns"] is True


def test_a_save_that_keeps_the_names_and_gender_rechecks_nothing(tmp_path, nlp) -> None:
    _calls, mark = _save_character(tmp_path, nlp, "first_name: Jael\nsurname: Adams\nlocation: London\n")

    mark.assert_not_called()
