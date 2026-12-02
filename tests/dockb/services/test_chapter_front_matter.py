"""Tests for writing a chapter file's derived mention markup."""

import subprocess

from dockb.infrastructure.document_store.store import DocumentStore
from dockb.infrastructure.markdown.writer import SpeakerMark
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import Token
from dockb.services.chapter_front_matter import write_mentions_markup

_OWNER = "acct-1"


def _chapter() -> Chapter:
    chapter = Chapter(id="c1", title="Intro", state=DataState.SYNC)
    paragraph = Paragraph(id="p1", state=DataState.SYNC)
    sentence = Sentence(id="s1", state=DataState.SYNC)
    sentence.tokens.append(Token(id="t1", text="Jael", trailing_ws=" ", state=DataState.SYNC))
    sentence.tokens.append(Token(id="t2", text="waited.", state=DataState.SYNC))
    paragraph.sentences.append(sentence)
    chapter.paragraphs.append(paragraph)
    return chapter


def _document() -> Document:
    return Document(id="d1", title="Faith", author="Paul", owner=_OWNER, state=DataState.SYNC)


def test_the_markup_is_written_into_the_chapter_file_and_committed(tmp_path, nlp) -> None:
    store = DocumentStore(base_dir=tmp_path, account_id=_OWNER)
    store.write_chapter("Faith", "", "Intro", "---\nid: c1\ntitle: Intro\n---\n", "Chapter")

    written = write_mentions_markup(store, _document(), _chapter(), nlp, mentions={"p1": "Jael"}, names={"t1": "Jael"})

    assert written is True
    content = store.read_chapter("Faith", "", "Intro")
    assert content is not None
    assert '<span data-par-id="p1" data-mentions="Jael">' in content
    assert '<span character="Jael">Jael</span> waited.' in content
    log = subprocess.run(["git", "log", "--format=%s"], cwd=str(store.account_dir()), capture_output=True, text=True, check=False)
    assert "mentions: chapter c1" in log.stdout


def test_the_speaker_spans_are_written_into_the_chapter_file(tmp_path, nlp) -> None:
    store = DocumentStore(base_dir=tmp_path, account_id=_OWNER)
    store.write_chapter("Faith", "", "Intro", "---\nid: c1\ntitle: Intro\n---\n", "Chapter")

    write_mentions_markup(
        store, _document(), _chapter(), nlp, mentions={}, names={}, speakers={"t1": SpeakerMark(title="Mary", utterance_id="u-1")}
    )

    content = store.read_chapter("Faith", "", "Intro")
    assert content is not None
    assert '<span speaker="Mary" utterance="u-1">Jael</span> waited.' in content


def test_a_chapter_without_a_file_is_not_written(tmp_path, nlp) -> None:
    store = DocumentStore(base_dir=tmp_path, account_id=_OWNER)

    written = write_mentions_markup(store, _document(), _chapter(), nlp, mentions={"p1": "Jael"}, names={})

    assert written is False
    assert store.read_chapter("Faith", "", "Intro") is None
