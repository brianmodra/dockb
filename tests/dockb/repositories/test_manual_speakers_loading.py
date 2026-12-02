"""Chapter and document loads read each paragraph's manual speaker corrections."""

from __future__ import annotations

from typing import Any

_TOKENLESS = {
    "sentence_id": None,
    "sentence_index": None,
    "token_id": None,
    "token_index": None,
    "token_text": None,
    "token_type": None,
    "token_trailing_ws": None,
    "token_pos": None,
    "token_lemma": None,
    "token_is_digit": None,
    "token_like_num": None,
    "token_is_alpha": None,
    "token_is_stop": None,
}


def _paragraph_record(**fields: Any) -> dict[str, Any]:
    return {
        "chapter_id": "ch-1",
        "chapter_index": 0,
        "chapter_title": "Intro",
        "chapter_act": "",
        "chapter_category": "Chapter",
        "paragraph_id": "p-1",
        "paragraph_index": 0,
        "paragraph_layout_kind": None,
        "paragraph_layout_variant": None,
        **_TOKENLESS,
        **fields,
    }


def test_a_chapter_load_reads_the_manual_speakers(chapter_repo, neo4j_session):
    neo4j_session.run.return_value = [_paragraph_record(paragraph_manual_speakers=["1:Mary@3fa2"])]

    chapter = chapter_repo.load("ch-1", "acct-1")

    assert chapter is not None and chapter.paragraphs[0].manual_speakers == ["1:Mary@3fa2"]
    assert "p.manual_speakers AS paragraph_manual_speakers" in neo4j_session.run.call_args.args[0]


def test_a_chapter_load_without_manual_speakers_reads_none(chapter_repo, neo4j_session):
    neo4j_session.run.return_value = [_paragraph_record()]

    chapter = chapter_repo.load("ch-1", "acct-1")

    assert chapter is not None and not chapter.paragraphs[0].manual_speakers


def test_a_document_load_reads_the_manual_speakers(document_repo, neo4j_session):
    neo4j_session.run.return_value = [
        _paragraph_record(document_id="d-1", document_title="Linchpin", document_author="Paul", paragraph_manual_speakers=["1:Mary@3fa2"])
    ]

    document = document_repo.load("d-1", "acct-1")

    assert document.chapters[0].paragraphs[0].manual_speakers == ["1:Mary@3fa2"]
    assert "p.manual_speakers AS paragraph_manual_speakers" in neo4j_session.run.call_args.args[0]
