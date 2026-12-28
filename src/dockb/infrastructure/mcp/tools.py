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
from dockb.services.character_references import AmbiguousCharacterError, UnknownCharacterError
from dockb.services.mcp_answers import character_reference, paged_answer
from dockb.services.mcp_queries import find_paragraphs_payload, get_chapter_payload, get_character_name_payload
from dockb.services.response_limit import leading_paragraphs_that_fit

logger = logging.getLogger(__name__)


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
        paragraphs = leading_paragraphs_that_fit(asked_for, payload)
        remaining = asked_for[len(paragraphs) :]
        logger.info("MCP get_chapter -> %d paragraph(s)", len(paragraphs))
        return {**payload, "paragraphs": paragraphs, "next_start_index": remaining[0]["index"] if remaining else None}

    def find_paragraphs(
        document_id: str,
        criteria: CriteriaTree,
        include_characters: bool = False,
        offset: Annotated[int, Field(ge=0)] = 0,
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
            raise ToolError("no such document for this account")
        answer = paged_answer(found, offset)
        logger.info("MCP find_paragraphs -> %d paragraph(s) of %d", len(answer["items"]), len(found))
        return answer

    def get_character_name(document_id: str, character: str) -> dict[str, Any]:
        """The names one character of one document is known by.

        *character* is a character-chapter id, a chapter title, or a proper
        name — the same reference a `find_paragraphs` character leaf takes. The
        answer carries the character's `id` and chapter `title`, then the name
        parts a reader sees: `first_name`, `middle_names`, `surname`, and
        `nicknames`. An unknown document, or a reference that names no
        character of it or several, is an error.
        """
        account = _account()
        logger.info("MCP get_character_name <- %s", json.dumps({"document_id": document_id}))
        payload = get_character_name_payload(
            document_id,
            character,
            search_repo=readers.search_repo,
            owner=account,
        )
        if payload is None:
            raise ToolError("no such document for this account")
        logger.info("MCP get_character_name -> %s", payload["id"])
        return payload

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
        get_character_name,
        description=(
            "The names one character of one of this account's documents is known by: "
            "first_name, middle_names, surname, and nicknames, plus the character's id and "
            "chapter title. Pass document_id and the same character reference a find_paragraphs "
            "character leaf takes (character-chapter id, chapter title, or proper name). Call it "
            "for every character you put in a find_paragraphs character leaf, so you know all "
            "the ways that person is named."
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
            "second lists each one's id and title. Before putting a person in a character leaf, call get_character_name for "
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
