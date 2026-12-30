"""The items that the MCP listing tools answer."""

from typing import Any

from dockb.services.mcp_listings import chapter_items, document_item


def _row(chapter_id: str, index: int, **fields: Any) -> dict[str, Any]:
    return {
        "id": chapter_id,
        "title": chapter_id.upper(),
        "act": "",
        "category": "Chapter",
        "index": index,
        "pov": "",
        "pov_id": "",
        "word_count": 0,
        "mentions": [],
        "first_name": "",
        "surname": "",
        "nicknames": [],
        "spoken": [],
        **fields,
    }


def test_a_document_carries_its_settings_and_word_count() -> None:
    settings = {
        "author": "A. Writer",
        "narrative_perspective": "",
        "dialogue_quotes": "double",
        "header_name": "",
        "nightly_attribution": False,
        "nightly_pov_analysis": True,
        "nightly_passage_index": True,
        "nightly_voice_analysis": True,
        "pov_suggestions": False,
    }

    assert document_item({"id": "d1", "title": "The Long Road", **settings}, 81250) == {
        "document": {"id": "d1", "title": "The Long Road"},
        "settings": settings,
        "word_count": 81250,
    }


def test_a_document_without_a_title_or_an_author_answers_empty_text() -> None:
    names = (
        "narrative_perspective",
        "dialogue_quotes",
        "header_name",
        "nightly_attribution",
        "nightly_pov_analysis",
        "nightly_passage_index",
        "nightly_voice_analysis",
        "pov_suggestions",
    )

    item = document_item({"id": "d1", "title": None, "author": None, **dict.fromkeys(names, False)}, 0)

    assert item["document"]["title"] == ""
    assert item["settings"]["author"] == ""
    assert item["settings"]["nightly_attribution"] is False


def test_a_chapter_names_its_characters_by_reference() -> None:
    rows = [
        _row("c1", 0, act="Act 1", pov="K1", pov_id="k1", word_count=3120, mentions=["k2"], spoken=["k1", "k2"]),
        _row("k1", 1, category="Character"),
        _row("k2", 2, category="Character"),
    ]

    items = chapter_items(rows)

    assert items[0] == {
        "chapter": {"id": "c1", "title": "C1", "index": 0},
        "category": "Chapter",
        "act": "Act 1",
        "pov": {"id": "k1", "title": "K1"},
        "word_count": 3120,
        "mentions": [{"id": "k2", "title": "K2"}],
        "speakers": [{"id": "k1", "title": "K1"}, {"id": "k2", "title": "K2"}],
    }
    assert [(item["chapter"]["id"], item["category"], item["pov"]) for item in items[1:]] == [
        ("k1", "Character", None),
        ("k2", "Character", None),
    ]


def test_a_character_of_another_document_is_not_named() -> None:
    [chapter, _] = chapter_items([_row("c1", 0, pov="Secret", pov_id="k9", mentions=["k9"], spoken=["k9"]), _row("c2", 1)])

    assert (chapter["pov"], chapter["mentions"], chapter["speakers"]) == (None, [], [])


def test_a_point_of_view_that_is_not_a_character_chapter_is_nobody() -> None:
    [chapter, _] = chapter_items([_row("c1", 0, pov="C2", pov_id="c2"), _row("c2", 1)])

    assert chapter["pov"] is None
