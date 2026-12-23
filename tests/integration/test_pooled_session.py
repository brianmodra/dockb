"""PooledSession against a real Neo4j: transactions overlap without mixing, and connections come back."""

import os
import threading
import time
import uuid
from collections.abc import Generator

import pytest

from dockb.infrastructure.neo4j.pooled_session import PooledSession
from dockb.infrastructure.neo4j.session_factory import SessionFactory
from dockb.infrastructure.neo4j.unit_of_work_factory import UnitOfWorkFactory
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import Token
from dockb.repositories.chapter_repository import ChapterRepository
from dockb.repositories.document_repository import DocumentRepository
from dockb.repositories.paragraph_repository import ParagraphRepository
from dockb.repositories.sentence_repository import SentenceRepository
from dockb.services.document_locks import DocumentLocks

pytestmark = pytest.mark.integration

_CREATE = "CREATE (:PooledSessionTest {run: $run, name: $name})"
_NAMES = "MATCH (n:PooledSessionTest {run: $run}) RETURN n.name AS name ORDER BY name"


@pytest.fixture()
def session() -> Generator[PooledSession, None, None]:
    factory = SessionFactory(
        os.environ.get("NEO4J_URL", "bolt://localhost:7687"),
        user=os.environ.get("NEO4J_USER", "neo4j"),
        password=os.environ.get("NEO4J_PASSWORD", ""),
    )
    yield PooledSession(factory, DocumentLocks())
    factory.close()


@pytest.fixture()
def run_id(session: PooledSession) -> Generator[str, None, None]:
    value = str(uuid.uuid4())
    yield value
    session.run("MATCH (n:PooledSessionTest {run: $run}) DELETE n", {"run": value})


def _names(session: PooledSession, run_id: str) -> list[str]:
    return [record["name"] for record in session.run(_NAMES, {"run": run_id})]


def test_overlapping_transactions_each_see_only_their_own_writes(session: PooledSession, run_id: str) -> None:
    with (
        session.begin_transaction(metadata={"owner": "acct-1"}) as first,
        session.begin_transaction(metadata={"owner": "acct-2"}) as second,
    ):
        first.run(_CREATE, {"run": run_id, "name": "first"})
        second.run(_CREATE, {"run": run_id, "name": "second"})
        assert [record["name"] for record in first.run(_NAMES, {"run": run_id})] == ["first"]
        assert [record["name"] for record in second.run(_NAMES, {"run": run_id})] == ["second"]
        assert not _names(session, run_id)
    assert _names(session, run_id) == ["first", "second"]


def test_a_failed_transaction_writes_nothing(session: PooledSession, run_id: str) -> None:
    with pytest.raises(RuntimeError, match="boom"):
        with session.begin_transaction(metadata={"owner": "acct-1"}) as tx:
            tx.run(_CREATE, {"run": run_id, "name": "lost"})
            raise RuntimeError("boom")
    assert not _names(session, run_id)


def test_connections_return_to_the_pool(session: PooledSession, run_id: str) -> None:
    """More failures and successes than the pool has connections, so a leak would block."""
    for _ in range(120):
        with pytest.raises(RuntimeError):
            with session.begin_transaction(metadata={"owner": "acct-1"}) as tx:
                tx.run(_NAMES, {"run": run_id})
                raise RuntimeError("boom")
        assert not _names(session, run_id)


def _chapter_of_version(run_id: str, version: int, paragraphs: int) -> Chapter:
    """A chapter in which every token reads `v<version>`, and nothing keeps its id from the last version."""
    chapter = Chapter(id=f"chapter-{run_id}", title="Opening", dirty=False, state=DataState.CHANGED if version else DataState.NEW)
    for number in range(paragraphs):
        key = f"{run_id}-{version}-{number}"
        tokens = [Token(id=f"token-{key}-{index}", text=f"v{version}", lemma="v", state=DataState.NEW) for index in range(10)]
        sentence = Sentence(id=f"sentence-{key}", dirty=False, state=DataState.NEW)
        sentence.tokens.extend(tokens)
        paragraph = Paragraph(id=f"paragraph-{key}", dirty=False, state=DataState.NEW)
        paragraph.sentences.append(sentence)
        chapter.paragraphs.append(paragraph)
        sentence.dirty = paragraph.dirty = False
    chapter.dirty = False
    return chapter


def test_a_chapter_read_while_it_is_saved_is_one_version_or_the_next(  # pylint: disable=too-many-locals
    session: PooledSession, run_id: str
) -> None:
    paragraphs, owner, document_id = 40, f"acct-{run_id}", f"document-{run_id}"
    chapters = ChapterRepository(session)
    factory = UnitOfWorkFactory(
        repos={
            Document: DocumentRepository(session),
            Chapter: chapters,
            Paragraph: ParagraphRepository(session),
            Sentence: SentenceRepository(session),
        },
        session_factory=None,  # type: ignore[arg-type]
        reconstructor=None,
    )

    def save(version: int) -> None:
        chapter = _chapter_of_version(run_id, version, paragraphs)
        uow = factory.get_unit_of_work()
        uow.register(chapter, document_id=document_id, owner=owner)
        for paragraph in chapter.paragraphs:
            uow.register(paragraph, chapter_id=chapter.id, owner=owner)
            uow.register(paragraph.sentences[0], paragraph_id=paragraph.id, owner=owner)
        uow.commit()

    document = Document(id=document_id, title=run_id, author="A", owner=owner, dirty=False, state=DataState.NEW)
    uow = factory.get_unit_of_work()
    uow.register(document)
    uow.commit()
    save(0)

    saving_until = time.monotonic() + 3
    saves = 0

    def save_repeatedly() -> None:
        nonlocal saves
        while time.monotonic() < saving_until:
            saves += 1
            save(saves)

    writer = threading.Thread(target=save_repeatedly)
    writer.start()
    loads = 0
    try:
        while writer.is_alive():
            chapter = chapters.load(f"chapter-{run_id}", owner)
            assert chapter is not None
            texts = [token.text for paragraph in chapter.paragraphs for sentence in paragraph.sentences for token in sentence.tokens]
            assert len(texts) == paragraphs * 10
            assert len(set(texts)) == 1
            loads += 1
    finally:
        writer.join()
        document.state = DataState.DELETED
        uow = factory.get_unit_of_work()
        uow.register(document)
        uow.commit()
    assert loads > 5 and saves > 5
