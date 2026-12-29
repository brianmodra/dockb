"""Tests for PassageRepository; the stored graph is covered by `tests/integration/test_passage_index.py`."""

from __future__ import annotations

from typing import Any

from dockb.repositories.passage_repository import DescribedParagraph, DescribedPassage, PassageRepository


def test_the_chapter_is_checked_in_the_transaction_that_writes(neo4j_session: Any) -> None:
    tx = neo4j_session.begin_transaction.return_value.__enter__.return_value
    tx.run.return_value = [{"id": "p1", "index": 0, "sentences": ["Hello."], "text_hash": None, "passage_id": None}]
    passage = DescribedPassage(
        summary="A greeting",
        meaning="",
        keywords=[],
        model="m",
        embedding=[0.1],
        details=[],
        paragraphs=[DescribedParagraph("p1", "Hello.", [0.1])],
    )

    assert PassageRepository(neo4j_session).add_passages("c1", [passage], "acct-1") == 1

    neo4j_session.begin_transaction.assert_called_once_with(metadata={"owner": "acct-1"})
    neo4j_session.run.assert_not_called()
