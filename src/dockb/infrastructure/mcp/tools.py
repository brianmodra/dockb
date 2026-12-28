"""The MCP manuscript tools (``README_tools.md``).

The tools answer for the account the bearer token was minted for — the
account arrives with the request (the bearer gate binds it), and every read is
scoped to that account's manuscripts, exactly as an editor session's are. A
token with no bound account can name no books, so the tools refuse it rather
than answer an empty world.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from functools import wraps
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, Field

from dockb.infrastructure.mcp.auth import get_account_id
from dockb.infrastructure.mcp.readers import ManuscriptReaders
from dockb.services.character_references import (
    AmbiguousCharacterError,
    UnknownCharacterError,
    characters_matching,
    resolve_character,
)
from dockb.services.mcp_answers import character_reference, paged_answer
from dockb.services.mcp_characters import character_item, found_character_item
from dockb.services.mcp_listings import chapter_items, document_item
from dockb.services.mcp_queries import find_paragraphs_payload, get_chapter_payload
from dockb.services.response_limit import leading_items_that_fit

logger = logging.getLogger(__name__)

_NO_DOCUMENT = "no such document for this account"


class WordCriterion(BaseModel):
    """A leaf that matches when the paragraph contains the word as a whole word, case-insensitively."""

    type: Literal["word"]
    word: str = Field(description="The word to match as a whole word, case-insensitively.")


class TextCriterion(BaseModel):
    """A leaf that matches when the paragraph contains the text as a substring, case-insensitively."""

    type: Literal["text"]
    text: str = Field(description="The text to match as a substring, case-insensitively. Prefer a word leaf when matching a single word.")


class CharacterCriterion(BaseModel):
    """A leaf that matches when the paragraph mentions a person of the story.

    Proper names go here, not in word leaves: the character is matched as the
    person — by character-chapter id, chapter title, or name — so surname
    mentions and nicknames find them too.
    """

    type: Literal["character"]
    character: str = Field(description="A person of the story, by character-chapter id, chapter title, or proper name.")


class CriteriaGroup(BaseModel):
    """A node that combines its children: `op` "and" matches when every child
    matches, "or" when any child does."""

    type: Literal["criteria"]
    op: Literal["and", "or"] = Field(description='"and" demands every child match; "or" any one of them.')
    criteria: list[CriteriaTree] = Field(description="The children this group combines.")


CriteriaTree = Annotated[
    WordCriterion | TextCriterion | CharacterCriterion | CriteriaGroup,
    Field(discriminator="type"),
]

CriteriaGroup.model_rebuild()

Offset = Annotated[int, Field(ge=0, description="How many results to skip: 0, or the next_offset of the last answer.")]

CharacterArgument = Annotated[str, Field(description="A person of the story, by character id, chapter title or name.")]

_PAGING_DESCRIPTION = (
    " Answers {items: [...], total, next_offset}. One answer has a size limit: when next_offset is not null, "
    "call again with it as offset to read on."
)


def _answers_character_errors(tool: Callable[..., Any]) -> Callable[..., Any]:
    """Tell the caller of *tool* that a character reference names nobody, or list everybody it names."""

    @wraps(tool)
    def answered(*args: Any, **kwargs: Any) -> Any:
        try:
            return tool(*args, **kwargs)
        except UnknownCharacterError as error:
            raise ToolError("no such character in this document") from error
        except AmbiguousCharacterError as error:
            logger.info("MCP %s -> ambiguous, %d characters", tool.__name__, len(error.characters))
            characters = [character_reference(row["id"], row["title"]) for row in error.characters]
            message = f"that name fits several characters; pass the id of one: {json.dumps(characters, ensure_ascii=False)}"
            # The library logs the message of a raised ToolError, and this one holds character names.
            return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)

    return answered


def _add_read_only_tool(mcp: MCPServer, tool: Callable[..., Any], *, description: str) -> None:
    tool = _answers_character_errors(tool)
    mcp.add_tool(tool, name=tool.__name__, description=description, annotations=ToolAnnotations(read_only_hint=True))


def mount_tools(mcp: MCPServer, readers: ManuscriptReaders) -> None:
    """Register the manuscript tools on *mcp*."""

    def _account() -> str:
        account = get_account_id()
        if not account:
            raise ToolError("this token has no account bound to it; the tools read one account's books")
        return account

    def _require_document(document_id: str, account: str) -> None:
        if not readers.search_repo.document_exists(document_id, account):
            raise ToolError(_NO_DOCUMENT)

    def list_documents(offset: Offset = 0) -> dict[str, Any]:
        """Every document of the account, with its settings and word count."""
        account = _account()
        logger.info("MCP list_documents <- %s", json.dumps({"offset": offset}))

        def item(row: dict[str, Any]) -> dict[str, Any]:
            info = readers.documents.get_info(row["id"], owner=account)
            return document_item(row, info["word_count"] if info else 0)

        answer = paged_answer(readers.documents.list_all(owner=account), offset, item)
        logger.info("MCP list_documents -> %d document(s) of %d", len(answer["items"]), answer["total"])
        return answer

    def list_chapters(document_id: str, offset: Offset = 0) -> dict[str, Any]:
        """Every chapter of one document in order, the character chapters included."""
        account = _account()
        logger.info("MCP list_chapters <- %s", json.dumps({"document_id": document_id, "offset": offset}))
        _require_document(document_id, account)
        answer = paged_answer(chapter_items(readers.chapters.list_by_document(document_id, owner=account)), offset, dict)
        logger.info("MCP list_chapters -> %d chapter(s) of %d", len(answer["items"]), answer["total"])
        return answer

    def get_chapter(
        chapter_id: str | None = None,
        document_id: str | None = None,
        title: str | None = None,
        start_index: int | None = None,
        end_index: int | None = None,
    ) -> dict[str, Any]:
        """A chapter as paragraphs: by chapter id, or by title within a document.

        Each paragraph carries its properties (id, quote type), its position,
        and its sentences — each sentence its properties and its text as the
        canonical markdown line. Optional *start_index* and *end_index*
        (0-based inclusive paragraph positions) return only that slice of
        paragraphs while keeping each paragraph's chapter-wide ``index``.
        ``next_start_index`` is where to go on when the paragraphs asked for do
        not fit in one answer, and null otherwise.
        Unknown id, or a title without a document (or that names no chapter of
        the account's), is an error.
        """
        account = _account()
        logger.info(
            "MCP get_chapter <- %s",
            json.dumps(
                {
                    "chapter_id": chapter_id,
                    "document_id": document_id,
                    "title": title,
                    "start_index": start_index,
                    "end_index": end_index,
                }
            ),
        )
        payload: dict[str, Any] | None = get_chapter_payload(
            chapter_id=chapter_id,
            document_id=document_id,
            title=title,
            start_index=start_index,
            end_index=end_index,
            chapter_repo=readers.chapter_repo,
            owner=account,
        )
        if payload is None:
            raise ToolError("no such chapter for this account")
        asked_for = payload.pop("paragraphs")
        paragraphs = leading_items_that_fit(asked_for, payload)
        remaining = asked_for[len(paragraphs) :]
        logger.info("MCP get_chapter -> %d paragraph(s)", len(paragraphs))
        return {**payload, "paragraphs": paragraphs, "next_start_index": remaining[0]["index"] if remaining else None}

    def find_paragraphs(
        document_id: str,
        criteria: CriteriaTree,
        include_characters: bool = False,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """The paragraphs of one document a criteria tree selects.

        The tree is a *CriteriaTree*: leaves — `{"type": "word", "word":
        "murder"}` (whole word), `{"type": "text", "text": "..."}` (substring),
        or `{"type": "character", "character": "Karakas"}` (a person of the
        story, proper names included) — over `{"type": "criteria", "op":
        "and"|"or", "criteria": [...]}` groups. The and-group demands every
        child; the or-group any. Each match carries its `chapter` and
        `paragraph` references, in reading order, and its sentences, each
        carrying its 0-based index within the paragraph — and
        "matched_sentence_indexes", the positions of the sentences whose own
        text the tree's word and text leaves select. Character leaves judge
        paragraphs, not sentences, so a tree of them alone marks nothing and
        the paragraph is what a reader is shown. *offset* skips that many
        matches; ``next_offset`` is the one to go on from when the matches do
        not fit in one answer, and null otherwise.
        """
        account = _account()
        tree = criteria.model_dump()
        logger.info(
            "MCP find_paragraphs <- %s",
            json.dumps({"document_id": document_id, "include_characters": include_characters, "offset": offset}),
        )
        found = find_paragraphs_payload(
            document_id,
            tree,
            search_repo=readers.search_repo,
            owner=account,
            include_characters=include_characters,
        )
        if found is None:
            raise ToolError(_NO_DOCUMENT)
        answer = paged_answer(found, offset, dict)
        logger.info("MCP find_paragraphs -> %d paragraph(s) of %d", len(answer["items"]), len(found))
        return answer

    def find_character(document_id: str, character: CharacterArgument, offset: Offset = 0) -> dict[str, Any]:
        """Every character of one document whose id, title or name fits *character*."""
        account = _account()
        logger.info("MCP find_character <- %s", json.dumps({"document_id": document_id, "offset": offset}))
        _require_document(document_id, account)
        found = characters_matching(readers.search_repo.character_directory(document_id, account), character)
        answer = paged_answer(found, offset, found_character_item)
        logger.info("MCP find_character -> %d character(s) of %d", len(answer["items"]), answer["total"])
        return answer

    def get_character(document_id: str, character: CharacterArgument) -> dict[str, Any]:
        """Who one character of one document is."""
        account = _account()
        logger.info("MCP get_character <- %s", json.dumps({"document_id": document_id}))
        _require_document(document_id, account)
        row = resolve_character(readers.search_repo.character_directory(document_id, account), character)
        attributes = readers.chapters.character_attributes(row["id"], owner=account)
        if attributes is None:
            raise UnknownCharacterError("the character was deleted during the call")
        descriptions = readers.chapter_repo.character_descriptions(document_id, account).get(row["id"], {})
        logger.info("MCP get_character -> %s", row["id"])
        return paged_answer([row], 0, lambda found: character_item(found, attributes, descriptions))

    _add_read_only_tool(
        mcp,
        list_documents,
        description=(
            "List the user's documents (their books), each with document {id, title}, settings (author, "
            "narrative_perspective, dialogue_quotes, header_name and three on/off settings) and word_count. "
            "document.id is the document_id that the other tools take." + _PAGING_DESCRIPTION
        ),
    )
    _add_read_only_tool(
        mcp,
        list_chapters,
        description=(
            "List the chapters of one document in order, each with chapter {id, title, index}, category, act, "
            "pov (the point-of-view character {id, title}, or null), word_count, mentions (the characters mentioned "
            "in it) and speakers (the characters with at least one quote in it). A chapter with the category "
            "Character describes a person of the story and is not part of the book's text." + _PAGING_DESCRIPTION
        ),
    )
    _add_read_only_tool(
        mcp,
        get_chapter,
        description=(
            "One chapter of one of this account's books: its paragraphs, each with its "
            "properties and its sentences' text as written in the markdown. Pass optional "
            "0-based inclusive start_index and end_index to read a window of paragraphs "
            "rather than the whole chapter. One answer has a size limit: when next_start_index is "
            "not null, call again with it as start_index to read on. A single paragraph over the "
            "limit has sentences_omitted, the number of its last sentences left out."
        ),
    )
    _add_read_only_tool(
        mcp,
        find_character,
        description=(
            "Find every character of one document that an id, a chapter title or a name fits: a nickname, the first name, "
            "the surname, or the full name with or without the middle names. Each item is character {id, title}. Use it "
            "to tell apart people who share a name; a name that fits nobody answers no items." + _PAGING_DESCRIPTION
        ),
    )
    _add_read_only_tool(
        mcp,
        get_character,
        description=(
            "Who one character of one document is. Answers {items: [one item], total, next_offset}; the item has "
            "character {id, title}, names {first_name, middle_names, surname, nicknames}, age, location, gender, role "
            "(their role in the story) and occupation. age and gender are null and texts are empty when the writer has "
            "not set them. A character that nobody answers to is an error, and so is a name that fits several, which "
            "lists each one's id and title. Call it for every character you put in a find_paragraphs character leaf, "
            "so you know all the ways that person is named."
        ),
    )
    _add_read_only_tool(
        mcp,
        find_paragraphs,
        description=(
            "Find paragraphs of one document by a nested criteria tree; answers {items: [...], total, next_offset}, "
            "in reading order, every item carrying its chapter {id, title, index} (chapter.index is the "
            "chapter's position in the document), its paragraph {id, index} (paragraph.index is its "
            "position within the chapter), its "
            "sentences (each with its 0-based index within the paragraph), "
            "mentions (an array of characters {id, title}) - which you should use as if they are written "
            "into the sentences of the paragraph themselves (because they are inferred or the speaker), "
            "and matched_sentence_indexes - "
            "the positions of the sentences whose own text the word and text leaves select (empty "
            "when the tree has only character leaves, so highlight the paragraph). Manuscript "
            "chapters only, "
            'unless include_characters is true. The leaves: {"type": "word", "word": ...} (whole '
            'word), {"type": "text", "text": ...} (substring), and {"type": "character", '
            '"character": ...} — proper names of the story\'s people go in a character leaf, never in '
            "a word leaf. A character leaf that names nobody, or fits several characters, is an error; the "
            "second lists each one's id and title. Before putting a person in a character leaf, call get_character for "
            "that person so you know all the ways they are named. A single word goes in a word "
            "leaf — use a text leaf only for phrases and "
            'fragments of several words. Combine leaves with {"type": "criteria", "op": "and"|"or", '
            '"criteria": [...]}, where "and" demands every child and "or" any. A match only shares '
            "the searched words and names: it is a candidate, not proof that the paragraph answers "
            "the question, so read the returned text before relying on it. For example, an "
            '"and" over a character, another character, and a word returns every paragraph that '
            "mentions both people and the word somewhere. One answer has a size limit: when next_offset "
            "is not null, more items follow, so narrow the criteria or call again with the same "
            "criteria and next_offset as offset. A single paragraph over the limit has "
            "sentences_omitted, the number of its last sentences left out."
        ),
    )
