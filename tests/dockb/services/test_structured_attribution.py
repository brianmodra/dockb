"""Structured whole-chapter character attribution tests."""

import json
import logging
from unittest.mock import MagicMock

import pytest

from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.services.structured_attribution import (
    ParsedAttribution,
    apply_response,
    build_payload,
    evaluate_chapter_structured_attribution,
    make_prompt,
    parse_response,
)

_OWNER = "acct-1"


def _paragraph(par_id: str, text: str, *, dialogue: bool = False) -> Paragraph:
    paragraph = Paragraph(id=par_id, state=DataState.SYNC)
    sentence = Sentence(id=f"s-{par_id}", text=text, state=DataState.SYNC, is_dialogue=dialogue)
    if dialogue:
        sentence.dialogue_spans = [(0, len(text) - 1)]
    paragraph.sentences.append(sentence)
    return paragraph


def _chapter() -> Chapter:
    chapter = Chapter(id="c1", title="Opening", category="Chapter", state=DataState.SYNC)
    chapter.paragraphs.append(_paragraph("p1", "Mary spoke.", dialogue=True))
    chapter.paragraphs.append(_paragraph("p2", "John left."))
    return chapter


def _characters() -> list[Chapter]:
    mary = Chapter(id="c1", title="Mary", category="Character", state=DataState.SYNC)
    mary.first_name = "Mary"
    mary.gender = "female"
    john = Chapter(id="c2", title="John", category="Character", state=DataState.SYNC)
    john.first_name = "John"
    john.surname = "Smith"
    john.nicknames = ["Jack"]
    john.gender = "male"
    return [mary, john]


def _payload() -> dict:
    return {
        "paragraphs": [
            {"id": "p1", "text": "Mary spoke.", "mentions": ["c1"]},
            {"id": "p2", "text": "John left.", "mentions": []},
        ],
        "characters": {
            "c1": {
                "first_name": "Mary",
                "middle_names": [],
                "surname": "",
                "nicknames": [],
                "gender": "female",
            },
            "c2": {
                "first_name": "John",
                "middle_names": [],
                "surname": "Smith",
                "nicknames": ["Jack"],
                "gender": "male",
            },
        },
    }


def test_build_payload_uses_paragraph_order_text_and_existing_mentions() -> None:
    assert build_payload(_chapter(), _characters(), {"p1": ["c1"]}) == _payload()


def test_prompt_appends_the_two_json_inputs() -> None:
    payload = _payload()

    prompt = make_prompt(payload)

    assert "# Task: Character Identification and Attribution" in prompt
    assert json.dumps(payload, ensure_ascii=False, indent=2) in prompt


def test_parse_response_accepts_the_exact_shape() -> None:
    text = json.dumps(
        {
            "paragraphs": {
                "p1": [{"character_id": "c1", "roles": ["mentioned", "speaking"], "confidence": 1.0}],
                "p2": [],
            }
        }
    )

    parsed = parse_response(text, _payload())

    assert parsed == ParsedAttribution(
        accepted={
            "p1": [{"character_id": "c1", "roles": ["mentioned", "speaking"], "confidence": 1.0}],
            "p2": [],
        },
        rejected=[],
        missing=[],
    )


@pytest.mark.parametrize("language", ["json", ""])
def test_parse_response_accepts_a_json_code_fence(language: str) -> None:
    body = json.dumps({"paragraphs": {"p1": [], "p2": []}})
    text = f"```{language}\n{body}\n```"

    parsed = parse_response(text, _payload())

    assert parsed is not None
    assert parsed.accepted == {"p1": [], "p2": []}


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        json.dumps(["p1", "p2"]),
        json.dumps({"notes": "none"}),
        json.dumps({"paragraphs": [[], []]}),
    ],
)
def test_parse_response_rejects_an_answer_without_a_paragraphs_object(text: str) -> None:
    assert parse_response(text, _payload()) is None


@pytest.mark.parametrize(
    "bad_p1",
    [
        "not a list",
        [{"character_id": "missing", "roles": ["mentioned"], "confidence": 1.0}],
        [{"character_id": "c1", "roles": ["invented"], "confidence": 1.0}],
        [{"character_id": "c1", "roles": [], "confidence": 1.0}],
        [{"character_id": "c1", "roles": ["mentioned"], "confidence": 1.0, "why": "x"}],
        [{"character_id": "c1", "roles": ["mentioned"], "confidence": 2.0}],
        [{"character_id": "c1", "roles": ["mentioned"], "confidence": True}],
        [
            {"character_id": "c1", "roles": ["mentioned"], "confidence": 1.0},
            {"character_id": "c1", "roles": ["inferred"], "confidence": 0.8},
        ],
    ],
)
def test_parse_response_rejects_only_the_paragraph_with_an_invalid_entry(bad_p1: object) -> None:
    good_p2 = [{"character_id": "c2", "roles": ["mentioned"], "confidence": 0.9}]
    text = json.dumps({"paragraphs": {"p1": bad_p1, "p2": good_p2}})

    parsed = parse_response(text, _payload())

    assert parsed == ParsedAttribution(accepted={"p2": good_p2}, rejected=["p1"], missing=[])


def test_parse_response_reports_a_paragraph_the_answer_left_out() -> None:
    parsed = parse_response(json.dumps({"paragraphs": {"p1": []}}), _payload())

    assert parsed == ParsedAttribution(accepted={"p1": []}, rejected=[], missing=["p2"])


def test_parse_response_ignores_invented_paragraph_ids_and_extra_top_level_keys() -> None:
    text = json.dumps({"paragraphs": {"p1": [], "p2": [], "p9": []}, "notes": "none"})

    parsed = parse_response(text, _payload())

    assert parsed == ParsedAttribution(accepted={"p1": [], "p2": []}, rejected=[], missing=[])


def test_apply_response_leaves_a_paragraph_without_an_accepted_answer_unstamped() -> None:
    response = {"p2": [{"character_id": "c2", "roles": ["mentioned"], "confidence": 0.9}]}

    stamps, spoken = apply_response(_payload(), response, {"p1": [], "p2": []}, _chapter().paragraphs)

    assert [stamp["paragraph_id"] for stamp in stamps] == ["p2"]
    assert not spoken


def test_apply_response_floors_confidence_and_folds_roles() -> None:
    payload = _payload()
    payload["paragraphs"][1]["mentions"] = ["c1"]
    response = {
        "p1": [
            {"character_id": "c1", "roles": ["inferred", "present"], "confidence": 0.6},
            {"character_id": "c2", "roles": ["speaking", "addressed"], "confidence": 0.9},
        ],
        "p2": [
            {"character_id": "c2", "roles": ["mentioned"], "confidence": 0.4},
            {"character_id": "c1", "roles": ["mentioned"], "confidence": 0.3},
        ],
    }
    existing = {
        "p1": [{"character_id": "c1", "method": "name", "confidence": 1.0}],
        "p2": [{"character_id": "c1", "method": "model", "confidence": 0.8}],
    }

    stamps, spoken = apply_response(payload, response, existing, _chapter().paragraphs)

    assert stamps[0]["paragraph_id"] == "p1"
    assert stamps[0]["verdicts"] == [
        {"character_id": "c1", "method": "model", "confidence": 0.75},
        {"character_id": "c2", "method": "model", "confidence": 0.9},
    ]
    assert stamps[1]["paragraph_id"] == "p2"
    assert stamps[1]["verdicts"] == [{"character_id": "c1", "method": "model", "confidence": 0.5}]
    assert [row["character_id"] for row in spoken] == ["c2"]
    assert all(row["sentence_id"] == "s-p1" for row in spoken)


def test_speaking_only_role_also_stamps_a_mention() -> None:
    payload = _payload()
    response = {
        "p1": [{"character_id": "c2", "roles": ["speaking"], "confidence": 0.8}],
        "p2": [],
    }

    stamps, spoken = apply_response(payload, response, {"p1": [], "p2": []}, _chapter().paragraphs)

    assert stamps[0]["verdicts"] == [{"character_id": "c2", "method": "model", "confidence": 0.8}]
    assert [row["character_id"] for row in spoken] == ["c2"]


@pytest.mark.parametrize("role", ["addressed", "referenced"])
def test_an_addressed_or_referenced_character_is_a_mention(role: str) -> None:
    response = {"p1": [], "p2": [{"character_id": "c2", "roles": [role], "confidence": 0.8}]}

    stamps, spoken = apply_response(_payload(), response, {"p1": [], "p2": []}, _chapter().paragraphs)

    assert stamps[1]["verdicts"] == [{"character_id": "c2", "method": "model", "confidence": 0.8}]
    assert not spoken


def test_a_character_only_present_is_not_a_mention() -> None:
    response = {"p1": [], "p2": [{"character_id": "c2", "roles": ["present"], "confidence": 0.8}]}

    stamps, _spoken = apply_response(_payload(), response, {"p1": [], "p2": []}, _chapter().paragraphs)

    assert stamps[1]["verdicts"] == []


def test_every_speaker_writes_to_every_dialogue_sentence() -> None:
    payload = _payload()
    paragraph = _paragraph("p1", "One.", dialogue=True)
    paragraph.sentences.append(_paragraph("p1b", "Two.", dialogue=True).sentences[0])
    response = {
        "p1": [
            {"character_id": "c1", "roles": ["speaking"], "confidence": 0.9},
            {"character_id": "c2", "roles": ["speaking"], "confidence": 0.8},
        ],
        "p2": [],
    }

    _stamps, spoken = apply_response(payload, response, {"p1": [], "p2": []}, [paragraph, _paragraph("p2", "Three.")])

    assert [(row["sentence_id"], row["character_id"]) for row in spoken] == [
        ("s-p1", "c1"),
        ("s-p1", "c2"),
        ("s-p1b", "c1"),
        ("s-p1b", "c2"),
    ]


def _fixture():
    mentions_repo = MagicMock()
    chapter_repo = MagicMock()
    sentence_repo = MagicMock()
    chapter_repo.find_document_id.return_value = "d1"
    chapter_repo.load.return_value = _chapter()
    chapter_repo.list_characters.return_value = _characters()
    mentions_repo.paragraph_verdicts.return_value = {"p1": [], "p2": []}
    mentions_repo.paragraph_states.return_value = [
        {"id": "p1", "state": 3, "mentions": ["c1"], "index": 0},
        {"id": "p2", "state": 2, "mentions": [], "index": 1},
    ]
    return mentions_repo, chapter_repo, sentence_repo


def test_evaluate_writes_attribution_and_refreshes_the_rollup() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    answer = json.dumps({"paragraphs": {"p1": [{"character_id": "c1", "roles": ["mentioned", "speaking"], "confidence": 0.9}], "p2": []}})

    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=lambda _prompt: answer,
    )

    stamps = mentions_repo.stamp_many.call_args.args[0]
    assert stamps[0]["verdicts"] == [{"character_id": "c1", "method": "model", "confidence": 0.9}]
    assert sentence_repo.stamp_spoken_by.call_args.args[0][0]["character_id"] == "c1"
    mentions_repo.stamp_chapter.assert_called_once_with("c1", ["c1"], owner=_OWNER)


def test_evaluate_refreshes_markup_after_writing() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    answer = json.dumps({"paragraphs": {"p1": [{"character_id": "c1", "roles": ["mentioned", "speaking"], "confidence": 0.9}], "p2": []}})
    refresh = MagicMock()

    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=lambda _prompt: answer,
        refresh_markup=refresh,
    )

    refresh.assert_called_once_with("c1")


def test_invalid_model_output_leaves_state_untouched() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    refresh = MagicMock()

    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=lambda _prompt: "not json",
        refresh_markup=refresh,
    )

    mentions_repo.stamp_many.assert_not_called()
    sentence_repo.stamp_spoken_by.assert_not_called()
    mentions_repo.stamp_chapter.assert_not_called()
    refresh.assert_not_called()


def test_a_partly_invalid_answer_writes_only_the_accepted_paragraphs() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    answer = json.dumps(
        {
            "paragraphs": {
                "p1": [{"character_id": "c1", "roles": ["invented"], "confidence": 0.9}],
                "p2": [{"character_id": "c2", "roles": ["mentioned"], "confidence": 0.9}],
            }
        }
    )
    refresh = MagicMock()

    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=lambda _prompt: answer,
        refresh_markup=refresh,
    )

    stamps = mentions_repo.stamp_many.call_args.args[0]
    assert [stamp["paragraph_id"] for stamp in stamps] == ["p2"]
    sentence_repo.stamp_spoken_by.assert_not_called()
    refresh.assert_called_once_with("c1")


def test_a_partly_invalid_answer_logs_the_skipped_paragraphs_and_the_raw_answer(caplog: pytest.LogCaptureFixture) -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    raw_answer = json.dumps({"paragraphs": {"p1": [{"character_id": "nobody", "roles": ["mentioned"], "confidence": 1.0}]}})

    with caplog.at_level(logging.WARNING, logger="dockb.services.structured_attribution"):
        evaluate_chapter_structured_attribution(
            "c1",
            owner=_OWNER,
            mentions_repo=mentions_repo,
            chapter_repo=chapter_repo,
            sentence_repo=sentence_repo,
            complete=lambda _prompt: raw_answer,
        )

    assert "rejected paragraphs: p1" in caplog.text
    assert "missing paragraphs: p2" in caplog.text
    assert raw_answer in caplog.text
    mentions_repo.stamp_many.assert_not_called()


def test_invalid_model_output_logs_the_raw_answer(caplog: pytest.LogCaptureFixture) -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    raw_answer = '{"paragraphs": ["p1"]}'

    with caplog.at_level(logging.WARNING, logger="dockb.services.structured_attribution"):
        evaluate_chapter_structured_attribution(
            "c1",
            owner=_OWNER,
            mentions_repo=mentions_repo,
            chapter_repo=chapter_repo,
            sentence_repo=sentence_repo,
            complete=lambda _prompt: raw_answer,
        )

    assert "The structured attribution model answer was not valid JSON in the required shape" in caplog.text
    assert raw_answer in caplog.text


def test_a_model_verdict_the_new_answer_omits_is_dropped_while_a_name_match_is_kept() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.paragraph_verdicts.return_value = {
        "p1": [{"character_id": "c1", "method": "name", "confidence": 1.0}],
        "p2": [{"character_id": "c1", "method": "model", "confidence": 1.0}],
    }
    answer = json.dumps({"paragraphs": {"p1": [], "p2": [{"character_id": "c2", "roles": ["mentioned"], "confidence": 0.9}]}})

    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=lambda _prompt: answer,
    )

    stamps = {stamp["paragraph_id"]: stamp["verdicts"] for stamp in mentions_repo.stamp_many.call_args.args[0]}
    assert stamps["p1"] == [{"character_id": "c1", "method": "name", "confidence": 1.0}]
    assert stamps["p2"] == [{"character_id": "c2", "method": "model", "confidence": 0.9}]


def test_the_model_is_told_only_the_name_and_pronoun_matches_as_existing_mentions() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.paragraph_verdicts.return_value = {
        "p1": [
            {"character_id": "c1", "method": "name", "confidence": 1.0},
            {"character_id": "c2", "method": "model", "confidence": 1.0},
        ],
        "p2": [{"character_id": "c2", "method": "pronoun", "confidence": 0.8}],
    }
    prompts: list[str] = []

    def complete(prompt: str) -> str:
        prompts.append(prompt)
        return json.dumps({"paragraphs": {"p1": [], "p2": []}})

    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=complete,
    )

    sent = json.loads(prompts[0].split("# Input\n\n", 1)[1])
    assert [item["mentions"] for item in sent["paragraphs"]] == [["c1"], ["c2"]]
