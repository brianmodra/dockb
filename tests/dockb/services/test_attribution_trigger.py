"""Tests for the delayed attribution trigger on ChapterService."""

from unittest.mock import MagicMock, patch

from dockb.models.chapter import Chapter
from dockb.services.crud_services import ChapterService


def _service() -> tuple[ChapterService, MagicMock, MagicMock, MagicMock, MagicMock]:
    chapter_repo = MagicMock()
    chapter_repo.load.return_value = Chapter(id="c1", title="Opening 1")
    mentions_repo = MagicMock()
    sentence_repo = MagicMock()
    scheduler = MagicMock()
    service = ChapterService(
        uow_factory=MagicMock(),
        chapter_repo=chapter_repo,
        mentions_repo=mentions_repo,
        mentions_sentence_repo=sentence_repo,
        attribution_scheduler=scheduler,
    )
    return service, chapter_repo, mentions_repo, sentence_repo, scheduler


def test_scheduling_attribution_builds_a_job_for_the_saved_chapter() -> None:
    service, _repo, mentions_repo, sentence_repo, scheduler = _service()

    with patch("dockb.services.crud_services.evaluate_chapter_structured_attribution") as evaluate:
        assert service.schedule_attribution("c1", owner="acct-1") is True
        scheduler.schedule.assert_called_once()
        assert scheduler.schedule.call_args.args[0] == "c1"

        make_job = scheduler.schedule.call_args.args[1]
        make_job()

    evaluate.assert_called_once()
    assert evaluate.call_args.args == ("c1",)
    assert evaluate.call_args.kwargs["owner"] == "acct-1"
    assert evaluate.call_args.kwargs["mentions_repo"] is mentions_repo
    assert evaluate.call_args.kwargs["chapter_repo"] is _repo
    assert evaluate.call_args.kwargs["sentence_repo"] is sentence_repo
    assert callable(evaluate.call_args.kwargs["refresh_markup"])


def test_a_chapter_outside_the_account_is_not_scheduled() -> None:
    service, repo, _mentions_repo, _sentence_repo, scheduler = _service()
    repo.load.return_value = None

    assert service.schedule_attribution("c1", owner="acct-1") is False
    scheduler.schedule.assert_not_called()


def test_attribution_without_the_mention_repositories_is_not_scheduled() -> None:
    chapter_repo = MagicMock()
    chapter_repo.load.return_value = Chapter(id="c1", title="Opening 1")
    scheduler = MagicMock()
    service = ChapterService(
        uow_factory=MagicMock(),
        chapter_repo=chapter_repo,
        attribution_scheduler=scheduler,
    )

    assert service.schedule_attribution("c1", owner="acct-1") is False
    scheduler.schedule.assert_not_called()
