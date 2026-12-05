"""Whole-chapter structured character attribution."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
from typing import Any

from dockb.models.chapter import Chapter
from dockb.models.paragraph import Paragraph
from dockb.models.utterance import UtteranceRecord
from dockb.services.mentions import MarkupRefresh, openai_complete, paragraph_names, parse_json_reply, refresh_chapter_rollup

logger = logging.getLogger(__name__)

_KEY_ENV_VAR = "OPENAI_API_KEY"

ATTRIBUTION_PROMPT = """# Task: Character Identification and Attribution

You are an expert literary text analysis system. Your task is to identify characters
mentioned, referred to, inferred, or speaking within each paragraph of a novel.

You will receive two JSON objects:

1. `paragraphs`: An ordered array of paragraph objects, each containing:
   - `id`: Unique paragraph identifier.
   - `text`: The complete text of the paragraph.
   - `mentions`: An array of character IDs previously identified as explicitly mentioned in the paragraph. This array may be empty.
   - `utterances`: An ordered array of the quotes that start in the paragraph. A quote
     continued from an earlier paragraph appears only in the paragraph where it starts.
     Each contains:
     - `id`: Unique utterance identifier.
     - `text`: The words between the quotation marks.
     - `deterministic_speaker`: The character ID a simple rule found from the speech tag
       nearest the quote, or null. It can be wrong, for example when a name in the tag is
       the person spoken to.
     - `manual_speaker`: The character ID the author chose for this quote, or null.
     - `changed_since_manual`: true when the quote's words have changed since the author chose `manual_speaker`.

2. `characters`: An object indexed by character ID. Each value contains:
   - `first_name`
   - `middle_names`
   - `surname`
   - `nicknames`
   - `gender`

Your task is to analyse the entire chapter, using the surrounding paragraphs as context,
and return the character associations for every paragraph.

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

Give a speaker for each utterance whose speaker can be established, in the top-level
`utterances` object, keyed by utterance ID. Judge each quote on its own: two quotes in the
same paragraph may have different speakers.

Treat `manual_speaker` as authoritative. Name a different speaker only when the author's
choice is clearly wrong, and then give a short `reason`. Set `overrides_manual` to true
only when `changed_since_manual` is true, you are at least 0.9 confident, and you give a
`reason`; otherwise leave it out. When you disagree with `deterministic_speaker`, give a
short `reason` as well.

## 4. Character roles

For each character associated with a paragraph, assign one or more of the following roles:

- `mentioned`: The character is explicitly identified by name, nickname, or descriptive reference.
- `inferred`: The character is identified through a pronoun or indirect reference.
- `speaking`: The character is the speaker of dialogue.
- `present`: The character is physically present in the described scene.
- `addressed`: The character is being spoken to.
- `referenced`: The character is referred to but is not necessarily present.

A character may have multiple roles.

Do not infer physical presence merely because a character is mentioned or addressed.

A character who is speaking should normally also be considered present, unless the text
indicates otherwise (for example, telephone or radio communication).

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

If the same character was in the mentions array passed in, and the assigned confidence
score is below 0.5, make it 0.5. If it was below 0.75, make it 0.75.

## 6. Output requirements

Return valid JSON only.

Return every supplied paragraph ID, including paragraphs with no identified characters.

Use this exact structure:

{
  "paragraphs": {
    "PARAGRAPH_ID": [
      {
        "character_id": "CHARACTER_ID",
        "roles": ["mentioned"],
        "confidence": 1.0
      }
    ]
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

- Include every paragraph ID exactly once.
- Include an utterance only when its speaker can be established; leave out the others.
- In an utterance, `overrides_manual` and `reason` are optional; `speaker_id` and `confidence` are required.
- Include each character only once per paragraph.
- Combine all applicable roles into the character's roles array.
- Use only character IDs supplied in the input.
- Return an empty array when no characters can be reliably associated with a paragraph.
- Do not include explanations, commentary, markdown fences, or additional properties.
- Ensure the JSON is syntactically valid.
"""

_DETERMINISTIC_METHODS = frozenset({"name", "pronoun", "gender", "unresolved"})
_UTTERANCE_ANSWER_KEYS = frozenset({"speaker_id", "confidence", "overrides_manual", "reason"})
_OVERRIDE_CONFIDENCE = 0.9

MENTION_ROLES = frozenset({"mentioned", "inferred", "addressed", "referenced"})
SPEAKING_ROLE = "speaking"
KNOWN_ROLES = frozenset({"mentioned", "inferred", "speaking", "present", "addressed", "referenced"})


@dataclass
class ParsedAttribution:
    """The paragraphs of a model answer that passed validation, and those that did not.

    ``accepted`` maps paragraph ids to their validated entries. ``rejected``
    names the supplied paragraphs whose answer held an invalid entry, and
    ``missing`` the supplied paragraphs the answer left out; neither is written.
    """

    accepted: dict[str, list[dict[str, Any]]]
    rejected: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    utterances: dict[str, dict[str, Any]] = field(default_factory=dict)


def build_payload(
    chapter: Chapter,
    characters: Sequence[Chapter],
    mentions_by_paragraph: dict[str, list[str]],
    utterances: Sequence[UtteranceRecord] = (),
) -> dict[str, Any]:
    """The whole-chapter JSON sent to the attribution model.

    Each paragraph lists the *utterances* starting in it, with the speakers the
    deterministic pass and the writer gave them.
    """
    utterances_by_paragraph: dict[str, list[UtteranceRecord]] = {}
    for utterance in sorted(utterances, key=lambda utterance: utterance.ordinal):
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


def _aliased_payload(payload: dict[str, Any], aliases: dict[str, str]) -> dict[str, Any]:
    def alias(real_id: str | None) -> str | None:
        return None if real_id is None else aliases.get(real_id)

    return {
        "paragraphs": [
            {
                "id": alias(paragraph["id"]),
                "text": paragraph["text"],
                "mentions": [aliases[character_id] for character_id in paragraph["mentions"] if character_id in aliases],
                "utterances": [
                    {
                        **utterance,
                        "id": alias(utterance["id"]),
                        "deterministic_speaker": alias(utterance["deterministic_speaker"]),
                        "manual_speaker": alias(utterance["manual_speaker"]),
                    }
                    for utterance in paragraph.get("utterances", [])
                ],
            }
            for paragraph in payload["paragraphs"]
        ],
        "characters": {alias(character_id): details for character_id, details in payload["characters"].items()},
    }


def make_prompt(payload: dict[str, Any]) -> str:
    """The task prompt with the two input objects appended, aliased and without indentation."""
    aliased = _aliased_payload(payload, prompt_aliases(payload))
    return f"{ATTRIBUTION_PROMPT}\n\n# Input\n\n{json.dumps(aliased, ensure_ascii=False, separators=(',', ':'))}"


def _answer_in_real_ids(data: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """*data* with each alias replaced by its real id.

    A key that is not an alias is dropped, and a value that is not one becomes
    None, so a real id or an invented alias in the answer is never taken for a
    supplied id.
    """
    real_ids = {alias: real_id for real_id, alias in prompt_aliases(payload).items()}

    def real(value: object) -> str | None:
        return real_ids.get(value) if isinstance(value, str) else None

    def entry_in_real_ids(entry: object) -> object:
        if isinstance(entry, dict) and "character_id" in entry:
            return {**entry, "character_id": real(entry["character_id"])}
        return entry

    paragraphs = {
        real_ids[key]: [entry_in_real_ids(entry) for entry in entries] if isinstance(entries, list) else entries
        for key, entries in data["paragraphs"].items()
        if key in real_ids
    }

    def answer_in_real_ids(answer: object) -> object:
        if isinstance(answer, dict) and "speaker_id" in answer:
            return {**answer, "speaker_id": real(answer["speaker_id"])}
        return answer

    answers = data.get("utterances")
    utterances: object = answers
    if isinstance(answers, dict):
        utterances = {real_ids[key]: answer_in_real_ids(answer) for key, answer in answers.items() if key in real_ids}
    return {"paragraphs": paragraphs, "utterances": utterances}


def parse_response(text: str, payload: dict[str, Any]) -> ParsedAttribution | None:
    """Validate the model's answer paragraph by paragraph against the submitted payload.

    Only an answer that is not a JSON object with a ``paragraphs`` object is
    rejected whole. Within it, each supplied paragraph is accepted or rejected
    on its own, so one malformed entry costs that paragraph and not the chapter.
    Paragraph ids the payload did not supply are ignored.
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

    parsed = ParsedAttribution(accepted={}, utterances=_valid_utterance_answers(data.get("utterances"), payload, character_ids))
    for item in payload["paragraphs"]:
        paragraph_id = str(item["id"])
        if paragraph_id not in raw:
            parsed.missing.append(paragraph_id)
            continue
        entries = _valid_entries(raw[paragraph_id], character_ids)
        if entries is None:
            parsed.rejected.append(paragraph_id)
        else:
            parsed.accepted[paragraph_id] = entries
    return parsed


def _valid_utterance_answers(answers: object, payload: dict[str, Any], character_ids: set[str]) -> dict[str, dict[str, Any]]:
    """The answers for supplied utterances that have a known speaker and well-typed fields; the rest are dropped one by one."""
    if not isinstance(answers, dict):
        return {}
    supplied = {str(item["id"]) for paragraph in payload["paragraphs"] for item in paragraph.get("utterances", [])}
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


def _valid_entries(entries: object, character_ids: set[str]) -> list[dict[str, Any]] | None:
    """One paragraph's entries normalised, or None when any entry is invalid."""
    if not isinstance(entries, list):
        return None
    clean: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in entries:
        if not _is_valid_entry(entry, character_ids - seen):
            return None
        seen.add(entry["character_id"])
        clean.append({"character_id": entry["character_id"], "roles": list(entry["roles"]), "confidence": float(entry["confidence"])})
    return clean


def _is_valid_entry(entry: object, allowed_character_ids: set[str]) -> bool:
    """Whether *entry* has exactly the three fields, a known character, known roles, and a 0-1 confidence."""
    if not isinstance(entry, dict) or set(entry) != {"character_id", "roles", "confidence"}:
        return False
    roles = entry["roles"]
    confidence = entry["confidence"]
    return (
        isinstance(entry["character_id"], str)
        and entry["character_id"] in allowed_character_ids
        and isinstance(roles, list)
        and bool(roles)
        and all(isinstance(role, str) and role in KNOWN_ROLES for role in roles)
        and not isinstance(confidence, bool)
        and isinstance(confidence, (int, float))
        and 0.0 <= float(confidence) <= 1.0
    )


def apply_response(  # pylint: disable=too-many-locals
    payload: dict[str, Any],
    response: dict[str, list[dict[str, Any]]],
    existing_verdicts: dict[str, list[dict[str, Any]]],
    paragraphs: Sequence[Paragraph],
) -> list[dict[str, Any]]:
    """Fold the model's roles into MENTIONS stamps; a ``speaking`` role counts as a mention."""
    now = datetime.now(timezone.utc).isoformat()
    mentions_by_id = {str(item["id"]): set(item["mentions"]) for item in payload["paragraphs"]}
    stamps: list[dict[str, Any]] = []

    for paragraph in paragraphs:
        paragraph_id = paragraph.id
        if paragraph_id not in response:
            continue
        verdicts = {str(verdict["character_id"]): dict(verdict) for verdict in existing_verdicts.get(paragraph_id, [])}
        already_mentioned = mentions_by_id.get(paragraph_id, set())
        for entry in response.get(paragraph_id, []):
            character_id = entry["character_id"]
            confidence = float(entry["confidence"])
            if character_id in already_mentioned:
                if confidence < 0.5:
                    confidence = 0.5
                elif confidence < 0.75:
                    confidence = 0.75
            elif confidence < 0.5:
                continue

            roles = set(entry["roles"])
            if roles & MENTION_ROLES or SPEAKING_ROLE in roles:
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


def _name_and_pronoun_verdicts(verdicts_by_paragraph: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """The verdicts this pass builds on: every one except the model's own.

    A model verdict is re-judged by each pass rather than kept, because the
    prompt presents the existing mentions as explicit and a kept guess would
    then confirm itself on every later pass.
    """
    return {
        paragraph_id: [verdict for verdict in verdicts if verdict["method"] != "model"]
        for paragraph_id, verdicts in verdicts_by_paragraph.items()
    }


def evaluate_chapter_structured_attribution(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    chapter_id: str,
    *,
    owner: str,
    mentions_repo: Any,
    chapter_repo: Any,
    sentence_repo: Any,
    complete: Any = None,
    refresh_markup: MarkupRefresh | None = None,
) -> None:
    """Run one structured attribution pass over a whole chapter."""
    if complete is None:
        key = os.environ.get(_KEY_ENV_VAR, "")
        if not key.strip():
            logger.warning("OPENAI_API_KEY is not set: structured attribution stays un-evaluated")
            return
        complete = partial(openai_complete, purpose=f"attribution chapter {chapter_id}")

    document_id = chapter_repo.find_document_id(chapter_id, owner)
    chapter = chapter_repo.load(chapter_id, owner)
    if document_id is None or chapter is None:
        return

    characters = chapter_repo.list_characters(document_id, owner)
    existing_verdicts = _name_and_pronoun_verdicts(mentions_repo.paragraph_verdicts(owner, chapter_id=chapter_id))
    mentions_by_paragraph = {
        paragraph_id: [str(verdict["character_id"]) for verdict in verdicts] for paragraph_id, verdicts in existing_verdicts.items()
    }
    payload = build_payload(chapter, characters, mentions_by_paragraph, sentence_repo.list_utterances(chapter_id, owner=owner))

    try:
        answer = complete(make_prompt(payload))
    except Exception:  # pylint: disable=broad-except; a failed model call leaves the chapter untouched
        logger.warning("The structured attribution model call failed", exc_info=True)
        return
    parsed = parse_response(answer, payload)
    if parsed is None:
        logger.warning(
            "The structured attribution model answer was not valid JSON in the required shape; raw answer: %s",
            answer,
        )
        return
    if parsed.rejected or parsed.missing:
        logger.warning(
            "The structured attribution answer for chapter '%s' skipped some paragraphs; "
            "rejected paragraphs: %s; missing paragraphs: %s; raw answer: %s",
            chapter.title,
            ", ".join(parsed.rejected) or "none",
            ", ".join(parsed.missing) or "none",
            answer,
        )
    if not parsed.accepted and not parsed.utterances:
        return

    stamps = apply_response(payload, parsed.accepted, existing_verdicts, chapter.paragraphs)
    paragraphs_by_id = {paragraph.id: paragraph for paragraph in chapter.paragraphs}
    for stamp in stamps:
        verdict_ids = {str(verdict["character_id"]) for verdict in stamp["verdicts"]}
        stamp["names"] = paragraph_names(paragraphs_by_id[stamp["paragraph_id"]], list(characters), verdict_ids)
    mentions_repo.stamp_many(stamps, owner=owner)
    model_speakers = model_speaker_rows(payload, parsed.utterances)
    if model_speakers:
        sentence_repo.stamp_model_speakers(model_speakers, owner=owner)
    refresh_chapter_rollup(
        chapter_id,
        owner=owner,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        chapter_title=chapter.title,
    )
    if refresh_markup is not None:
        refresh_markup(chapter_id)
