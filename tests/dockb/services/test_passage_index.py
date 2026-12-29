"""Tests for the indexing of a chapter: what is sent, what is stored, and what a failure costs."""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from typing import Any

import httpx2
import pytest

from dockb.infrastructure.accounts.model_usage import UsagePurpose
from dockb.models.chapter import Chapter
from dockb.repositories.passage_repository import ChapterParagraph, DescribedPassage
from dockb.services.openai_usage import UsageContext
from dockb.services.passage_descriptions import DESCRIBE_PROMPT
from dockb.services.passage_index import PassageIndexer, passage_model


@pytest.fixture(autouse=True)
def _openai_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "key-1")
    monkeypatch.delenv("DOCKB_PASSAGE_MODEL", raising=False)


class _World:  # pylint: disable=too-many-instance-attributes
    """One chapter, and an OpenAI that describes each run as one passage."""

    def __init__(self, texts: Sequence[str], covered: Sequence[int] = ()) -> None:
        self.paragraphs = [ChapterParagraph(f"p{i}", i, text, i in covered) for i, text in enumerate(texts)]
        self.owners: set[str] = set()
        self.calls: list[dict[str, Any]] = []
        self.embedded: list[list[str]] = []
        self.embedding_contexts: list[UsageContext] = []
        self.stored: list[DescribedPassage] = []
        self.answers: dict[int, str | Exception] = {}
        self.indexer = PassageIndexer(
            passage_repo=self, chapter_repo=self, mentions_repo=self, complete=self._complete, embed=self._embed  # type: ignore[arg-type]
        )

    # The repositories' methods.
    def list_paragraphs(self, chapter_id: str, owner: str) -> list[ChapterParagraph]:
        """The chapter's paragraphs."""
        self.owners.add(owner)
        return self.paragraphs if chapter_id == "c1" else []

    def add_passages(self, chapter_id: str, passages: list[DescribedPassage], owner: str) -> int:
        """Store all but the passages described as outdated."""
        assert chapter_id == "c1"
        self.owners.add(owner)
        accepted = [passage for passage in passages if passage.summary != "outdated"]
        self.stored += accepted
        return len(accepted)

    def find_narrative_context(self, _chapter_id: str, owner: str) -> dict[str, Any]:
        """The chapter's document and point of view."""
        self.owners.add(owner)
        return {"document_id": "d1", "pov_character": {"title": "Mara"}}

    def list_characters(self, document_id: str, owner: str) -> list[Chapter]:
        """The document's characters."""
        assert document_id == "d1"
        self.owners.add(owner)
        return [Chapter(id="mara", title="Mara", category="Character"), Chapter(id="oke", title="Oke", category="Character")]

    def chapter_mentions(self, _chapter_id: str, owner: str) -> dict[str, list[str]]:
        """Paragraph 0 mentions Oke, and a character who has since been deleted."""
        self.owners.add(owner)
        return {"p0": ["oke", "deleted"]}

    # OpenAI.
    def _complete(self, prompt: str, **kwargs: Any) -> str:
        self.calls.append({"question": json.loads(prompt), **kwargs})
        answer = self.answers.get(len(self.calls))
        if isinstance(answer, Exception):
            raise answer
        numbers = [paragraph["number"] for paragraph in self.calls[-1]["question"]["paragraphs"]]
        return answer or _answer(numbers[0], numbers[-1])

    def _embed(self, texts: Sequence[str], usage_context: UsageContext) -> list[list[float]]:
        self.embedded.append(list(texts))
        self.embedding_contexts.append(usage_context)
        return [[float(len(self.embedded)), float(i)] for i, _ in enumerate(texts)]

    def index(self) -> int:
        """Index the chapter."""
        return self.indexer.index_chapter("c1", owner="acct-1")

    def sent(self) -> list[list[str]]:
        """The texts of the paragraphs of each run that was sent."""
        return [[paragraph["text"] for paragraph in call["question"]["paragraphs"]] for call in self.calls]


def _answer(first: int, last: int, summary: str = "s") -> str:
    return json.dumps(
        {"passages": [{"first": first, "last": last, "summary": summary, "meaning": "m", "keywords": ["k"], "details": ["d"]}]}
    )


def test_a_new_chapter_is_sent_whole_with_what_the_model_needs() -> None:
    world = _World(["He sat.", "It rained."])

    assert world.index() == 1

    assert len(world.calls) == 1
    call = world.calls[0]
    assert call["model"] == "gpt-6-luna"
    assert call["instructions"] == DESCRIBE_PROMPT
    assert call["timeout_seconds"] >= 300
    assert call["question"] == {
        "point_of_view": "Mara",
        "context_before": [],
        "paragraphs": [{"number": 1, "text": "He sat.", "characters": ["Oke"]}, {"number": 2, "text": "It rained."}],
        "context_after": [],
    }


def test_the_passage_is_stored_with_the_embedding_of_each_of_its_texts() -> None:
    world = _World(["He sat.", " ", "It rained."])

    world.index()

    assert (len(world.embedded), len(world.stored)) == (1, 1)
    texts, passage = world.embedded[0], world.stored[0]
    embedding_of = {text: [1.0, float(i)] for i, text in enumerate(texts)}
    assert sorted(texts) == sorted(["s m k", "d", "He sat.", "It rained."])
    assert (passage.summary, passage.meaning, passage.keywords, passage.model) == ("s", "m", ["k"], "gpt-6-luna")
    assert passage.embedding == embedding_of["s m k"]
    assert [(detail.text, detail.embedding) for detail in passage.details] == [("d", embedding_of["d"])]
    assert [(p.id, p.text, p.embedding) for p in passage.paragraphs] == [
        ("p0", "He sat.", embedding_of["He sat."]),
        ("p1", " ", None),
        ("p2", "It rained.", embedding_of["It rained."]),
    ]


def test_several_passages_each_keep_their_own_paragraphs_and_embeddings() -> None:
    world = _World(["a", "b", "c"])
    world.answers[1] = json.dumps(
        {
            "passages": [
                {"first": 1, "last": 1, "summary": "one", "meaning": "m", "keywords": [], "details": ["ring", "key"]},
                {"first": 2, "last": 3, "summary": "two", "meaning": "m", "keywords": [], "details": ["boat"]},
            ]
        }
    )

    assert world.index() == 2

    assert len(world.embedded) == 1
    texts = world.embedded[0]
    for passage in world.stored:
        for text, embedding in [(d.text, d.embedding) for d in passage.details] + [(p.text, p.embedding) for p in passage.paragraphs]:
            assert embedding is not None
            assert texts[int(embedding[1])] == text
        assert texts[int(passage.embedding[1])].startswith(passage.summary)
    assert [[p.id for p in passage.paragraphs] for passage in world.stored] == [["p0"], ["p1", "p2"]]


def test_only_the_uncovered_runs_are_sent_with_two_paragraphs_either_side() -> None:
    world = _World([f"t{i}" for i in range(10)], covered=[0, 1, 2, 5, 6, 7, 8])

    world.index()

    assert world.sent() == [["t3", "t4"], ["t9"]]
    assert [(c["question"]["context_before"], c["question"]["context_after"]) for c in world.calls] == [
        (["t1", "t2"], ["t5", "t6"]),
        (["t7", "t8"], []),
    ]
    assert [[p.id for p in passage.paragraphs] for passage in world.stored] == [["p3", "p4"], ["p9"]]


def test_a_covered_chapter_and_blank_runs_cost_nothing() -> None:
    assert _World(["a", "b"], covered=[0, 1]).index() == 0

    world = _World(["a", " ", "", "b"], covered=[0, 3])
    assert world.index() == 0
    assert not world.calls and not world.embedded


def test_another_accounts_chapter_or_a_character_chapter_costs_nothing() -> None:
    world = _World(["a"])

    assert world.indexer.index_chapter("theirs", owner="acct-1") == 0

    assert not world.calls and not world.embedded


def test_without_a_key_nothing_is_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", " ")
    world = _World(["a"])

    assert world.index() == 0
    assert not world.calls and not world.embedded


def test_a_long_run_is_divided_between_paragraphs() -> None:
    texts = [f"{i:02}" + "x" * 2_998 for i in range(15)]
    world = _World(texts)

    assert world.index() == len(world.calls) > 1

    assert all(sum(map(len, run)) <= 20_000 for run in world.sent())
    assert [text for run in world.sent() for text in run] == texts
    assert world.calls[1]["question"]["context_before"] == [text[:2_000] for text in texts[4:6]]


def test_a_part_of_a_long_run_that_is_only_blank_makes_no_call() -> None:
    world = _World(["x" * 20_000, " " * 20_000, "y" * 20_000])

    world.index()

    assert world.sent() == [["x" * 20_000], ["y" * 20_000]]


def test_a_paragraph_longer_than_a_run_is_sent_by_its_start_and_stored_whole() -> None:
    text = "x" * 30_000
    world = _World(["a", text, "b"])

    assert world.index() == 3

    assert world.sent() == [["a"], ["x" * 20_000], ["b"]]
    assert world.stored[1].paragraphs[0].text == text


def test_a_refused_answer_costs_only_its_run(caplog: pytest.LogCaptureFixture) -> None:
    world = _World(["secret a", "b", "c"], covered=[1])
    world.answers[1] = _answer(1, 5, summary="secret")

    with caplog.at_level(logging.DEBUG):
        assert world.index() == 1

    assert [[p.id for p in passage.paragraphs] for passage in world.stored] == [["p2"]]
    assert "c1" in caplog.text
    assert "secret" not in caplog.text


def test_a_model_that_will_not_answer_costs_only_its_run() -> None:
    world = _World(["a", "b", "c"], covered=[1])
    world.answers[1] = RuntimeError("The model refused to answer")

    assert world.index() == 1


def test_a_failed_call_keeps_the_runs_before_it_and_stops() -> None:
    world = _World(["a", "b", "c", "d", "e"], covered=[1, 3])
    world.answers[2] = httpx2.ConnectError("down")

    with pytest.raises(httpx2.ConnectError):
        world.index()

    assert len(world.calls) == 2
    assert [[p.id for p in passage.paragraphs] for passage in world.stored] == [["p0"]]


def test_passages_dropped_because_the_text_changed_are_not_counted() -> None:
    world = _World(["a"])
    world.answers[1] = _answer(1, 1, summary="outdated")

    assert world.index() == 0


def test_every_read_and_write_is_the_owners_and_both_calls_are_recorded() -> None:
    world = _World(["a"])

    world.index()

    assert world.owners == {"acct-1"}
    assert world.calls[0]["usage_context"] == UsageContext("acct-1", UsagePurpose.PASSAGE_INDEX, "d1", "c1")
    assert world.embedding_contexts == [UsageContext("acct-1", UsagePurpose.PASSAGE_EMBEDDING, "d1", "c1")]


def test_the_model_can_be_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKB_PASSAGE_MODEL", " ")
    assert passage_model() == "gpt-6-luna"
    monkeypatch.setenv("DOCKB_PASSAGE_MODEL", "gpt-test")
    world = _World(["a"])

    world.index()

    assert (world.calls[0]["model"], world.stored[0].model) == ("gpt-test", "gpt-test")
