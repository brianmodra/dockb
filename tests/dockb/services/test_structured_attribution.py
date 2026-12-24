"""Structured whole-chapter character attribution tests."""

# pylint: disable=too-many-lines

import json
import logging
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from dockb.infrastructure.accounts.model_usage import UsagePurpose
from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.utterance import SpeakerEdge, UtteranceRecord
from dockb.services.openai_usage import UsageContext
from dockb.services.structured_attribution import (
    ATTRIBUTION_PROMPT,
    ParsedAttribution,
    apply_response,
    build_payload,
    evaluate_chapter_structured_attribution,
    make_prompt,
    model_speaker_rows,
    paragraph_hashes,
    paragraphs_to_judge,
    parse_response,
)

_OWNER = "acct-1"

_FIXTURE_ALIASES = {
    "p1": "P1",
    "p2": "P2",
    "p9": "P9",
    "c1": "C1",
    "c2": "C2",
    "c-unknown": "C9",
    "u-1": "U1",
    "u-2": "U2",
    "u-invented": "U9",
}


def _aliased(value: object) -> object:
    """*value* with every fixture id, as a key or a string, replaced by the alias the prompt gives it."""
    if isinstance(value, dict):
        return {_FIXTURE_ALIASES.get(key, key): _aliased(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_aliased(item) for item in value]
    if isinstance(value, str):
        return _FIXTURE_ALIASES.get(value, value)
    return value


def _as_answer(value: object) -> str:
    """A model answer written, as the model writes it, in the prompt's aliases."""
    return json.dumps(_aliased(value))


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


def _edge(character_id: str, method: str, **fields) -> SpeakerEdge:
    return SpeakerEdge(character_id=character_id, title=None, method=method, confidence=1.0, **fields)


def _utterance(utterance_id: str, paragraph_id: str, ordinal: int, *edges: SpeakerEdge) -> UtteranceRecord:
    return UtteranceRecord(id=utterance_id, paragraph_id=paragraph_id, ordinal=ordinal, text="Hi.", text_hash="abcd", edges=edges)


def _payload() -> dict:
    return {
        "paragraphs": [
            {"id": "p1", "text": "Mary spoke.", "mentions": ["c1"], "utterances": []},
            {"id": "p2", "text": "John left.", "mentions": [], "utterances": []},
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


def test_the_prompt_is_compact_aliased_json_from_least_to_most_changing() -> None:
    prompt = make_prompt(_utterance_payload(manual="c2", changed=True))

    expected = {
        "characters": {
            "C1": {"first_name": "Mary", "middle_names": [], "surname": "", "nicknames": [], "gender": "female"},
            "C2": {"first_name": "John", "middle_names": [], "surname": "Smith", "nicknames": ["Jack"], "gender": "male"},
        },
        "paragraphs": [
            {"id": "P1", "text": "Mary spoke.", "utterances": [{"id": "U1", "text": "Hi."}]},
            {"id": "P2", "text": "John left.", "utterances": []},
        ],
        "hints": {
            "mentions": {"P1": ["C1"]},
            "utterances": {"U1": {"deterministic_speaker": "C1", "manual_speaker": "C2", "changed_since_manual": True}},
        },
        "judge": ["P1", "P2"],
    }
    assert prompt == json.dumps(expected, ensure_ascii=False, separators=(",", ":"))


def test_the_instructions_are_not_part_of_the_input() -> None:
    assert "# Task" not in make_prompt(_payload())


def test_prompt_numbers_characters_in_list_order_and_quotes_in_reading_order() -> None:
    payload = _utterance_payload(manual="c2")
    payload["characters"] = {"c2": payload["characters"]["c2"], "c1": payload["characters"]["c1"]}
    payload["paragraphs"][1]["utterances"] = [
        {"id": "u-2", "text": "Bye.", "deterministic_speaker": None, "manual_speaker": None, "changed_since_manual": False}
    ]

    sent = json.loads(make_prompt(payload))

    assert list(sent["characters"]) == ["C1", "C2"]
    assert sent["characters"]["C1"]["first_name"] == "John"
    assert sent["hints"]["mentions"] == {"P1": ["C2"]}
    assert sent["paragraphs"][0]["utterances"] == [{"id": "U1", "text": "Hi."}]
    assert sent["paragraphs"][1]["utterances"] == [{"id": "U2", "text": "Bye."}]
    assert sent["hints"]["utterances"] == {
        "U1": {"deterministic_speaker": "C2", "manual_speaker": "C1", "changed_since_manual": False},
        "U2": {"deterministic_speaker": None, "manual_speaker": None, "changed_since_manual": False},
    }


def test_the_prompt_never_shows_a_real_id() -> None:
    prompt = make_prompt(_utterance_payload(manual="c2"))

    for real_id in ('"p1"', '"p2"', '"c1"', '"c2"', '"u-1"'):
        assert real_id not in prompt


def test_an_answer_in_real_ids_counts_as_unknown_ids() -> None:
    text = json.dumps(
        {
            "paragraphs": {"p1": {}, "P2": {"c2": 0.9}},
            "utterances": {"u-1": {"speaker_id": "C1", "confidence": 0.9}, "U1": {"speaker_id": "c1", "confidence": 0.9}},
        }
    )

    parsed = parse_response(text, _utterance_payload())

    assert parsed == ParsedAttribution(accepted={}, rejected=["p2"], missing=["p1"], utterances={})


def test_an_alias_the_prompt_did_not_use_counts_as_an_unknown_id() -> None:
    text = json.dumps({"paragraphs": {"P1": {"C3": 0.9}, "P2": {}}})

    parsed = parse_response(text, _payload())

    assert parsed == ParsedAttribution(accepted={"p2": {}}, rejected=["p1"], missing=[])


def test_parse_response_accepts_the_exact_shape() -> None:
    text = _as_answer(
        {
            "paragraphs": {
                "p1": {"c1": 1.0},
                "p2": {},
            }
        }
    )

    parsed = parse_response(text, _payload())

    assert parsed == ParsedAttribution(
        accepted={
            "p1": {"c1": 1.0},
            "p2": {},
        },
        rejected=[],
        missing=[],
    )


@pytest.mark.parametrize("language", ["json", ""])
def test_parse_response_accepts_a_json_code_fence(language: str) -> None:
    body = _as_answer({"paragraphs": {"p1": {}, "p2": {}}})
    text = f"```{language}\n{body}\n```"

    parsed = parse_response(text, _payload())

    assert parsed is not None
    assert parsed.accepted == {"p1": {}, "p2": {}}


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        _as_answer(["p1", "p2"]),
        _as_answer({"notes": "none"}),
        _as_answer({"paragraphs": [[], []]}),
    ],
)
def test_parse_response_rejects_an_answer_without_a_paragraphs_object(text: str) -> None:
    assert parse_response(text, _payload()) is None


@pytest.mark.parametrize(
    "bad_p1",
    [
        "not a list",
        ["c1"],
        [{"character_id": "c1", "confidence": 1.0}],
        {"missing": 1.0},
        {"c1": 2.0},
        {"c1": -0.1},
        {"c1": True},
        {"c1": "high"},
        {"c1": {"confidence": 0.9}},
    ],
)
def test_parse_response_rejects_only_the_paragraph_with_an_invalid_entry(bad_p1: object) -> None:
    good_p2 = {"c2": 0.9}
    text = _as_answer({"paragraphs": {"p1": bad_p1, "p2": good_p2}})

    parsed = parse_response(text, _payload())

    assert parsed == ParsedAttribution(accepted={"p2": good_p2}, rejected=["p1"], missing=[])


def test_parse_response_reports_a_paragraph_the_answer_left_out() -> None:
    parsed = parse_response(_as_answer({"paragraphs": {"p1": {}}}), _payload())

    assert parsed == ParsedAttribution(accepted={"p1": {}}, rejected=[], missing=["p2"])


def test_parse_response_ignores_invented_paragraph_ids_and_extra_top_level_keys() -> None:
    text = _as_answer({"paragraphs": {"p1": {}, "p2": {}, "p9": {}}, "notes": "none"})

    parsed = parse_response(text, _payload())

    assert parsed == ParsedAttribution(accepted={"p1": {}, "p2": {}}, rejected=[], missing=[])


def test_apply_response_leaves_a_paragraph_without_an_accepted_answer_unstamped() -> None:
    response = {"p2": {"c2": 0.9}}

    stamps = apply_response(response, {"p1": [], "p2": []}, _chapter().paragraphs)

    assert [stamp["paragraph_id"] for stamp in stamps] == ["p2"]


def test_apply_response_keeps_a_name_verdict_whatever_the_model_answers_for_it() -> None:
    response = {
        "p1": {"c1": 0.6, "c2": 0.9},
        "p2": {"c2": 0.4, "c1": 0.3},
    }
    existing = {
        "p1": [{"character_id": "c1", "method": "name", "confidence": 1.0}],
        "p2": [{"character_id": "c1", "method": "name", "confidence": 1.0}],
    }

    stamps = apply_response(response, existing, _chapter().paragraphs)

    assert stamps[0]["paragraph_id"] == "p1"
    assert stamps[0]["verdicts"] == [
        {"character_id": "c1", "method": "name", "confidence": 1.0},
        {"character_id": "c2", "method": "model", "confidence": 0.9},
    ]
    assert stamps[1]["paragraph_id"] == "p2"
    assert stamps[1]["verdicts"] == [{"character_id": "c1", "method": "name", "confidence": 1.0}]


def test_a_name_verdict_the_model_also_gives_survives_a_later_pass_that_omits_it() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.paragraph_verdicts.return_value = {"p1": [{"character_id": "c1", "method": "name", "confidence": 1.0}], "p2": []}
    first = _as_answer({"paragraphs": {"p1": {"c1": 0.9}, "p2": {}}})
    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=lambda _prompt: first,
    )
    written = {stamp["paragraph_id"]: stamp["verdicts"] for stamp in mentions_repo.stamp_many.call_args.args[0]}
    mentions_repo.paragraph_verdicts.return_value = written
    second = _as_answer({"paragraphs": {"p1": {}, "p2": {}}})

    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=lambda _prompt: second,
        force=True,
    )

    stamps = {stamp["paragraph_id"]: stamp["verdicts"] for stamp in mentions_repo.stamp_many.call_args.args[0]}
    assert stamps["p1"] == [{"character_id": "c1", "method": "name", "confidence": 1.0}]


def test_every_character_the_answer_lists_becomes_a_model_mention() -> None:
    response = {"p1": {}, "p2": {"c2": 0.8}}

    stamps = apply_response(response, {"p1": [], "p2": []}, _chapter().paragraphs)

    assert stamps[1]["verdicts"] == [{"character_id": "c2", "method": "model", "confidence": 0.8}]


def test_the_prompt_asks_for_no_roles_and_for_every_paragraph() -> None:
    prompt = ATTRIBUTION_PROMPT

    assert "roles" not in prompt
    assert '"PARAGRAPH_ID": {"CHARACTER_ID": 0.95}' in prompt
    assert "Include every paragraph ID listed in `judge` exactly once, and no other paragraph ID." in prompt
    assert "Give a speaker for each utterance in a paragraph listed in `judge`" in prompt
    assert "only physically present" in prompt


def test_the_prompt_lists_a_listener_only_when_the_words_refer_to_them() -> None:
    listed, left_out = ATTRIBUTION_PROMPT.split("Being spoken to is not enough.")

    assert "- spoken to;" not in listed
    assert 'every character included in "we", "us" or "they"' in listed
    assert "do not refer to the listener, so list the speaker only" in left_out
    assert "a character whose name is used for something else" in left_out


def _fixture():
    mentions_repo = MagicMock()
    chapter_repo = MagicMock()
    sentence_repo = MagicMock()
    chapter_repo.find_document_id.return_value = "d1"
    chapter_repo.load.return_value = _chapter()
    chapter_repo.list_characters.return_value = _characters()
    chapter_repo.character_descriptions.return_value = {}
    sentence_repo.list_utterances.return_value = [_utterance("u-1", "p1", 1, _edge("c2", "name"))]
    mentions_repo.paragraph_verdicts.return_value = {"p1": [], "p2": []}
    mentions_repo.paragraph_states.return_value = [
        {"id": "p1", "state": 3, "mentions": ["c1"], "index": 0},
        {"id": "p2", "state": 2, "mentions": [], "index": 1},
    ]
    return mentions_repo, chapter_repo, sentence_repo


def test_evaluate_writes_attribution_and_refreshes_the_rollup() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    answer = _as_answer({"paragraphs": {"p1": {"c1": 0.9}, "p2": {}}})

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
    mentions_repo.stamp_chapter.assert_called_once_with("c1", ["c1"], owner=_OWNER)


@pytest.mark.parametrize(
    ("answer", "complete"),
    [
        (_as_answer({"paragraphs": {"p1": {"c1": 0.9}, "p2": {}}}), True),
        (_as_answer({"paragraphs": {"p1": {"c1": 0.9}}}), False),
        ("not json", False),
    ],
)
def test_evaluate_says_whether_every_paragraph_was_judged(answer: str, complete: bool) -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()

    judged_all = evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=lambda _prompt: answer,
        force=True,
    )

    assert judged_all is complete


def test_evaluate_refreshes_markup_after_writing() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    answer = _as_answer({"paragraphs": {"p1": {"c1": 0.9}, "p2": {}}})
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
    mentions_repo.stamp_chapter.assert_not_called()
    refresh.assert_not_called()


def test_a_partly_invalid_answer_writes_only_the_accepted_paragraphs() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    answer = _as_answer(
        {
            "paragraphs": {
                "p1": {"c1": 2.0},
                "p2": {"c2": 0.9},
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
    refresh.assert_called_once_with("c1")


def test_a_partly_invalid_answer_logs_the_skipped_paragraphs_without_the_raw_answer(caplog: pytest.LogCaptureFixture) -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    raw_answer = _as_answer({"paragraphs": {"p1": {"nobody": 1.0}}})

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
    assert raw_answer not in caplog.text
    mentions_repo.stamp_many.assert_not_called()


def test_invalid_model_output_is_reported_without_its_text(caplog: pytest.LogCaptureFixture) -> None:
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
    assert "chapter 'Opening'" in caplog.text
    assert raw_answer not in caplog.text


def test_a_model_verdict_the_new_answer_omits_is_dropped_while_a_name_match_is_kept() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.paragraph_verdicts.return_value = {
        "p1": [{"character_id": "c1", "method": "name", "confidence": 1.0}],
        "p2": [{"character_id": "c1", "method": "model", "confidence": 1.0}],
    }
    answer = _as_answer({"paragraphs": {"p1": {}, "p2": {"c2": 0.9}}})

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


def test_the_model_is_told_only_the_name_matches_as_existing_mentions() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.paragraph_verdicts.return_value = {
        "p1": [
            {"character_id": "c1", "method": "name", "confidence": 1.0},
            {"character_id": "c2", "method": "model", "confidence": 1.0},
        ],
        "p2": [{"character_id": "c2", "method": "name", "confidence": 1.0}],
    }
    prompts: list[str] = []

    def complete(prompt: str) -> str:
        prompts.append(prompt)
        return _as_answer({"paragraphs": {"p1": {}, "p2": {}}})

    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=complete,
    )

    sent = json.loads(prompts[0])
    assert sent["hints"]["mentions"] == {"P1": ["C1"], "P2": ["C2"]}


def test_build_payload_lists_each_paragraphs_utterances_with_their_speakers() -> None:
    utterances = [
        _utterance("u-2", "p1", 2, _edge("unresolved", "unresolved")),
        _utterance("u-1", "p1", 1, _edge("c1", "name"), _edge("c2", "manual", text_changed=True), _edge("c2", "model")),
    ]

    payload = build_payload(_chapter(), _characters(), {}, utterances)

    assert payload["paragraphs"][0]["utterances"] == [
        {"id": "u-1", "text": "Hi.", "deterministic_speaker": "c1", "manual_speaker": "c2", "changed_since_manual": True},
        {"id": "u-2", "text": "Hi.", "deterministic_speaker": None, "manual_speaker": None, "changed_since_manual": False},
    ]
    assert payload["paragraphs"][1]["utterances"] == []


def test_prompt_explains_the_utterances_and_the_override_rule() -> None:
    prompt = ATTRIBUTION_PROMPT

    assert '"utterances"' in prompt
    assert "overrides_manual" in prompt
    assert "changed_since_manual" in prompt


def _utterance_payload(manual: str | None = None, changed: bool = False) -> dict:
    payload = _payload()
    payload["paragraphs"][0]["utterances"] = [
        {"id": "u-1", "text": "Hi.", "deterministic_speaker": "c1", "manual_speaker": manual, "changed_since_manual": changed}
    ]
    return payload


def test_parse_response_accepts_each_valid_utterance_answer_on_its_own() -> None:
    payload = _utterance_payload()
    payload["paragraphs"][1]["utterances"] = [
        {"id": "u-2", "text": "Bye.", "deterministic_speaker": None, "manual_speaker": None, "changed_since_manual": False}
    ]
    text = _as_answer(
        {
            "paragraphs": {"p1": {}, "p2": {}},
            "utterances": {
                "u-1": {"speaker_id": "c2", "confidence": 0.95, "overrides_manual": False, "reason": "John answers"},
                "u-2": {"speaker_id": "c-unknown", "confidence": 0.9},
                "u-invented": {"speaker_id": "c1", "confidence": 0.9},
            },
        }
    )

    parsed = parse_response(text, payload)

    assert parsed is not None
    assert parsed.utterances == {"u-1": {"speaker_id": "c2", "confidence": 0.95, "overrides_manual": False, "reason": "John answers"}}


@pytest.mark.parametrize(
    "answer",
    [
        {"speaker_id": "c1", "confidence": 1.5},
        {"speaker_id": "c1", "confidence": True},
        {"speaker_id": "c1", "confidence": 0.9, "overrides_manual": "yes"},
        {"speaker_id": "c1", "confidence": 0.9, "reason": 3},
        {"speaker_id": "c1", "confidence": 0.9, "mood": "calm"},
        {"confidence": 0.9},
    ],
)
def test_parse_response_refuses_a_malformed_utterance_answer(answer: dict) -> None:
    text = _as_answer({"paragraphs": {"p1": {}, "p2": {}}, "utterances": {"u-1": answer}})

    parsed = parse_response(text, _utterance_payload())

    assert parsed is not None and not parsed.utterances
    assert parsed.accepted == {"p1": {}, "p2": {}}


def test_parse_response_without_utterances_accepts_the_paragraphs() -> None:
    parsed = parse_response(_as_answer({"paragraphs": {"p1": {}, "p2": {}}, "utterances": []}), _utterance_payload())

    assert parsed is not None and not parsed.utterances and parsed.accepted == {"p1": {}, "p2": {}}


def _rows(payload: dict, **answer) -> list[dict]:
    return model_speaker_rows(payload, {"u-1": {"speaker_id": "c2", "confidence": 0.95, **answer}})


def test_a_speaker_without_a_correction_is_a_plain_model_verdict() -> None:
    assert _rows(_utterance_payload(), reason="John answers") == [
        {"utterance_id": "u-1", "character_id": "c2", "confidence": 0.95, "overrides_manual": False, "reason": "John answers"}
    ]


def test_an_override_without_a_correction_is_ignored() -> None:
    assert not _rows(_utterance_payload(), overrides_manual=True, reason="r")[0]["overrides_manual"]


def test_a_current_correction_is_never_overridden() -> None:
    row = _rows(_utterance_payload(manual="c1", changed=False), overrides_manual=True, reason="r")[0]

    assert row["character_id"] == "c2"
    assert not row["overrides_manual"]
    assert row["reason"] == "r"


def test_a_stale_correction_is_overridden_with_a_reason_and_high_confidence() -> None:
    row = _rows(_utterance_payload(manual="c1", changed=True), overrides_manual=True, reason="r")[0]

    assert row["overrides_manual"]


def test_a_stale_correction_stands_without_a_reason_or_below_0_9() -> None:
    payload = _utterance_payload(manual="c1", changed=True)

    assert not _rows(payload, overrides_manual=True)[0]["overrides_manual"]
    assert not _rows(payload, overrides_manual=True, reason="")[0]["overrides_manual"]
    assert not model_speaker_rows(payload, {"u-1": {"speaker_id": "c2", "confidence": 0.85, "overrides_manual": True, "reason": "r"}})[0][
        "overrides_manual"
    ]


def test_agreeing_with_a_correction_overrides_nothing() -> None:
    answer = {"speaker_id": "c2", "confidence": 0.95, "overrides_manual": True, "reason": "r"}
    rows = model_speaker_rows(_utterance_payload(manual="c2", changed=True), {"u-1": answer})

    assert not rows[0]["overrides_manual"]


def test_evaluate_writes_each_answered_utterances_model_speaker() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.paragraph_verdicts.return_value = {"p1": [], "p2": [{"character_id": "c1", "method": "name", "confidence": 1.0}]}
    answer = _as_answer(
        {
            "paragraphs": {"p1": {"c1": 0.9}, "p2": {}},
            "utterances": {"u-1": {"speaker_id": "c1", "confidence": 0.9, "reason": "Mary gives the order"}},
        }
    )

    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=lambda _prompt: answer,
    )

    sentence_repo.list_utterances.assert_called_with("c1", owner=_OWNER)
    sentence_repo.stamp_model_speakers.assert_called_once_with(
        [{"utterance_id": "u-1", "character_id": "c1", "confidence": 0.9, "overrides_manual": False, "reason": "Mary gives the order"}],
        owner=_OWNER,
    )


def test_an_override_at_exactly_0_9_confidence_stands() -> None:
    answer = {"speaker_id": "c2", "confidence": 0.9, "overrides_manual": True, "reason": "r"}
    rows = model_speaker_rows(_utterance_payload(manual="c1", changed=True), {"u-1": answer})

    assert rows[0]["overrides_manual"]


def test_the_default_model_calls_usage_belongs_to_the_owner_and_the_chapter(monkeypatch) -> None:
    from dockb.services import structured_attribution

    mentions_repo, chapter_repo, sentence_repo = _fixture()
    monkeypatch.setenv("OPENAI_API_KEY", "key-test")
    monkeypatch.setenv("DOCKB_ATTRIBUTION_MODEL", "gpt-attribution")
    calls: list[dict[str, Any]] = []

    def fake_complete(prompt: str, **options: Any) -> str:
        calls.append({"prompt": prompt, **options})
        return "not json"

    monkeypatch.setattr(structured_attribution, "openai_complete", fake_complete)

    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
    )

    assert [call["usage_context"] for call in calls] == [
        UsageContext(account_id=_OWNER, purpose=UsagePurpose.ATTRIBUTION, document_id="d1", chapter_id="c1")
    ]
    assert calls[0]["instructions"] == ATTRIBUTION_PROMPT
    assert calls[0]["model"] == "gpt-attribution"
    assert calls[0]["cache_key"] == "dockb-attribution-d1"
    assert calls[0]["timeout_seconds"] == 300.0
    assert "# Task" not in calls[0]["prompt"]


def test_an_id_outside_the_character_map_is_left_out_of_the_prompt() -> None:
    payload = _utterance_payload(manual="c-gone")
    payload["paragraphs"][0]["mentions"] = ["c1", "c-gone"]

    sent = json.loads(make_prompt(payload))

    assert sent["hints"]["mentions"] == {"P1": ["C1"]}
    assert sent["hints"]["utterances"]["U1"]["manual_speaker"] is None


def _complete_answer(_prompt: str) -> str:
    return _as_answer({"paragraphs": {"p1": {"c1": 0.9}, "p2": {}}})


def _run(mentions_repo, chapter_repo, sentence_repo, complete=_complete_answer, **options) -> None:
    evaluate_chapter_structured_attribution(
        "c1",
        owner=_OWNER,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
        complete=complete,
        **options,
    )


def _stored_hashes(mentions_repo) -> dict[str, str]:
    call = mentions_repo.stamp_attribution_hashes.call_args
    assert call.kwargs == {"owner": _OWNER}
    return dict(call.args[0])


def _fixture_with_hashes(stored: dict[str, str]):
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.attribution_hashes.return_value = stored
    return mentions_repo, chapter_repo, sentence_repo


def _hashes_after_a_first_pass() -> dict[str, str]:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_hashes({})
    _run(mentions_repo, chapter_repo, sentence_repo)
    return _stored_hashes(mentions_repo)


def test_a_first_pass_judges_every_paragraph_and_stores_each_accepted_hash() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_hashes({})
    prompts: list[str] = []

    def complete(prompt: str) -> str:
        prompts.append(prompt)
        return _complete_answer(prompt)

    _run(mentions_repo, chapter_repo, sentence_repo, complete=complete)

    assert json.loads(prompts[0])["judge"] == ["P1", "P2"]
    hashes = _stored_hashes(mentions_repo)
    assert set(hashes) == {"p1", "p2"} and all(len(value) == 64 for value in hashes.values())
    mentions_repo.attribution_hashes.assert_called_once_with("c1", owner=_OWNER)


def test_an_unchanged_chapter_calls_no_model_and_writes_nothing() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_hashes(_hashes_after_a_first_pass())
    complete = MagicMock(side_effect=AssertionError("an unchanged chapter must not reach the model"))
    refresh = MagicMock()

    _run(mentions_repo, chapter_repo, sentence_repo, complete=complete, refresh_markup=refresh)

    complete.assert_not_called()
    mentions_repo.stamp_many.assert_not_called()
    mentions_repo.stamp_attribution_hashes.assert_not_called()
    sentence_repo.stamp_model_speakers.assert_not_called()
    refresh.assert_not_called()


@pytest.mark.parametrize("pending_state", [1, 4])
def test_a_paragraph_without_a_verdict_is_judged_though_its_hash_is_unchanged(pending_state: int) -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_hashes(_hashes_after_a_first_pass())
    mentions_repo.paragraph_states.return_value = [
        {"id": "p1", "state": 3, "mentions": ["c1"], "index": 0},
        {"id": "p2", "state": pending_state, "mentions": [], "index": 1},
    ]
    prompts: list[str] = []

    def complete(prompt: str) -> str:
        prompts.append(prompt)
        return _complete_answer(prompt)

    _run(mentions_repo, chapter_repo, sentence_repo, complete=complete)

    assert json.loads(prompts[0])["judge"] == ["P2"]
    mentions_repo.paragraph_states.assert_any_call(_OWNER, chapter_id="c1")


def test_force_judges_every_paragraph_of_an_unchanged_chapter() -> None:
    hashes = _hashes_after_a_first_pass()
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_hashes(hashes)
    prompts: list[str] = []

    def complete(prompt: str) -> str:
        prompts.append(prompt)
        return _complete_answer(prompt)

    _run(mentions_repo, chapter_repo, sentence_repo, complete=complete, force=True)

    assert json.loads(prompts[0])["judge"] == ["P1", "P2"]
    assert _stored_hashes(mentions_repo) == hashes


def test_only_the_judged_paragraphs_are_written_and_hashed() -> None:
    hashes = _hashes_after_a_first_pass()
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_hashes({"p2": hashes["p2"]})
    window = MagicMock(return_value=["p1"])
    prompts: list[str] = []

    def complete(prompt: str) -> str:
        prompts.append(prompt)
        return _as_answer({"paragraphs": {"p1": {"c1": 0.9}, "p2": {"c2": 0.9}}})

    with patch("dockb.services.structured_attribution.paragraphs_to_judge", window):
        _run(mentions_repo, chapter_repo, sentence_repo, complete=complete)

    assert json.loads(prompts[0])["judge"] == ["P1"]
    assert [stamp["paragraph_id"] for stamp in mentions_repo.stamp_many.call_args.args[0]] == ["p1"]
    assert _stored_hashes(mentions_repo) == {"p1": hashes["p1"]}


def test_a_rejected_paragraph_stores_no_hash_so_the_next_save_judges_it_again() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_hashes({})

    _run(mentions_repo, chapter_repo, sentence_repo, complete=lambda _prompt: _as_answer({"paragraphs": {"p1": {"c1": 2.0}, "p2": {}}}))

    assert set(_stored_hashes(mentions_repo)) == {"p2"}


@pytest.mark.parametrize(
    "complete",
    [lambda _prompt: "not json", MagicMock(side_effect=RuntimeError("the model is down"))],
    ids=["an unparseable answer", "a failed call"],
)
def test_a_pass_without_an_answer_stores_no_hash(complete) -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_hashes({})

    _run(mentions_repo, chapter_repo, sentence_repo, complete=complete)

    mentions_repo.stamp_attribution_hashes.assert_not_called()


def test_the_prompt_ends_with_the_judged_paragraphs() -> None:
    sent = json.loads(make_prompt(_payload(), judged=["p2"]))

    assert list(sent) == ["characters", "paragraphs", "hints", "judge"]
    assert sent["judge"] == ["P2"]


def test_without_a_judged_list_every_paragraph_is_judged() -> None:
    assert json.loads(make_prompt(_payload()))["judge"] == ["P1", "P2"]


def test_the_answer_is_required_and_read_only_for_the_judged_paragraphs() -> None:
    payload = _utterance_payload()
    payload["paragraphs"][1]["utterances"] = [
        {"id": "u-2", "text": "Bye.", "deterministic_speaker": None, "manual_speaker": None, "changed_since_manual": False}
    ]
    text = _as_answer(
        {
            "paragraphs": {"p1": {"c1": 0.9}},
            "utterances": {"u-1": {"speaker_id": "c1", "confidence": 0.9}, "u-2": {"speaker_id": "c2", "confidence": 0.9}},
        }
    )

    parsed = parse_response(text, payload, judged=["p2"])

    expected_utterances = {"u-2": {"speaker_id": "c2", "confidence": 0.9}}
    assert parsed == ParsedAttribution(accepted={}, rejected=[], missing=["p2"], utterances=expected_utterances)


def _ids(count: int) -> list[str]:
    return [f"p{number}" for number in range(count)]


def test_paragraphs_without_a_stored_hash_are_all_judged() -> None:
    ids = _ids(3)

    assert paragraphs_to_judge(ids, {pid: "h" for pid in ids}, {}) == ids


def test_paragraphs_whose_hashes_all_match_are_not_judged() -> None:
    ids = _ids(3)
    hashes = {pid: "h" for pid in ids}

    assert not paragraphs_to_judge(ids, hashes, dict(hashes))


@pytest.mark.parametrize(
    ("changed", "judged"),
    [(5, [4, 5, 6, 7, 8]), (0, [0, 1, 2, 3]), (9, [8, 9])],
    ids=["middle", "first", "last"],
)
def test_a_changed_paragraph_is_judged_with_one_before_and_three_after(changed: int, judged: list[int]) -> None:
    ids = _ids(10)
    hashes = {pid: "h" for pid in ids}
    stored = dict(hashes, **{ids[changed]: "old"})

    assert paragraphs_to_judge(ids, hashes, stored) == [ids[index] for index in judged]


def test_overlapping_windows_judge_each_paragraph_once_in_reading_order() -> None:
    ids = _ids(10)
    hashes = {pid: "h" for pid in ids}
    stored = dict(hashes, p2="old", p4="old")

    assert paragraphs_to_judge(ids, hashes, stored) == ["p1", "p2", "p3", "p4", "p5", "p6", "p7"]


def _hash_of(payload: dict, paragraph_id: str, model: str = "gpt-4.1") -> str:
    return paragraph_hashes(payload, model)[paragraph_id]


def test_a_paragraphs_hash_follows_its_own_text_mentions_and_quotes() -> None:
    baseline = _utterance_payload()
    edited_text = _utterance_payload()
    edited_text["paragraphs"][0]["text"] = "Mary shouted."
    new_mention = _utterance_payload()
    new_mention["paragraphs"][0]["mentions"] = ["c1", "c2"]
    corrected = _utterance_payload(manual="c2")

    for changed in (edited_text, new_mention, corrected):
        assert _hash_of(changed, "p1") != _hash_of(baseline, "p1")


def test_a_paragraphs_hash_ignores_a_later_paragraphs_text() -> None:
    edited = _payload()
    edited["paragraphs"][1]["text"] = "John stayed."

    assert _hash_of(edited, "p1") == _hash_of(_payload(), "p1")


def test_inserting_a_paragraph_changes_the_hash_of_the_one_after_it() -> None:
    inserted = _payload()
    inserted["paragraphs"].insert(1, {"id": "p-new", "text": "Rain fell.", "mentions": [], "utterances": []})

    assert _hash_of(inserted, "p2") != _hash_of(_payload(), "p2")


def test_a_character_the_model_or_the_prompt_change_every_hash(monkeypatch) -> None:
    from dockb.services import structured_attribution

    renamed = _payload()
    renamed["characters"]["c2"] = dict(renamed["characters"]["c2"], nicknames=["Johnny"])
    baseline = _hash_of(_payload(), "p1")

    assert _hash_of(renamed, "p1") != baseline
    assert _hash_of(_payload(), "p1", model="gpt-4.1-mini") != baseline
    monkeypatch.setattr(structured_attribution, "ATTRIBUTION_PROMPT", structured_attribution.ATTRIBUTION_PROMPT + "\nBe brief.")
    assert _hash_of(_payload(), "p1") != baseline


def test_the_models_own_verdicts_do_not_change_the_hashes() -> None:
    first = _hashes_after_a_first_pass()
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_hashes({})
    mentions_repo.paragraph_verdicts.return_value = {"p1": [], "p2": [{"character_id": "c2", "method": "model", "confidence": 0.7}]}

    _run(mentions_repo, chapter_repo, sentence_repo)

    assert _stored_hashes(mentions_repo) == first


def test_the_attribution_model_setting_changes_the_hashes_and_the_judge_model_does_not(monkeypatch) -> None:
    monkeypatch.delenv("DOCKB_ATTRIBUTION_MODEL", raising=False)
    monkeypatch.delenv("DOCKB_MENTION_JUDGE_MODEL", raising=False)
    baseline = _hashes_after_a_first_pass()

    monkeypatch.setenv("DOCKB_MENTION_JUDGE_MODEL", "gpt-judge")
    assert _hashes_after_a_first_pass() == baseline
    monkeypatch.setenv("DOCKB_ATTRIBUTION_MODEL", "gpt-attribution")
    assert _hashes_after_a_first_pass() != baseline


def _fixture_with_a_quote_in_each_paragraph():
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_hashes({})
    sentence_repo.list_utterances.return_value = [
        _utterance("u-1", "p1", 1, _edge("c1", "name")),
        _utterance("u-2", "p2", 2, _edge("c2", "name")),
    ]
    return mentions_repo, chapter_repo, sentence_repo


def _answer_after(change):
    """A model call during which *change* happens to the chapter."""

    def complete(_prompt: str) -> str:
        change()
        return json.dumps(
            {
                "paragraphs": {"P1": {"C1": 0.9}, "P2": {"C2": 0.9}},
                "utterances": {"U1": {"speaker_id": "C1", "confidence": 0.9}, "U2": {"speaker_id": "C2", "confidence": 0.9}},
            }
        )

    return complete


def _assert_only_the_second_paragraph_was_written(mentions_repo, sentence_repo) -> None:
    assert [stamp["paragraph_id"] for stamp in mentions_repo.stamp_many.call_args.args[0]] == ["p2"]
    assert list(_stored_hashes(mentions_repo)) == ["p2"]
    assert [row["utterance_id"] for row in sentence_repo.stamp_model_speakers.call_args.args[0]] == ["u-2"]


def test_the_answer_for_a_paragraph_edited_during_the_call_is_discarded() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_a_quote_in_each_paragraph()
    edited = Chapter(id="c1", title="Opening", category="Chapter", state=DataState.SYNC)
    edited.paragraphs.append(_paragraph("p1", "Anne spoke.", dialogue=True))
    edited.paragraphs.append(_paragraph("p2", "John left."))

    _run(
        mentions_repo,
        chapter_repo,
        sentence_repo,
        complete=_answer_after(lambda: setattr(chapter_repo.load, "return_value", edited)),
    )

    _assert_only_the_second_paragraph_was_written(mentions_repo, sentence_repo)


def test_the_answer_for_a_paragraph_whose_name_matches_changed_during_the_call_is_discarded() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_a_quote_in_each_paragraph()
    rematched = {"p1": [{"character_id": "c2", "method": "name", "confidence": 1.0}], "p2": []}

    _run(
        mentions_repo,
        chapter_repo,
        sentence_repo,
        complete=_answer_after(lambda: setattr(mentions_repo.paragraph_verdicts, "return_value", rematched)),
    )

    _assert_only_the_second_paragraph_was_written(mentions_repo, sentence_repo)


def test_a_chapter_deleted_during_the_call_is_not_written() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_a_quote_in_each_paragraph()
    refresh = MagicMock()

    _run(
        mentions_repo,
        chapter_repo,
        sentence_repo,
        complete=_answer_after(lambda: setattr(chapter_repo.load, "return_value", None)),
        refresh_markup=refresh,
    )

    mentions_repo.stamp_many.assert_not_called()
    sentence_repo.stamp_model_speakers.assert_not_called()
    refresh.assert_not_called()


@pytest.mark.parametrize("speaker_unknown", [False, True])
def test_build_payload_leaves_out_a_quote_the_writer_gave_to_nobody(speaker_unknown: bool) -> None:
    nobody = SpeakerEdge(character_id="unresolved", title=None, method="manual", confidence=1.0, speaker_unknown=speaker_unknown)
    mary = SpeakerEdge(character_id="c1", title="Mary", method="name", confidence=1.0)
    sign = UtteranceRecord(id="u-1", paragraph_id="p1", ordinal=1, text="Exit", text_hash="aaaa", edges=(mary, nobody))
    speech = UtteranceRecord(id="u-2", paragraph_id="p1", ordinal=2, text="Hi.", text_hash="bbbb", edges=(mary,))

    payload = build_payload(_chapter(), _characters(), {}, [sign, speech])

    assert [utterance["id"] for utterance in payload["paragraphs"][0]["utterances"]] == ["u-2"]


def test_build_payload_gives_each_character_its_role_and_occupation_when_known() -> None:
    descriptions = {"c2": {"role": "Police mate of Tobi’s", "occupation": "Police Sergeant"}, "c1": {"role": "Narrator"}}

    payload = build_payload(_chapter(), _characters(), {}, descriptions=descriptions)

    assert payload["characters"]["c1"]["role"] == "Narrator"
    assert "occupation" not in payload["characters"]["c1"]
    assert payload["characters"]["c2"]["role"] == "Police mate of Tobi’s"
    assert payload["characters"]["c2"]["occupation"] == "Police Sergeant"


def test_build_payload_leaves_role_and_occupation_out_without_descriptions() -> None:
    payload = build_payload(_chapter(), _characters(), {})

    assert "role" not in payload["characters"]["c1"]
    assert "occupation" not in payload["characters"]["c2"]


def test_the_prompt_shows_each_characters_role_and_occupation() -> None:
    payload = _payload()
    payload["characters"]["c2"]["occupation"] = "Police Sergeant"

    sent = json.loads(make_prompt(payload))

    assert sent["characters"]["C2"]["occupation"] == "Police Sergeant"


def test_the_prompt_tells_the_model_to_use_role_and_occupation_for_descriptions() -> None:
    assert "`role`" in ATTRIBUTION_PROMPT
    assert "`occupation`" in ATTRIBUTION_PROMPT
    assert "the sergeant" in ATTRIBUTION_PROMPT


def test_a_changed_occupation_changes_every_paragraph_hash() -> None:
    payload = _payload()
    before = paragraph_hashes(payload, "m")
    payload["characters"]["c2"]["occupation"] = "Police Sergeant"

    after = paragraph_hashes(payload, "m")

    assert all(after[paragraph_id] != old_hash for paragraph_id, old_hash in before.items())


def test_evaluate_reads_the_characters_descriptions_for_the_document() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    chapter_repo.character_descriptions.return_value = {"c2": {"occupation": "Police Sergeant"}}
    prompts: list[str] = []

    def complete(prompt: str) -> str:
        prompts.append(prompt)
        return _complete_answer(prompt)

    _run(mentions_repo, chapter_repo, sentence_repo, complete=complete)

    chapter_repo.character_descriptions.assert_called_with("d1", _OWNER)
    assert json.loads(prompts[0])["characters"]["C2"]["occupation"] == "Police Sergeant"


def _speaker_answer(speaker_id: str) -> str:
    return _as_answer(
        {
            "paragraphs": {"p1": {}, "p2": {}},
            "utterances": {"u-1": {"speaker_id": speaker_id, "confidence": 0.95}},
        }
    )


def _fixture_with_an_unnamed_john():
    """A chapter whose only quote has an unresolved rule-based speaker, where only Mary is named."""
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    sentence_repo.list_utterances.return_value = [_utterance("u-1", "p1", 1, _edge("unresolved", "unresolved"))]
    mentions_repo.paragraph_verdicts.return_value = {
        "p1": [],
        "p2": [{"character_id": "c1", "method": "name", "confidence": 1.0}],
    }
    return mentions_repo, chapter_repo, sentence_repo


def test_a_model_speaker_nobody_names_in_the_chapter_is_refused() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_an_unnamed_john()

    _run(mentions_repo, chapter_repo, sentence_repo, complete=lambda _prompt: _speaker_answer("c2"))

    sentence_repo.stamp_model_speakers.assert_not_called()


def test_a_refused_model_speaker_clears_the_quotes_previous_model_speaker() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_an_unnamed_john()

    _run(mentions_repo, chapter_repo, sentence_repo, complete=lambda _prompt: _speaker_answer("c2"))

    sentence_repo.clear_model_speakers.assert_called_once_with(["u-1"], owner=_OWNER)


def test_a_refused_model_speaker_is_logged(caplog) -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_an_unnamed_john()

    with caplog.at_level(logging.INFO, logger="dockb.services.structured_attribution"):
        _run(mentions_repo, chapter_repo, sentence_repo, complete=lambda _prompt: _speaker_answer("c2"))

    assert "u-1" in caplog.text
    assert "John" in caplog.text


def test_a_model_speaker_named_elsewhere_in_the_chapter_is_kept() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_an_unnamed_john()

    _run(mentions_repo, chapter_repo, sentence_repo, complete=lambda _prompt: _speaker_answer("c1"))

    rows = sentence_repo.stamp_model_speakers.call_args.args[0]
    assert [row["character_id"] for row in rows] == ["c1"]
    sentence_repo.clear_model_speakers.assert_not_called()


@pytest.mark.parametrize("method", ["name", "gender", "manual"])
def test_a_model_speaker_the_quote_already_gives_is_kept(method: str) -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_an_unnamed_john()
    sentence_repo.list_utterances.return_value = [_utterance("u-1", "p1", 1, _edge("c2", method))]

    _run(mentions_repo, chapter_repo, sentence_repo, complete=lambda _prompt: _speaker_answer("c2"))

    rows = sentence_repo.stamp_model_speakers.call_args.args[0]
    assert [row["character_id"] for row in rows] == ["c2"]


def test_a_model_speaker_who_is_the_chapters_point_of_view_is_kept() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_an_unnamed_john()
    narrated = _chapter()
    narrated.pov = "c2"
    chapter_repo.load.return_value = narrated

    _run(mentions_repo, chapter_repo, sentence_repo, complete=lambda _prompt: _speaker_answer("c2"))

    rows = sentence_repo.stamp_model_speakers.call_args.args[0]
    assert [row["character_id"] for row in rows] == ["c2"]


def _speaker_answer_with_mentions(speaker_id: str, mentions: dict[str, dict[str, float]]) -> str:
    utterances = {"u-1": {"speaker_id": speaker_id, "confidence": 0.95}}
    return _as_answer({"paragraphs": {"p1": {}, "p2": {}, **mentions}, "utterances": utterances})


def _stamped_mentions(mentions_repo) -> dict[str, set[str]]:
    stamps = mentions_repo.stamp_many.call_args.args[0]
    return {stamp["paragraph_id"]: {verdict["character_id"] for verdict in stamp["verdicts"]} for stamp in stamps}


def test_a_stored_model_mention_in_another_paragraph_names_the_speaker() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_an_unnamed_john()
    mentions_repo.paragraph_verdicts.return_value = {
        "p1": [],
        "p2": [{"character_id": "c2", "method": "model", "confidence": 0.9}],
    }

    _run(mentions_repo, chapter_repo, sentence_repo, complete=lambda _prompt: _speaker_answer("c2"))

    rows = sentence_repo.stamp_model_speakers.call_args.args[0]
    assert [row["character_id"] for row in rows] == ["c2"]


def test_a_stored_model_mention_in_the_paragraph_where_the_answer_has_them_speak_does_not_name_them() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_an_unnamed_john()
    mentions_repo.paragraph_verdicts.return_value = {
        "p1": [{"character_id": "c2", "method": "model", "confidence": 0.95}],
        "p2": [],
    }

    _run(mentions_repo, chapter_repo, sentence_repo, complete=lambda _prompt: _speaker_answer("c2"))

    sentence_repo.stamp_model_speakers.assert_not_called()


def test_a_name_mention_in_the_paragraph_where_the_answer_has_them_speak_names_them() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_an_unnamed_john()
    mentions_repo.paragraph_verdicts.return_value = {
        "p1": [{"character_id": "c2", "method": "name", "confidence": 1.0}],
        "p2": [],
    }

    _run(mentions_repo, chapter_repo, sentence_repo, complete=lambda _prompt: _speaker_answer("c2"))

    rows = sentence_repo.stamp_model_speakers.call_args.args[0]
    assert [row["character_id"] for row in rows] == ["c2"]


def test_the_answers_own_mention_in_another_paragraph_names_the_speaker() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_an_unnamed_john()

    _run(
        mentions_repo,
        chapter_repo,
        sentence_repo,
        complete=lambda _prompt: _speaker_answer_with_mentions("c2", {"p2": {"c2": 0.9}}),
    )

    rows = sentence_repo.stamp_model_speakers.call_args.args[0]
    assert [row["character_id"] for row in rows] == ["c2"]


def test_the_answers_own_mention_where_it_has_them_speak_does_not_name_them_and_is_not_stamped() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_an_unnamed_john()

    _run(
        mentions_repo,
        chapter_repo,
        sentence_repo,
        complete=lambda _prompt: _speaker_answer_with_mentions("c2", {"p1": {"c2": 0.9, "c1": 0.9}}),
    )

    sentence_repo.stamp_model_speakers.assert_not_called()
    assert _stamped_mentions(mentions_repo)["p1"] == {"c1"}


def test_a_refused_speaker_keeps_a_mention_the_paragraph_already_had() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_an_unnamed_john()
    mentions_repo.paragraph_verdicts.return_value = {
        "p1": [{"character_id": "c2", "method": "model", "confidence": 0.95}],
        "p2": [],
    }

    _run(
        mentions_repo,
        chapter_repo,
        sentence_repo,
        complete=lambda _prompt: _speaker_answer_with_mentions("c2", {"p1": {"c2": 0.9}}),
    )

    sentence_repo.stamp_model_speakers.assert_not_called()
    assert _stamped_mentions(mentions_repo)["p1"] == {"c2"}


def test_the_raw_model_answer_is_not_logged_even_at_debug_level(caplog) -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    answer = _complete_answer("")

    with caplog.at_level(logging.DEBUG):
        _run(mentions_repo, chapter_repo, sentence_repo)

    assert answer not in caplog.text


def test_a_rejected_pronoun_answer_is_reported_without_its_text(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    module = "dockb.services.structured_attribution"
    monkeypatch.setattr(f"{module}.list_pronouns", lambda _chapter: [SimpleNamespace(paragraph_id="p2")])
    monkeypatch.setattr(f"{module}.pronoun_question", lambda *_: "a question")
    mentions_repo, chapter_repo, sentence_repo = _fixture()

    with caplog.at_level(logging.DEBUG):
        _run(mentions_repo, chapter_repo, sentence_repo, complete_pronouns=lambda _prompt: "John left the harbour.")

    assert "The pronoun answer for chapter 'Opening' had no pronouns object" in caplog.text
    assert "harbour" not in caplog.text


_NAMED = [{"character_id": "c1", "method": "name", "confidence": 1.0}]


def _judge_named_paragraph(answer: dict, **options):
    """Run a pass over a first paragraph whose stored name match is c1, and return its stamp and the repositories."""
    repos = _fixture_with_hashes(options.pop("stored", {}))
    repos[0].paragraph_verdicts.return_value = {"p1": options.pop("verdicts", _NAMED), "p2": []}
    _run(*repos, complete=lambda _prompt: json.dumps(answer), **options)
    stamps = repos[0].stamp_many.call_args.args[0] if repos[0].stamp_many.called else []
    return next((stamp for stamp in stamps if stamp["paragraph_id"] == "p1"), None), repos


def test_a_name_the_model_says_means_something_else_is_no_mention_and_no_link() -> None:
    stamp, _repos_used = _judge_named_paragraph({"paragraphs": {"P1": {"C1": 0}, "P2": {}}})

    assert stamp["verdicts"] == []
    assert stamp["names"] == []


@pytest.mark.parametrize("answer", [{}, {"C1": 0.01}, {"C1": 0.3}])
def test_a_name_match_stays_unless_the_model_says_outright_that_it_means_something_else(answer: dict) -> None:
    stamp, _repos_used = _judge_named_paragraph({"paragraphs": {"P1": answer, "P2": {}}})

    assert stamp["verdicts"] == _NAMED


def test_a_name_match_stays_when_the_same_answer_has_the_character_speak_there() -> None:
    answer = {"paragraphs": {"P1": {"C1": 0}, "P2": {}}, "utterances": {"U1": {"speaker_id": "C1", "confidence": 0.9}}}

    stamp, _repos_used = _judge_named_paragraph(answer)

    assert stamp["verdicts"] == _NAMED


def test_a_dropped_name_match_is_judged_again_only_if_the_name_rules_find_it_again() -> None:
    answer = {"paragraphs": {"P1": {"C1": 0}, "P2": {}}}
    _stamp, repos = _judge_named_paragraph(answer)
    stored = _stored_hashes(repos[0])

    settled, _repos_used = _judge_named_paragraph(answer, stored=stored, verdicts=[])
    found_again, _repos_used = _judge_named_paragraph(answer, stored=stored)

    assert settled is None
    assert found_again is not None and found_again["verdicts"] == []


def test_a_dropped_name_match_does_not_make_the_character_a_possible_speaker() -> None:
    answer = {
        "paragraphs": {"P1": {"C1": 0}, "P2": {}},
        "utterances": {"U2": {"speaker_id": "C1", "confidence": 0.9}},
    }
    mentions_repo, chapter_repo, sentence_repo = _fixture_with_hashes({})
    mentions_repo.paragraph_verdicts.return_value = {"p1": _NAMED, "p2": []}
    sentence_repo.list_utterances.return_value = [_utterance("u-1", "p1", 1), _utterance("u-2", "p2", 2)]

    _run(mentions_repo, chapter_repo, sentence_repo, complete=lambda _prompt: json.dumps(answer))

    sentence_repo.clear_model_speakers.assert_called_once_with(["u-2"], owner=_OWNER)


def test_the_prompt_asks_for_zero_when_a_hinted_name_means_something_else() -> None:
    assert "give that character exactly 0" in ATTRIBUTION_PROMPT
