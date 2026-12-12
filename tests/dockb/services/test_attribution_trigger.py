"""Tests for the structured attribution a chapter save schedules on ChapterService."""

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from dockb.infrastructure.accounts.pending_work import CHAPTER_ATTRIBUTION, DOCUMENT_JUDGE, PendingWork
from dockb.models.chapter import Chapter
from dockb.services.crud_services import ChapterService

_OWNER = "acct-1"
_NO_IDENTITY: tuple[str, str, tuple[str, ...], tuple[str, ...]] = ("", "", (), ())


def _service(*, sentence_repo: MagicMock | None = None) -> tuple[ChapterService, MagicMock, MagicMock, MagicMock]:
    chapter_repo = MagicMock()
    mentions_repo = MagicMock()
    scheduler = MagicMock()
    service = ChapterService(
        uow_factory=MagicMock(),
        chapter_repo=chapter_repo,
        mentions_repo=mentions_repo,
        mentions_scheduler=MagicMock(),
        mentions_sentence_repo=sentence_repo,
        attribution_scheduler=scheduler,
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


def test_leaving_an_owned_chapter_leaves_its_model_work_waiting_for_after_hours() -> None:
    service, chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=MagicMock())
    chapter_repo.find_document_id.return_value = "d1"

    assert service.mark_left("c1", owner=_OWNER) is True

    chapter_repo.find_document_id.assert_called_once_with("c1", _OWNER)
    scheduler.run_now.assert_not_called()


def test_leaving_another_accounts_chapter_changes_nothing() -> None:
    service, chapter_repo, _mentions_repo, scheduler = _service(sentence_repo=MagicMock())
    chapter_repo.find_document_id.return_value = None

    assert service.mark_left("c1", owner=_OWNER) is False

    scheduler.run_now.assert_not_called()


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


@pytest.mark.parametrize(
    "work",
    [
        PendingWork(key="x1", kind="something_else", owner=_OWNER, saved_at=_SAVED),
        PendingWork(key="k1", kind=DOCUMENT_JUDGE, owner=_OWNER, saved_at=_SAVED, document_id=None),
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
