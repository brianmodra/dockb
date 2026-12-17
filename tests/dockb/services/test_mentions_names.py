"""The NAMES links: the tokens of a character's name, linked to that character."""

import json
from unittest.mock import MagicMock

import pytest

from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import POS, Token
from dockb.services.mentions import MentionsJob, evaluate_chapter_tier1, evaluate_chapter_tier2, paragraph_names, tag_character_names
from dockb.services.structured_attribution import evaluate_chapter_structured_attribution

_OWNER = "acct-1"


def _paragraph(par_id: str, tokens: list[tuple[str, str, POS] | tuple[str, str, POS, str]]) -> Paragraph:
    """A one-sentence paragraph from (token id, text, POS[, dep]) tuples."""
    paragraph = Paragraph(id=par_id, state=DataState.SYNC)
    sentence = Sentence(id=f"s-{par_id}", state=DataState.SYNC)
    for token_id, text, pos, *dep in tokens:
        sentence.tokens.append(
            Token(id=token_id, text=text, trailing_ws="" if text == "-" else " ", pos=pos, dep=dep[0] if dep else "", state=DataState.SYNC)
        )
    paragraph.sentences.append(sentence)
    return paragraph


def _character(chapter_id: str, title: str, **props) -> Chapter:
    character = Chapter(id=chapter_id, title=title, category="Character", state=DataState.SYNC)
    character.first_name = props.get("first_name", "")
    character.surname = props.get("surname", "")
    character.middle_names = list(props.get("middle_names", []))
    character.nicknames = list(props.get("nicknames", []))
    character.gender = props.get("gender")
    return character


_JEREMIAH = _character(
    "k1", "Jeremiah", first_name="Jeremiah", surname="Adams", middle_names=["Edgar"], nicknames=["Jer-bear"], gender="male"
)
_IAN = _character("k2", "Ian", first_name="Ian", surname="Mordecai", gender="male")
_TOBI = _character("k3", "Tobi", first_name="Tobias", surname="Mordecai", gender="male")


def _links(names: list[dict[str, str]]) -> list[tuple[str, str]]:
    return [(name["token_id"], name["character_id"]) for name in names]


class TestParagraphNames:
    """Which tokens are linked, and to whom."""

    def test_a_unique_name_links_its_token(self) -> None:
        paragraph = _paragraph("p1", [("t1", "Jeremiah", POS.PROPN), ("t2", "spoke", POS.VERB)])

        assert _links(paragraph_names(paragraph, [_JEREMIAH, _IAN], {"k1"})) == [("t1", "k1")]

    @pytest.mark.parametrize("pos", [POS.NOUN, POS.ADJ, POS.INTJ, POS.X])
    def test_a_capitalised_name_is_linked_when_spacy_takes_it_for_another_kind_of_word(self, pos: POS) -> None:
        paragraph = _paragraph("p1", [("t1", "Ian", pos), ("t2", "sat", POS.VERB)])

        assert _links(paragraph_names(paragraph, [_IAN], {"k2"})) == [("t1", "k2")]

    def test_a_capitalised_name_tagged_as_a_verb_is_linked_inside_a_sentence(self) -> None:
        paragraph = _paragraph("p1", [("t1", "Then", POS.ADV), ("t2", "Ian", POS.VERB), ("t3", "left", POS.VERB)])

        assert _links(paragraph_names(paragraph, [_IAN], {"k2"})) == [("t2", "k2")]

    @pytest.mark.parametrize(
        "tokens",
        [
            [("t1", "Mark", POS.VERB), ("t2", "my", POS.PRON), ("t3", "words", POS.NOUN)],
            [("t0", "“", POS.PUNCT), ("t1", "Mark", POS.VERB), ("t2", "my", POS.PRON), ("t3", "words", POS.NOUN)],
            [("t1", "A", POS.DET), ("t2", "mark", POS.NOUN), ("t3", "remained", POS.VERB)],
        ],
    )
    def test_an_ordinary_word_spelled_like_a_name_is_not_linked(self, tokens: list[tuple[str, str, POS]]) -> None:
        mark = _character("k9", "Mark", first_name="Mark")

        assert not paragraph_names(_paragraph("p1", tokens), [mark], {"k9"})

    def test_a_grammatical_word_spelled_like_a_name_is_not_linked(self) -> None:
        will = _character("k9", "Will", first_name="Will")
        paragraph = _paragraph("p1", [("t1", "Will", POS.AUX), ("t2", "he", POS.PRON), ("t3", "come", POS.VERB)])

        assert not paragraph_names(paragraph, [will], {"k9"})

    def test_every_token_of_a_full_name_is_linked(self) -> None:
        paragraph = _paragraph(
            "p1",
            [("t1", "Jeremiah", POS.PROPN), ("t2", "Edgar", POS.PROPN), ("t3", "Adams", POS.PROPN), ("t4", "spoke", POS.VERB)],
        )

        assert _links(paragraph_names(paragraph, [_JEREMIAH], {"k1"})) == [("t1", "k1"), ("t2", "k1"), ("t3", "k1")]

    def test_a_hyphenated_name_links_its_hyphen_and_its_non_propn_words(self) -> None:
        paragraph = _paragraph(
            "p1", [("t1", "Jer", POS.PROPN), ("t2", "-", POS.PUNCT), ("t3", "bear", POS.NOUN), ("t4", "smiled", POS.VERB)]
        )

        assert _links(paragraph_names(paragraph, [_JEREMIAH], {"k1"})) == [("t1", "k1"), ("t2", "k1"), ("t3", "k1")]

    def test_a_hyphenated_name_with_dependency_tags_links_all_three_tokens(self) -> None:
        paragraph = _paragraph(
            "p1",
            [
                ("t1", "Jer", POS.PROPN, "compound"),
                ("t2", "-", POS.PUNCT, "punct"),
                ("t3", "bear", POS.PROPN, "nsubj"),
                ("t4", "smiled", POS.VERB, "ROOT"),
            ],
        )

        assert _links(paragraph_names(paragraph, [_JEREMIAH], {"k1"})) == [("t1", "k1"), ("t2", "k1"), ("t3", "k1")]

    def test_punctuation_between_two_names_is_not_linked(self) -> None:
        paragraph = _paragraph("p1", [("t1", "Ian", POS.PROPN), ("t2", ",", POS.PUNCT), ("t3", "Jeremiah", POS.PROPN)])

        assert _links(paragraph_names(paragraph, [_JEREMIAH, _IAN], {"k1", "k2"})) == [("t1", "k2"), ("t3", "k1")]

    def test_the_tokens_of_a_longer_name_all_link_to_its_character(self) -> None:
        jael = _character("k4", "Jael", first_name="Jael", surname="Adams")
        jeremiah = _character("k1", "Jeremiah", first_name="Jeremiah", nicknames=["Adams"])
        paragraph = _paragraph("p1", [("t1", "Jael", POS.PROPN), ("t2", "Adams", POS.PROPN), ("t3", "waited", POS.VERB)])

        assert _links(paragraph_names(paragraph, [jael, jeremiah], {"k4", "k1"})) == [("t1", "k4"), ("t2", "k4")]

    def test_a_pronoun_is_never_linked(self) -> None:
        paragraph = _paragraph("p1", [("t1", "He", POS.PRON), ("t2", "spoke", POS.VERB)])

        assert not paragraph_names(paragraph, [_JEREMIAH], {"k1"})

    def test_a_shared_name_links_the_one_candidate_among_the_verdicts(self) -> None:
        paragraph = _paragraph("p1", [("t1", "Mr", POS.PROPN), ("t2", "Mordecai", POS.PROPN)])

        assert _links(paragraph_names(paragraph, [_IAN, _TOBI], {"k2"})) == [("t2", "k2")]

    def test_a_shared_name_with_two_candidates_among_the_verdicts_is_not_linked(self) -> None:
        paragraph = _paragraph("p1", [("t1", "Mordecai", POS.PROPN)])

        assert not paragraph_names(paragraph, [_IAN, _TOBI], {"k2", "k3"})

    def test_a_name_whose_character_is_not_among_the_verdicts_is_not_linked(self) -> None:
        paragraph = _paragraph("p1", [("t1", "Mordecai", POS.PROPN)])

        assert not paragraph_names(paragraph, [_IAN, _TOBI], set())


def _repos(chapter: Chapter, characters: list[Chapter], states: list[dict]) -> tuple[MagicMock, MagicMock]:
    mentions_repo = MagicMock()
    mentions_repo.paragraph_states.return_value = states
    chapter_repo = MagicMock()
    chapter_repo.find_document_id.return_value = "d1"
    chapter_repo.load.return_value = chapter
    chapter_repo.list_characters.return_value = characters
    chapter_repo.character_descriptions.return_value = {}
    return mentions_repo, chapter_repo


def _chapter(*paragraphs: Paragraph) -> Chapter:
    chapter = Chapter(id="c1", title="Opening", state=DataState.SYNC)
    chapter.paragraphs.extend(paragraphs)
    return chapter


def test_tier1_stamps_carry_the_name_links() -> None:
    chapter = _chapter(_paragraph("p1", [("t1", "Jeremiah", POS.PROPN), ("t2", "spoke", POS.VERB)]))
    mentions_repo, chapter_repo = _repos(chapter, [_JEREMIAH, _IAN], [{"id": "p1", "state": 1}])

    evaluate_chapter_tier1("c1", owner=_OWNER, mentions_repo=mentions_repo, chapter_repo=chapter_repo)

    stamps = mentions_repo.stamp_many.call_args.args[0]
    assert _links(stamps[0]["names"]) == [("t1", "k1")]


def test_a_tier1_partial_stamp_links_only_the_settled_name() -> None:
    chapter = _chapter(_paragraph("p1", [("t1", "Jeremiah", POS.PROPN), ("t2", "met", POS.VERB), ("t3", "Mordecai", POS.PROPN)]))
    mentions_repo, chapter_repo = _repos(chapter, [_JEREMIAH, _IAN, _TOBI], [{"id": "p1", "state": 1}])

    evaluate_chapter_tier1("c1", owner=_OWNER, mentions_repo=mentions_repo, chapter_repo=chapter_repo)

    stamps = mentions_repo.stamp_many.call_args.args[0]
    assert stamps[0]["checked_at"] is None
    assert _links(stamps[0]["names"]) == [("t1", "k1")]


def test_tier2_links_a_shared_name_to_the_character_the_model_chose(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    chapter = _chapter(_paragraph("p1", [("t1", "Mr", POS.PROPN), ("t2", "Mordecai", POS.PROPN), ("t3", "nodded", POS.VERB)]))
    mentions_repo, chapter_repo = _repos(chapter, [_IAN, _TOBI], [{"id": "p1", "state": 1}])

    evaluate_chapter_tier2(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        complete=lambda _prompt: '{"1": true, "2": false}',
    )

    stamps = mentions_repo.stamp_many.call_args.args[0]
    assert [verdict["character_id"] for verdict in stamps[0]["verdicts"]] == ["k2"]
    assert _links(stamps[0]["names"]) == [("t2", "k2")]


def test_attribution_links_a_shared_name_to_the_character_the_model_chose() -> None:
    chapter = _chapter(_paragraph("p1", [("t1", "Pleased", POS.ADJ), ("t2", "Mr", POS.PROPN), ("t3", "Mordecai", POS.PROPN)]))
    mentions_repo, chapter_repo = _repos(chapter, [_IAN, _TOBI], [])
    mentions_repo.paragraph_verdicts.return_value = {"p1": []}
    answer = json.dumps({"paragraphs": {"P1": {"C1": 0.8}}})

    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=MagicMock(),
        complete=lambda _prompt: answer,
    )

    stamps = mentions_repo.stamp_many.call_args.args[0]
    assert _links(stamps[0]["names"]) == [("t3", "k2")]


def _tagged(chapter: Chapter, characters: list[Chapter]) -> list[dict[str, str]]:
    """The words the tagging pass sends to the graph for *chapter*."""
    mentions_repo, chapter_repo = _repos(chapter, characters, [])
    tag_character_names("c1", owner=_OWNER, mentions_repo=mentions_repo, chapter_repo=chapter_repo)
    if not mentions_repo.tag_proper_nouns.called:
        return []
    assert mentions_repo.tag_proper_nouns.call_args.kwargs == {"owner": _OWNER}
    return list(mentions_repo.tag_proper_nouns.call_args.args[0])


def test_every_mistagged_word_of_a_characters_name_is_tagged_as_a_proper_noun() -> None:
    chapter = _chapter(
        _paragraph("p1", [("t1", "Jeremiah", POS.NOUN), ("t2", "Adams", POS.ADJ), ("t3", "spoke", POS.VERB)]),
        _paragraph("p2", [("t4", "Ian", POS.PROPN), ("t5", "spoke", POS.VERB)]),
        _paragraph("p3", [("t6", "Ian", POS.X), ("t7", "left", POS.VERB)]),
    )

    assert _tagged(chapter, [_JEREMIAH, _IAN]) == [
        {"token_id": "t1", "text": "Jeremiah"},
        {"token_id": "t2", "text": "Adams"},
        {"token_id": "t6", "text": "Ian"},
    ]


def test_the_hyphen_and_the_uncapitalised_word_of_a_name_keep_their_tags() -> None:
    chapter = _chapter(_paragraph("p1", [("t1", "Jer", POS.NOUN), ("t2", "-", POS.PUNCT), ("t3", "bear", POS.NOUN)]))

    assert _tagged(chapter, [_JEREMIAH]) == [{"token_id": "t1", "text": "Jer"}]


@pytest.mark.parametrize(
    "tokens",
    [
        [("t1", "Mordecai", POS.NOUN), ("t2", "spoke", POS.VERB)],
        [("t1", "Breakfast", POS.NOUN), ("t2", "waited", POS.VERB)],
        [("t1", "Ian", POS.PROPN), ("t2", "spoke", POS.VERB)],
    ],
    ids=["shared name", "ordinary word", "already tagged"],
)
def test_nothing_is_written_without_a_mistagged_name_of_one_character(tokens: list[tuple[str, str, POS]]) -> None:
    assert not _tagged(_chapter(_paragraph("p1", tokens)), [_IAN, _TOBI])


def test_a_job_tags_the_names_before_it_looks_for_speakers(monkeypatch: pytest.MonkeyPatch) -> None:
    chapter = _chapter(_paragraph("p1", [("t1", "Ian", POS.NOUN), ("t2", "spoke", POS.VERB)]))
    mentions_repo, chapter_repo = _repos(chapter, [_IAN], [])
    order: list[str] = []
    mentions_repo.tag_proper_nouns.side_effect = lambda *_args, **_kwargs: order.append("tags")
    monkeypatch.setattr("dockb.services.mentions.evaluate_chapter_dialogue", lambda *_args, **_kwargs: order.append("speakers"))

    MentionsJob(mentions_repo=mentions_repo, chapter_repo=chapter_repo, owner=_OWNER, chapter_id="c1", sentence_repo=MagicMock()).run()

    assert order == ["tags", "speakers"]
