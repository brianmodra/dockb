"""What the MCP tools may read a manuscript through.

Each protocol names only methods that read. The services behind them can also
write, and a tool that called a writing method would fail the type check. See
``README_mcp_auth.md`` §4 for why the tools must not write.
"""

# pylint: disable=missing-function-docstring

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from dockb.models.chapter import Chapter
from dockb.models.utterance import PlacedUtterance, UtteranceRecord
from dockb.repositories.passage_repository import FoundPassage
from dockb.services.chapter_front_matter import CharacterAttributes


class ChapterTextReader(Protocol):
    """Finds and loads chapters, and reads what the character chapters say about each character."""

    def load(self, chapter_id: str, owner: str) -> Chapter | None: ...

    def list_by_document(self, document_id: str, owner: str) -> list[dict[str, str | int]]: ...

    def find_paragraphs_matching(self, document_id: str, pattern: str, owner: str) -> list[dict[str, Any]]: ...

    def character_descriptions(self, document_id: str, owner: str) -> dict[str, dict[str, str]]: ...


class ParagraphSearcher(Protocol):
    """Selects paragraphs by a compiled criteria tree."""

    def document_exists(self, document_id: str, owner: str) -> bool: ...

    def character_directory(self, document_id: str, owner: str) -> list[dict[str, Any]]: ...

    def match_paragraphs(
        self, document_id: str, owner: str, *, compiled: tuple[str, dict[str, Any]], include_characters: bool
    ) -> list[dict[str, Any]]: ...


class DocumentReader(Protocol):
    """Lists an account's documents and counts their words."""

    def list_all(self, *, owner: str) -> list[dict[str, Any]]: ...

    def get_info(self, document_id: str, *, owner: str) -> dict[str, int] | None: ...


class ChapterReader(Protocol):
    """Lists a document's chapters and describes its characters."""

    def list_by_document(self, document_id: str, *, owner: str) -> list[dict[str, object]]: ...

    def character_attributes(self, chapter_id: str, *, owner: str) -> CharacterAttributes | None: ...


class UtteranceReader(Protocol):
    """Lists quotes with their speakers."""

    def list_utterances(self, chapter_id: str, *, owner: str) -> list[UtteranceRecord]: ...

    def utterance_tokens(self, chapter_id: str, *, owner: str) -> dict[str, list[str]]: ...

    def list_placed_utterances(
        self, document_id: str, *, owner: str, chapter_id: str | None = None, pattern: str | None = None
    ) -> list[PlacedUtterance]: ...


class MentionsReader(Protocol):
    """Maps paragraphs, and the names in them, to the characters they mean."""

    def chapter_mentions(self, chapter_id: str, owner: str) -> dict[str, list[str]]: ...

    def paragraph_states(self, owner: str, *, chapter_id: str | None = None) -> list[dict[str, Any]]: ...

    def token_names(self, owner: str, *, chapter_id: str) -> dict[str, str]: ...


class PassageFinder(Protocol):
    """Finds passages by what they are about. Only ``find`` pays OpenAI, to embed the description."""

    def find(self, document_id: str, description: str, *, owner: str) -> list[FoundPassage]: ...

    def find_related(self, document_id: str, chapter_id: str, paragraph_id: str, *, owner: str) -> list[FoundPassage]: ...


@dataclass(frozen=True)
class ManuscriptReaders:
    """Everything the MCP tools read through; each call is scoped to the token's account."""

    chapter_repo: ChapterTextReader
    search_repo: ParagraphSearcher
    documents: DocumentReader
    chapters: ChapterReader
    utterances: UtteranceReader
    mentions: MentionsReader
    passages: PassageFinder
