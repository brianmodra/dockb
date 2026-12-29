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

import httpx2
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
from dockb.services.mcp_answers import character_reference, paged_answer, passage_item
from dockb.services.mcp_chapter_text import ChapterMarkup, chapter_answer, text_match_items
from dockb.services.mcp_characters import character_item, found_character_item
from dockb.services.mcp_listings import chapter_items, document_item
from dockb.services.mcp_people import mention_items, quote_item, quotes_spoken_by
from dockb.services.mcp_queries import find_paragraphs_payload
from dockb.services.mentions import mentions_markup
from dockb.services.passage_search import BookNotIndexedError, ParagraphNotIndexedError
from dockb.services.utterances import speaker_markup
from dockb.services.word_match import word_pattern

logger = logging.getLogger(__name__)

_NO_DOCUMENT = "no such document for this account"
_NO_CHAPTER = "no such chapter in this document"
_NOT_INDEXED = (
    "this document has no index for search by meaning; the writer can turn it on in the document's settings, under "
    '"Index the book every night so that the assistant can find passages by meaning"'
)
_PARAGRAPH_NOT_INDEXED = "no such paragraph in this chapter, or the chapter is not indexed for search by meaning yet"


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

_QUOTE_DESCRIPTION = (
    "Each item has chapter {id, title, index}, paragraph {id, index} (where the quote starts), quote {id, text}, speaker "
    "{id, title}, confidence from 0 to 1, and method: how the speaker was decided (manual is the writer's own choice, "
    "model is an AI model's, and name, gender and unresolved are a rule's). speaker is null when nobody is known to say it."
)

Offset = Annotated[int, Field(ge=0, description="How many results to skip: 0, or the next_offset of the last answer.")]

CharacterArgument = Annotated[str, Field(description="A person of the story, by character id, chapter title or name.")]

TextArgument = Annotated[str, Field(max_length=500, description="The word or phrase to find.")]

DescriptionArgument = Annotated[
    str, Field(max_length=500, description="What the passage is about, in your own words. Name the characters instead of using pronouns.")
]

_PAGING_DESCRIPTION = (
    " Answers {items: [...], total, next_offset}. One answer has a size limit: when next_offset is not null, "
    "call again with it as offset to read on."
)


def _text_pattern(text: str) -> str:
    pattern = word_pattern(text)
    if pattern is None:
        raise ToolError("text must not be blank")
    return pattern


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


class _ManuscriptTools:
    """The tools, each answering from *readers* for the account of the request's token."""

    def __init__(self, readers: ManuscriptReaders) -> None:
        self._readers = readers

    @staticmethod
    def _account() -> str:
        account = get_account_id()
        if not account:
            raise ToolError("this token has no account bound to it; the tools read one account's books")
        return account

    def _chapter_row(self, document_id: str, chapter_id: str, account: str) -> dict[str, str | int]:
        self._require_document(document_id, account)
        for row in self._readers.chapter_repo.list_by_document(document_id, account):
            if row["id"] == chapter_id:
                return row
        raise ToolError(_NO_CHAPTER)

    def _character_titles(self, document_id: str, account: str) -> dict[str, str]:
        return {row["id"]: row["title"] for row in self._readers.search_repo.character_directory(document_id, account)}

    def _require_document(self, document_id: str, account: str) -> None:
        if not self._readers.search_repo.document_exists(document_id, account):
            raise ToolError(_NO_DOCUMENT)

    def list_documents(self, offset: Offset = 0) -> dict[str, Any]:
        """Every document of the account, with its settings and word count."""
        account = self._account()
        logger.info("MCP list_documents <- %s", json.dumps({"offset": offset}))

        def item(row: dict[str, Any]) -> dict[str, Any]:
            info = self._readers.documents.get_info(row["id"], owner=account)
            return document_item(row, info["word_count"] if info else 0)

        answer = paged_answer(self._readers.documents.list_all(owner=account), offset, item)
        logger.info("MCP list_documents -> %d document(s) of %d", len(answer["items"]), answer["total"])
        return answer

    def list_chapters(self, document_id: str, offset: Offset = 0) -> dict[str, Any]:
        """Every chapter of one document in order, the character chapters included."""
        account = self._account()
        logger.info("MCP list_chapters <- %s", json.dumps({"document_id": document_id, "offset": offset}))
        self._require_document(document_id, account)
        answer = paged_answer(chapter_items(self._readers.chapters.list_by_document(document_id, owner=account)), offset, dict)
        logger.info("MCP list_chapters -> %d chapter(s) of %d", len(answer["items"]), answer["total"])
        return answer

    def get_chapter(self, document_id: str, chapter_id: str, offset: Offset = 0) -> dict[str, Any]:
        """One chapter of one document as its canonical markdown, rendered from the graph."""
        account = self._account()
        logger.info("MCP get_chapter <- %s", json.dumps({"document_id": document_id, "chapter_id": chapter_id, "offset": offset}))
        index = self._chapter_row(document_id, chapter_id, account)["index"]
        chapter = self._readers.chapter_repo.load(chapter_id, account)
        if chapter is None:
            raise ToolError(_NO_CHAPTER)
        titles = self._character_titles(document_id, account)
        markup = ChapterMarkup(
            pov_title=titles.get(chapter.pov, ""),
            mentions=mentions_markup(self._readers.mentions.chapter_mentions(chapter_id, account), titles),
            names=self._readers.mentions.token_names(account, chapter_id=chapter_id),
            speakers=speaker_markup(chapter_id, owner=account, sentence_repo=self._readers.utterances),
        )
        answer = chapter_answer(chapter, int(index), markup, offset)
        logger.info("MCP get_chapter -> next_offset %s of %d paragraph(s)", answer["next_offset"], answer["total"])
        return answer

    def find_text(self, document_id: str, text: TextArgument, offset: Offset = 0) -> dict[str, Any]:
        """The manuscript chapters of one document that contain *text*, with the paragraphs it is in."""
        account = self._account()
        logger.info("MCP find_text <- %s", json.dumps({"document_id": document_id, "offset": offset}))
        self._require_document(document_id, account)
        rows = self._readers.chapter_repo.find_paragraphs_matching(document_id, _text_pattern(text), account)
        answer = paged_answer(text_match_items(rows), offset, dict)
        logger.info("MCP find_text -> %d chapter(s) of %d", len(answer["items"]), answer["total"])
        return answer

    def find_paragraphs(
        self,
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
        account = self._account()
        tree = criteria.model_dump()
        logger.info(
            "MCP find_paragraphs <- %s",
            json.dumps({"document_id": document_id, "include_characters": include_characters, "offset": offset}),
        )
        found = find_paragraphs_payload(
            document_id,
            tree,
            search_repo=self._readers.search_repo,
            owner=account,
            include_characters=include_characters,
        )
        if found is None:
            raise ToolError(_NO_DOCUMENT)
        answer = paged_answer(found, offset, dict)
        logger.info("MCP find_paragraphs -> %d paragraph(s) of %d", len(answer["items"]), len(found))
        return answer

    def find_passages(self, document_id: str, description: DescriptionArgument, offset: Offset = 0) -> dict[str, Any]:
        """The passages of one document nearest in meaning to *description*, best first."""
        account = self._account()
        logger.info("MCP find_passages <- %s", json.dumps({"document_id": document_id, "offset": offset}))
        self._require_document(document_id, account)
        if not description.strip():
            raise ToolError("description must not be blank")
        try:
            found = self._readers.passages.find(document_id, description.strip(), owner=account)
        except BookNotIndexedError as error:
            raise ToolError(_NOT_INDEXED) from error
        except (httpx2.HTTPError, RuntimeError) as error:
            logger.warning("MCP find_passages could not embed the description: %s", type(error).__name__)
            raise ToolError("the book cannot be searched by meaning now; use the other tools") from None
        answer = paged_answer(found, offset, passage_item)
        logger.info("MCP find_passages -> %d passage(s) of %d", len(answer["items"]), answer["total"])
        return answer

    def find_related_passages(self, document_id: str, chapter_id: str, paragraph_id: str, offset: Offset = 0) -> dict[str, Any]:
        """The passages of the document's other chapters nearest in meaning to the one that holds the paragraph."""
        account = self._account()
        arguments = {"document_id": document_id, "chapter_id": chapter_id, "paragraph_id": paragraph_id, "offset": offset}
        logger.info("MCP find_related_passages <- %s", json.dumps(arguments))
        self._chapter_row(document_id, chapter_id, account)
        try:
            found = self._readers.passages.find_related(document_id, chapter_id, paragraph_id, owner=account)
        except BookNotIndexedError as error:
            raise ToolError(_NOT_INDEXED) from error
        except ParagraphNotIndexedError as error:
            raise ToolError(_PARAGRAPH_NOT_INDEXED) from error
        answer = paged_answer(found, offset, passage_item)
        logger.info("MCP find_related_passages -> %d passage(s) of %d", len(answer["items"]), answer["total"])
        return answer

    def find_character(self, document_id: str, character: CharacterArgument, offset: Offset = 0) -> dict[str, Any]:
        """Every character of one document whose id, title or name fits *character*."""
        account = self._account()
        logger.info("MCP find_character <- %s", json.dumps({"document_id": document_id, "offset": offset}))
        self._require_document(document_id, account)
        found = characters_matching(self._readers.search_repo.character_directory(document_id, account), character)
        answer = paged_answer(found, offset, found_character_item)
        logger.info("MCP find_character -> %d character(s) of %d", len(answer["items"]), answer["total"])
        return answer

    def get_character(self, document_id: str, character: CharacterArgument) -> dict[str, Any]:
        """Who one character of one document is."""
        account = self._account()
        logger.info("MCP get_character <- %s", json.dumps({"document_id": document_id}))
        self._require_document(document_id, account)
        row = resolve_character(self._readers.search_repo.character_directory(document_id, account), character)
        attributes = self._readers.chapters.character_attributes(row["id"], owner=account)
        if attributes is None:
            raise UnknownCharacterError("the character was deleted during the call")
        descriptions = self._readers.chapter_repo.character_descriptions(document_id, account).get(row["id"], {})
        logger.info("MCP get_character -> %s", row["id"])
        return paged_answer([row], 0, lambda found: character_item(found, attributes, descriptions))

    def list_mentions(self, document_id: str, chapter_id: str, offset: Offset = 0) -> dict[str, Any]:
        """Every paragraph of one chapter with the characters it mentions."""
        account = self._account()
        logger.info("MCP list_mentions <- %s", json.dumps({"document_id": document_id, "chapter_id": chapter_id, "offset": offset}))
        chapter = self._chapter_row(document_id, chapter_id, account)
        states = self._readers.mentions.paragraph_states(account, chapter_id=chapter_id)
        answer = paged_answer(mention_items(chapter, states, self._character_titles(document_id, account)), offset, dict)
        logger.info("MCP list_mentions -> %d paragraph(s) of %d", len(answer["items"]), answer["total"])
        return answer

    def list_quotes(self, document_id: str, chapter_id: str, offset: Offset = 0) -> dict[str, Any]:
        """Every quote of one chapter with its speaker."""
        account = self._account()
        logger.info("MCP list_quotes <- %s", json.dumps({"document_id": document_id, "chapter_id": chapter_id, "offset": offset}))
        self._chapter_row(document_id, chapter_id, account)
        quotes = self._readers.utterances.list_placed_utterances(document_id, owner=account, chapter_id=chapter_id)
        titles = self._character_titles(document_id, account)
        answer = paged_answer(quotes, offset, lambda quote: quote_item(quote, titles))
        logger.info("MCP list_quotes -> %d quote(s) of %d", len(answer["items"]), answer["total"])
        return answer

    def find_quotes(
        self, document_id: str, character: CharacterArgument, text: TextArgument | None = None, offset: Offset = 0
    ) -> dict[str, Any]:
        """Every quote of one document that *character* says, or only those that contain *text*."""
        account = self._account()
        logger.info("MCP find_quotes <- %s", json.dumps({"document_id": document_id, "offset": offset}))
        self._require_document(document_id, account)
        directory = self._readers.search_repo.character_directory(document_id, account)
        speaker = resolve_character(directory, character)
        pattern = _text_pattern(text) if text is not None else None
        quotes = self._readers.utterances.list_placed_utterances(document_id, owner=account, pattern=pattern)
        titles = {row["id"]: row["title"] for row in directory}
        answer = paged_answer(quotes_spoken_by(speaker["id"], quotes), offset, lambda quote: quote_item(quote, titles))
        logger.info("MCP find_quotes -> %d quote(s) of %d", len(answer["items"]), answer["total"])
        return answer


def mount_tools(mcp: MCPServer, readers: ManuscriptReaders) -> None:
    """Register the manuscript tools on *mcp*."""
    tools = _ManuscriptTools(readers)
    _add_read_only_tool(
        mcp,
        tools.list_documents,
        description=(
            "List the user's documents (their books), each with document {id, title}, settings (author, "
            "narrative_perspective, dialogue_quotes, header_name and three on/off settings) and word_count. "
            "document.id is the document_id that the other tools take." + _PAGING_DESCRIPTION
        ),
    )
    _add_read_only_tool(
        mcp,
        tools.list_chapters,
        description=(
            "List the chapters of one document in order, each with chapter {id, title, index}, category, act, "
            "pov (the point-of-view character {id, title}, or null), word_count, mentions (the characters mentioned "
            "in it) and speakers (the characters with at least one quote in it). A chapter with the category "
            "Character describes a person of the story and is not part of the book's text." + _PAGING_DESCRIPTION
        ),
    )
    _add_read_only_tool(
        mcp,
        tools.get_chapter,
        description=(
            "Read one chapter of one document. The item has chapter {id, title, index} and markdown: front matter, then one "
            "span for each paragraph with one sentence on each line. A paragraph's data-par-id is its id, data-mentions "
            "names the characters mentioned in it, and the speaker of a span is who says that quote. offset and total "
            "count paragraphs. A single paragraph over the limit has sentences_omitted, the number of its last sentences "
            "left out." + _PAGING_DESCRIPTION
        ),
    )
    _add_read_only_tool(
        mcp,
        tools.find_text,
        description=(
            "Find the chapters of one document whose text contains a word or phrase, ignoring case and the kind of "
            "quotation mark. Each item is chapter {id, title, index} and paragraphs, the {id, index} of every paragraph "
            "that contains it; the paragraphs' own text is not included. Use it to say where, or in how many chapters, "
            "a phrase occurs. Character chapters are not searched." + _PAGING_DESCRIPTION
        ),
    )
    _add_read_only_tool(
        mcp,
        tools.find_character,
        description=(
            "Find every character of one document that an id, a chapter title or a name fits: a nickname, the first name, "
            "the surname, or the full name with or without the middle names. Each item is character {id, title}. Use it "
            "to tell apart people who share a name; a name that fits nobody answers no items." + _PAGING_DESCRIPTION
        ),
    )
    _add_read_only_tool(
        mcp,
        tools.get_character,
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
        tools.find_paragraphs,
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
    _add_read_only_tool(
        mcp,
        tools.find_passages,
        description=(
            "Find the passages of one document that are about something, when the words the book uses for it are not known: an "
            "event, an exchange, a theme or a small detail. Each item is chapter {id, title, index} and paragraphs, the {id, "
            "index, text} of the consecutive paragraphs of the passage. The ten nearest are always answered, best first, even "
            "when none of them is about it, so read each one before relying on it. Text that changed since the book was last "
            "indexed, which happens at night, may be missing. A single passage over the limit has paragraphs_omitted, the "
            "number of its last paragraphs left out." + _PAGING_DESCRIPTION
        ),
    )
    _add_read_only_tool(
        mcp,
        tools.find_related_passages,
        description=(
            "Find where else one document deals with what a paragraph is about: the ten passages of other chapters nearest in "
            "meaning to the passage that holds the paragraph, nearest first. Use it to trace a theme, find repetition, or compare "
            "two accounts of an event. Get the paragraph_id from another tool first. Items are the same as those of "
            "find_passages. The nearest are answered even when they are not related, so read each one, and leave out those that "
            "share only characters or setting with the paragraph and not its subject." + _PAGING_DESCRIPTION
        ),
    )
    _add_read_only_tool(
        mcp,
        tools.list_mentions,
        description=(
            "List every paragraph of one chapter with the characters it mentions. Each item has chapter {id, title, "
            "index}, paragraph {id, index}, mentions (characters {id, title}) and checked. When checked is false the "
            "paragraph has not been evaluated since it changed, so its empty mentions do not mean that nobody is "
            "mentioned." + _PAGING_DESCRIPTION
        ),
    )
    _add_read_only_tool(
        mcp,
        tools.list_quotes,
        description=("List every quote of one chapter in reading order with who says it. " + _QUOTE_DESCRIPTION + _PAGING_DESCRIPTION),
    )
    _add_read_only_tool(
        mcp,
        tools.find_quotes,
        description=(
            "Find what one character says anywhere in a document, in reading order. Pass text to find only the quotes that "
            "contain a word or phrase, ignoring case and the kind of quotation mark. " + _QUOTE_DESCRIPTION + _PAGING_DESCRIPTION
        ),
    )
