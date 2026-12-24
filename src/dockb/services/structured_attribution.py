"""Whole-chapter structured character attribution."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from functools import partial
from typing import Any

from dockb.infrastructure.accounts.model_usage import UsagePurpose
from dockb.models.chapter import Chapter
from dockb.models.paragraph import Paragraph
from dockb.models.utterance import UtteranceRecord
from dockb.services.mentions import (
    MarkupRefresh,
    attribution_model,
    openai_complete,
    paragraph_names,
    parse_json_reply,
    pending_paragraph_ids,
    refresh_chapter_rollup,
)
from dockb.services.openai_usage import UsageContext
from dockb.services.pronoun_attribution import OTHER, PRONOUN_PROMPT, list_pronouns, marked_texts, pronoun_question, read_referents

logger = logging.getLogger(__name__)

_KEY_ENV_VAR = "OPENAI_API_KEY"

# The answer lists every paragraph of the chapter, so a long chapter takes minutes.
_ATTRIBUTION_TIMEOUT_SECONDS = 300.0

ATTRIBUTION_PROMPT = """# Task: Character Identification and Attribution

You are an expert literary text analysis system. Your task is to identify characters
mentioned, referred to, inferred, or speaking within each paragraph of a novel.

You will receive one JSON object with three members:

1. `characters`: An object indexed by character ID. Each value contains:
   - `first_name`
   - `middle_names`
   - `surname`
   - `nicknames`
   - `gender`

2. `paragraphs`: An ordered array of paragraph objects, each containing:
   - `id`: Unique paragraph identifier.
   - `text`: The complete text of the paragraph. A third-person singular pronoun is followed in braces by the
     ID of the character it refers to, as in "She{C4}", or by {other} when it refers to a person who is not in
     the character database. The braces are not part of the text.
   - `utterances`: An ordered array of the quotes that start in the paragraph. A quote
     continued from an earlier paragraph appears only in the paragraph where it starts.
     Each contains:
     - `id`: Unique utterance identifier.
     - `text`: The words between the quotation marks.

3. `hints`: What simpler methods already found, containing:
   - `mentions`: An object from paragraph ID to the character IDs previously identified as
     explicitly mentioned in that paragraph. A paragraph with none is left out.
   - `utterances`: An object from utterance ID to:
     - `deterministic_speaker`: The character ID a simple rule found from the speech tag
       nearest the quote, or null. It can be wrong, for example when a name in the tag is
       the person spoken to.
     - `manual_speaker`: The character ID the author chose for this quote, or null.
     - `changed_since_manual`: true when the quote's words have changed since the author chose `manual_speaker`.

4. `judge`: The paragraph IDs to answer for, in reading order. The other paragraphs are
   context only.

Your task is to analyse the entire chapter, using every paragraph as context, and return
the character associations for each paragraph listed in `judge`.

## 1. Character identification

Identify characters using:
- Full names.
- First names.
- Middle names.
- Surnames.
- Nicknames.
- Pronouns referring to characters.
- Descriptive references to characters, such as "the old man", "the stranger", or "the prisoner".

Use the supplied character database as the authoritative list of known characters.

A character may have a `role` and an `occupation`, taken from the writer's notes. Use them
to resolve descriptive references such as "the sergeant" or "the constable", and to tell
which character a title such as "Sergeant Gary" names.

Do not invent character IDs or introduce characters that are not in the supplied database.

Do not assume that two characters are the same person merely because they share a first name, surname, nickname, or gender.

## 2. Pronoun and reference resolution

Resolve pronouns and indirect references to their most likely character.

Consider:
- Grammatical gender.
- Singular or plural agreement.
- Grammatical role.
- Proximity to the pronoun.
- Previous references in the chapter.
- Sentence and paragraph context.
- Narrative continuity.
- The current scene and its participants.

Use the entire chapter as context, not just the paragraph currently being analysed.

Do not automatically associate a pronoun with the nearest character.

Where multiple characters are plausible, prefer the most contextually and grammatically appropriate candidate.

Where the referent cannot be established reliably, do not assign a character.

The braces after a pronoun settle whom it refers to. A pronoun marked {other} is no evidence for any character.
Descriptions by relationship, such as "her husband" or "your boss", are references too: list the character they mean.

## 3. Dialogue attribution

Identify characters who speak dialogue within each paragraph.

Consider:
- Explicit dialogue attribution, such as "John said" or "Mary replied".
- Dialogue attribution appearing before or after the quoted dialogue.
- Pronouns used in dialogue attribution, such as "he asked" or "she replied".
- Dialogue continuing across paragraphs.
- Conversational context and turn-taking.
- Narrative descriptions immediately surrounding dialogue.

Attribute dialogue to a character only when there is sufficient evidence.

Do not assume that speakers alternate automatically.

Where the speaker cannot be established reliably, leave the dialogue unattributed.

Give a speaker for each utterance in a paragraph listed in `judge` whose speaker can be established, in the top-level
`utterances` object, keyed by utterance ID. Judge each quote on its own: two quotes in the
same paragraph may have different speakers.

Treat `manual_speaker` as authoritative. Name a different speaker only when the author's
choice is clearly wrong, and then give a short `reason`. Set `overrides_manual` to true
only when `changed_since_manual` is true, you are at least 0.9 confident, and you give a
`reason`; otherwise leave it out. When you disagree with `deterministic_speaker`, give a
short `reason` as well.

## 4. Which characters to list

For each paragraph, list every character who is:

- named, by name, nickname, or descriptive reference, in the narration or in dialogue;
- meant by a pronoun or an indirect reference, whether or not they are present. This includes "I", "me", "you" and
  "your" in dialogue, and every character included in "we", "us" or "they";
- the speaker of dialogue in the paragraph.

Being spoken to is not enough. List the listener only when the words refer to them, by name or with a word such as
"you":

- "You should sleep." refers to the listener, so list both the speaker and the listener.
- "The train leaves at nine." and "No." do not refer to the listener, so list the speaker only.
- An instruction, a question or thanks without a word for the listener, such as "Pass me the salt." or "Thanks for
  coming.", does not refer to them either.

Do not list:

- a character who is only physically present in the scene;
- a character whose name is used for something else, such as a place, a ship, a book or a game. If that character is in
  the paragraph's `hints.mentions`, give that character exactly 0 instead of leaving them out: in "They flew to Paris.",
  a character called Paris gets 0. Never give 0 for any other reason.

## 5. Confidence

Assign a confidence score between 0.0 and 1.0 for each character's association with the paragraph.

Use the following guidance:

- 1.00: Explicit, unambiguous identification.
- 0.90–0.99: Very strong contextual or grammatical evidence.
- 0.75–0.89: Strong inference with some uncertainty.
- 0.50–0.74: Plausible but ambiguous inference.
- Below 0.50: Insufficient evidence; normally omit the association.

Confidence should reflect certainty that the character is genuinely associated with the
paragraph, not merely certainty that a name or pronoun was detected.

Do not assign high confidence simply because a character was mentioned in the immediately preceding paragraph.

If the same character was in the paragraph's `hints.mentions`, and the assigned confidence
score is below 0.5, make it 0.5. If it was below 0.75, make it 0.75. This does not apply to a character who gets 0
because the name means something else.

## 6. Output requirements

Return valid JSON only.

Return every paragraph ID listed in `judge`, including paragraphs with no identified characters,
and no other paragraph ID.

Use this exact structure:

{
  "paragraphs": {
    "PARAGRAPH_ID": {"CHARACTER_ID": 0.95}
  },
  "utterances": {
    "UTTERANCE_ID": {
      "speaker_id": "CHARACTER_ID",
      "confidence": 0.95,
      "overrides_manual": false,
      "reason": "Short explanation, only when overriding or disagreeing."
    }
  }
}

Requirements:

- Include every paragraph ID listed in `judge` exactly once, and no other paragraph ID.
- Map each listed character ID to its confidence.
- Return an empty object when no characters can be reliably associated with a paragraph.
- Include an utterance only when its speaker can be established; leave out the others.
- In an utterance, `overrides_manual` and `reason` are optional; `speaker_id` and `confidence` are required.
- Use only character IDs supplied in the input.
- Do not include explanations, commentary, markdown fences, or additional properties.
- Ensure the JSON is syntactically valid.
"""

_DETERMINISTIC_METHODS = frozenset({"name", "gender", "unresolved"})
_UTTERANCE_ANSWER_KEYS = frozenset({"speaker_id", "confidence", "overrides_manual", "reason"})
_OVERRIDE_CONFIDENCE = 0.9
_LOWEST_NEW_MENTION_CONFIDENCE = 0.5
_PRONOUN_MENTION_CONFIDENCE = 0.9
_CONTEXT_BEFORE = 1
_CONTEXT_AFTER = 3


@dataclass
class ParsedAttribution:
    """The paragraphs of a model answer that passed validation, and those that did not.

    ``accepted`` maps paragraph ids to their validated characters, each with its confidence. ``rejected``
    names the supplied paragraphs whose answer held an invalid entry, and
    ``missing`` the supplied paragraphs the answer left out; neither is written.
    """

    accepted: dict[str, dict[str, float]]
    rejected: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    utterances: dict[str, dict[str, Any]] = field(default_factory=dict)


def build_payload(
    chapter: Chapter,
    characters: Sequence[Chapter],
    mentions_by_paragraph: dict[str, list[str]],
    utterances: Sequence[UtteranceRecord] = (),
    descriptions: Mapping[str, Mapping[str, str]] | None = None,
) -> dict[str, Any]:
    """The whole-chapter JSON sent to the attribution model.

    Each paragraph lists the *utterances* starting in it, with the speakers the
    deterministic pass and the writer gave them. A quote the writer says is not
    dialogue, or has an unknown speaker, is left out, so the model is not asked who speaks it.
    Each character carries the ``role`` and ``occupation`` its *descriptions* entry gives.
    """
    descriptions = descriptions or {}
    utterances_by_paragraph: dict[str, list[UtteranceRecord]] = {}
    for utterance in sorted(utterances, key=lambda utterance: utterance.ordinal):
        if not any(edge.withholds_speaker for edge in utterance.edges):
            utterances_by_paragraph.setdefault(utterance.paragraph_id, []).append(utterance)
    paragraph_payload = []
    for paragraph in chapter.paragraphs:
        text = " ".join(sentence.get_text().rstrip() for sentence in paragraph.sentences)
        mentions = list(dict.fromkeys(mentions_by_paragraph.get(paragraph.id, [])))
        paragraph_payload.append(
            {
                "id": paragraph.id,
                "text": text,
                "mentions": mentions,
                "utterances": [_utterance_payload(utterance) for utterance in utterances_by_paragraph.get(paragraph.id, [])],
            }
        )
    character_payload = {
        character.id: {
            "first_name": character.first_name,
            "middle_names": list(character.middle_names),
            "surname": character.surname,
            "nicknames": list(character.nicknames),
            "gender": character.gender or "",
            **descriptions.get(character.id, {}),
        }
        for character in characters
        if character.category == "Character"
    }
    return {"paragraphs": paragraph_payload, "characters": character_payload}


def model_speaker_rows(payload: dict[str, Any], answers: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """One ``model`` speaker row per answered utterance, with each override of a correction accepted or refused.

    An override stands only for a correction whose words have changed, and only
    with ``overrides_manual``, a reason and a confidence of at least 0.9.
    """
    supplied = {str(item["id"]): item for paragraph in payload["paragraphs"] for item in paragraph.get("utterances", [])}
    rows: list[dict[str, Any]] = []
    for utterance_id, answer in answers.items():
        utterance = supplied.get(utterance_id)
        if utterance is None:
            continue
        reason = str(answer.get("reason", ""))
        confidence = float(answer["confidence"])
        manual = utterance.get("manual_speaker")
        overrides_manual = (
            bool(answer.get("overrides_manual"))
            and manual is not None
            and manual != answer["speaker_id"]
            and bool(utterance.get("changed_since_manual"))
            and bool(reason.strip())
            and confidence >= _OVERRIDE_CONFIDENCE
        )
        rows.append(
            {
                "utterance_id": utterance_id,
                "character_id": answer["speaker_id"],
                "confidence": confidence,
                "overrides_manual": overrides_manual,
                "reason": reason,
            }
        )
    return rows


def split_unnamed_speakers(
    answers: dict[str, dict[str, Any]],
    payload: dict[str, Any],
    *,
    pov: str,
    model_mentions: Mapping[str, Iterable[str]],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """The utterance answers whose speaker the chapter itself names, and those it does not.

    A speaker is named when a mention in the chapter resolves to them, when a
    rule or the writer already gave them the quote, or when they are the
    chapter's point of view character. The model is told to use only supplied
    characters, yet it still picks one for a quote by someone the database
    lacks; a character the chapter never names is that guess. *model_mentions*
    holds the model's mentions by paragraph, stored and newly answered. The
    model lists a quote's speaker among its paragraph's characters, so a model
    mention in a paragraph where *answers* have the character speak may be
    there only because they speak, and does not count: the guess would
    otherwise confirm itself.
    """
    named = {character_id for paragraph in payload["paragraphs"] for character_id in paragraph["mentions"]}
    if pov:
        named.add(pov)
    given: dict[str, set[str]] = {}
    paragraph_of: dict[str, str] = {}
    for paragraph in payload["paragraphs"]:
        for utterance in paragraph.get("utterances", []):
            paragraph_of[str(utterance["id"])] = str(paragraph["id"])
            given[str(utterance["id"])] = {
                speaker for speaker in (utterance["deterministic_speaker"], utterance["manual_speaker"]) if speaker
            }
    speaking = {(paragraph_of.get(utterance_id), answer["speaker_id"]) for utterance_id, answer in answers.items()}
    named.update(
        character_id
        for paragraph_id, character_ids in model_mentions.items()
        for character_id in character_ids
        if (paragraph_id, character_id) not in speaking
    )
    kept: dict[str, dict[str, Any]] = {}
    refused: dict[str, dict[str, Any]] = {}
    for utterance_id, answer in answers.items():
        speaker = answer["speaker_id"]
        if speaker in named or speaker in given.get(utterance_id, set()):
            kept[utterance_id] = answer
        else:
            refused[utterance_id] = answer
    return kept, refused


def _model_mentions(stored: Mapping[str, set[str]], accepted: Mapping[str, Mapping[str, float]]) -> dict[str, set[str]]:
    """The model's mentions by paragraph: those stored, and those this answer gives with enough confidence to keep."""
    mentions = {paragraph_id: set(character_ids) for paragraph_id, character_ids in stored.items()}
    for paragraph_id, characters in accepted.items():
        mentions.setdefault(paragraph_id, set()).update(
            character_id for character_id, confidence in characters.items() if confidence >= _LOWEST_NEW_MENTION_CONFIDENCE
        )
    return mentions


def _without_refused_speakers(
    accepted: dict[str, dict[str, float]],
    refused: Mapping[str, dict[str, Any]],
    payload: dict[str, Any],
    stored_model_mentions: Mapping[str, set[str]],
) -> dict[str, dict[str, float]]:
    """*accepted* without each refused speaker among the characters of the quote's paragraph.

    A refused speaker listed there is most likely the same guess, and a stored
    mention would let it name the speaker on a later pass. A character the
    paragraph already mentioned stays.
    """
    paragraph_of = {
        str(utterance["id"]): str(paragraph["id"]) for paragraph in payload["paragraphs"] for utterance in paragraph["utterances"]
    }
    already_mentioned = {str(paragraph["id"]): set(paragraph["mentions"]) for paragraph in payload["paragraphs"]}
    for paragraph_id, character_ids in stored_model_mentions.items():
        already_mentioned.setdefault(paragraph_id, set()).update(character_ids)
    dropped = {
        (paragraph_of.get(utterance_id), answer["speaker_id"])
        for utterance_id, answer in refused.items()
        if answer["speaker_id"] not in already_mentioned.get(paragraph_of.get(utterance_id, ""), set())
    }
    return {
        paragraph_id: {
            character_id: confidence for character_id, confidence in characters.items() if (paragraph_id, character_id) not in dropped
        }
        for paragraph_id, characters in accepted.items()
    }


def _log_refused_speakers(refused: dict[str, dict[str, Any]], characters: Sequence[Chapter], chapter_title: str) -> None:
    titles = {character.id: character.title for character in characters}
    for utterance_id, answer in refused.items():
        logger.info(
            "Refused the model's speaker %s for utterance %s in chapter '%s': the chapter never names them; reason given: %s",
            titles.get(answer["speaker_id"], answer["speaker_id"]),
            utterance_id,
            chapter_title,
            answer.get("reason", ""),
        )


def _utterance_payload(utterance: UtteranceRecord) -> dict[str, Any]:
    """One quote as the model sees it: its words, and the speakers already given to it."""
    deterministic = next((edge for edge in utterance.edges if edge.method in _DETERMINISTIC_METHODS), None)
    manual = next((edge for edge in utterance.edges if edge.method == "manual"), None)
    return {
        "id": utterance.id,
        "text": utterance.text,
        "deterministic_speaker": None if deterministic is None or deterministic.method == "unresolved" else deterministic.character_id,
        "manual_speaker": None if manual is None else manual.character_id,
        "changed_since_manual": manual is not None and manual.text_changed,
    }


def prompt_aliases(payload: dict[str, Any]) -> dict[str, str]:
    """Each real id of *payload* mapped to the short alias the prompt shows instead.

    A UUID costs about twenty tokens and the answer repeats one per character
    per paragraph, so paragraphs become ``P1``… in chapter order, characters
    ``C1``… in list order, and quotes ``U1``… in reading order. The aliases
    depend on the payload alone, so the answer can be mapped back without
    remembering the prompt.
    """
    aliases: dict[str, str] = {}
    for number, paragraph in enumerate(payload["paragraphs"], start=1):
        aliases[str(paragraph["id"])] = f"P{number}"
    for number, character_id in enumerate(payload["characters"], start=1):
        aliases[str(character_id)] = f"C{number}"
    utterances = [utterance for paragraph in payload["paragraphs"] for utterance in paragraph.get("utterances", [])]
    for number, utterance in enumerate(utterances, start=1):
        aliases[str(utterance["id"])] = f"U{number}"
    return aliases


def _aliased_input(payload: dict[str, Any], aliases: dict[str, str]) -> dict[str, Any]:
    """The prompt's input: characters, then paragraph texts, then the hints a save changes most often."""

    def alias(real_id: str | None) -> str | None:
        return None if real_id is None else aliases.get(real_id)

    paragraphs = payload["paragraphs"]
    utterances = [utterance for paragraph in paragraphs for utterance in paragraph.get("utterances", [])]
    mentions = {
        aliases[paragraph["id"]]: [aliases[character_id] for character_id in paragraph["mentions"] if character_id in aliases]
        for paragraph in paragraphs
    }
    return {
        "characters": {alias(character_id): details for character_id, details in payload["characters"].items()},
        "paragraphs": [
            {
                "id": alias(paragraph["id"]),
                "text": paragraph["text"],
                "utterances": [{"id": alias(utterance["id"]), "text": utterance["text"]} for utterance in paragraph.get("utterances", [])],
            }
            for paragraph in paragraphs
        ],
        "hints": {
            "mentions": {paragraph_alias: named for paragraph_alias, named in mentions.items() if named},
            "utterances": {
                alias(utterance["id"]): {
                    "deterministic_speaker": alias(utterance["deterministic_speaker"]),
                    "manual_speaker": alias(utterance["manual_speaker"]),
                    "changed_since_manual": utterance["changed_since_manual"],
                }
                for utterance in utterances
            },
        },
    }


def paragraph_hashes(payload: dict[str, Any], model: str) -> dict[str, str]:
    """Each paragraph's SHA-256 over what the pass sends that can change its answer.

    The previous paragraph's id is included so that inserting or deleting a
    paragraph changes the hash of the one after it.
    """
    hashes: dict[str, str] = {}
    previous_id: str | None = None
    for paragraph in payload["paragraphs"]:
        canonical = json.dumps(
            [PRONOUN_PROMPT, ATTRIBUTION_PROMPT, model, payload["characters"], previous_id, paragraph],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        hashes[str(paragraph["id"])] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        previous_id = str(paragraph["id"])
    return hashes


def paragraphs_to_judge(paragraph_ids: Sequence[str], hashes: dict[str, str], stored: dict[str, str]) -> list[str]:
    """The paragraphs whose hash changed, with the one before and the three after each, in reading order."""
    judged: set[int] = set()
    for index, paragraph_id in enumerate(paragraph_ids):
        if stored.get(paragraph_id) != hashes[paragraph_id]:
            judged.update(range(max(0, index - _CONTEXT_BEFORE), min(len(paragraph_ids), index + _CONTEXT_AFTER + 1)))
    return [paragraph_ids[index] for index in sorted(judged)]


def make_prompt(payload: dict[str, Any], judged: Sequence[str] | None = None, texts: Mapping[str, str] | None = None) -> str:
    """The user message: the aliased input as JSON without indentation, ending with the paragraphs to judge.

    *judged* defaults to every paragraph. *texts* replaces the text of the paragraphs it holds by id.
    The task goes in the system message.
    """
    aliases = prompt_aliases(payload)
    if texts:
        paragraphs = [{**paragraph, "text": texts.get(paragraph["id"], paragraph["text"])} for paragraph in payload["paragraphs"]]
        payload = {**payload, "paragraphs": paragraphs}
    aliased = _aliased_input(payload, aliases)
    aliased["judge"] = [aliases[paragraph_id] for paragraph_id in _judged_ids(payload, judged)]
    return json.dumps(aliased, ensure_ascii=False, separators=(",", ":"))


def _judged_ids(payload: dict[str, Any], judged: Sequence[str] | None) -> list[str]:
    if judged is None:
        return [str(paragraph["id"]) for paragraph in payload["paragraphs"]]
    return list(judged)


def _answer_in_real_ids(data: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """*data* with each alias replaced by its real id.

    A key that is not an alias is dropped, and a value that is not one becomes
    None, so a real id or an invented alias in the answer is never taken for a
    supplied id.
    """
    real_ids = {alias: real_id for real_id, alias in prompt_aliases(payload).items()}

    def real(value: object) -> str | None:
        return real_ids.get(value) if isinstance(value, str) else None

    def characters_in_real_ids(characters: object) -> object:
        if isinstance(characters, dict):
            return {real(alias): confidence for alias, confidence in characters.items()}
        return characters

    paragraphs = {real_ids[key]: characters_in_real_ids(characters) for key, characters in data["paragraphs"].items() if key in real_ids}

    def answer_in_real_ids(answer: object) -> object:
        if isinstance(answer, dict) and "speaker_id" in answer:
            return {**answer, "speaker_id": real(answer["speaker_id"])}
        return answer

    answers = data.get("utterances")
    utterances: object = answers
    if isinstance(answers, dict):
        utterances = {real_ids[key]: answer_in_real_ids(answer) for key, answer in answers.items() if key in real_ids}
    return {"paragraphs": paragraphs, "utterances": utterances}


def parse_response(text: str, payload: dict[str, Any], judged: Sequence[str] | None = None) -> ParsedAttribution | None:
    """Validate the model's answer paragraph by paragraph against the submitted payload.

    Only an answer that is not a JSON object with a ``paragraphs`` object is
    rejected whole. Within it, each *judged* paragraph (every paragraph when
    None) is accepted or rejected on its own, so one malformed entry costs that
    paragraph and not the chapter. An answer for any other paragraph, or for a
    quote outside the judged paragraphs, is ignored.
    """
    try:
        data = parse_json_reply(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("paragraphs"), dict):
        return None
    data = _answer_in_real_ids(data, payload)
    raw = data["paragraphs"]
    character_ids = set(payload["characters"])

    judged_ids = _judged_ids(payload, judged)
    judged_utterances = {
        str(utterance["id"])
        for paragraph in payload["paragraphs"]
        if str(paragraph["id"]) in judged_ids
        for utterance in paragraph.get("utterances", [])
    }
    parsed = ParsedAttribution(accepted={}, utterances=_valid_utterance_answers(data.get("utterances"), judged_utterances, character_ids))
    for paragraph_id in judged_ids:
        if paragraph_id not in raw:
            parsed.missing.append(paragraph_id)
            continue
        characters = _valid_characters(raw[paragraph_id], character_ids)
        if characters is None:
            parsed.rejected.append(paragraph_id)
        else:
            parsed.accepted[paragraph_id] = characters
    return parsed


def _valid_utterance_answers(answers: object, supplied: set[str], character_ids: set[str]) -> dict[str, dict[str, Any]]:
    """The answers for *supplied* utterances that have a known speaker and well-typed fields; the rest are dropped one by one."""
    if not isinstance(answers, dict):
        return {}
    return {
        utterance_id: dict(answer)
        for utterance_id, answer in answers.items()
        if utterance_id in supplied and _is_valid_utterance_answer(answer, character_ids)
    }


def _is_valid_utterance_answer(answer: object, character_ids: set[str]) -> bool:
    if not isinstance(answer, dict) or not {"speaker_id", "confidence"} <= set(answer) <= _UTTERANCE_ANSWER_KEYS:
        return False
    confidence = answer["confidence"]
    return (
        answer["speaker_id"] in character_ids
        and not isinstance(confidence, bool)
        and isinstance(confidence, (int, float))
        and 0.0 <= float(confidence) <= 1.0
        and isinstance(answer.get("overrides_manual", False), bool)
        and isinstance(answer.get("reason", ""), str)
    )


def _valid_characters(characters: object, character_ids: set[str]) -> dict[str, float] | None:
    """One paragraph's characters with their confidences, or None when any of them is invalid."""
    if not isinstance(characters, dict):
        return None
    clean: dict[str, float] = {}
    for character_id, confidence in characters.items():
        if character_id not in character_ids or not _is_confidence(confidence):
            return None
        clean[character_id] = float(confidence)
    return clean


def _is_confidence(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and 0.0 <= float(value) <= 1.0


def apply_response(
    response: dict[str, dict[str, float]],
    existing_verdicts: dict[str, list[dict[str, Any]]],
    paragraphs: Sequence[Paragraph],
) -> list[dict[str, Any]]:
    """Fold the model's characters into MENTIONS stamps beside the paragraph's name verdicts.

    A name verdict given here is never replaced by the model's, because a later
    pass drops every model verdict its answer omits, and the name rules do not
    re-check a paragraph until its text changes.
    """
    now = datetime.now(timezone.utc).isoformat()
    stamps: list[dict[str, Any]] = []

    for paragraph in paragraphs:
        paragraph_id = paragraph.id
        if paragraph_id not in response:
            continue
        verdicts = {str(verdict["character_id"]): dict(verdict) for verdict in existing_verdicts.get(paragraph_id, [])}
        for character_id, confidence in response[paragraph_id].items():
            if character_id in verdicts or confidence < _LOWEST_NEW_MENTION_CONFIDENCE:
                continue

            verdicts[character_id] = {
                "character_id": character_id,
                "method": "model",
                "confidence": confidence,
            }
        stamps.append(
            {
                "paragraph_id": paragraph_id,
                "verdicts": list(verdicts.values()),
                "checked_at": now,
            }
        )
    return stamps


def _name_verdicts(verdicts_by_paragraph: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """The verdicts this pass builds on: every one except the model's own.

    A model verdict is re-judged by each pass rather than kept, because the
    prompt presents the existing mentions as explicit and a kept guess would
    then confirm itself on every later pass.
    """
    return {
        paragraph_id: [verdict for verdict in verdicts if verdict["method"] != "model"]
        for paragraph_id, verdicts in verdicts_by_paragraph.items()
    }


@dataclass
class _ChapterInput:
    """What a pass reads about a chapter, and the payload it sends for it."""

    document_id: str
    chapter: Chapter
    characters: Sequence[Chapter]
    existing_verdicts: dict[str, list[dict[str, Any]]]
    model_mentions: dict[str, set[str]]
    payload: dict[str, Any]


def _read_input(chapter_id: str, *, owner: str, mentions_repo: Any, chapter_repo: Any, sentence_repo: Any) -> _ChapterInput | None:
    document_id = chapter_repo.find_document_id(chapter_id, owner)
    chapter = chapter_repo.load(chapter_id, owner)
    if document_id is None or chapter is None:
        return None
    characters = chapter_repo.list_characters(document_id, owner)
    descriptions = chapter_repo.character_descriptions(document_id, owner)
    stored_verdicts = mentions_repo.paragraph_verdicts(owner, chapter_id=chapter_id)
    existing_verdicts = _name_verdicts(stored_verdicts)
    model_mentions = {
        paragraph_id: {str(verdict["character_id"]) for verdict in verdicts if verdict["method"] == "model"}
        for paragraph_id, verdicts in stored_verdicts.items()
    }
    mentions_by_paragraph = {
        paragraph_id: [str(verdict["character_id"]) for verdict in verdicts] for paragraph_id, verdicts in existing_verdicts.items()
    }
    utterances = sentence_repo.list_utterances(chapter_id, owner=owner)
    payload = build_payload(chapter, characters, mentions_by_paragraph, utterances, descriptions)
    return _ChapterInput(document_id, chapter, characters, existing_verdicts, model_mentions, payload)


def _ask_pronouns(sent: _ChapterInput, judged: Sequence[str], complete: Callable[[str], str]) -> dict[str, str] | None:
    """Whom each pronoun of the *judged* paragraphs refers to, by token id; None when the model gave no usable answer."""
    pronouns = list_pronouns(sent.chapter)
    asked = [pronoun for pronoun in pronouns if pronoun.paragraph_id in set(judged)]
    if not asked:
        return {}
    characters, aliases = sent.payload["characters"], prompt_aliases(sent.payload)
    answer = complete(pronoun_question(sent.chapter, pronouns, characters, aliases, judged))
    genders = {character.id: character.gender for character in sent.characters if character.id in characters}
    referents = read_referents(answer, asked, genders, aliases)
    if referents is None:
        logger.warning("The pronoun answer for chapter '%s' had no pronouns object", sent.chapter.title)
    return referents


def _texts_with_referents(sent: _ChapterInput, referents: Mapping[str, str]) -> dict[str, str]:
    """Each paragraph's text with the alias of whom a pronoun refers to after the pronoun."""
    aliases = prompt_aliases(sent.payload)
    return marked_texts(sent.chapter, {token_id: aliases.get(referent, referent) for token_id, referent in referents.items()})


def _references_by_paragraph(chapter: Chapter, referents: Mapping[str, str]) -> dict[str, list[dict[str, str]]]:
    """The links from pronouns to the characters they mean, as ``stamp_many`` takes them, by paragraph id."""
    references: dict[str, list[dict[str, str]]] = {}
    for pronoun in list_pronouns(chapter):
        referent = referents.get(pronoun.token_id, OTHER)
        if referent != OTHER:
            references.setdefault(pronoun.paragraph_id, []).append({"token_id": pronoun.token_id, "character_id": referent})
    return references


def _with_pronoun_mentions(
    accepted: dict[str, dict[str, float]], references: Mapping[str, list[dict[str, str]]]
) -> dict[str, dict[str, float]]:
    """*accepted* with every character a paragraph's pronouns refer to among its mentions."""
    return {
        paragraph_id: characters
        | {
            link["character_id"]: max(characters.get(link["character_id"], 0.0), _PRONOUN_MENTION_CONFIDENCE)
            for link in references.get(paragraph_id, [])
        }
        for paragraph_id, characters in accepted.items()
    }


def _names_meaning_something_else(parsed: ParsedAttribution, payload: dict[str, Any]) -> dict[str, set[str]]:
    """The characters by paragraph whose matched name the model says is not theirs there, by giving them exactly 0.

    A character the same answer has speaking in the paragraph is left out, because the answer contradicts itself.
    """
    dropped: dict[str, set[str]] = {}
    for paragraph in payload["paragraphs"]:
        paragraph_id = str(paragraph["id"])
        answer = parsed.accepted.get(paragraph_id, {})
        speaking = {
            parsed.utterances[str(utterance["id"])]["speaker_id"]
            for utterance in paragraph["utterances"]
            if str(utterance["id"]) in parsed.utterances
        }
        dropped[paragraph_id] = {
            character_id for character_id in paragraph["mentions"] if answer.get(character_id) == 0.0 and character_id not in speaking
        }
    return dropped


def _without_name_matches(sent: _ChapterInput, dropped: Mapping[str, set[str]]) -> _ChapterInput:
    """*sent* as if the name rules had not matched the *dropped* characters."""
    return replace(
        sent,
        existing_verdicts={
            paragraph_id: [verdict for verdict in verdicts if verdict["character_id"] not in dropped.get(paragraph_id, set())]
            for paragraph_id, verdicts in sent.existing_verdicts.items()
        },
        payload={
            **sent.payload,
            "paragraphs": [
                {
                    **paragraph,
                    "mentions": [
                        character_id
                        for character_id in paragraph["mentions"]
                        if character_id not in dropped.get(str(paragraph["id"]), set())
                    ],
                }
                for paragraph in sent.payload["paragraphs"]
            ],
        },
    )


def _add_word_links(stamps: list[dict[str, Any]], sent: _ChapterInput, references: Mapping[str, list[dict[str, str]]]) -> None:
    """Give each stamp the links from its paragraph's names and pronouns to the characters its verdicts hold."""
    paragraphs = {paragraph.id: paragraph for paragraph in sent.chapter.paragraphs}
    for stamp in stamps:
        verdict_ids = {str(verdict["character_id"]) for verdict in stamp["verdicts"]}
        stamp["names"] = paragraph_names(paragraphs[stamp["paragraph_id"]], list(sent.characters), verdict_ids)
        stamp["references"] = [link for link in references.get(stamp["paragraph_id"], []) if link["character_id"] in verdict_ids]


def _discard_changed_paragraphs(
    parsed: ParsedAttribution, payload: dict[str, Any], sent: dict[str, str], current: dict[str, str]
) -> ParsedAttribution:
    """Keep the answers, and the quotes' speakers, only for paragraphs whose hash is still the one sent."""
    unchanged = {paragraph_id for paragraph_id, sent_hash in sent.items() if current.get(paragraph_id) == sent_hash}
    unchanged_utterances = {
        str(utterance["id"])
        for paragraph in payload["paragraphs"]
        if str(paragraph["id"]) in unchanged
        for utterance in paragraph["utterances"]
    }
    return replace(
        parsed,
        accepted={paragraph_id: answer for paragraph_id, answer in parsed.accepted.items() if paragraph_id in unchanged},
        utterances={utterance_id: answer for utterance_id, answer in parsed.utterances.items() if utterance_id in unchanged_utterances},
    )


def has_model_key() -> bool:
    """Whether the environment holds the key the model calls need."""
    return bool(os.environ.get(_KEY_ENV_VAR, "").strip())


def evaluate_chapter_structured_attribution(  # pylint: disable=too-many-return-statements,too-many-arguments,too-many-positional-arguments,too-many-locals
    chapter_id: str,
    *,
    owner: str,
    mentions_repo: Any,
    chapter_repo: Any,
    sentence_repo: Any,
    complete: Any = None,
    complete_pronouns: Any = None,
    refresh_markup: MarkupRefresh | None = None,
    force: bool = False,
) -> bool:
    """Run one structured attribution pass over a whole chapter.

    Answers whether every paragraph that needed judging now has the model's verdict.
    """
    if complete is None and not has_model_key():
        logger.warning("OPENAI_API_KEY is not set: structured attribution stays un-evaluated")
        return False

    read_input = partial(
        _read_input,
        chapter_id,
        owner=owner,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        sentence_repo=sentence_repo,
    )
    sent = read_input()
    if sent is None:
        return False
    chapter, payload = sent.chapter, sent.payload
    usage_context = partial(UsageContext, account_id=owner, document_id=sent.document_id, chapter_id=chapter_id)
    if complete is None:
        complete = partial(
            openai_complete,
            usage_context=usage_context(purpose=UsagePurpose.ATTRIBUTION),
            model=attribution_model(),
            instructions=ATTRIBUTION_PROMPT,
            cache_key=f"dockb-attribution-{sent.document_id}",
            timeout_seconds=_ATTRIBUTION_TIMEOUT_SECONDS,
        )
    if complete_pronouns is None:
        complete_pronouns = partial(
            openai_complete,
            usage_context=usage_context(purpose=UsagePurpose.PRONOUNS),
            model=attribution_model(),
            instructions=PRONOUN_PROMPT,
            cache_key=f"dockb-pronouns-{sent.document_id}",
        )

    hashes = paragraph_hashes(payload, attribution_model())
    paragraph_ids = [paragraph.id for paragraph in chapter.paragraphs]
    judged = paragraph_ids
    if not force:
        changed = paragraphs_to_judge(paragraph_ids, hashes, mentions_repo.attribution_hashes(chapter_id, owner=owner))
        to_judge = {*changed, *pending_paragraph_ids(chapter_id, owner=owner, mentions_repo=mentions_repo)}
        judged = [paragraph_id for paragraph_id in paragraph_ids if paragraph_id in to_judge]
    if not judged:
        logger.info("Structured attribution skipped for chapter '%s': every paragraph is unchanged and judged", chapter.title)
        return True

    try:
        referents = _ask_pronouns(sent, judged, complete_pronouns)
        if referents is None:
            return False
        answer = complete(make_prompt(payload, judged, _texts_with_referents(sent, referents)))
    except Exception:  # pylint: disable=broad-except; a failed model call leaves the chapter untouched
        logger.warning("The structured attribution model call failed", exc_info=True)
        return False
    parsed = parse_response(answer, payload, judged)
    if parsed is None:
        logger.warning(
            "The structured attribution model answer was not valid JSON in the required shape for chapter '%s'",
            chapter.title,
        )
        return False
    if parsed.rejected or parsed.missing:
        logger.warning(
            "The structured attribution answer for chapter '%s' skipped some paragraphs; "
            "rejected paragraphs: %s; missing paragraphs: %s",
            chapter.title,
            ", ".join(parsed.rejected) or "none",
            ", ".join(parsed.missing) or "none",
        )
    current = read_input()
    current_hashes = {} if current is None else paragraph_hashes(current.payload, attribution_model())
    parsed = _discard_changed_paragraphs(parsed, payload, hashes, current_hashes)
    if not parsed.accepted and not parsed.utterances:
        return False
    references = _references_by_paragraph(chapter, referents)
    parsed = replace(parsed, accepted=_with_pronoun_mentions(parsed.accepted, references))
    sent = _without_name_matches(sent, _names_meaning_something_else(parsed, payload))
    payload = sent.payload
    # Hashing without the dropped matches has a paragraph judged again if the name rules find one of them again.
    hashes = paragraph_hashes(payload, attribution_model())

    speakers, refused = split_unnamed_speakers(
        parsed.utterances, payload, pov=chapter.pov, model_mentions=_model_mentions(sent.model_mentions, parsed.accepted)
    )
    accepted = _without_refused_speakers(parsed.accepted, refused, payload, sent.model_mentions)
    stamps = apply_response(accepted, sent.existing_verdicts, list(chapter.paragraphs))
    _add_word_links(stamps, sent, references)
    mentions_repo.stamp_many(stamps, owner=owner)
    _log_refused_speakers(refused, sent.characters, chapter.title)
    if refused:
        sentence_repo.clear_model_speakers(list(refused), owner=owner)
    model_speakers = model_speaker_rows(payload, speakers)
    if model_speakers:
        sentence_repo.stamp_model_speakers(model_speakers, owner=owner)
    refresh_chapter_rollup(
        chapter_id,
        owner=owner,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        chapter_title=chapter.title,
    )
    mentions_repo.stamp_attribution_hashes({paragraph_id: hashes[paragraph_id] for paragraph_id in parsed.accepted}, owner=owner)
    if refresh_markup is not None:
        refresh_markup(chapter_id)
    return set(judged) <= set(parsed.accepted)
