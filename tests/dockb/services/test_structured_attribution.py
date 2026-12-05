"""Structured whole-chapter character attribution tests."""

import json
import logging
from unittest.mock import MagicMock

import pytest

from dockb.models.base import DataState
from dockb.models.chapter import Chapter
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.utterance import SpeakerEdge, UtteranceRecord
from dockb.services.structured_attribution import (
    ATTRIBUTION_PROMPT,
    ParsedAttribution,
    apply_response,
    build_payload,
    evaluate_chapter_structured_attribution,
    make_prompt,
    model_speaker_rows,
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

    stamps = apply_response(_payload(), response, {"p1": [], "p2": []}, _chapter().paragraphs)

    assert [stamp["paragraph_id"] for stamp in stamps] == ["p2"]


def test_apply_response_floors_the_confidence_of_an_existing_mention() -> None:
    payload = _payload()
    payload["paragraphs"][1]["mentions"] = ["c1"]
    response = {
        "p1": {"c1": 0.6, "c2": 0.9},
        "p2": {"c2": 0.4, "c1": 0.3},
    }
    existing = {
        "p1": [{"character_id": "c1", "method": "name", "confidence": 1.0}],
        "p2": [{"character_id": "c1", "method": "model", "confidence": 0.8}],
    }

    stamps = apply_response(payload, response, existing, _chapter().paragraphs)

    assert stamps[0]["paragraph_id"] == "p1"
    assert stamps[0]["verdicts"] == [
        {"character_id": "c1", "method": "model", "confidence": 0.75},
        {"character_id": "c2", "method": "model", "confidence": 0.9},
    ]
    assert stamps[1]["paragraph_id"] == "p2"
    assert stamps[1]["verdicts"] == [{"character_id": "c1", "method": "model", "confidence": 0.5}]


def test_every_character_the_answer_lists_becomes_a_model_mention() -> None:
    response = {"p1": {}, "p2": {"c2": 0.8}}

    stamps = apply_response(_payload(), response, {"p1": [], "p2": []}, _chapter().paragraphs)

    assert stamps[1]["verdicts"] == [{"character_id": "c2", "method": "model", "confidence": 0.8}]


def test_the_prompt_asks_for_no_roles_and_for_every_paragraph() -> None:
    prompt = ATTRIBUTION_PROMPT

    assert "roles" not in prompt
    assert '"PARAGRAPH_ID": {"CHARACTER_ID": 0.95}' in prompt
    assert "Include every paragraph ID exactly once" in prompt
    assert "only physically present" in prompt


def _fixture():
    mentions_repo = MagicMock()
    chapter_repo = MagicMock()
    sentence_repo = MagicMock()
    chapter_repo.find_document_id.return_value = "d1"
    chapter_repo.load.return_value = _chapter()
    chapter_repo.list_characters.return_value = _characters()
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


def test_a_partly_invalid_answer_logs_the_skipped_paragraphs_and_the_raw_answer(caplog: pytest.LogCaptureFixture) -> None:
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

    sentence_repo.list_utterances.assert_called_once_with("c1", owner=_OWNER)
    sentence_repo.stamp_model_speakers.assert_called_once_with(
        [{"utterance_id": "u-1", "character_id": "c1", "confidence": 0.9, "overrides_manual": False, "reason": "Mary gives the order"}],
        owner=_OWNER,
    )


def test_an_override_at_exactly_0_9_confidence_stands() -> None:
    answer = {"speaker_id": "c2", "confidence": 0.9, "overrides_manual": True, "reason": "r"}
    rows = model_speaker_rows(_utterance_payload(manual="c1", changed=True), {"u-1": answer})

    assert rows[0]["overrides_manual"]


def test_the_default_model_call_logs_its_usage_as_attribution_of_the_chapter(monkeypatch) -> None:
    from dockb.services import structured_attribution

    mentions_repo, chapter_repo, sentence_repo = _fixture()
    monkeypatch.setenv("OPENAI_API_KEY", "key-test")
    calls: list[dict[str, str]] = []

    def fake_complete(prompt: str, **options: str) -> str:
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

    assert [call["purpose"] for call in calls] == ["attribution chapter c1"]
    assert calls[0]["instructions"] == ATTRIBUTION_PROMPT
    assert calls[0]["cache_key"] == "dockb-attribution-d1"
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


def _stored_fingerprint(mentions_repo) -> str:
    call = mentions_repo.stamp_attribution_fingerprint.call_args
    assert call.args[0] == "c1" and call.kwargs == {"owner": _OWNER}
    return str(call.args[1])


def test_a_complete_answer_stores_the_chapters_fingerprint() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.attribution_fingerprint.return_value = None

    _run(mentions_repo, chapter_repo, sentence_repo)

    fingerprint = _stored_fingerprint(mentions_repo)
    assert len(fingerprint) == 64 and int(fingerprint, 16) >= 0
    mentions_repo.attribution_fingerprint.assert_called_once_with("c1", owner=_OWNER)


def test_an_unchanged_chapter_calls_no_model_and_writes_nothing() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.attribution_fingerprint.return_value = None
    _run(mentions_repo, chapter_repo, sentence_repo)
    unchanged = _fixture()
    unchanged[0].attribution_fingerprint.return_value = _stored_fingerprint(mentions_repo)
    complete = MagicMock(side_effect=AssertionError("an unchanged chapter must not reach the model"))
    refresh = MagicMock()

    _run(*unchanged, complete=complete, refresh_markup=refresh)

    complete.assert_not_called()
    unchanged[0].stamp_many.assert_not_called()
    unchanged[0].stamp_attribution_fingerprint.assert_not_called()
    unchanged[2].stamp_model_speakers.assert_not_called()
    refresh.assert_not_called()


def test_force_calls_the_model_for_an_unchanged_chapter_and_stores_its_fingerprint() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.attribution_fingerprint.return_value = None
    _run(mentions_repo, chapter_repo, sentence_repo)
    fingerprint = _stored_fingerprint(mentions_repo)
    unchanged = _fixture()
    unchanged[0].attribution_fingerprint.return_value = fingerprint
    complete = MagicMock(side_effect=_complete_answer)

    _run(*unchanged, complete=complete, force=True)

    complete.assert_called_once()
    assert _stored_fingerprint(unchanged[0]) == fingerprint


def test_a_different_fingerprint_calls_the_model() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.attribution_fingerprint.return_value = "0" * 64
    complete = MagicMock(side_effect=_complete_answer)

    _run(mentions_repo, chapter_repo, sentence_repo, complete=complete)

    complete.assert_called_once()


@pytest.mark.parametrize(
    "answer",
    [
        _as_answer({"paragraphs": {"p1": {"c1": 2.0}, "p2": {}}}),
        _as_answer({"paragraphs": {"p1": {"c1": 0.9}}}),
        "not json",
    ],
    ids=["a rejected paragraph", "a missing paragraph", "an unparseable answer"],
)
def test_an_incomplete_answer_stores_no_fingerprint(answer: str) -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.attribution_fingerprint.return_value = None

    _run(mentions_repo, chapter_repo, sentence_repo, complete=lambda _prompt: answer)

    mentions_repo.stamp_attribution_fingerprint.assert_not_called()


def test_a_failed_model_call_stores_no_fingerprint() -> None:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.attribution_fingerprint.return_value = None

    _run(mentions_repo, chapter_repo, sentence_repo, complete=MagicMock(side_effect=RuntimeError("the model is down")))

    mentions_repo.stamp_attribution_fingerprint.assert_not_called()


def _fingerprint_of_a_run(**fixture_changes) -> str:
    mentions_repo, chapter_repo, sentence_repo = _fixture()
    mentions_repo.attribution_fingerprint.return_value = None
    if "verdicts" in fixture_changes:
        mentions_repo.paragraph_verdicts.return_value = fixture_changes["verdicts"]
    if "chapter" in fixture_changes:
        chapter_repo.load.return_value = fixture_changes["chapter"]
    if "utterances" in fixture_changes:
        sentence_repo.list_utterances.return_value = fixture_changes["utterances"]
    if "characters" in fixture_changes:
        chapter_repo.list_characters.return_value = fixture_changes["characters"]
    _run(mentions_repo, chapter_repo, sentence_repo)
    return _stored_fingerprint(mentions_repo)


def test_the_models_own_verdicts_do_not_change_the_fingerprint() -> None:
    with_a_model_guess = {"p1": [], "p2": [{"character_id": "c2", "method": "model", "confidence": 0.7}]}

    assert _fingerprint_of_a_run(verdicts=with_a_model_guess) == _fingerprint_of_a_run()


def test_a_name_match_or_a_text_change_changes_the_fingerprint() -> None:
    with_a_name_match = {"p1": [], "p2": [{"character_id": "c2", "method": "name", "confidence": 1.0}]}
    edited = Chapter(id="c1", title="Opening", category="Chapter", state=DataState.SYNC)
    edited.paragraphs.append(_paragraph("p1", "Mary spoke.", dialogue=True))
    edited.paragraphs.append(_paragraph("p2", "John stayed."))

    baseline = _fingerprint_of_a_run()

    assert _fingerprint_of_a_run(verdicts=with_a_name_match) != baseline
    assert _fingerprint_of_a_run(chapter=edited) != baseline


def test_a_different_model_changes_the_fingerprint(monkeypatch) -> None:
    monkeypatch.setenv("DOCKB_MENTIONS_MODEL", "gpt-4.1")
    first = _fingerprint_of_a_run()
    monkeypatch.setenv("DOCKB_MENTIONS_MODEL", "gpt-4.1-mini")

    assert _fingerprint_of_a_run() != first


def test_a_different_prompt_changes_the_fingerprint(monkeypatch) -> None:
    from dockb.services import structured_attribution

    first = _fingerprint_of_a_run()
    monkeypatch.setattr(structured_attribution, "ATTRIBUTION_PROMPT", structured_attribution.ATTRIBUTION_PROMPT + "\nBe brief.")

    assert _fingerprint_of_a_run() != first


def test_a_quotes_speaker_or_a_characters_names_change_the_fingerprint() -> None:
    corrected = [_utterance("u-1", "p1", 1, _edge("c2", "name"), _edge("c1", "manual"))]
    renamed = _characters()
    renamed[1].nicknames = ["Johnny"]

    baseline = _fingerprint_of_a_run()

    assert _fingerprint_of_a_run(utterances=corrected) != baseline
    assert _fingerprint_of_a_run(characters=renamed) != baseline
