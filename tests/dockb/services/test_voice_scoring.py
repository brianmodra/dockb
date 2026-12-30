"""Tests for which lines count towards a voice, what is asked about them, and what is stored."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Mapping, Sequence
from typing import Any

import httpx2
import pytest

from dockb.infrastructure.accounts.model_usage import UsagePurpose
from dockb.models.utterance import UNRESOLVED_CHARACTER_ID, PlacedUtterance, SpeakerEdge, UtteranceRecord
from dockb.services.openai_usage import UsageContext
from dockb.services.voice_qualities import BLUNT_PROMPT, WORDING_PROMPT, scored_with
from dockb.services.voice_scoring import SpokenLine, VoiceScorer, spoken_lines, voice_model


@pytest.fixture(autouse=True)
def _default_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCKB_VOICE_MODEL", raising=False)


def _edge(method: str = "model", confidence: float = 0.9, character_id: str = "mara", **more: Any) -> SpeakerEdge:
    return SpeakerEdge(character_id=character_id, title=character_id.title(), method=method, confidence=confidence, **more)


def _utterance(*edges: SpeakerEdge, text: str = "I will go now", chapter_id: str = "c1") -> PlacedUtterance:
    record = UtteranceRecord(id="u1", paragraph_id="p1", ordinal=1, text=text, text_hash="abcd", edges=edges)
    return PlacedUtterance(chapter_id=chapter_id, chapter_title="One", chapter_index=0, paragraph_index=0, record=record)


def _counted(*utterances: PlacedUtterance) -> list[SpokenLine]:
    return spoken_lines(utterances, manuscript_chapter_ids={"c1"})


def test_a_confident_line_carries_its_speaker_and_place() -> None:
    assert _counted(_utterance(_edge())) == [SpokenLine("u1", "I will go now", "c1", "p1", "mara", "Mara")]


@pytest.mark.parametrize(("confidence", "counts"), [(0.75, 1), (0.74, 0)])
def test_a_line_counts_from_the_lowest_confidence_upwards(confidence: float, counts: int) -> None:
    assert len(_counted(_utterance(_edge(confidence=confidence)))) == counts


def test_the_chosen_speaker_decides_and_not_the_most_confident_one() -> None:
    assert not _counted(_utterance(_edge("name", 1.0, "oke"), _edge("model", 0.5)))
    assert _counted(_utterance(_edge("name", 1.0, "oke"), _edge("model", 0.8)))[0].speaker_id == "mara"


def test_a_line_the_writer_gave_to_nobody_does_not_count() -> None:
    nobody = SpeakerEdge(character_id=UNRESOLVED_CHARACTER_ID, title=None, method="manual", confidence=1.0, speaker_unknown=True)

    assert not _counted(_utterance(nobody, _edge()))


def test_a_line_without_verdicts_does_not_count() -> None:
    assert not _counted(_utterance())


@pytest.mark.parametrize(("text", "counts"), [("I will go now", 1), ("I  will   go", 0), ("", 0)])
def test_a_line_counts_from_four_words(text: str, counts: int) -> None:
    assert len(_counted(_utterance(_edge(), text=text))) == counts


def test_a_line_of_a_character_chapter_does_not_count() -> None:
    assert not _counted(_utterance(_edge(), chapter_id="mara"))


class _World:  # pylint: disable=too-many-instance-attributes
    """A store of scores, and an OpenAI that takes a line's blunt score at each asking from the next digit its text starts with."""

    def __init__(self) -> None:
        self.stored: dict[str, tuple[int, ...]] = {}
        self.store_calls: list[int] = []
        self.calls: list[dict[str, Any]] = []
        self.blunt_askings: dict[str, int] = {}
        self.left_out: dict[str, int] = {}
        self.unanswered_blunt_askings: set[int] = set()
        self.failure: Exception | None = None
        self.fail_from_call = 0
        self._lock = threading.Lock()
        self.scorer = VoiceScorer(self, complete=self._complete)  # type: ignore[arg-type]

    def scores(
        self, document_id: str, *, owner: str, scored_with: str
    ) -> dict[str, tuple[int, ...]]:  # pylint: disable=redefined-outer-name
        """The scores stored so far."""
        assert (document_id, owner) == ("d1", "acct-1")
        assert scored_with.startswith(voice_model())
        return dict(self.stored)

    def store_scores(
        self, document_id: str, scores: Mapping[str, Sequence[int]], *, owner: str, scored_with: str  # pylint: disable=redefined-outer-name
    ) -> int:
        """Store all but the scores of a line that was edited meanwhile."""
        assert (document_id, owner) == ("d1", "acct-1")
        assert scored_with.startswith(voice_model())
        kept = {id: tuple(values) for id, values in scores.items() if id != "edited"}
        self.store_calls.append(len(scores))
        self.stored |= kept
        return len(kept)

    def _complete(self, prompt: str, **kwargs: Any) -> str:
        with self._lock:
            self.calls.append({"lines": json.loads(prompt), **kwargs})
            if self.failure is not None and len(self.calls) > self.fail_from_call:
                raise self.failure
            is_blunt = kwargs["instructions"] == BLUNT_PROMPT
            answer: dict[str, Any] = {}
            for number, text in self.calls[-1]["lines"].items():
                if self.left_out.get(text, 0):
                    self.left_out[text] -= 1
                elif is_blunt:
                    asking = self.blunt_askings.get(text, 0)
                    self.blunt_askings[text] = asking + 1
                    if asking in self.unanswered_blunt_askings:
                        continue
                    answer[number] = int(text[asking]) if text[asking : asking + 1].isdigit() else 0
                else:
                    answer[number] = [len(text) % 6] + [0] * 11
            return json.dumps(answer)

    def score(self, lines: Sequence[SpokenLine], **kwargs: Any) -> int:
        """Score *lines*."""
        return self.scorer.score("d1", lines, owner="acct-1", **kwargs)

    def asked(self, prompt: str) -> list[list[str]]:
        """The texts of each call made with *prompt*."""
        return [list(call["lines"].values()) for call in self.calls if call["instructions"] == prompt]


def _line(utterance_id: str, text: str | None = None) -> SpokenLine:
    return SpokenLine(utterance_id, text if text is not None else f"000 {utterance_id} says so", "c1", "p1", "mara", "Mara")


def test_a_line_is_stored_with_the_wording_scores_and_then_the_blunt_one() -> None:
    world = _World()

    assert world.score([_line("a", "333 xy")]) == 1

    assert world.stored == {"a": (0,) * 12 + (3,)}


@pytest.mark.parametrize(("askings", "blunt"), [("401", 1), ("104", 1), ("550", 5), ("235", 3)])
def test_the_middle_of_three_blunt_scores_is_kept(askings: str, blunt: int) -> None:
    world = _World()

    world.score([_line("a", f"{askings} go away now")])

    assert (world.stored["a"][-1], len(world.asked(BLUNT_PROMPT))) == (blunt, 3)


def test_a_line_that_is_not_blunt_at_first_is_not_asked_about_again() -> None:
    world = _World()

    world.score([_line("a", "055 one two"), _line("b", "222 one two")])

    assert sorted(map(sorted, world.asked(BLUNT_PROMPT))) == [["055 one two", "222 one two"], ["222 one two"], ["222 one two"]]
    assert world.stored["a"][-1] == 0


def test_only_lines_without_scores_are_sent() -> None:
    world = _World()
    world.score([_line("a")])
    world.calls.clear()

    assert world.score([_line("a"), _line("b")]) == 1

    assert world.asked(WORDING_PROMPT) == [["000 b says so"]]


def test_nothing_is_asked_when_every_line_has_scores() -> None:
    world = _World()
    world.score([_line("a")])
    world.calls.clear()

    assert world.score([_line("a")]) == 0

    assert not world.calls


def test_a_call_names_the_account_and_document_and_never_the_speaker() -> None:
    world = _World()

    world.score([_line("a")])

    for call in world.calls:
        assert call["usage_context"] == UsageContext("acct-1", UsagePurpose.VOICE, "d1")
        assert call["model"] == "gpt-6-luna"
        assert call["timeout_seconds"] >= 300
        assert "Mara" not in json.dumps(call["lines"])


def test_no_call_has_more_than_sixty_lines_and_no_group_more_than_240() -> None:
    world = _World()

    assert world.score([_line(f"u{n}") for n in range(301)]) == 301

    assert max(len(call["lines"]) for call in world.calls) == 60
    assert world.store_calls == [240, 61]


def test_the_lines_are_not_sent_in_the_order_of_the_book() -> None:
    world = _World()
    lines = [_line(f"u{n:02}") for n in range(30)]

    world.score(lines)

    texts = [line.text for line in lines]
    assert world.asked(WORDING_PROMPT)[0] != texts
    assert sorted(world.asked(WORDING_PROMPT)[0]) == texts


def test_a_long_line_is_cut() -> None:
    world = _World()

    world.score([_line("a", "0" + "x" * 5_000)])

    assert {len(text) for call in world.calls for text in call["lines"].values()} == {2_000}


def test_a_line_the_answer_leaves_out_is_asked_about_once_more() -> None:
    world = _World()
    world.left_out = {"000 a says so": 1}

    assert world.score([_line("a"), _line("b")]) == 2

    assert world.asked(WORDING_PROMPT)[1] == ["000 a says so"]


def test_a_line_left_out_twice_stays_without_scores_and_costs_no_other_line() -> None:
    world = _World()
    world.left_out = {"000 a says so": 2}

    assert world.score([_line("a"), _line("b")]) == 1

    assert set(world.stored) == {"b"}


def test_a_line_without_all_three_blunt_scores_stays_without_scores() -> None:
    world = _World()
    world.unanswered_blunt_askings = {2, 3, 4, 5}

    assert world.score([_line("a", "333 go away now"), _line("b")]) == 1

    assert set(world.stored) == {"b"}


def test_a_line_edited_meanwhile_is_not_counted() -> None:
    assert _World().score([_line("edited"), _line("b")]) == 1


def test_an_unreachable_openai_stops_the_scoring_and_keeps_the_groups_before() -> None:
    world = _World()
    world.failure, world.fail_from_call = httpx2.ConnectError("down"), 8

    with pytest.raises(httpx2.ConnectError):
        world.score([_line(f"u{n}") for n in range(700)])

    assert world.store_calls == [240]
    assert len(world.calls) <= 8 + 4


def test_a_refused_answer_leaves_its_lines_without_scores_and_logs_none_of_them(caplog: pytest.LogCaptureFixture) -> None:
    world = _World()
    world.failure = RuntimeError("The model refused to answer")

    with caplog.at_level(logging.DEBUG):
        assert world.score([_line("a", "000 secret words here")]) == 0

    assert not world.stored
    assert "refused" in caplog.text
    assert "secret" not in caplog.text and "Mara" not in caplog.text


def test_progress_counts_the_lines_dealt_with() -> None:
    world = _World()
    heard: list[tuple[int, int]] = []

    world.score([_line(f"u{n}") for n in range(250)], on_progress=lambda done, total: heard.append((done, total)))

    assert heard == [(0, 250), (240, 250), (250, 250)]


def test_the_model_can_be_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKB_VOICE_MODEL", "gpt-test")
    world = _World()

    world.score([_line("a")])

    assert {call["model"] for call in world.calls} == {"gpt-test"}
    assert scored_with("gpt-test") != scored_with("gpt-6-luna")
