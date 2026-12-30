"""Tests for the analyses a writer asks for, and for what is answered about each voice."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

import pytest

from dockb.models.utterance import PlacedUtterance, SpeakerEdge, UtteranceRecord
from dockb.services.ai_chat import MissingApiKeyError
from dockb.services.voice_analysis import AnalysisProgress, VoiceAnalysis, VoiceAnalysisRunningError, VoiceNotFoundError
from dockb.services.voice_scoring import SpokenLine

ZEROS = (0,) * 13
SLANGY = (0, 0, 4) + (0,) * 10
BEFORE = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _openai_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "key-1")


class _World:  # pylint: disable=too-many-instance-attributes
    """Account 1's document, in which Mara and Oke speak and Una never does."""

    def __init__(self, mara: int = 2, oke: int = 2) -> None:
        self.stored: dict[str, tuple[int, ...]] = {}
        self.analysed: dict[str, datetime] = {}
        self.scored: list[list[str]] = []
        self.refused: set[str] = set()
        self.failure: Exception | None = None
        self.waiting: list[Callable[[], None]] = []
        self.utterances = [_utterance("mara", n) for n in range(mara)] + [_utterance("oke", n) for n in range(oke)]
        self.analysis = VoiceAnalysis(
            voice_repo=self,  # type: ignore[arg-type]
            chapter_repo=self,
            sentence_repo=self,
            scorer=self,  # type: ignore[arg-type]
            run_in_background=self.waiting.append,
        )

    def list_by_document(self, document_id: str, owner: str) -> list[dict[str, Any]]:
        """The document's chapters."""
        if (document_id, owner) not in {("d1", "acct-1"), ("d2", "acct-1"), ("d3", "acct-3")}:
            return []
        return [
            {"id": "c1", "title": "One", "category": "Chapter"},
            {"id": "c2", "title": "Two", "category": "Chapter"},
            *({"id": who, "title": who.title(), "category": "Character"} for who in ("mara", "oke", "una")),
        ]

    def list_placed_utterances(self, document_id: str, *, owner: str) -> list[PlacedUtterance]:
        """The document's utterances."""
        assert (document_id, owner) in {("d1", "acct-1"), ("d2", "acct-1")}
        return self.utterances

    def scores(self, document_id: str, *, owner: str, scored_with: str) -> Mapping[str, tuple[int, ...]]:
        """The stored scores."""
        assert (document_id, owner) == ("d1", "acct-1")
        assert scored_with.startswith("gpt-6-luna:")
        return self.stored

    def mark_analysed(self, document_id: str, character_ids: Sequence[str], *, owner: str, analysed_at: datetime) -> None:
        """Record when the characters were analysed."""
        assert (document_id, owner) == ("d1", "acct-1")
        self.analysed |= dict.fromkeys(character_ids, analysed_at)

    def analysed_at(self, document_id: str, *, owner: str) -> dict[str, datetime]:
        """When each character was analysed."""
        assert (document_id, owner) == ("d1", "acct-1")
        return self.analysed

    def score(
        self,
        document_id: str,
        lines: Sequence[SpokenLine],
        *,
        owner: str,
        on_progress: Callable[[int, int], None] = lambda done, total: None,
    ) -> int:
        """Score every line but the refused ones."""
        assert (document_id, owner) == ("d1", "acct-1")
        self.scored.append([line.utterance_id for line in lines])
        on_progress(1, len(lines))
        if self.failure is not None:
            raise self.failure
        before = len(self.stored)
        self.stored |= {line.utterance_id: ZEROS for line in lines if line.speaker_id not in self.refused}
        on_progress(len(lines), len(lines))
        return len(self.stored) - before

    def start(self, character_id: str | None = None, *, finish: bool = True) -> None:
        """Start an analysis, and let it finish."""
        self.analysis.start("d1", character_id, owner="acct-1")
        if finish:
            self.waiting.pop()()

    def progress(self) -> AnalysisProgress:
        """How far the analysis has got."""
        return self.analysis.progress("d1", owner="acct-1")


def _utterance(who: str, number: int, chapter_id: str = "c1") -> PlacedUtterance:
    edge = SpeakerEdge(character_id=who, title=who.title(), method="model", confidence=0.9)
    record = UtteranceRecord(f"{who}-{number}", "p1", 1, "Come over here now", "abcd", (edge,))
    return PlacedUtterance(chapter_id, "One", 0, 0, record)


def test_one_character_is_scored_and_marked_alone() -> None:
    world = _World()

    world.start("mara")

    assert world.scored == [["mara-0", "mara-1"]]
    assert set(world.analysed) == {"mara"}
    assert world.analysed["mara"].tzinfo is not None
    assert world.progress() == AnalysisProgress("finished", 2, 2)


def test_without_a_character_everyone_who_speaks_is_analysed() -> None:
    world = _World()

    world.start()

    assert world.scored == [["mara-0", "mara-1", "oke-0", "oke-1"]]
    assert set(world.analysed) == {"mara", "oke"}


def test_a_character_who_never_speaks_can_be_analysed_and_has_too_few_lines() -> None:
    world = _World()

    world.start("una")

    assert [voice.description for voice in world.analysis.voices("d1", "una", owner="acct-1")] == ["Una has too few lines to describe."]


def test_an_analysis_runs_in_the_background_and_tells_how_far_it_is() -> None:
    world = _World()
    world.start(finish=False)

    assert (world.progress(), world.scored) == (AnalysisProgress("running", 0, 0), [])


def test_an_account_has_one_analysis_at_a_time_whichever_document_it_is_for() -> None:
    world = _World()
    world.start("mara", finish=False)

    for document_id in ("d1", "d2"):
        with pytest.raises(VoiceAnalysisRunningError):
            world.analysis.start(document_id, None, owner="acct-1")

    world.waiting.pop()()
    world.start("oke")
    assert set(world.analysed) == {"mara", "oke"}


def test_another_account_is_not_held_up() -> None:
    world = _World()
    world.start(finish=False)

    world.analysis.start("d3", None, owner="acct-3")

    assert len(world.waiting) == 2


@pytest.mark.parametrize("character_id", [None, "mara"])
def test_another_accounts_document_is_not_found(character_id: str | None) -> None:
    world = _World()

    with pytest.raises(VoiceNotFoundError):
        world.analysis.start("d1", character_id, owner="acct-2")
    with pytest.raises(VoiceNotFoundError):
        world.analysis.voices("d1", character_id, owner="acct-2")
    assert not world.waiting


@pytest.mark.parametrize("character_id", ["nobody", "c1"])
def test_only_a_character_of_the_document_can_be_named(character_id: str) -> None:
    world = _World()

    with pytest.raises(VoiceNotFoundError):
        world.start(character_id)
    with pytest.raises(VoiceNotFoundError):
        world.analysis.voices("d1", character_id, owner="acct-1")


def test_without_a_key_nothing_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", " ")
    world = _World()

    with pytest.raises(MissingApiKeyError):
        world.start()

    assert world.progress().state == "none"


def test_a_failed_analysis_marks_nobody_and_lets_the_next_one_start(caplog: pytest.LogCaptureFixture) -> None:
    world = _World()
    world.failure = ConnectionError("down")

    with caplog.at_level(logging.DEBUG):
        world.start()

    assert (world.progress(), world.analysed) == (AnalysisProgress("failed", 1, 4), {})
    assert "Mara" not in caplog.text and "Come over" not in caplog.text
    world.failure = None
    world.start()
    assert world.progress().state == "finished"


def test_a_character_whose_lines_got_no_scores_is_not_marked() -> None:
    world = _World()
    world.refused = {"mara"}

    world.start()

    assert set(world.analysed) == {"oke"}


def test_the_progress_of_another_document_or_account_is_not_told() -> None:
    world = _World()
    world.start()

    assert world.analysis.progress("d2", owner="acct-1").state == "none"
    assert world.analysis.progress("d1", owner="acct-2").state == "none"


def test_only_analysed_characters_have_a_voice() -> None:
    world = _World()
    world.stored = {"mara-0": ZEROS, "oke-0": ZEROS}
    world.analysed = {"oke": BEFORE}

    assert [voice.title for voice in world.analysis.voices("d1", None, owner="acct-1")] == ["Oke"]
    assert not world.analysis.voices("d1", "mara", owner="acct-1")


def test_a_voice_tells_what_is_known_and_how_many_lines_are_not_scored_yet() -> None:
    world = _World(mara=62)
    world.stored = {f"mara-{n}": ZEROS for n in range(59)} | {"mara-59": SLANGY}
    world.analysed = {"mara": BEFORE}

    (voice,) = world.analysis.voices("d1", "mara", owner="acct-1")

    assert (voice.character_id, voice.title, voice.analysed_at, voice.unscored_lines) == ("mara", "Mara", BEFORE, 2)
    assert voice.description.startswith("Mara has too few lines to compare")
    assert [(found.line.utterance_id, found.note) for found in voice.wavering] == [("mara-59", "More slangy than Mara almost ever is.")]


def test_a_character_is_compared_with_the_others_when_only_one_is_asked_for() -> None:
    world = _World(mara=80, oke=80)
    world.utterances += [_utterance("una", n) for n in range(80)]
    world.stored = {utterance.record.id: ZEROS for utterance in world.utterances} | {f"mara-{n}": SLANGY for n in range(80)}
    world.analysed = {"mara": BEFORE}

    (voice,) = world.analysis.voices("d1", "mara", owner="acct-1")

    assert voice.description == "Compared with the other main characters, Mara is far more slangy."


def _night(world: _World) -> None:
    world.analysis.analyse_saved_chapter("d1", "c1", owner="acct-1")


def test_a_saved_chapter_is_scored_only_for_characters_analysed_before() -> None:
    world = _World()
    world.utterances.append(_utterance("mara", 9, "c2"))
    world.stored = {"mara-9": ZEROS}
    world.analysed = {"mara": BEFORE}

    _night(world)

    assert world.scored == [["mara-0", "mara-1"]]
    assert set(world.analysed) == {"mara"} and world.analysed["mara"] > BEFORE


def test_a_character_with_unscored_lines_in_other_chapters_keeps_their_date() -> None:
    world = _World()
    world.utterances.append(_utterance("mara", 9, "c2"))
    world.analysed = {"mara": BEFORE}

    _night(world)

    assert set(world.stored) == {"mara-0", "mara-1"}
    assert world.analysed == {"mara": BEFORE}


def test_a_night_that_scores_nothing_new_changes_no_date() -> None:
    world = _World()
    world.stored = {"mara-0": ZEROS, "mara-1": ZEROS}
    world.analysed = {"mara": BEFORE}

    _night(world)

    assert world.analysed == {"mara": BEFORE}


def test_a_night_without_a_key_scores_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY")
    world = _World()
    world.analysed = {"mara": BEFORE}

    _night(world)

    assert not world.scored
