"""Tier 1 of the mention pipeline: the deterministic name-set evaluation."""

from unittest.mock import MagicMock

from dockb.infrastructure.document_store.factory import DocumentStoreFactory
from dockb.infrastructure.document_store.store import DocumentStore
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import POS, Token
from dockb.services.crud_services import ChapterService
from dockb.services.mentions import evaluate_chapter_tier1, name_set

_OWNER = "acct-1"


def _paragraph(par_id: str, words_and_pos: list[tuple[str, POS]]) -> Paragraph:
    paragraph = Paragraph(id=par_id, state=DataState.SYNC)
    sentence = Sentence(state=DataState.SYNC)
    for text, pos in words_and_pos:
        sentence.tokens.append(Token(text=text, trailing_ws=" ", pos=pos, state=DataState.SYNC))
    paragraph.sentences.append(sentence)
    return paragraph


def _dep_paragraph(par_id: str, words_and_deps: list[tuple[str, POS, str]]) -> Paragraph:
    paragraph = Paragraph(id=par_id, state=DataState.SYNC)
    sentence = Sentence(state=DataState.SYNC)
    for text, pos, dep in words_and_deps:
        sentence.tokens.append(Token(text=text, trailing_ws=" ", pos=pos, dep=dep, state=DataState.SYNC))
    paragraph.sentences.append(sentence)
    return paragraph


def _character(chapter_id: str, title: str, **props) -> Chapter:
    character = Chapter(id=chapter_id, title=title, category="Character", state=DataState.SYNC)
    character.first_name = props.get("first_name", "")
    character.surname = props.get("surname", "")
    character.middle_names = list(props.get("middle_names", []))
    character.nicknames = list(props.get("nicknames", []))
    return character


def _stamps(repo) -> list[dict]:
    """The batched stamps the tier-1 pass wrote, in order (empty when it wrote none)."""
    call = repo.stamp_many.call_args
    return list(call.args[0]) if call is not None else []


def _document() -> Document:
    document = Document(id="d1", state=DataState.SYNC)
    chapter = Chapter(id="c1", title="Opening 1", state=DataState.SYNC)
    chapter.paragraphs.append(_paragraph("p1", [("The", POS.DET), ("murder", POS.NOUN), ("was", POS.AUX), ("discovered", POS.VERB)]))
    chapter.paragraphs.append(_paragraph("p2", [("Jeremiah", POS.PROPN), ("spoke", POS.VERB)]))
    chapter.paragraphs.append(_paragraph("p3", [("Adams", POS.PROPN), ("entered", POS.VERB)]))
    chapter.paragraphs.append(_paragraph("p4", [("Jer", POS.PROPN), ("-", POS.PUNCT), ("bear", POS.PROPN), ("smiled", POS.VERB)]))
    document.chapters.append(chapter)
    return document


def _fixture(chapter_states: list[dict]):
    chapter = _document().chapters[0]
    jeremiah = _character(
        "k1",
        "Jeremiah",
        first_name="Jeremiah",
        surname="Adams",
        middle_names=["Edgar"],
        nicknames=["Adams", "Jer", "Jer-bear"],
    )
    jael = _character("k2", "Jael", first_name="Jael", surname="Adams")
    characters = [jeremiah, jael]

    mentions_repo = MagicMock()
    mentions_repo.paragraph_states.return_value = chapter_states
    chapter_repo = MagicMock()
    chapter_repo.load.return_value = chapter
    chapter_repo.find_document_id.return_value = "d1"
    chapter_repo.list_characters.return_value = characters
    return mentions_repo, chapter_repo, characters, chapter


def test_a_first_name_match_becomes_a_name_verdict() -> None:
    mentions_repo, chapter_repo, _characters, _chapter = _fixture([{"id": "p2", "state": 1}])

    evaluate_chapter_tier1(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
    )

    stamped = mentions_repo.stamp_many.call_args
    assert stamped is not None
    stamps = stamped.args[0]
    assert stamps[0]["paragraph_id"] == "p2"
    assert stamps[0]["checked_at"]
    assert stamps[0]["verdicts"] == [{"character_id": "k1", "method": "name", "confidence": 1.0}]


def test_a_nickname_wins_over_a_surname_of_the_same_length() -> None:
    # "Adams" is Jeremiah's nickname and Jael's surname: nickname priority wins.
    mentions_repo, chapter_repo, _characters, _chapter = _fixture([{"id": "p3", "state": 1}])

    evaluate_chapter_tier1(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
    )

    stamped = mentions_repo.stamp_many.call_args
    assert stamped is not None
    stamps = stamped.args[0]
    assert stamps[0]["paragraph_id"] == "p3"
    assert [verdict["character_id"] for verdict in stamps[0]["verdicts"]] == ["k1"]


def test_a_hyphenated_nickname_matches_through_its_tokens() -> None:
    # spaCy stores "Jer-bear" as three tokens — Jer, -, bear — and the hyphen
    # (a PUNCT token) is skipped, so the name matches through its word tokens.
    mentions_repo, chapter_repo, _characters, _chapter = _fixture([{"id": "p4", "state": 1}])

    evaluate_chapter_tier1(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
    )

    stamped = mentions_repo.stamp_many.call_args
    assert stamped is not None
    stamps = stamped.args[0]
    assert stamps[0]["paragraph_id"] == "p4"
    assert [v["character_id"] for v in stamps[0]["verdicts"]] == ["k1"]


def test_a_hyphenated_name_with_dependency_tags_matches() -> None:
    mentions_repo, chapter_repo, _characters, chapter = _fixture([{"id": "p8", "state": 1}])
    chapter.paragraphs.append(
        _dep_paragraph(
            "p8",
            [
                ("Jer", POS.PROPN, "compound"),
                ("-", POS.PUNCT, "punct"),
                ("bear", POS.PROPN, "nsubj"),
                ("smiled", POS.VERB, "ROOT"),
            ],
        )
    )

    evaluate_chapter_tier1(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
    )

    stamps = _stamps(mentions_repo)
    assert [verdict["character_id"] for verdict in stamps[0]["verdicts"]] == ["k1"]


def test_a_hyphen_without_a_punct_dependency_does_not_join_a_name() -> None:
    mentions_repo, chapter_repo, _characters, chapter = _fixture([{"id": "p9", "state": 1}])
    chapter_repo.list_characters.return_value = [_character("k3", "Jabber", first_name="Jabber", nicknames=["Bear-hug"])]
    chapter.paragraphs.append(
        _dep_paragraph(
            "p9",
            [
                ("Bear", POS.PROPN, "compound"),
                ("-", POS.PUNCT, "root"),
                ("Hug", POS.PROPN, "nsubj"),
                ("smiled", POS.VERB, "ROOT"),
            ],
        )
    )

    evaluate_chapter_tier1(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
    )

    stamps = _stamps(mentions_repo)
    assert stamps[0]["verdicts"] == []


def test_a_pronoun_stamps_the_current_paragraph_from_an_earlier_paragraph() -> None:
    mentions_repo, chapter_repo, _characters, chapter = _fixture([{"id": "p11", "state": 1}])
    mary = _character("k4", "Mary", first_name="Mary")
    mary.gender = "female"
    chapter_repo.list_characters.return_value = [mary]
    chapter.paragraphs.append(_dep_paragraph("p10", [("Mary", POS.PROPN, "nsubj"), ("left", POS.VERB, "ROOT")]))
    chapter.paragraphs.append(_dep_paragraph("p11", [("she", POS.PRON, "nsubj"), ("returned", POS.VERB, "ROOT")]))

    evaluate_chapter_tier1(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
    )

    stamps = _stamps(mentions_repo)
    assert stamps[0]["paragraph_id"] == "p11"
    assert stamps[0]["verdicts"] == [{"character_id": "k4", "method": "pronoun", "confidence": 0.8}]


def test_name_set_uses_the_shared_nickname_first_order() -> None:
    character = _character(
        "k1",
        "Jeremiah",
        first_name="Jeremiah",
        surname="Adams",
        middle_names=["Edgar"],
        nicknames=["Bear", "Jer-bear"],
    )

    assert name_set(character) == ["Bear", "Jer-bear", "Jeremiah", "Adams", "Jeremiah Edgar Adams"]


def test_a_paragraph_with_no_name_tokens_becomes_state_2() -> None:
    mentions_repo, chapter_repo, _characters, _chapter = _fixture([{"id": "p1", "state": 1}])

    evaluate_chapter_tier1(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
    )

    stamped = mentions_repo.stamp_many.call_args
    assert stamped is not None
    stamps = stamped.args[0]
    assert stamps[0]["paragraph_id"] == "p1"
    assert stamps[0]["verdicts"] == []


def test_states_2_and_3_paragraphs_are_not_touched() -> None:
    mentions_repo, chapter_repo, _characters, _chapter = _fixture(
        [
            {"id": "p2", "state": 1, "mentions": []},
            {"id": "p3", "state": 2, "mentions": []},
            {"id": "p1", "state": 3, "mentions": []},
            {"id": "p4", "state": 4, "mentions": []},
        ]
    )

    evaluate_chapter_tier1(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
    )

    stamps = _stamps(mentions_repo)
    assert sorted(stamp["paragraph_id"] for stamp in stamps) == ["p2", "p4"]


def test_a_job_evaluates_its_scoped_chapter() -> None:
    from dockb.services import mentions as mentions_module

    chapter = _character("k1", "Jeremiah", first_name="Jeremiah")
    mentions_repo = MagicMock()
    mentions_repo.paragraph_states.return_value = []
    chapter_repo = MagicMock()
    chapter_repo.load.return_value = chapter
    chapter_repo.find_document_id.return_value = "d1"
    chapter_repo.list_characters.return_value = [chapter]

    job = mentions_module.MentionsJob(
        chapter_id="k1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        owner="acct-1",
    )
    job.run()

    assert mentions_repo.paragraph_states.call_count >= 1


def test_a_job_runs_the_dialogue_pass_with_the_sentence_repository(monkeypatch) -> None:
    from dockb.services import mentions as mentions_module

    seen: dict[str, object] = {}

    def record(chapter_id, **kwargs):
        seen["chapter_id"] = chapter_id
        seen.update(kwargs)

    monkeypatch.setattr(mentions_module, "evaluate_chapter_dialogue", record)
    mentions_repo = MagicMock()
    mentions_repo.paragraph_states.return_value = []
    chapter_repo = MagicMock()
    chapter_repo.find_document_id.return_value = None
    sentence_repo = object()

    job = mentions_module.MentionsJob(
        chapter_id="c1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        owner="acct-1",
    )
    job.run()

    assert seen["chapter_id"] == "c1"
    assert seen["sentence_repo"] is sentence_repo
    assert seen["owner"] == "acct-1"


def test_a_document_job_passes_the_sentence_repository_to_each_chapter(monkeypatch) -> None:
    from dockb.services import mentions as mentions_module

    seen: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(
        mentions_module,
        "_evaluate_chapter",
        lambda chapter_id, **kwargs: seen.append((chapter_id, kwargs)),
    )
    chapter_repo = MagicMock()
    chapter_repo.list_by_document.return_value = [
        {"id": "c1", "category": "Chapter"},
        {"id": "c2", "category": "Chapter"},
        {"id": "k1", "category": "Character"},
    ]
    sentence_repo = object()

    job = mentions_module.DocumentMentionsJob(
        document_id="d1",
        mentions_repo=MagicMock(),
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        owner="acct-1",
    )
    job.run()

    assert [chapter_id for chapter_id, _ in seen] == ["c1", "c2"]
    assert all(kwargs["sentence_repo"] is sentence_repo for _, kwargs in seen)


def test_a_job_refreshes_markup_when_finished(monkeypatch) -> None:
    from dockb.services import mentions as mentions_module

    evaluated: list[str] = []
    refreshed: list[str] = []
    monkeypatch.setattr(
        mentions_module,
        "_evaluate_chapter",
        lambda chapter_id, **_kwargs: evaluated.append(chapter_id),
    )
    job = mentions_module.MentionsJob(
        chapter_id="c1",
        mentions_repo=MagicMock(),
        chapter_repo=MagicMock(),
        owner="acct-1",
        refresh_markup=refreshed.append,
    )

    job.run()

    assert evaluated == ["c1"]
    assert refreshed == ["c1"]


def test_a_document_job_refreshes_markup_for_every_chapter(monkeypatch) -> None:
    from dockb.services import mentions as mentions_module

    refreshed: list[str] = []
    monkeypatch.setattr(
        mentions_module,
        "_evaluate_chapter",
        lambda chapter_id, **_kwargs: None,
    )
    chapter_repo = MagicMock()
    chapter_repo.list_by_document.return_value = [
        {"id": "c1", "category": "Chapter"},
        {"id": "k1", "category": "Character"},
        {"id": "c2", "category": "Chapter"},
    ]
    job = mentions_module.DocumentMentionsJob(
        document_id="d1",
        mentions_repo=MagicMock(),
        chapter_repo=chapter_repo,
        owner="acct-1",
        refresh_markup=refreshed.append,
    )

    job.run()

    assert refreshed == ["c1", "c2"]


def test_a_cancelled_chapter_does_not_refresh_markup() -> None:
    from dockb.services import mentions as mentions_module

    cancel = MagicMock()
    cancel.is_set.return_value = True
    refresh = MagicMock()
    job = mentions_module.MentionsJob(
        chapter_id="c1",
        mentions_repo=MagicMock(),
        chapter_repo=MagicMock(),
        owner="acct-1",
        cancel=cancel,
        refresh_markup=refresh,
    )

    job.run()

    refresh.assert_not_called()


def test_the_job_logs_the_mentions_found_for_the_finished_chapter(caplog) -> None:
    from dockb.services import mentions as mentions_module

    mentions_repo = MagicMock()
    mentions_repo.paragraph_states.return_value = [
        {"id": "p1", "state": 3, "index": 0, "mentions": ["k1", "k2"]},
        {"id": "p2", "state": 2, "index": 1, "mentions": []},
    ]
    chapter_repo = MagicMock()
    chapter_repo.load.return_value = Chapter(id="c1", title="Opening 1", state=DataState.SYNC)
    chapter_repo.find_document_id.return_value = "d1"
    chapter_repo.list_characters.return_value = [_character("k1", "Karakas"), _character("k2", "Jael")]

    job = mentions_module.MentionsJob(
        chapter_id="c1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        owner="acct-1",
    )
    with caplog.at_level("INFO", logger="dockb.services.mentions"):
        job.run()

    assert any("Mentions for chapter 'Opening 1': 2" in record.message for record in caplog.records)


def _save_service(tmp_path, chapter, mentions_repo, nlp, scheduler=None):
    chapter_repo = MagicMock()
    chapter_repo.load.return_value = chapter
    chapter_repo.find_document_id.return_value = "d1"
    doc_repo = MagicMock()
    document = Document(id="d1", title="T", author="A", owner="acct-1", state=DataState.SYNC)
    document.chapters.append(chapter)
    doc_repo.load.return_value = document
    doc_repo.load_shell.return_value = document
    store = DocumentStore(base_dir=tmp_path, account_id="acct-1")
    store.write_chapter("T", chapter.act, chapter.title, chapter.get_text() or "body")
    store.git_commit("T", "materialize: doc")
    service = ChapterService(
        uow_factory=MagicMock(),
        chapter_repo=chapter_repo,
        document_repo=doc_repo,
        document_store_factory=DocumentStoreFactory(base_dir=tmp_path),
        nlp=nlp,
        mentions_repo=mentions_repo,
        mentions_scheduler=scheduler,
    )
    return service, chapter_repo, doc_repo, store


def test_a_manuscript_save_schedules_its_own_chapter(tmp_path, nlp) -> None:
    chapter = _text_chapter("c1", "Opening 1", act="Act I")
    scheduler = _RecordingScheduler()
    service, _chapter_repo, _doc_repo, _store = _save_service(tmp_path, chapter, MagicMock(), nlp, scheduler)

    service.save_document("c1", '---\nid: c1\n---\n\n<span data-par-id="p1">\nBody.\n</span>', owner="acct-1")

    assert [chapter_id for chapter_id, _make in scheduler.scheduled] == ["c1"]
    job = scheduler.scheduled[0][1]()  # the factory builds the job the run evaluates
    assert job.chapter_id == "c1"


def test_a_character_identity_change_schedules_a_document_wide_job(tmp_path, nlp) -> None:
    """The ambiguity set is document-wide, so every chapter's verdicts are re-judged."""
    ker = _text_chapter("k1", "Jeremiah", category="Character")
    scheduler = _RecordingScheduler()
    service, _chapter_repo, _doc_repo, _store = _save_service(tmp_path, ker, MagicMock(), nlp, scheduler)

    content = (
        "---\nid: k1\ntitle: Jeremiah\ncategory: Character\n"
        "first_name: Jeremiah\nsurname: Adams\n---\n\n"
        '<span data-par-id="p-k1">\nBody.\n</span>'
    )
    service.save_document("k1", content, owner="acct-1")

    assert [chapter_id for chapter_id, _make in scheduler.scheduled] == ["k1"]
    job = scheduler.scheduled[0][1]()  # the factory builds the job the run evaluates
    assert job.document_id == "d1"


def test_an_identity_change_still_schedules_when_the_repository_loads_fresh_models(tmp_path, nlp) -> None:
    """A real repository builds a new model per load; the save still sees the change.

    The identity verdict must not depend on both loads handing back the same
    object — the save's own chapter model is the one the file's front matter is
    applied to."""
    ker = _text_chapter("k1", "Jeremiah", category="Character")
    scheduler = _RecordingScheduler()
    service, chapter_repo, _doc_repo, _store = _save_service(tmp_path, ker, MagicMock(), nlp, scheduler)
    chapter_repo.load.side_effect = lambda model_id, owner="acct-1": ker.model_copy(deep=True)

    content = (
        "---\nid: k1\ntitle: Jeremiah\ncategory: Character\n"
        "first_name: Jeremiah\nsurname: Adams\n---\n\n"
        '<span data-par-id="p-k1">\nBody.\n</span>'
    )
    service.save_document("k1", content, owner="acct-1")

    assert [chapter_id for chapter_id, _make in scheduler.scheduled] == ["k1"]


def test_a_document_job_evaluates_every_manuscript_chapter(monkeypatch) -> None:
    from dockb.services import mentions as mentions_module

    mentions_repo = MagicMock()
    chapter_repo = MagicMock()
    chapter_repo.list_by_document.return_value = [
        {"id": "c1", "title": "Opening 1", "act": "Act I", "category": "Chapter", "index": 0},
        {"id": "k1", "title": "Jeremiah", "act": "", "category": "Character", "index": 1},
        {"id": "c2", "title": "Opening 2", "act": "Act I", "category": "Chapter", "index": 2},
    ]
    evaluated: list[str] = []
    monkeypatch.setattr(mentions_module, "_evaluate_chapter", lambda chapter_id, **_kwargs: evaluated.append(chapter_id))

    mentions_module._evaluate_document("d1", owner="acct-1", mentions_repo=mentions_repo, chapter_repo=chapter_repo)

    assert evaluated == ["c1", "c2"]  # manuscript chapters only, in order


def test_a_document_job_stops_when_cancelled(monkeypatch) -> None:
    import threading

    from dockb.services import mentions as mentions_module

    mentions_repo = MagicMock()
    chapter_repo = MagicMock()
    chapter_repo.list_by_document.return_value = [
        {"id": "c1", "title": "Opening 1", "act": "Act I", "category": "Chapter", "index": 0},
        {"id": "c2", "title": "Opening 2", "act": "Act I", "category": "Chapter", "index": 1},
    ]
    cancel = threading.Event()
    evaluated: list[str] = []

    def record_then_cancel(chapter_id, **_kwargs):
        evaluated.append(chapter_id)
        cancel.set()

    monkeypatch.setattr(mentions_module, "_evaluate_chapter", record_then_cancel)

    mentions_module._evaluate_document("d1", owner="acct-1", mentions_repo=mentions_repo, chapter_repo=chapter_repo, cancel=cancel)

    assert evaluated == ["c1"]  # the successor run evaluates the rest


def test_a_character_save_without_identity_change_triggers_nothing(tmp_path, nlp) -> None:
    chapter = Chapter(id="k1", title="Jeremiah", category="Character", state=DataState.SYNC)
    chapter.first_name = "Jeremiah"
    paragraph = Paragraph(id="p1", state=DataState.SYNC)
    sentence = Sentence(state=DataState.SYNC)
    sentence.tokens.append(Token(text="Body.", trailing_ws=" ", state=DataState.SYNC))
    paragraph.sentences.append(sentence)
    chapter.paragraphs.append(paragraph)
    scheduler = _RecordingScheduler()
    service, _chapter_repo, _doc_repo, _store = _save_service(tmp_path, chapter, MagicMock(), nlp, scheduler)

    content = (
        "---\nid: k1\ntitle: Jeremiah\ncategory: Character\n"
        'first_name: Jeremiah\n---\n\n<span data-par-id="p1">\nBody text changed.\n</span>'
    )
    service.save_document("k1", content, owner="acct-1")

    assert not scheduler.scheduled


def test_a_longer_adjacent_run_beats_the_defeated_shorter_match() -> None:
    # "Jael Adams": the two-token run is Jael's name; the nickname "Adams"
    # (Jeremiah's) is defeated — no verdict for Jeremiah, one for Jael.
    mentions_repo, chapter_repo, _characters, chapter = _fixture([{"id": "p5", "state": 1}])
    chapter.paragraphs.append(_paragraph("p5", [("Jael", POS.PROPN), ("Adams", POS.PROPN), ("waited", POS.VERB)]))

    evaluate_chapter_tier1("c1", owner=_OWNER, mentions_repo=mentions_repo, chapter_repo=chapter_repo)

    stamped = mentions_repo.stamp_many.call_args
    assert stamped is not None
    stamps = stamped.args[0]
    assert stamps[0]["paragraph_id"] == "p5"
    assert [v["character_id"] for v in stamps[0]["verdicts"]] == ["k2"]


def test_the_full_name_run_beats_both_the_first_name_and_the_nickname() -> None:
    mentions_repo, chapter_repo, _characters, chapter = _fixture([{"id": "p6", "state": 1}])
    chapter.paragraphs.append(
        _paragraph(
            "p6",
            [("Jeremiah", POS.PROPN), ("Edgar", POS.PROPN), ("Adams", POS.PROPN), ("spoke", POS.VERB)],
        )
    )

    evaluate_chapter_tier1("c1", owner=_OWNER, mentions_repo=mentions_repo, chapter_repo=chapter_repo)

    stamped = mentions_repo.stamp_many.call_args
    assert stamped is not None
    stamps = stamped.args[0]
    assert stamps[0]["paragraph_id"] == "p6"
    assert [v["character_id"] for v in stamps[0]["verdicts"]] == ["k1"]
    assert stamps[0]["checked_at"]


def test_a_possessive_clitic_does_not_block_the_name_match() -> None:
    mentions_repo, chapter_repo, _characters, chapter = _fixture([{"id": "p7", "state": 1}])
    # "Jael's" tokenizes as Jael + 's
    paragraph = Paragraph(id="p7", state=DataState.SYNC)
    sentence = Sentence(state=DataState.SYNC)
    sentence.tokens.append(Token(text="Jael", trailing_ws="", pos=POS.PROPN, state=DataState.SYNC))
    sentence.tokens.append(Token(text="'s", trailing_ws=" ", pos=POS.PART, state=DataState.SYNC))
    sentence.tokens.append(Token(text="brother", trailing_ws=" ", pos=POS.NOUN, state=DataState.SYNC))
    paragraph.sentences.append(sentence)
    chapter.paragraphs.append(paragraph)

    evaluate_chapter_tier1("c1", owner=_OWNER, mentions_repo=mentions_repo, chapter_repo=chapter_repo)

    stamped = mentions_repo.stamp_many.call_args
    assert stamped is not None
    stamps = stamped.args[0]
    assert stamps[0]["paragraph_id"] == "p7"
    assert [v["character_id"] for v in stamps[0]["verdicts"]] == ["k2"]


def test_the_evaluation_refreshes_the_chapters_mention_rollup() -> None:
    mentions_repo, chapter_repo, _characters, _chapter = _fixture([{"id": "p2", "state": 1}])

    def states_evolve(*_args, **_kwargs):
        # the graph's view: pending until tier 1 stamps it, then a valid verdict
        if mentions_repo.stamp_many.call_args_list:
            return [{"id": "p2", "state": 3, "index": 0, "mentions": ["k1"]}]
        return [{"id": "p2", "state": 1, "index": 0, "mentions": []}]

    mentions_repo.paragraph_states.side_effect = states_evolve

    evaluate_chapter_tier1("c1", owner=_OWNER, mentions_repo=mentions_repo, chapter_repo=chapter_repo)

    mentions_repo.stamp_chapter.assert_called_once_with("c1", ["k1"], owner=_OWNER)


def test_a_cancelled_job_evaluates_nothing() -> None:
    import threading

    from dockb.services import mentions as mentions_module

    mentions_repo, chapter_repo, _characters, _chapter = _fixture([{"id": "p2", "state": 1}])

    job = mentions_module.MentionsJob(
        chapter_id="c1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        owner=_OWNER,
    )
    job.cancel = threading.Event()
    job.cancel.set()
    job.run()

    mentions_repo.paragraph_states.assert_not_called()  # cancelled before it read anything


def test_a_job_cancelled_between_paragraphs_stamps_nothing_more(monkeypatch) -> None:
    import threading

    from dockb.services import mentions as mentions_module

    mentions_repo, chapter_repo, _characters, _chapter = _fixture([{"id": "p2", "state": 1}, {"id": "p4", "state": 1}])
    job = mentions_module.MentionsJob(
        chapter_id="c1",
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        owner=_OWNER,
    )
    job.cancel = threading.Event()

    real_judge = mentions_module._judge_paragraph

    def judge_then_cancel(paragraph, characters, ambiguity):
        job.cancel.set()
        return real_judge(paragraph, characters, ambiguity)

    monkeypatch.setattr(mentions_module, "_judge_paragraph", judge_then_cancel)
    job.run()

    mentions_repo.stamp_many.assert_not_called()  # the cancelled pass wrote nothing
    mentions_repo.stamp_chapter.assert_not_called()  # a cancelled run refreshes no rollup


class _RecordingScheduler:  # pylint: disable=too-few-public-methods
    """A scheduler stand-in that records what the save triggers scheduled."""

    def __init__(self) -> None:
        self.scheduled: list[tuple[str, object]] = []  # (chapter_id, make_job)

    def schedule(self, chapter_id: str, make_job) -> None:
        self.scheduled.append((chapter_id, make_job))


def _text_chapter(chapter_id: str, title: str, act: str = "", category: str = "Chapter") -> Chapter:
    """A chapter whose one paragraph carries the default body text."""
    chapter = Chapter(id=chapter_id, title=title, act=act, category=category, state=DataState.SYNC)
    paragraph = Paragraph(id=f"p-{chapter_id}", state=DataState.SYNC)
    sentence = Sentence(state=DataState.SYNC)
    sentence.tokens.append(Token(text="Body.", trailing_ws=" ", state=DataState.SYNC))
    paragraph.sentences.append(sentence)
    chapter.paragraphs.append(paragraph)
    return chapter


def test_a_job_gives_tier2_the_spacy_model_for_its_ner_pass(monkeypatch) -> None:
    from dockb.services import mentions as mentions_module

    tier2 = MagicMock()
    monkeypatch.setattr(mentions_module, "evaluate_chapter_dialogue", MagicMock())
    monkeypatch.setattr(mentions_module, "evaluate_chapter_tier1", MagicMock())
    monkeypatch.setattr(mentions_module, "evaluate_chapter_tier2", tier2)
    monkeypatch.setattr(mentions_module, "_refresh_rollup", MagicMock())
    nlp = object()

    job = mentions_module.MentionsJob(
        chapter_id="c1",
        mentions_repo=MagicMock(),
        chapter_repo=MagicMock(),
        sentence_repo=object(),
        owner="acct-1",
        nlp=nlp,
    )
    job.run()

    assert tier2.call_args.args == ("c1",)
    assert tier2.call_args.kwargs["nlp"] is nlp


def test_a_document_job_passes_the_spacy_model_to_each_chapter(monkeypatch) -> None:
    from dockb.services import mentions as mentions_module

    seen: list[dict[str, object]] = []
    monkeypatch.setattr(mentions_module, "_evaluate_chapter", lambda _chapter_id, **kwargs: seen.append(kwargs))
    chapter_repo = MagicMock()
    chapter_repo.list_by_document.return_value = [{"id": "c1", "category": "Chapter"}, {"id": "c2", "category": "Chapter"}]
    nlp = object()

    job = mentions_module.DocumentMentionsJob(
        document_id="d1",
        mentions_repo=MagicMock(),
        chapter_repo=chapter_repo,
        owner="acct-1",
        nlp=nlp,
    )
    job.run()

    assert len(seen) == 2
    assert all(kwargs["nlp"] is nlp for kwargs in seen)
