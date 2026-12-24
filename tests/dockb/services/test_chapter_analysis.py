"""Tests for re-judging a whole chapter on the writer's request."""

# pylint: disable=redefined-outer-name

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from unittest.mock import MagicMock

import pytest

from dockb.exceptions import ChapterAnalysisUnavailableError, ChapterCategoryMismatchError
from dockb.infrastructure.accounts.pending_work import CHAPTER_ATTRIBUTION, CHAPTER_RETRY
from dockb.models.chapter import Chapter
from dockb.services import chapter_analysis
from dockb.services.attribution_scheduler import AfterHoursScheduler
from dockb.services.crud_services import ChapterService
from dockb.services.mentions_scheduler import MentionsScheduler

_OWNER = "acct-1"


@dataclass
class _Setup:
    service: ChapterService
    chapter_repo: MagicMock
    steps: MagicMock
    attribution: AfterHoursScheduler
    saved_chapter_job: MagicMock
    store: MagicMock


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Setup]:
    """A service on real schedulers, whose passes are recorded in order by ``steps``."""
    monkeypatch.setenv("OPENAI_API_KEY", "key")
    steps = MagicMock()
    steps.attribute.return_value = True
    steps.mentions_job.return_value.run.side_effect = steps.evaluated
    monkeypatch.setattr(chapter_analysis, "MentionsJob", steps.mentions_job)
    monkeypatch.setattr(chapter_analysis, "evaluate_chapter_structured_attribution", steps.attribute)
    mentions = MentionsScheduler()
    store = MagicMock()
    attribution = AfterHoursScheduler(may_run=mentions.is_idle, store=store)
    mentions.on_idle = attribution.wake
    chapter_repo = MagicMock()
    chapter_repo.load.return_value = Chapter(id="c1", title="Opening 1", category="Chapter")
    service = ChapterService(
        uow_factory=MagicMock(),
        chapter_repo=chapter_repo,
        mentions_repo=steps.mentions_repo,
        mentions_sentence_repo=steps.sentence_repo,
        mentions_scheduler=mentions,
        attribution_scheduler=attribution,
    )
    saved_chapter_job = MagicMock()
    attribution.schedule("c1", saved_chapter_job, owner=_OWNER, kind=CHAPTER_ATTRIBUTION)
    yield _Setup(service, chapter_repo, steps, attribution, saved_chapter_job, store)
    attribution.shutdown()


def _waiting(attribution: AfterHoursScheduler) -> list[str]:
    return list(attribution._dirty)  # pylint: disable=protected-access


def test_it_forgets_the_chapters_verdicts_then_runs_every_pass(setup: _Setup) -> None:
    assert setup.service.analyse("c1", owner=_OWNER) is True

    names = [call[0] for call in setup.steps.mock_calls if call[0] != "mentions_job().run"]
    assert names == ["mentions_repo.reset", "sentence_repo.reset_dialogue", "mentions_job", "evaluated", "attribute"]
    setup.steps.mentions_repo.reset.assert_called_once_with(_OWNER, chapter_id="c1")
    setup.steps.sentence_repo.reset_dialogue.assert_called_once_with("c1", owner=_OWNER)
    assert setup.steps.attribute.call_args.args == ("c1",)
    assert setup.steps.attribute.call_args.kwargs["force"] is True
    assert callable(setup.steps.attribute.call_args.kwargs["refresh_markup"])


def test_it_replaces_the_model_work_the_chapters_save_left_waiting(setup: _Setup) -> None:
    setup.service.analyse("c1", owner=_OWNER)

    assert not _waiting(setup.attribution)
    setup.saved_chapter_job.assert_not_called()


def test_an_unfinished_model_pass_is_retried_in_the_next_after_hours_run(setup: _Setup) -> None:
    setup.steps.attribute.return_value = False

    assert setup.service.analyse("c1", owner=_OWNER) is False

    assert _waiting(setup.attribution) == ["retry:c1"]
    assert setup.attribution.seconds_to_sleep() > 0
    stored = setup.store.put_pending_work.call_args.args[0]
    assert (stored.key, stored.kind, stored.owner) == ("retry:c1", CHAPTER_RETRY, _OWNER)


def test_a_save_after_an_unfinished_analysis_leaves_its_retry_waiting(setup: _Setup) -> None:
    setup.steps.attribute.return_value = False
    setup.service.analyse("c1", owner=_OWNER)

    setup.service._schedule_attribution("c1", owner=_OWNER)  # pylint: disable=protected-access

    assert _waiting(setup.attribution) == ["retry:c1", "c1"]


def test_a_new_analysis_takes_the_place_of_a_waiting_retry(setup: _Setup) -> None:
    retry = MagicMock()
    setup.attribution.schedule("retry:c1", retry, owner=_OWNER, kind=CHAPTER_RETRY)

    assert setup.service.analyse("c1", owner=_OWNER) is True

    assert not _waiting(setup.attribution)
    retry.assert_not_called()


@pytest.mark.parametrize(
    "break_step",
    [
        lambda steps: setattr(steps.sentence_repo.reset_dialogue, "side_effect", RuntimeError("down")),
        lambda steps: setattr(steps.attribute, "side_effect", RuntimeError("down")),
    ],
)
def test_a_failed_pass_raises_and_leaves_the_chapter_waiting_for_a_retry(setup: _Setup, break_step: Callable[[MagicMock], None]) -> None:
    break_step(setup.steps)

    with pytest.raises(RuntimeError, match="down"):
        setup.service.analyse("c1", owner=_OWNER)

    assert _waiting(setup.attribution) == ["retry:c1"]


def test_without_a_model_key_nothing_is_forgotten(setup: _Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY")

    with pytest.raises(ChapterAnalysisUnavailableError):
        setup.service.analyse("c1", owner=_OWNER)

    setup.steps.mentions_repo.reset.assert_not_called()


def test_a_character_chapter_is_refused(setup: _Setup) -> None:
    setup.chapter_repo.load.return_value = Chapter(id="c1", title="Mary", category="Character")

    with pytest.raises(ChapterCategoryMismatchError):
        setup.service.analyse("c1", owner=_OWNER)

    setup.steps.mentions_repo.reset.assert_not_called()


def test_another_accounts_chapter_is_not_found(setup: _Setup) -> None:
    setup.chapter_repo.load.return_value = None

    assert setup.service.analyse("c1", owner=_OWNER) is None

    setup.chapter_repo.load.assert_called_once_with("c1", _OWNER)
    setup.steps.mentions_repo.reset.assert_not_called()
