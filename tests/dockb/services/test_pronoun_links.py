"""The attribution pass asks whom each pronoun means first, and links the words to their characters."""

import json
from collections.abc import Callable
from unittest.mock import MagicMock

import pytest

from dockb.infrastructure.accounts.model_usage import UsagePurpose
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import POS, Token
from dockb.services import structured_attribution
from dockb.services.openai_usage import UsageContext
from dockb.services.structured_attribution import evaluate_chapter_structured_attribution

_OWNER = "acct-1"


def _character(character_id: str, gender: str) -> Chapter:
    character = Chapter(id=character_id, title=character_id.title(), category="Character", state=DataState.SYNC)
    character.first_name = character_id.title()
    character.gender = gender  # type: ignore[assignment]
    return character


def _repos(*texts: str) -> tuple[MagicMock, MagicMock, MagicMock]:
    """A chapter of one-sentence paragraphs p1, p2…, whose token ids are the paragraph id and the word."""
    chapter = Chapter(id="c1", title="Opening", state=DataState.SYNC)
    for number, text in enumerate(texts, start=1):
        paragraph = Paragraph(id=f"p{number}", state=DataState.SYNC)
        sentence = Sentence(id=f"s{number}", state=DataState.SYNC)
        for word in text.split():
            pos = POS.PROPN if word in ("Mary", "John") else POS.X
            sentence.tokens.append(Token(id=f"p{number}-{word}", text=word, trailing_ws=" ", pos=pos, state=DataState.SYNC))
        paragraph.sentences.append(sentence)
        chapter.paragraphs.append(paragraph)
    mentions_repo, chapter_repo, sentence_repo = MagicMock(), MagicMock(), MagicMock()
    mentions_repo.paragraph_states.return_value = []
    mentions_repo.paragraph_verdicts.return_value = {}
    mentions_repo.attribution_hashes.return_value = {}
    chapter_repo.find_document_id.return_value = "d1"
    chapter_repo.load.return_value = chapter
    chapter_repo.list_characters.return_value = [_character("mary", "female"), _character("john", "male")]
    chapter_repo.character_descriptions.return_value = {}
    sentence_repo.list_utterances.return_value = []
    return mentions_repo, chapter_repo, sentence_repo


def _run(
    repos: tuple[MagicMock, MagicMock, MagicMock], pronouns: Callable[[str], str], mentions: Callable[[str], str]
) -> tuple[bool, dict[str, dict]]:
    """Run the pass; answers whether it was complete and the stamp it wrote for each paragraph."""
    mentions_repo, chapter_repo, sentence_repo = repos
    complete = evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=mentions,
        complete_pronouns=pronouns,
    )
    if not mentions_repo.stamp_many.called:
        return complete, {}
    return complete, {stamp["paragraph_id"]: stamp for stamp in mentions_repo.stamp_many.call_args.args[0]}


def _answers(answers: dict[str, str]) -> Callable[[str], str]:
    return lambda _prompt: json.dumps({"pronouns": answers})


def _mentions(paragraphs: dict[str, dict[str, float]]) -> Callable[[str], str]:
    return lambda _prompt: json.dumps({"paragraphs": paragraphs})


def _characters_of(stamp: dict) -> set[str]:
    return {verdict["character_id"] for verdict in stamp["verdicts"]}


def test_a_pronoun_is_linked_to_its_character_and_a_stranger_to_nobody() -> None:
    complete, stamps = _run(
        _repos("Mary waited", "She saw him"),
        _answers({"2.1": "C1", "2.2": "other"}),
        _mentions({"P1": {"C1": 1.0}, "P2": {"C1": 0.95}}),
    )

    assert complete
    assert stamps["p2"]["references"] == [{"token_id": "p2-She", "character_id": "mary"}]
    assert stamps["p1"]["references"] == []
    assert _characters_of(stamps["p2"]) == {"mary"}


def test_the_mentions_question_shows_whom_each_pronoun_means() -> None:
    asked: list[str] = []

    def mentions(prompt: str) -> str:
        asked.append(prompt)
        return json.dumps({"paragraphs": {"P1": {}, "P2": {}}})

    _run(_repos("Mary waited", "She saw him"), _answers({"2.1": "C1", "2.2": "other"}), mentions)

    assert [paragraph["text"] for paragraph in json.loads(asked[0])["paragraphs"]] == ["Mary waited", "She{C1} saw him{other}"]


def test_a_paragraph_mentions_the_character_a_pronoun_means_when_the_mentions_answer_leaves_them_out() -> None:
    _complete, stamps = _run(_repos("Mary waited", "She left"), _answers({"2.1": "C1"}), _mentions({"P1": {}, "P2": {"C1": 0.2}}))

    assert _characters_of(stamps["p2"]) == {"mary"}


@pytest.mark.parametrize("fails", [lambda _prompt: "not json", MagicMock(side_effect=RuntimeError("offline"))])
def test_without_an_answer_about_the_pronouns_nothing_is_written(fails) -> None:
    mentions = MagicMock()

    complete, stamps = _run(_repos("She left"), fails, mentions)

    assert not complete
    assert not stamps
    mentions.assert_not_called()


def test_a_chapter_without_he_or_she_asks_no_question_about_pronouns() -> None:
    pronouns = MagicMock()

    _complete, stamps = _run(_repos("Mary waited"), pronouns, _mentions({"P1": {"C1": 1.0}}))

    pronouns.assert_not_called()
    assert stamps["p1"]["references"] == []


def test_a_changed_pronoun_prompt_judges_every_paragraph_again(monkeypatch) -> None:
    payload = {"characters": {}, "paragraphs": [{"id": "p1", "text": "She left", "mentions": [], "utterances": []}]}
    before = structured_attribution.paragraph_hashes(payload, "gpt-4.1")

    monkeypatch.setattr(structured_attribution, "PRONOUN_PROMPT", "changed")

    assert structured_attribution.paragraph_hashes(payload, "gpt-4.1") != before


def test_the_default_calls_record_the_pronouns_and_the_attribution_apart(monkeypatch) -> None:
    mentions_repo, chapter_repo, sentence_repo = _repos("She left")
    monkeypatch.setenv("OPENAI_API_KEY", "key-test")
    contexts: list[UsageContext] = []

    def fake_complete(prompt: str, *, usage_context: UsageContext, **_options: object) -> str:
        contexts.append(usage_context)
        answer = _answers({"1.1": "C1"}) if usage_context.purpose is UsagePurpose.PRONOUNS else _mentions({"P1": {"C1": 1.0}})
        return answer(prompt)

    monkeypatch.setattr(structured_attribution, "openai_complete", fake_complete)

    evaluate_chapter_structured_attribution(
        "c1", owner=_OWNER, mentions_repo=mentions_repo, chapter_repo=chapter_repo, sentence_repo=sentence_repo
    )

    assert contexts == [
        UsageContext(account_id=_OWNER, purpose=purpose, document_id="d1", chapter_id="c1")
        for purpose in (UsagePurpose.PRONOUNS, UsagePurpose.ATTRIBUTION)
    ]
