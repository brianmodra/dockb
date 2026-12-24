"""The mentions sweep CLI: backfill a document's paragraphs, states 1 and 4 (or all)."""

import logging
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock, call

import pytest

from dockb.cli import mentions as cli
from dockb.cli import startup
from dockb.cli.startup import UnknownUserError
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.document import Document
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import POS, Token


def test_build_leaves_the_repositories_live(monkeypatch):
    """The repos outlive _build's return; a query after it must not hit a closed session."""
    events: list[str] = []

    class FakeSession:
        def __enter__(self):
            events.append("session-open")
            return self

        def __exit__(self, *exc):
            events.append("session-closed")

    class FakeFactory:
        def __init__(self, **_kwargs):
            events.append("factory")

        def session(self):
            return FakeSession()

        def close(self):
            events.append("factory-closed")

    monkeypatch.setattr(cli, "SessionFactory", FakeFactory)
    settings = {name: "unused" for name in ("NEO4J_URL", "NEO4J_USER", "NEO4J_PASSWORD")}

    stack = ExitStack()
    try:
        cli._build(stack, settings)
        assert "session-closed" not in events
    finally:
        stack.close()
    assert "session-closed" in events
    assert "factory-closed" in events


@pytest.fixture()
def document():
    document = Document(id="d-uuid-1", title="Linchpin", owner="acct-1", state=DataState.SYNC)
    character = Chapter(id="k1", title="Karakas", category="Character", state=DataState.SYNC)
    character.first_name = "Jeremiah"
    character.surname = "Adams"
    character.nicknames = ["Adams"]
    document.chapters.append(character)
    jael = Chapter(id="k2", title="Jael", category="Character", state=DataState.SYNC)
    jael.first_name = "Jael"
    jael.surname = "Adams"
    document.chapters.append(jael)
    chapter = Chapter(id="c1", title="Opening 1", act="Act I", state=DataState.SYNC)
    paragraph = Paragraph(id="p1", state=DataState.SYNC)
    sentence = Sentence(state=DataState.SYNC)
    sentence.tokens.append(Token(text="Jeremiah", trailing_ws=" ", pos=POS.PROPN, state=DataState.SYNC))
    sentence.tokens.append(Token(text="waited.", trailing_ws="", pos=POS.VERB, state=DataState.SYNC))
    paragraph.sentences.append(sentence)
    chapter.paragraphs.append(paragraph)
    ambiguous = Paragraph(id="p2", state=DataState.SYNC)
    ambiguous_sentence = Sentence(state=DataState.SYNC)
    ambiguous_sentence.tokens.append(Token(text="Adams", trailing_ws=" ", pos=POS.PROPN, state=DataState.SYNC))
    ambiguous_sentence.tokens.append(Token(text="waited.", trailing_ws="", pos=POS.VERB, state=DataState.SYNC))
    ambiguous.sentences.append(ambiguous_sentence)
    chapter.paragraphs.append(ambiguous)
    document.chapters.append(chapter)
    return document


@pytest.fixture()
def hooks(monkeypatch):
    """The sweep's model call and file write-back, replaced so no test reaches either."""
    replaced = SimpleNamespace(
        attribute=MagicMock(),
        dialogue=MagicMock(),
        nlp=MagicMock(),
        markup_store=MagicMock(),
        write_markup=MagicMock(),
    )
    monkeypatch.setattr(cli, "evaluate_chapter_structured_attribution", replaced.attribute)
    monkeypatch.setattr(cli, "evaluate_chapter_dialogue", replaced.dialogue)
    monkeypatch.setattr(cli, "load_spacy_model", lambda: replaced.nlp)
    monkeypatch.setattr(cli, "_markup_store", replaced.markup_store)
    monkeypatch.setattr(cli, "write_mentions_markup", replaced.write_markup)
    return replaced


@pytest.fixture()
def wired(document, monkeypatch, hooks):  # pylint: disable=unused-argument
    """The CLI's world: repos over the fixture document, no database touched."""
    chapter_repo = MagicMock()
    chapter_repo.find_document_id.return_value = document.id
    document_repo = MagicMock()
    document_repo.load.return_value = document
    document_repo.list_all.return_value = [{"id": document.id, "title": "Linchpin", "author": "A"}]
    mentions_repo = MagicMock()

    def load_chapter(chapter_id, _owner="acct-1"):
        return next((c for c in document_repo.load.return_value.chapters if c.id == chapter_id), None)

    def list_characters(_document_id, _owner="acct-1"):
        return [c for c in document_repo.load.return_value.chapters if c.category == "Character"]

    chapter_repo.load.side_effect = load_chapter
    chapter_repo.list_characters.side_effect = list_characters

    def states(_owner, chapter_id=None, document_id=None):  # pylint: disable=unused-argument
        # the graph's view: p1 settles when tier 1 stamps it; p2's "Adams" is
        # ambiguous and only the model can rule on it
        if chapter_id == "c1" and mentions_repo.stamp_many.call_args_list:
            return [
                {"id": "p1", "state": 3, "index": 0, "mentions": ["k1"]},
                {"id": "p2", "state": 1, "index": 1, "mentions": []},
            ]
        if chapter_id == "c1":
            return [
                {"id": "p1", "state": 1, "index": 0, "mentions": []},
                {"id": "p2", "state": 1, "index": 1, "mentions": []},
            ]
        return [{"id": "kp1", "state": 2, "index": 0, "mentions": []}]

    mentions_repo.paragraph_states.side_effect = states

    sentence_repo = MagicMock()
    monkeypatch.setattr(cli, "_build", lambda _stack, _settings: (chapter_repo, document_repo, mentions_repo, sentence_repo))
    monkeypatch.setattr(cli, "account_id_for", lambda _username: "acct-1")
    monkeypatch.setattr(cli, "neo4j_settings", lambda: {})
    monkeypatch.setattr(cli, "account_store", MagicMock())
    monkeypatch.setattr(cli, "set_usage_store", MagicMock())
    return chapter_repo, document_repo, mentions_repo


def test_the_sweep_runs_attribution_on_each_manuscript_chapter_only(wired, hooks):
    chapter_repo, _, mentions_repo = wired

    cli.main(["sweep", "Linchpin", "--owner", "abby"])

    attribute = hooks.attribute
    assert [call.args for call in attribute.call_args_list] == [("c1",)]
    kwargs = attribute.call_args.kwargs
    assert kwargs["owner"] == "acct-1"
    assert kwargs["mentions_repo"] is mentions_repo
    assert kwargs["chapter_repo"] is chapter_repo
    assert kwargs["sentence_repo"] is not None


def test_no_ai_skips_attribution_and_says_so(wired, hooks, caplog):  # pylint: disable=unused-argument
    with caplog.at_level(logging.INFO, logger="dockb.cli.mentions"):
        cli.main(["sweep", "Linchpin", "--owner", "abby", "--no-ai"])

    hooks.attribute.assert_not_called()
    assert "Structured attribution skipped for chapter 'Opening 1' (--no-ai)" in caplog.text


@pytest.mark.parametrize("flags", [[], ["--no-ai"]])
def test_the_sweep_refreshes_each_manuscript_chapters_markup_after_attribution(
    wired, hooks, document, flags
):  # pylint: disable=unused-argument
    events: list[str] = []
    hooks.attribute.side_effect = lambda *_a, **_k: events.append("attribution")
    store, nlp = hooks.markup_store.return_value, hooks.nlp
    titles = MagicMock(return_value={"p1": "Karakas"})

    def write(*args, **kwargs):
        events.append("markup")
        assert args[0] is store and args[3] is nlp
        assert args[1] is document and args[2].id == "c1"
        assert kwargs["mentions"] == {"p1": "Karakas"}
        assert kwargs["names"] == {"t1": "Karakas"}
        assert kwargs["speakers"] == {}

    hooks.write_markup.side_effect = write
    wired[2].token_names.return_value = {"t1": "Karakas"}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cli, "mentions_titles_by_paragraph", titles)
        cli.main(["sweep", "Linchpin", "--owner", "abby", *flags])

    hooks.markup_store.assert_called_once_with("acct-1")
    assert events == (["markup"] if flags else ["attribution", "markup"])


@pytest.mark.parametrize("flags", [[], ["--no-ai"]])
def test_the_sweep_runs_the_dialogue_pass_on_each_manuscript_chapter_before_tier1(wired, hooks, monkeypatch, flags):
    chapter_repo, _document_repo, _mentions_repo = wired
    events: list[str] = []
    hooks.dialogue.side_effect = lambda *_a, **_k: events.append("dialogue")
    monkeypatch.setattr(cli, "evaluate_chapter_tier1", lambda *_a, **_k: events.append("tier1"))
    monkeypatch.setattr(cli, "evaluate_chapter_tier2", MagicMock())

    cli.main(["sweep", "Linchpin", "--owner", "abby", *flags])

    assert [call.args for call in hooks.dialogue.call_args_list] == [("c1",)]
    kwargs = hooks.dialogue.call_args.kwargs
    assert kwargs["owner"] == "acct-1"
    assert kwargs["chapter_repo"] is chapter_repo
    assert kwargs["sentence_repo"] is not None
    # The document holds two character chapters, then manuscript chapter c1.
    assert events == ["tier1", "tier1", "dialogue", "tier1"]


def test_the_sweep_tags_each_manuscript_chapters_names_before_its_dialogue_pass(
    wired, hooks, monkeypatch
):  # pylint: disable=unused-argument
    events = []
    monkeypatch.setattr(cli, "tag_character_names", lambda chapter_id, **_kwargs: events.append(f"tags {chapter_id}"))
    hooks.dialogue.side_effect = lambda *_a, **_k: events.append("dialogue")

    cli.main(["sweep", "d1", "--owner", "acct-1", "--no-ai"])

    assert events == ["tags c1", "dialogue"]


def test_full_clears_each_manuscript_chapters_dialogue_stamps_before_its_dialogue_pass(wired, hooks):  # pylint: disable=unused-argument
    def dialogue(chapter_id, **kwargs):
        kwargs["sentence_repo"].reset_dialogue.assert_called_once_with(chapter_id, owner="acct-1")

    hooks.dialogue.side_effect = dialogue

    cli.main(["sweep", "Linchpin", "--owner", "abby", "--full"])

    sentence_repo = hooks.dialogue.call_args.kwargs["sentence_repo"]
    assert [call.args for call in sentence_repo.reset_dialogue.call_args_list] == [("c1",)]


def test_without_full_the_dialogue_stamps_are_kept(wired, hooks):  # pylint: disable=unused-argument
    cli.main(["sweep", "Linchpin", "--owner", "abby"])

    hooks.dialogue.call_args.kwargs["sentence_repo"].reset_dialogue.assert_not_called()


def test_tier2_is_given_the_spacy_model_for_its_ner_pass(wired, hooks, monkeypatch):  # pylint: disable=unused-argument
    tier2 = MagicMock()
    monkeypatch.setattr(cli, "evaluate_chapter_tier2", tier2)

    cli.main(["sweep", "Linchpin", "--owner", "abby"])

    assert tier2.call_args_list
    assert all(call.kwargs["nlp"] is hooks.nlp for call in tier2.call_args_list)


def test_the_sweep_evaluates_the_documents_pending_chapters(wired, capsys):
    _, _, mentions_repo = wired

    code = cli.main(["sweep", "Linchpin", "--owner", "abby"])

    assert code == 0
    mentions_repo.mark_stale.assert_not_called()
    assert mentions_repo.stamp_many.called
    assert "Opening 1" in capsys.readouterr().out


def test_full_resets_the_verdicts_first(wired):
    _, _, mentions_repo = wired

    code = cli.main(["sweep", "Linchpin", "--owner", "abby", "--full"])

    assert code == 0
    # every chapter is reset: both character chapters and the manuscript chapter
    assert mentions_repo.reset.call_count == 3


def test_the_document_may_be_named_by_its_id(wired):
    _chapter_repo, document_repo, _mentions = wired

    code = cli.main(["sweep", "d-uuid-1", "--owner", "abby"])

    assert code == 0
    document_repo.load.assert_any_call("d-uuid-1", "acct-1")


def test_the_document_may_be_named_by_an_inexactly_cased_title(wired, document, capsys):
    _chapter_repo, document_repo, _mentions = wired
    # the id lookup misses for the raw title; the resolved id loads afterwards
    document_repo.load.side_effect = lambda ref, owner: None if str(ref).lower() == "linchpin" else document

    code = cli.main(["sweep", "LINCHPIN", "--owner", "abby"])

    assert code == 0
    assert "Opening 1" in capsys.readouterr().out


def test_an_unknown_document_fails_with_a_message(wired, capsys):
    _, document_repo, _mentions = wired
    document_repo.load.return_value = None  # the id lookup misses
    document_repo.list_all.return_value = []  # and no title matches

    code = cli.main(["sweep", "Nope", "--owner", "abby"])

    assert code == 1
    assert "Nope" in capsys.readouterr().err


def test_no_ai_is_passed_down_and_a_warning_is_logged(wired, monkeypatch, caplog):  # pylint: disable=too-many-locals
    _, document_repo, mentions_repo = wired
    monkeypatch.setenv("OPENAI_API_KEY", "key-test")
    tier2_kwargs = {}
    real_tier2 = cli.evaluate_chapter_tier2

    # a paragraph whose only evidence is a nickname shared at the same precedence: a tier-3 candidate

    ambiguous_document = Document(id="d-uuid-1", title="Linchpin", owner="acct-1", state=DataState.SYNC)
    ambiguous_chapter = Chapter(id="c1", title="Opening 1", act="Act I", state=DataState.SYNC)
    ambiguous_paragraph = Paragraph(id="p1", state=DataState.SYNC)
    ambiguous_sentence = Sentence(state=DataState.SYNC)
    ambiguous_sentence.tokens.append(Token(text="Adams", trailing_ws=" ", pos=POS.PROPN, state=DataState.SYNC))
    ambiguous_sentence.tokens.append(Token(text="waited.", trailing_ws="", pos=POS.VERB, state=DataState.SYNC))
    ambiguous_paragraph.sentences.append(ambiguous_sentence)
    ambiguous_chapter.paragraphs.append(ambiguous_paragraph)
    jeremiah = Chapter(id="k1", title="Karakas", category="Character", state=DataState.SYNC)
    jeremiah.first_name = "Jeremiah"
    jeremiah.surname = "Adams"
    jeremiah.nicknames = ["Adams"]
    jael = Chapter(id="k2", title="Jael", category="Character", state=DataState.SYNC)
    jael.first_name = "Jael"
    jael.surname = "Adams"
    jael.nicknames = ["Adams"]
    for node in (ambiguous_chapter, jeremiah, jael):
        ambiguous_document.chapters.append(node)
    document_repo.load.return_value = ambiguous_document

    def spy(chapter_id, **kwargs):
        tier2_kwargs.update(kwargs)
        return real_tier2(chapter_id, **kwargs)

    monkeypatch.setattr(cli, "evaluate_chapter_tier2", spy)
    mentions_repo.paragraph_states.side_effect = None
    mentions_repo.paragraph_states.return_value = [{"id": "p1", "state": 1, "index": 0, "mentions": []}]

    with caplog.at_level("WARNING"):
        code = cli.main(["sweep", "Linchpin", "--owner", "abby", "--no-ai"])

    assert code == 0
    assert tier2_kwargs.get("no_ai") is True
    assert any("prevented" in record.message for record in caplog.records)


def test_the_sweep_logs_each_mention_and_a_chapter_summary(wired, caplog):
    _chapter_repo, _document_repo, _mentions_repo = wired

    with caplog.at_level("INFO"):
        code = cli.main(["sweep", "Linchpin", "--owner", "abby"])

    assert code == 0
    messages = [record.message for record in caplog.records]
    assert any("Karakas" in m and "Opening 1" in m and "paragraph 0" in m for m in messages)
    assert any("summary" in m.lower() and "Karakas" in m and "Opening 1" in m for m in messages)


def test_help_is_a_command_that_prints_the_command_and_its_arguments(capsys):
    code = cli.main(["help"])

    out = capsys.readouterr().out
    assert code == 0
    assert "evaluate the document's pending mention verdicts" in out
    assert "--owner" in out
    assert "--full" in out
    assert "--no-ai" in out


def test_an_unknown_command_explains_what_the_choices_do(capsys):
    code = cli.main(["hlep"])

    err = capsys.readouterr().err
    assert code == 2
    assert "hlep" in err
    assert "sweep" in err
    assert "evaluate the document's pending mention verdicts" in err
    assert "--owner" in err


def test_the_sweep_help_describes_its_flags_and_the_states(capsys):
    code = cli.main(["sweep", "--help"])

    out = capsys.readouterr().out
    assert code == 0
    assert "re-evaluate every paragraph" in out
    assert "leave those candidates un-evaluated" in out
    assert "state" in out
    assert "stale" in out


@pytest.fixture()
def unbuilt(monkeypatch):
    """A sweep whose .env is not read and whose session must never be opened."""
    monkeypatch.setattr(cli, "load_dotenv", MagicMock())
    build = MagicMock()
    monkeypatch.setattr(cli, "_build", build)
    monkeypatch.setattr(cli, "account_id_for", lambda _username: "acct-1")
    for name in ("NEO4J_URL", "NEO4J_USER", "NEO4J_PASSWORD"):
        monkeypatch.setenv(name, "set")
    return build


@pytest.mark.parametrize("value", [None, ""])
def test_a_missing_neo4j_setting_is_one_error_line_before_any_session(unbuilt, monkeypatch, capsys, value):
    if value is None:
        monkeypatch.delenv("NEO4J_URL")
    else:
        monkeypatch.setenv("NEO4J_URL", value)

    code = cli.main(["sweep", "Linchpin", "--owner", "abby"])

    assert code == 1
    error = capsys.readouterr().err
    assert error.startswith("error: ")
    assert "NEO4J_URL" in error
    assert error.count("\n") == 1, "the explanation must be a single line, not a traceback"
    unbuilt.assert_not_called()


def test_an_unknown_owner_is_one_error_line_before_any_session(unbuilt, monkeypatch, capsys):
    def unknown(_username):
        raise UnknownUserError("no account names the username or id 'ghost'")

    monkeypatch.setattr(cli, "account_id_for", unknown)

    code = cli.main(["sweep", "Linchpin", "--owner", "ghost"])

    assert code == 1
    error = capsys.readouterr().err
    assert error == "error: no account names the username or id 'ghost'\n"
    unbuilt.assert_not_called()


def test_a_missing_secret_key_is_one_error_line_before_any_session(unbuilt, monkeypatch, capsys):
    monkeypatch.setattr(cli, "account_id_for", startup.account_id_for)
    monkeypatch.setattr(startup, "load_dotenv", MagicMock())
    monkeypatch.delenv("DOCKB_SECRET_KEY", raising=False)

    code = cli.main(["sweep", "Linchpin", "--owner", "abby"])

    assert code == 1
    error = capsys.readouterr().err
    assert error.startswith("error: ")
    assert "DOCKB_SECRET_KEY" in error
    unbuilt.assert_not_called()


def test_a_missing_spacy_model_is_one_error_line_before_any_session(unbuilt, monkeypatch, capsys):
    def missing():
        raise startup.MissingConfigurationError("the spaCy model 'en_core_web_sm' is not installed")

    monkeypatch.setattr(cli, "load_spacy_model", missing)

    code = cli.main(["sweep", "Linchpin", "--owner", "abby"])

    assert code == 1
    assert capsys.readouterr().err == "error: the spaCy model 'en_core_web_sm' is not installed\n"
    unbuilt.assert_not_called()


def test_full_runs_structured_attribution_whatever_its_fingerprint(wired, hooks):  # pylint: disable=unused-argument
    cli.main(["sweep", "Linchpin", "--owner", "abby", "--full"])

    assert hooks.attribute.call_args_list
    assert all(call.kwargs.get("force") is True for call in hooks.attribute.call_args_list)


def test_without_full_structured_attribution_honours_its_fingerprint(wired, hooks):  # pylint: disable=unused-argument
    cli.main(["sweep", "Linchpin", "--owner", "abby"])

    assert hooks.attribute.call_args_list
    assert all(call.kwargs.get("force") is False for call in hooks.attribute.call_args_list)


def test_the_sweep_records_its_usage_in_the_account_store_before_it_calls_a_model(
    wired, hooks, monkeypatch
):  # pylint: disable=unused-argument
    events, store = MagicMock(), MagicMock()
    monkeypatch.setattr(cli, "account_store", lambda: store)
    monkeypatch.setattr(cli, "set_usage_store", events.set_usage_store)
    monkeypatch.setattr(cli, "evaluate_chapter_tier2", events.evaluate_chapter_tier2)

    assert cli.main(["sweep", "Linchpin", "--owner", "brian"]) == 0

    assert events.mock_calls[0] == call.set_usage_store(store)
    assert events.evaluate_chapter_tier2.call_args.kwargs["owner"] == "acct-1"
