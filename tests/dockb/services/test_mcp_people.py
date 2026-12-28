"""The items that say who is mentioned and who speaks."""

import json
from typing import Any

import pytest

from dockb.models.utterance import UNRESOLVED_CHARACTER_ID, PlacedUtterance, SpeakerEdge, UtteranceRecord
from dockb.services.mcp_answers import paged_answer
from dockb.services.mcp_people import MAX_QUOTE_CHARS, mention_items, quote_item, quotes_spoken_by
from dockb.services.response_limit import MAX_RESPONSE_CHARS

_TITLES = {"k1": "Karakas", "k2": "Cooper"}


def _edge(character_id: str, method: str, confidence: float) -> SpeakerEdge:
    return SpeakerEdge(character_id=character_id, title=_TITLES.get(character_id), method=method, confidence=confidence)


def _quote(*edges: SpeakerEdge, text: str = "Where were you?") -> PlacedUtterance:
    record = UtteranceRecord(id="u12", paragraph_id="p31", ordinal=1, text=text, text_hash="hash", edges=edges)
    return PlacedUtterance("c7", "Opening 7", 6, 30, record)


def test_a_quote_carries_its_place_its_speaker_and_the_verdict() -> None:
    assert quote_item(_quote(_edge("k1", "gender", 0.8)), _TITLES) == {
        "chapter": {"id": "c7", "title": "Opening 7", "index": 6},
        "paragraph": {"id": "p31", "index": 30},
        "quote": {"id": "u12", "text": "Where were you?"},
        "speaker": {"id": "k1", "title": "Karakas"},
        "confidence": 0.8,
        "method": "gender",
    }


def test_the_speaker_is_the_one_the_editor_chooses() -> None:
    quote = _quote(_edge("k1", "name", 1.0), _edge("k2", "manual", 0.9))

    item = quote_item(quote, _TITLES)

    assert (item["speaker"], item["confidence"], item["method"]) == ({"id": "k2", "title": "Cooper"}, 0.9, "manual")
    assert quotes_spoken_by("k2", [quote]) == [quote]
    assert quotes_spoken_by("k1", [quote]) == []


@pytest.mark.parametrize(
    ("edges", "confidence", "method"),
    [
        ((), None, None),
        ((_edge(UNRESOLVED_CHARACTER_ID, "unresolved", 0.0),), 0.0, "unresolved"),
        ((_edge(UNRESOLVED_CHARACTER_ID, "manual", 1.0), _edge("k1", "name", 1.0)), 1.0, "manual"),
        ((_edge("elsewhere", "name", 1.0),), 1.0, "name"),
    ],
)
def test_a_quote_that_no_character_of_the_document_has(
    edges: tuple[SpeakerEdge, ...], confidence: float | None, method: str | None
) -> None:
    item = quote_item(_quote(*edges), _TITLES)

    assert (item["speaker"], item["confidence"], item["method"]) == (None, confidence, method)


def test_a_very_long_quote_is_cut_and_fits_in_an_answer() -> None:
    quote = _quote(text='"' * (MAX_QUOTE_CHARS + 5))

    answer = paged_answer([quote], 0, lambda found: quote_item(found, _TITLES))

    assert len(answer["items"][0]["quote"]["text"]) == MAX_QUOTE_CHARS
    assert answer["items"][0]["quote"]["text_omitted"] == 5
    assert len(json.dumps(answer, ensure_ascii=False)) <= MAX_RESPONSE_CHARS


def test_every_paragraph_is_answered_in_order_and_only_a_current_verdict_is_checked() -> None:
    def state(index: int, number: int, *mentions: str) -> dict[str, Any]:
        return {"id": f"p{index}", "index": index, "state": number, "mentions": list(mentions)}

    items = mention_items(
        {"id": "c7", "title": "Opening 7", "index": 6}, [state(3, 4), state(1, 2), state(2, 3, "k2", "elsewhere"), state(0, 1)], _TITLES
    )

    assert [(item["paragraph"], item["mentions"], item["checked"]) for item in items] == [
        ({"id": "p0", "index": 0}, [], False),
        ({"id": "p1", "index": 1}, [], True),
        ({"id": "p2", "index": 2}, [{"id": "k2", "title": "Cooper"}], True),
        ({"id": "p3", "index": 3}, [], False),
    ]
    assert all(item["chapter"] == {"id": "c7", "title": "Opening 7", "index": 6} for item in items)
