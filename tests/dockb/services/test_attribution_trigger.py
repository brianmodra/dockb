"""Tests for the structured attribution a chapter save schedules on ChapterService."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, cast
from unittest.mock import MagicMock, patch

import pytest

from dockb.infrastructure.accounts.pending_work import CHAPTER_ATTRIBUTION, CHAPTER_POV, CHAPTER_RETRY, DOCUMENT_JUDGE, PendingWork
from dockb.models.chapter import Chapter
from dockb.services.crud_services import ChapterService

_OWNER = "acct-1"
_NO_IDENTITY: tuple[str, str, tuple[str, ...], tuple[str, ...]] = ("", "", (), ())


class _Documents:  # pylint: disable=too-few-public-methods
    """One document of ``_OWNER``, whose nightly setting a test can change."""

    def __init__(self, *, nightly_attribution: bool = True) -> None:
        self.nightly_attribution = nightly_attribution

    def load_attrs(self, document_id: str, owner: str) -> dict[str, object] | None:
        return {"nightly_attribution": self.nightly_attribution} if (document_id, owner) == ("d1", _OWNER) else None


def _service(
    *, sentence_repo: MagicMock | None = None, pov_analysis: MagicMock | None = None, documents: _Documents | None = None
) -> tuple[ChapterService, MagicMock, MagicMock, MagicMock]:
    chapter_repo = MagicMock()
    chapter_repo.find_document_id.side_effect = lambda chapter_id, owner: "d1" if (chapter_id, owner) == ("c1", _OWNER) else None
    mentions_repo = MagicMock()
    scheduler = MagicMock()
    service = ChapterService(
        uow_factory=MagicMock(),
        chapter_repo=chapter_repo,
        document_repo=cast(Any, documents or _Documents()),
        mentions_repo=mentions_repo,
        mentions_scheduler=MagicMock(),
        mentions_sentence_repo=sentence_repo,
        attribution_scheduler=scheduler,
        pov_analysis=pov_analysis,
    )
    return service, chapter_repo, mentions_repo, scheduler


def test_a_manuscript_chapter_save_schedules_attribution_for_that_chapter() -> None:
    sentence_repo = MagicMock()
    service, chapter_repo, mentions_repo, scheduler = _service(sentence_repo=sentence_repo)
    chapter = Chapter(id="c1", title="Opening 1", category="Chapter")

    with patch("dockb.services.crud_services.evaluate_chapter_structured_attribution") as evaluate:
        service._trigger_mentions(chapter, "d1", _NO_IDENTITY, _OWNER)  # pylint: disable=protected-access
        scheduler.schedule.assert_called_once()
        assert scheduler.schedule.call_args.args[0] == "c1"
        assert scheduler.schedule.call_args.kwargs["owner"] == _OWNER
        assert scheduler.schedule.call_args.kwargs["kind"] == CHAPTER_ATTRIBUTION

        make_job = scheduler.schedule.call_args.args[1]
        make_job()

    evaluate.assert_called_once()
    assert evaluate.call_args.args == ("c1",)
    assert evaluate.call_args.kwargs["owner"] == _OWNER
    assert evaluate.call_args.kwargs["mentions_repo"] is mentions_repo
    assert evaluate.call_args.kwargs["chapter_repo"] is chapter_repo
    assert evaluate.call_args.kwargs["sentence_repo"] is sentence_repo
    assert callable(evaluate.call_args.kwargs["refresh_markup"])


def test_a_manuscript_chapter_save_schedules_its_pov_analysis_beside_the_attribution() -> None:
    pov_analysis = MagicMock()
    service, _chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=MagicMock(), pov_analysis=pov_analysis)

    service._trigger_mentions(  # pylint: disable=protected-access
        Chapter(id="c1", title="Opening 1", category="Chapter"), "d1", _NO_IDENTITY, _OWNER
    )

    attribution, pov = scheduler.schedule.call_args_list
    assert (attribution.args[0], attribution.kwargs["kind"]) == ("c1", CHAPTER_ATTRIBUTION)
    assert pov.args[0] != "c1"
    assert pov.kwargs == {"owner": _OWNER, "kind": CHAPTER_POV}
    pov_analysis.analyse_saved_chapter.assert_not_called()
    pov.args[1]()
    pov_analysis.analyse_saved_chapter.assert_called_once_with("c1", owner=_OWNER)


def test_a_character_save_schedules_no_pov_analysis() -> None:
    service, _chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=MagicMock(), pov_analysis=MagicMock())

    service._trigger_mentions(  # pylint: disable=protected-access
        Chapter(id="k1", title="Mary", category="Character", first_name="Mary"), "d1", _NO_IDENTITY, _OWNER
    )

    assert [call.kwargs["kind"] for call in scheduler.schedule.call_args_list] == [DOCUMENT_JUDGE]


def test_a_character_identity_change_schedules_the_judge_for_the_document_under_that_character() -> None:
    service, chapter_repo, mentions_repo, scheduler = _service(sentence_repo=MagicMock())
    character = Chapter(id="k1", title="Mary", category="Character", first_name="Mary")

    with patch("dockb.services.crud_services.judge_document_mentions") as judge:
        service._trigger_mentions(character, "d1", _NO_IDENTITY, _OWNER)  # pylint: disable=protected-access
        scheduler.schedule.assert_called_once()
        assert scheduler.schedule.call_args.args[0] == "k1"
        assert scheduler.schedule.call_args.kwargs["owner"] == _OWNER
        assert scheduler.schedule.call_args.kwargs["kind"] == DOCUMENT_JUDGE
        assert scheduler.schedule.call_args.kwargs["document_id"] == "d1"
        scheduler.schedule.call_args.args[1]()

    judge.assert_called_once()
    assert judge.call_args.args == ("d1",)
    assert judge.call_args.kwargs["owner"] == _OWNER
    assert judge.call_args.kwargs["mentions_repo"] is mentions_repo
    assert judge.call_args.kwargs["chapter_repo"] is chapter_repo
    assert callable(judge.call_args.kwargs["refresh_markup"])


def test_a_character_save_that_keeps_its_identity_schedules_no_model_work() -> None:
    service, _chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=MagicMock())
    character = Chapter(id="k1", title="Mary", category="Character", first_name="Mary")

    service._trigger_mentions(character, "d1", ("Mary", "", (), (), None), _OWNER)  # pylint: disable=protected-access

    scheduler.schedule.assert_not_called()


def test_attribution_without_the_sentence_repository_is_not_scheduled() -> None:
    service, _chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=None)
    chapter = Chapter(id="c1", title="Opening 1", category="Chapter")

    service._trigger_mentions(chapter, "d1", _NO_IDENTITY, _OWNER)  # pylint: disable=protected-access

    scheduler.schedule.assert_not_called()


_SAVED = datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc)


def test_stored_chapter_work_is_rebuilt_as_that_chapters_attribution_pass() -> None:
    sentence_repo = MagicMock()
    service, chapter_repo, mentions_repo, scheduler = _service(sentence_repo=sentence_repo)
    work = PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner=_OWNER, saved_at=_SAVED)

    with patch("dockb.services.crud_services.evaluate_chapter_structured_attribution") as evaluate:
        service.restore_pending_work([work])
        scheduler.restore.assert_called_once()
        assert scheduler.restore.call_args.args[0] == work
        scheduler.restore.call_args.args[1]()

    assert evaluate.call_args.args == ("c1",)
    assert evaluate.call_args.kwargs["owner"] == _OWNER
    assert evaluate.call_args.kwargs["mentions_repo"] is mentions_repo
    assert evaluate.call_args.kwargs["chapter_repo"] is chapter_repo
    assert evaluate.call_args.kwargs["sentence_repo"] is sentence_repo


def test_stored_character_work_is_rebuilt_as_the_judge_of_its_document() -> None:
    service, _chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=MagicMock())
    work = PendingWork(key="k1", kind=DOCUMENT_JUDGE, owner=_OWNER, saved_at=_SAVED, document_id="d1")

    with patch("dockb.services.crud_services.judge_document_mentions") as judge:
        service.restore_pending_work([work])
        assert scheduler.restore.call_args.args[0] == work
        scheduler.restore.call_args.args[1]()

    assert judge.call_args.args == ("d1",)
    assert judge.call_args.kwargs["owner"] == _OWNER


def test_stored_pov_work_is_rebuilt_as_the_analysis_of_the_chapter_it_was_scheduled_for() -> None:
    pov_analysis = MagicMock()
    service, _chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=MagicMock(), pov_analysis=pov_analysis)
    service._trigger_mentions(  # pylint: disable=protected-access
        Chapter(id="c1", title="Opening 1", category="Chapter"), "d1", _NO_IDENTITY, _OWNER
    )
    work = PendingWork(key=scheduler.schedule.call_args.args[0], kind=CHAPTER_POV, owner=_OWNER, saved_at=_SAVED)

    service.restore_pending_work([work])

    assert scheduler.restore.call_args.args[0] == work
    scheduler.restore.call_args.args[1]()
    pov_analysis.analyse_saved_chapter.assert_called_once_with("c1", owner=_OWNER)


@pytest.mark.parametrize(
    "work",
    [
        PendingWork(key="x1", kind="something_else", owner=_OWNER, saved_at=_SAVED),
        PendingWork(key="k1", kind=DOCUMENT_JUDGE, owner=_OWNER, saved_at=_SAVED, document_id=None),
        PendingWork(key="pov:c1", kind=CHAPTER_POV, owner=_OWNER, saved_at=_SAVED),
    ],
)
def test_stored_work_that_cannot_be_rebuilt_is_dropped_with_a_warning(work: PendingWork, caplog) -> None:
    service, _chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=MagicMock())

    service.restore_pending_work([work])

    scheduler.restore.assert_not_called()
    scheduler.discard.assert_called_once_with(work.key)
    assert work.key in caplog.text


def test_stored_work_is_not_restored_without_the_mention_passes() -> None:
    service, _chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=None)

    service.restore_pending_work([PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner=_OWNER, saved_at=_SAVED)])

    scheduler.restore.assert_not_called()


@dataclass
class _ModelPasses:
    attribute: MagicMock
    judge: MagicMock


@pytest.fixture(name="passes")
def fixture_passes() -> Iterator[_ModelPasses]:
    """The two passes that call a model, replaced by mocks."""
    with (
        patch("dockb.services.crud_services.evaluate_chapter_structured_attribution") as attribute,
        patch("dockb.services.crud_services.judge_document_mentions") as judge,
    ):
        yield _ModelPasses(attribute, judge)


_CHAPTER = Chapter(id="c1", title="Opening 1", category="Chapter")
_CHARACTER = Chapter(id="k1", title="Mary", category="Character", first_name="Mary")


@pytest.mark.parametrize("saved", [_CHAPTER, _CHARACTER])
@pytest.mark.parametrize("on_at_save", [True, False])
@pytest.mark.parametrize("on_at_run", [True, False])
def test_the_nightly_setting_is_read_when_the_work_runs(passes: _ModelPasses, saved: Chapter, on_at_save: bool, on_at_run: bool) -> None:
    documents = _Documents(nightly_attribution=on_at_save)
    service, _chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=MagicMock(), documents=documents)
    service._trigger_mentions(saved, "d1", _NO_IDENTITY, _OWNER)  # pylint: disable=protected-access

    documents.nightly_attribution = on_at_run
    scheduler.schedule.call_args.args[1]()

    assert passes.attribute.called is (on_at_run and saved is _CHAPTER)
    assert passes.judge.called is (on_at_run and saved is _CHARACTER)


@pytest.mark.parametrize(
    "work",
    [
        PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner=_OWNER, saved_at=_SAVED),
        PendingWork(key="k1", kind=DOCUMENT_JUDGE, owner=_OWNER, saved_at=_SAVED, document_id="d1"),
    ],
)
def test_restored_work_obeys_the_nightly_setting(passes: _ModelPasses, work: PendingWork) -> None:
    service, _chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=MagicMock(), documents=_Documents(nightly_attribution=False))

    service.restore_pending_work([work])
    scheduler.restore.call_args.args[1]()

    passes.attribute.assert_not_called()
    passes.judge.assert_not_called()


@pytest.mark.parametrize(
    "work",
    [
        PendingWork(key="c1", kind=CHAPTER_ATTRIBUTION, owner="mallory", saved_at=_SAVED),
        PendingWork(key="k1", kind=DOCUMENT_JUDGE, owner="mallory", saved_at=_SAVED, document_id="d1"),
        PendingWork(key="deleted", kind=CHAPTER_ATTRIBUTION, owner=_OWNER, saved_at=_SAVED),
    ],
)
def test_a_document_the_account_does_not_have_gets_no_model_work(passes: _ModelPasses, work: PendingWork) -> None:
    service, _chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=MagicMock())

    service.restore_pending_work([work])
    scheduler.restore.call_args.args[1]()

    passes.attribute.assert_not_called()
    passes.judge.assert_not_called()


def test_a_stored_retry_runs_whatever_the_nightly_setting(passes: _ModelPasses) -> None:
    service, _chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=MagicMock(), documents=_Documents(nightly_attribution=False))
    work = PendingWork(key="retry:c1", kind=CHAPTER_RETRY, owner=_OWNER, saved_at=_SAVED)

    service.restore_pending_work([work])
    assert scheduler.restore.call_args.args[0] == work
    scheduler.restore.call_args.args[1]()

    passes.attribute.assert_called_once()
    assert passes.attribute.call_args.args == ("c1",)
    assert passes.attribute.call_args.kwargs["owner"] == _OWNER
    assert not passes.attribute.call_args.kwargs.get("force")
