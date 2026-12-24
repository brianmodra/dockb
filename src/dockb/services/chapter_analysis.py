"""Re-judging a whole chapter on the writer's request.

The analysis forgets the chapter's mentions and speakers, then runs every pass
over every paragraph. It runs on the same two workers as the passes a save
schedules, so it never overlaps them: the dialogue and mention passes on the
mentions worker, then the model pass on the attribution worker.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from concurrent.futures import Future
from functools import partial
from typing import Any

from dockb.services.attribution_scheduler import AfterHoursScheduler
from dockb.services.mentions import MarkupRefresh, MentionsJob
from dockb.services.structured_attribution import evaluate_chapter_structured_attribution


class ChapterAnalysis:  # pylint: disable=too-few-public-methods,too-many-instance-attributes
    """One requested analysis of one chapter, as a job for the mentions scheduler.

    ``outcome`` resolves to whether the model judged every paragraph, or to the
    exception that stopped the analysis. ``key`` is unique to the request,
    because a scheduler drops a waiting job when its key is scheduled again and
    the caller would then wait for a job that never runs.

    *schedule_retry* puts a model pass over what is still unjudged on the dirty
    list, under *retry_key*. It is called when the analysis does not finish,
    because by then the chapter's earlier verdicts are gone.
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        chapter_id: str,
        *,
        owner: str,
        mentions_repo: Any,
        chapter_repo: Any,
        sentence_repo: Any,
        nlp: Any,
        refresh_markup: MarkupRefresh,
        attribution_scheduler: AfterHoursScheduler,
        schedule_retry: Callable[[], None],
        retry_key: str,
    ) -> None:
        self.key = f"analysis:{uuid.uuid4()}"
        self.outcome: Future[bool] = Future()
        self.cancel: threading.Event | None = None
        self._chapter_id = chapter_id
        self._mentions_repo = mentions_repo
        self._sentence_repo = sentence_repo
        self._owner = owner
        self._attribution_scheduler = attribution_scheduler
        self._schedule_retry = schedule_retry
        self._retry_key = retry_key
        shared = {
            "owner": owner,
            "mentions_repo": mentions_repo,
            "chapter_repo": chapter_repo,
            "sentence_repo": sentence_repo,
            "refresh_markup": refresh_markup,
        }
        self._make_mentions_job = partial(MentionsJob, chapter_id=chapter_id, nlp=nlp, **shared)
        self._ask_model = partial(evaluate_chapter_structured_attribution, chapter_id, force=True, **shared)

    def run(self) -> None:
        """Forget the chapter's verdicts, run the passes that need no model, and queue the one that does."""
        try:
            self._attribution_scheduler.discard(self._chapter_id)
            self._attribution_scheduler.discard(self._retry_key)
            self._mentions_repo.reset(self._owner, chapter_id=self._chapter_id)
            self._sentence_repo.reset_dialogue(self._chapter_id, owner=self._owner)
            self._make_mentions_job().run()
            self._attribution_scheduler.run_now(self.key, self._run_model_pass)
        except Exception as error:
            self._fail(error)
            raise

    def _run_model_pass(self) -> None:
        try:
            complete = self._ask_model()
            if not complete:
                self._schedule_retry()
            self.outcome.set_result(complete)
        except Exception as error:
            self._fail(error)
            raise

    def _fail(self, error: Exception) -> None:
        self._schedule_retry()
        self.outcome.set_exception(error)
