"""The mention pipeline's tiers: deterministic names first, the model for the
ambiguous remainder.

Tier 1: a paragraph mentions a character when one of the character's **name
set** entries — nickname, first name, surname, first+surname, the full name —
appears in it as whole words, read from the graph's `PROPN` tokens. Tier 1
settles every unambiguous case without a model call; a match on a name that two
or more of the document's characters share at the same precedence level is left
for tier 2, the model, to judge.

Tier 2: the ambiguous candidates' sentences go to OpenAI in one batched prompt
(numbered sentences, JSON verdicts back). Any failure — no API key, network,
unparseable answer — is benign: the candidate stays un-evaluated and is
retried by the next trigger.

Only paragraphs in states 1 (never evaluated) and 4 (invalidated) are
evaluated; 2 and 3 carry fresh verdicts already.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
from typing import Any

import httpx2

from dockb.models.chapter import Chapter, name_entries, name_words
from dockb.models.paragraph import Paragraph
from dockb.models.sentence import Sentence
from dockb.models.token import POS
from dockb.services.dialogue_pipeline import evaluate_chapter_dialogue
from dockb.services.mention_rechecks import kept_model_verdicts
from dockb.services.model_settings import model_setting
from dockb.services.openai_usage import log_usage
from dockb.services.speakers import resolve_pronoun
from dockb.services.titles import title_gender_before

logger = logging.getLogger(__name__)

MarkupRefresh = Callable[[str], None]

_JUDGE_MODEL_ENV_VAR = "DOCKB_MENTION_JUDGE_MODEL"
_DEFAULT_JUDGE_MODEL = "gpt-4.1-mini"
_ATTRIBUTION_MODEL_ENV_VAR = "DOCKB_ATTRIBUTION_MODEL"
_DEFAULT_ATTRIBUTION_MODEL = "gpt-4.1"
_KEY_ENV_VAR = "OPENAI_API_KEY"
_NAME_HYPHENS = frozenset({"-", "–", "—"})
_NAME_PARTS = frozenset({"compound", "nsubj"})


def name_set(chapter: Chapter) -> list[str]:
    """Every string that can count as naming *chapter*'s character."""
    return name_entries(chapter)


def _paragraph_text(paragraph: Paragraph) -> str:
    """The paragraph's sentences joined, each token's whitespace preserved."""
    return " ".join(sentence.get_text().rstrip() for sentence in paragraph.sentences)


def _is_proper_noun(token: Any) -> bool:
    return bool(token.pos == POS.PROPN)


def _ambiguity(characters: list[Chapter]) -> dict[str, list[str]]:
    """Which characters share each name entry at the same precedence level."""
    owners: dict[str, list[str]] = {}
    for chapter in characters:
        for rank, entry in enumerate(name_set(chapter)):
            owners.setdefault(_ambiguity_key(entry, rank), []).append(chapter.id)
    return owners


def evaluate_chapter_tier1(  # pylint: disable=too-many-positional-arguments,too-many-arguments,too-many-locals
    chapter_id: str,
    *,
    owner: str,
    mentions_repo: Any,
    chapter_repo: Any,
    cancel: threading.Event | None = None,
) -> None:
    """Evaluate a chapter's state-1 and state-4 paragraphs, tier 1.

    Writes each settled paragraph's verdicts (a mention per character, or a
    "mentions nobody" verdict) and stamps it checked. A paragraph with a
    match on an ambiguous entry is left **unstamped** — tier 2, the model,
    must judge it first — but its unambiguous verdicts are written so a
    search can already see them.

    *cancel*, when set between paragraphs, ends the pass: nothing further is
    stamped and the rollup is left for the successor run.
    """
    pending, chapter, characters, ambiguity = _gather(chapter_id, owner, mentions_repo, chapter_repo)
    if pending is None or chapter is None or _stop_requested(cancel):
        return

    now = datetime.now(timezone.utc).isoformat()
    paragraph_indexes = {paragraph.id: index for index, paragraph in enumerate(chapter.paragraphs)}
    paragraph_sentences = [list(paragraph.sentences) for paragraph in chapter.paragraphs]
    stored = mentions_repo.paragraph_verdicts(owner, chapter_id=chapter_id)
    stamps: list[dict[str, Any]] = []
    for paragraph_id in pending:
        if _stop_requested(cancel):
            return
        paragraph_index = paragraph_indexes.get(paragraph_id)
        if paragraph_index is None:
            continue
        paragraph = chapter.paragraphs[paragraph_index]
        verdicts, waiting = _judge_paragraph(paragraph, characters, ambiguity)
        waiting = _merge_pronoun_verdicts(verdicts, waiting, paragraph_index, paragraph_sentences, characters)
        verdicts += kept_model_verdicts(stored.get(paragraph_id, []), verdicts, waiting)
        if waiting:
            # Tier 2 must judge the ambiguous evidence; the settled verdicts
            # are written without the stamp so the paragraph stays un-evaluated.
            if verdicts:
                stamps.append(_stamp(paragraph, verdicts, None, characters))
        else:
            stamps.append(_stamp(paragraph, verdicts, now, characters))
    if _stop_requested(cancel):
        return
    if stamps:
        mentions_repo.stamp_many(stamps, owner=owner)
    _refresh_rollup(chapter_id, owner=owner, mentions_repo=mentions_repo, chapter_repo=chapter_repo, chapter_title=chapter.title)


def _stamp(paragraph: Paragraph, verdicts: list[dict[str, Any]], checked_at: str | None, characters: list[Chapter]) -> dict[str, Any]:
    """One paragraph's stamp: its verdicts, its check time, and its NAMES links."""
    return {
        "paragraph_id": paragraph.id,
        "verdicts": verdicts,
        "checked_at": checked_at,
        "names": paragraph_names(paragraph, characters, _verdict_ids(verdicts)),
    }


def _gather(
    chapter_id: str,
    owner: str,
    mentions_repo: Any,
    chapter_repo: Any,
) -> tuple[list[str] | None, Chapter | None, list[Chapter], dict[str, list[str]]]:
    """The chapter's pending paragraph ids, the chapter, the cast, and the ambiguity map."""
    document_id = chapter_repo.find_document_id(chapter_id, owner)
    if document_id is None:
        return None, None, [], {}
    chapter: Chapter | None = chapter_repo.load(chapter_id, owner)
    if chapter is None:
        return None, None, [], {}
    characters = chapter_repo.list_characters(document_id, owner)
    if not characters:
        return None, None, [], {}
    ambiguity = _ambiguity(characters)
    pending = pending_paragraph_ids(chapter_id, owner=owner, mentions_repo=mentions_repo)
    return pending, chapter, characters, ambiguity


def pending_paragraph_ids(chapter_id: str, *, owner: str, mentions_repo: Any) -> list[str]:
    """The chapter's paragraphs without a current verdict: state 1 or state 4."""
    return [state["id"] for state in mentions_repo.paragraph_states(owner, chapter_id=chapter_id) if state["state"] in (1, 4)]


def _judge_paragraph(  # pylint: disable=too-many-locals,too-many-branches
    paragraph: Paragraph,
    characters: list[Chapter],
    ambiguity: dict[str, list[str]],
) -> tuple[list[dict[str, Any]], list[Chapter]]:
    """One paragraph's tier-1 verdicts, and the characters waiting on tier 2.

    The paragraph's sentences are read as token runs: at each position, the
    LONGEST name-set entry matching an adjacent run of tokens wins, and the
    defeated shorter matches (a nickname "Adams" completed by "Jael" before
    it) create no verdict for the character they would have named. Equal-length
    ties are resolved by name-entry precedence (nickname, first name, surname,
    full name); only characters tied at the same precedence wait on tier 2.
    """
    by_id = {character.id: character for character in characters}
    matched: dict[str, bool] = {}  # character id -> pending anywhere in the paragraph?
    for run in _name_runs(paragraph, _name_entries(characters, ambiguity), characters):
        for character_id, unique in run.candidates.items():
            matched[character_id] = matched.get(character_id, False) or not unique

    verdicts: list[dict[str, Any]] = []
    waiting: list[Chapter] = []
    for character_id, is_pending in matched.items():
        if is_pending:
            waiting.append(by_id[character_id])
        else:
            verdicts.append({"character_id": character_id, "method": "name", "confidence": 1.0})
    return verdicts, waiting


@dataclass(frozen=True)
class _NameRun:
    """The tokens of one winning name match, and the characters it could name.

    ``candidates`` maps each character id to whether the matched entry is
    unique to that character at its precedence level.
    """

    token_ids: tuple[str, ...]
    candidates: dict[str, bool]


def _name_runs(
    paragraph: Paragraph, entries: list[tuple[tuple[str, ...], Chapter, bool, int]], characters: Sequence[Chapter]
) -> list[_NameRun]:
    """Every winning name match in *paragraph*, read as token runs.

    At each position the LONGEST name-set entry matching an adjacent run of
    words wins, and the winning run consumes its words, so a defeated shorter
    match inside it (the "Adams" of "Jael Adams") is no run of its own.
    Equal-length ties are resolved by name-entry precedence; characters tied at
    the same precedence are all candidates of the one run. A gendered title
    before a surname replaces the candidates with the characters it fits. A
    run's tokens are its words plus the hyphens joining them.
    """
    runs: list[_NameRun] = []
    for sentence in paragraph.sentences:
        tokens = list(sentence.tokens)
        words = _matching_words(sentence)
        position = 0
        while position < len(words):
            best_length, winners = _winning_entry(words, position, entries)
            if winners:
                run = words[position : position + best_length]
                titled = _titled_candidates(tokens, run, characters)
                runs.append(_NameRun(_run_token_ids(tokens, run), winners if titled is None else titled))
            position += max(best_length, 1)
    return runs


def _titled_candidates(tokens: list[Any], run: list[tuple[str, bool, int]], characters: Sequence[Chapter]) -> dict[str, bool] | None:
    """The characters a surname *run* can name after a gendered title; None when it is not a surname or has no such title."""
    gender = title_gender_before(tokens, run[0][2])
    relatives = [character for character in characters if name_words(character.surname) == [word for word, _proper, _index in run]]
    if gender is None or not relatives:
        return None
    fitting = [character for character in relatives if character.gender in (gender, None)]
    return {character.id: len(fitting) == 1 for character in fitting}


def _winning_entry(
    words: list[tuple[str, bool, int]],
    position: int,
    entries: list[tuple[tuple[str, ...], Chapter, bool, int]],
) -> tuple[int, dict[str, bool]]:
    """The length of the longest entry matching at *position*, and the characters it names."""
    best_length = 0
    best_rank = len(entries) + 1
    winners: dict[str, bool] = {}
    for entry_words, character, unique, rank in entries:
        length = len(entry_words)
        if length < best_length or position + length > len(words):
            continue
        run = words[position : position + length]
        if [word for word, _proper, _index in run] != list(entry_words):
            continue
        if not run[0][1]:  # a name run starts at a proper noun
            continue
        if length > best_length:
            best_length = length
            best_rank = rank
            winners = {character.id: unique}
        elif length == best_length and rank < best_rank:
            best_rank = rank
            winners = {character.id: unique}
        elif length == best_length and rank == best_rank:
            winners[character.id] = winners.get(character.id, False) or unique
    return best_length, winners


def _run_token_ids(tokens: list[Any], run: list[tuple[str, bool, int]]) -> tuple[str, ...]:
    """The ids of a run's word tokens and of the hyphens between them."""
    word_indexes = {index for _word, _proper, index in run}
    first, last = run[0][2], run[-1][2]
    return tuple(str(tokens[index].id) for index in range(first, last + 1) if index in word_indexes or tokens[index].text in _NAME_HYPHENS)


def paragraph_names(paragraph: Paragraph, characters: list[Chapter], character_ids: set[str]) -> list[dict[str, str]]:
    """The NAMES links of *paragraph*: each name run's tokens, linked to its one verdict character.

    *character_ids* are the characters the paragraph's verdicts name. A run is
    linked when exactly one of its candidates is among them, so a name shared
    by several characters is linked once a judgement has picked one of them,
    and never while two remain. Pronouns and descriptions are not name runs,
    so they are never linked.
    """
    names: list[dict[str, str]] = []
    for run in _name_runs(paragraph, _name_entries(characters, _ambiguity(characters)), characters):
        chosen = [character_id for character_id in run.candidates if character_id in character_ids]
        if len(chosen) == 1:
            names.extend({"token_id": token_id, "character_id": chosen[0]} for token_id in run.token_ids)
    return names


def _verdict_ids(verdicts: list[dict[str, Any]]) -> set[str]:
    return {str(verdict["character_id"]) for verdict in verdicts}


def _pronoun_verdicts(
    paragraphs: Sequence[Sequence[Sentence]],
    paragraph_index: int,
    characters: Sequence[Chapter],
) -> list[dict[str, Any]]:
    """Pronoun evidence settled against nsubj names in this and earlier paragraphs."""
    verdicts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for sentence_index, sentence in enumerate(paragraphs[paragraph_index]):
        for token_index, token in enumerate(sentence.tokens):
            if token.pos != POS.PRON:
                continue
            character = resolve_pronoun(
                token.text,
                paragraphs,
                (paragraph_index, sentence_index, token_index),
                characters,
            )
            if character is None or character.id in seen:
                continue
            seen.add(character.id)
            verdicts.append({"character_id": character.id, "method": "pronoun", "confidence": 0.8})
    return verdicts


def _merge_pronoun_verdicts(
    verdicts: list[dict[str, Any]],
    waiting: list[Chapter],
    paragraph_index: int,
    paragraphs: Sequence[Sequence[Sentence]],
    characters: Sequence[Chapter],
) -> list[Chapter]:
    """Fold settled pronoun evidence into verdicts, removing settled candidates."""
    found = _pronoun_verdicts(paragraphs, paragraph_index, characters)
    existing = {verdict["character_id"] for verdict in verdicts}
    for verdict in found:
        if verdict["character_id"] not in existing:
            verdicts.append(verdict)
            existing.add(verdict["character_id"])
    return [character for character in waiting if character.id not in existing]


def _name_entries(characters: list[Chapter], ambiguity: dict[str, list[str]]) -> list[tuple[tuple[str, ...], Chapter, bool, int]]:
    """Every name-set entry as words, character, uniqueness, and precedence."""
    entries: list[tuple[tuple[str, ...], Chapter, bool, int]] = []
    for character in characters:
        for rank, entry in enumerate(name_set(character)):
            entry_words = _entry_words(entry)
            if entry_words:
                unique = len(ambiguity.get(_ambiguity_key(entry, rank), [])) <= 1
                entries.append((tuple(entry_words), character, unique, rank))
    return entries


def _entry_words(entry: str) -> list[str]:
    """An entry split into words, hyphenated pieces split apart, lowercased."""
    return name_words(entry)


def _ambiguity_key(entry: str, rank: int) -> str:
    return f"{rank}:{' '.join(_entry_words(entry))}"


def _matching_words(sentence: Any) -> list[tuple[str, bool, int]]:
    """A sentence's name-matching words with their token indexes, skipping only dep-licensed hyphens."""
    words: list[tuple[str, bool, int]] = []
    tokens = list(sentence.tokens)
    previous_dep = ""
    position = 0
    while position < len(tokens):
        token = tokens[position]
        if token.pos in (POS.PUNCT, POS.PART):
            if token.pos == POS.PUNCT and token.dep and token.text in _NAME_HYPHENS:
                following = tokens[position + 1] if position + 1 < len(tokens) else None
                licensed = (
                    token.dep == "punct"
                    and previous_dep in _NAME_PARTS
                    and following is not None
                    and following.pos == POS.PROPN
                    and following.dep in _NAME_PARTS
                )
                if not licensed:
                    words.append((token.text.lower(), False, position))
                    previous_dep = ""
                position += 1
                continue
            position += 1
            continue
        words.append((token.text.lower(), token.pos == POS.PROPN, position))
        previous_dep = token.dep if token.pos == POS.PROPN else ""
        position += 1
    return words


def parse_json_reply(text: str) -> Any:
    """Load a model JSON reply, allowing one surrounding markdown code fence."""
    stripped = text.strip()
    if stripped.startswith("```"):
        newline = stripped.find("\n")
        if newline < 0:
            raise ValueError("empty JSON code fence")
        stripped = stripped[newline + 1 :]
        if not stripped.endswith("```"):
            raise ValueError("unterminated JSON code fence")
        stripped = stripped[:-3].strip()
    return json.loads(stripped)


def judge_ambiguous(candidates: list[dict[str, Any]], *, complete: Any) -> dict[str, bool | None]:
    """Ask the model to judge each ambiguous candidate; answer per candidate key.

    *candidates* is `[{key, sentence, character_title, names}]`; the prompt
    numbers them, states each candidate character's names once, and asks for
    JSON verdicts. An answer that cannot be got — a model error, an
    unparseable reply — leaves that candidate None: unresolved, not false.
    """
    if not candidates:
        return {}
    lines = [
        f"{number}. {candidate['sentence']} - possibly mentioning "
        f"\"{candidate['character_title']}\" (names: {', '.join(candidate['names'])})"
        for number, candidate in enumerate(candidates, start=1)
    ]
    prompt = "\n".join(
        [
            "For each numbered sentence, decide whether it mentions the named character",
            "(a person, not just words that happen to match). Answer with a JSON object",
            "mapping each number to true or false, and nothing else.",
            "",
            *lines,
        ]
    )
    try:
        # A failed call is a pending candidate, not a crash: the paragraph
        # stays un-evaluated and the next trigger retries it.
        answer = complete(prompt)
    except Exception:  # pylint: disable=broad-except; any failure is a pending candidate, not a crash
        logger.warning("The mention judge's model call failed; the candidates stay un-evaluated", exc_info=True)
        return {candidate["key"]: None for candidate in candidates}
    try:
        verdicts = parse_json_reply(answer)
        if not isinstance(verdicts, dict):
            raise ValueError("not a JSON object")
    except (ValueError, TypeError):
        logger.warning(
            "The mention judge's answer was not a JSON verdict object; raw answer: %s",
            answer,
        )
        return {candidate["key"]: None for candidate in candidates}
    out: dict[str, bool | None] = {}
    for number, candidate in enumerate(candidates, start=1):
        value = verdicts.get(str(number))
        out[candidate["key"]] = bool(value) if isinstance(value, bool) else None
    return out


def evaluate_chapter_tier2(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals,too-many-branches
    chapter_id: str,
    *,
    owner: str,
    mentions_repo: Any,
    chapter_repo: Any,
    complete: Any = None,
    nlp: Any = None,
    no_ai: bool = False,
    ask_model: bool = True,
    cancel: threading.Event | None = None,
) -> None:
    """Evaluate a chapter's pending paragraphs (tier 2): the model judges the
    ambiguous evidence.

    The tier-1 pass leaves a paragraph un-stamped when its only evidence is
    ambiguous; this pass gathers those paragraphs' candidates, asks the model
    in one batch, and stamps each paragraph whose candidates are all settled —
    mentions as `method: "model"`, rejections as a no-mentions verdict. A
    candidate the model could not answer leaves its paragraph un-stamped for
    the next trigger to retry. With *ask_model* false the pass stops after NER
    and writes what that settled.

    *cancel* marks the pass superseded: checked before the batch is sent (an
    unanswered document costs nothing), and again before each paragraph's
    verdicts are stamped, so what a still-flying batch comes back with is
    discarded rather than written.
    """
    pending, chapter, characters, ambiguity = _gather(chapter_id, owner, mentions_repo, chapter_repo)
    if pending is None or chapter is None or _stop_requested(cancel):
        return

    if complete is None:
        complete = partial(_openai_complete, purpose="mention-judge", model=mention_judge_model())

    paragraph_indexes = {paragraph.id: index for index, paragraph in enumerate(chapter.paragraphs)}
    paragraph_sentences = [list(paragraph.sentences) for paragraph in chapter.paragraphs]
    stored = mentions_repo.paragraph_verdicts(owner, chapter_id=chapter_id)
    candidates: list[dict[str, Any]] = []
    per_paragraph: dict[str, tuple[Paragraph, list[dict[str, Any]], list[Chapter]]] = {}
    for paragraph_id in pending:
        paragraph_index = paragraph_indexes.get(paragraph_id)
        if paragraph_index is None:
            continue
        paragraph = chapter.paragraphs[paragraph_index]
        settled, waiting = _judge_paragraph(paragraph, characters, ambiguity)
        waiting = _merge_pronoun_verdicts(settled, waiting, paragraph_index, paragraph_sentences, characters)
        text = _paragraph_text(paragraph)
        settled, still_waiting = _settle_by_ner(text, settled, waiting, ambiguity, nlp)
        settled += kept_model_verdicts(stored.get(paragraph_id, []), settled, still_waiting)
        per_paragraph[paragraph_id] = (paragraph, settled, still_waiting)
        for character in still_waiting:
            candidates.append(
                {
                    "key": f"{paragraph_id}:{character.id}",
                    "sentence": text,
                    "character_title": character.title,
                    "names": name_set(character),
                }
            )

    if not candidates or not ask_model:
        if not _stamps_tier2_verdicts(per_paragraph, {}, characters, mentions_repo=mentions_repo, owner=owner, cancel=cancel):
            _refresh_rollup(chapter_id, owner=owner, mentions_repo=mentions_repo, chapter_repo=chapter_repo, chapter_title=chapter.title)
        return
    if _stop_requested(cancel):
        return

    api_key = os.environ.get(_KEY_ENV_VAR)
    if not api_key or not api_key.strip():
        logger.warning("OPENAI_API_KEY is not set: the ambiguous mention candidates stay un-evaluated")
        return

    if no_ai and candidates:
        logger.warning(
            "The model was needed to judge %d ambiguous mention candidate(s), "
            "but the call was prevented by the --no-ai setting; they stay un-evaluated",
            len(candidates),
        )
        return
    verdicts = judge_ambiguous(candidates, complete=complete)
    current_texts = _pending_texts_under_names(chapter_id, characters, owner=owner, mentions_repo=mentions_repo, chapter_repo=chapter_repo)
    per_paragraph = {
        paragraph_id: judged
        for paragraph_id, judged in per_paragraph.items()
        if current_texts.get(paragraph_id) == _paragraph_text(judged[0])
    }
    if _stamps_tier2_verdicts(per_paragraph, verdicts, characters, mentions_repo=mentions_repo, owner=owner, cancel=cancel):
        return
    _refresh_rollup(chapter_id, owner=owner, mentions_repo=mentions_repo, chapter_repo=chapter_repo, chapter_title=chapter.title)


def _pending_texts_under_names(
    chapter_id: str, judged_characters: list[Chapter], *, owner: str, mentions_repo: Any, chapter_repo: Any
) -> dict[str, str]:
    """The chapter's pending paragraphs' text as it is now, or nothing when the characters' names or genders are not the judged ones."""
    pending, chapter, characters, _ = _gather(chapter_id, owner, mentions_repo, chapter_repo)
    judged_names = {character.id: (name_set(character), character.gender) for character in judged_characters}
    current_names = {character.id: (name_set(character), character.gender) for character in characters}
    if pending is None or chapter is None or current_names != judged_names:
        return {}
    return {paragraph.id: _paragraph_text(paragraph) for paragraph in chapter.paragraphs if paragraph.id in pending}


def _stamps_tier2_verdicts(  # pylint: disable=too-many-arguments
    per_paragraph: dict[str, tuple[Paragraph, list[dict[str, Any]], list[Chapter]]],
    verdicts: dict[str, bool | None],
    characters: list[Chapter],
    *,
    mentions_repo: Any,
    owner: str,
    cancel: threading.Event | None,
) -> bool:
    """Stamp the model's verdicts per paragraph; say whether the run was cancelled.

    Each paragraph whose candidates all settled is stamped — mentions as
    `method: "model"`, rejections as a no-mentions verdict — and one the
    model could not answer stays un-stamped for the next trigger to retry.
    A post-answer cancellation still discards the rest: the verdicts were
    computed for a state the chapter has left behind.
    """
    now = datetime.now(timezone.utc).isoformat()
    stamps: list[dict[str, Any]] = []
    for paragraph_id, (paragraph, settled, waiting) in per_paragraph.items():
        if _stop_requested(cancel):
            return True
        settled = list(settled)
        unresolved = False
        for character in waiting:
            verdict = verdicts.get(f"{paragraph_id}:{character.id}")
            if verdict is True:
                settled.append({"character_id": character.id, "method": "model", "confidence": 1.0})
            elif verdict is None:
                unresolved = True
        if unresolved:
            if settled:
                stamps.append(_stamp(paragraph, settled, None, characters))
        else:
            stamps.append(_stamp(paragraph, settled, now, characters))
    if _stop_requested(cancel):
        return True
    if stamps:
        mentions_repo.stamp_many(stamps, owner=owner)
    return False


def _settle_by_ner(
    text: str,
    settled: list[dict[str, Any]],
    waiting: list[Chapter],
    ambiguity: dict[str, list[str]],
    nlp: Any,
) -> tuple[list[dict[str, Any]], list[Chapter]]:
    """The NER pass: a PERSON span exactly equal to one candidate's name-set
    entry — and to nobody else's — resolves that candidate deterministically.

    NER never rejects: a name the small model failed to tag falls through to
    the real judge.
    """
    person_spans = _ner_spans(nlp, text) if nlp is not None else []
    settled = list(settled)
    still_waiting: list[Chapter] = []
    for character in waiting:
        claimed_keys = [
            _ambiguity_key(entry, rank)
            for rank, entry in enumerate(name_set(character))
            if any(span.label_ == "PERSON" and _normalised(span.text) == _normalised(entry) for span in person_spans)
        ]
        if claimed_keys and all(len(ambiguity.get(key, [])) <= 1 for key in claimed_keys):
            settled.append({"character_id": character.id, "method": "name", "confidence": 1.0})
        else:
            still_waiting.append(character)
    return settled, still_waiting


def _ner_spans(nlp: Any, text: str) -> list[Any]:
    """The entity spans of *text* under the pipeline's spaCy model (None-safe)."""
    try:
        return list(nlp(text).ents)
    except Exception:  # pylint: disable=broad-except
        # NER is an optimisation, never a gate: a failure falls to the model.
        logger.warning("The NER pass failed; the candidates go straight to the model", exc_info=True)
        return []


def _normalised(name: str) -> str:
    """A name's comparison key: lowercased, hyphens and possessives flattened."""
    return " ".join(word for word in name.lower().replace("'", "").replace("-", " ").split())


def _openai_complete(  # pylint: disable=too-many-arguments
    prompt: str,
    *,
    purpose: str,
    model: str,
    instructions: str | None = None,
    cache_key: str | None = None,
) -> str:
    """One chat-completion, temperature 0, JSON out; its usage is logged under *purpose*.

    *instructions* go in a system message ahead of *prompt*, and *cache_key* is
    sent as ``prompt_cache_key`` so calls that share a prefix reach the same cache.
    """
    key = os.environ.get(_KEY_ENV_VAR, "")
    messages = [{"role": "user", "content": prompt}]
    if instructions is not None:
        messages.insert(0, {"role": "system", "content": instructions})
    body: dict[str, Any] = {"model": model, "messages": messages, "temperature": 0, "response_format": {"type": "json_object"}}
    if cache_key is not None:
        body["prompt_cache_key"] = cache_key
    response = httpx2.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json=body,
        timeout=120.0,
    )
    response.raise_for_status()
    payload = response.json()
    log_usage(purpose, model, payload)
    return _answer_text(payload["choices"][0])


def _answer_text(choice: dict[str, Any]) -> str:
    """The answer of one completion choice, or an error naming why there is none to use.

    JSON mode makes a complete answer parseable, so a refusal and a cut-off
    answer are the remaining ways to get no usable JSON, and each is named here
    rather than surfacing later as unparseable text.
    """
    message = choice.get("message") or {}
    content = message.get("content")
    if content is None:
        raise RuntimeError(f"The model refused: {message.get('refusal') or 'no reason given'}")
    if choice.get("finish_reason") == "length":
        raise RuntimeError("The model's answer was cut off at the token limit")
    return str(content)


def mention_judge_model() -> str:
    """The model the tier-2 judge calls."""
    return model_setting(_JUDGE_MODEL_ENV_VAR, _DEFAULT_JUDGE_MODEL)


def attribution_model() -> str:
    """The model the structured attribution pass calls."""
    return model_setting(_ATTRIBUTION_MODEL_ENV_VAR, _DEFAULT_ATTRIBUTION_MODEL)


def openai_complete(  # pylint: disable=too-many-arguments
    prompt: str,
    *,
    purpose: str,
    model: str,
    instructions: str | None = None,
    cache_key: str | None = None,
) -> str:
    """The shared chat-completion call used by the model-backed passes."""
    return _openai_complete(prompt, purpose=purpose, model=model, instructions=instructions, cache_key=cache_key)


def _stop_requested(cancel: threading.Event | None) -> bool:
    """Whether *cancel* has been asked to stop (never for a None cancel)."""
    return cancel is not None and cancel.is_set()


class MentionsJob:  # pylint: disable=too-few-public-methods
    """The evaluation of one chapter's pending paragraphs.

    Carries the chapter's scope and the repositories; `run` does the work
    (tier 1, then tier 2 for what tier 1 left pending). It is a plain object
    rather than a JobQueue job: the queue a chapter save could use is not
    wired in production, and a mentions evaluation wants no ordering
    guarantees beyond "after the commit" — which the caller guarantees by
    only constructing it after the save returned. One chapter per job; a
    character identity change schedules a :class:`DocumentMentionsJob` instead.

    *cancel* is the scheduler's cooperative stop signal — the job checks it
    at its own checkpoints and leaves the rest to a successor run.
    """

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        *,
        mentions_repo: Any,
        chapter_repo: Any,
        owner: str,
        chapter_id: str,
        sentence_repo: Any | None = None,
        cancel: threading.Event | None = None,
        refresh_markup: MarkupRefresh | None = None,
        nlp: Any = None,
    ) -> None:
        self.chapter_id = chapter_id
        self._repos = (mentions_repo, chapter_repo)
        self._sentence_repo = sentence_repo
        self._owner = owner
        self.cancel = cancel
        self._refresh_markup = refresh_markup
        self._nlp = nlp

    def run(self) -> None:
        """Evaluate every pending paragraph of the job's chapter, both tiers."""
        mentions_repo, chapter_repo = self._repos
        _evaluate_chapter(
            self.chapter_id,
            owner=self._owner,
            mentions_repo=mentions_repo,
            chapter_repo=chapter_repo,
            sentence_repo=self._sentence_repo,
            cancel=self.cancel,
            nlp=self._nlp,
        )
        if self._refresh_markup is not None and not _stop_requested(self.cancel):
            self._refresh_markup(self.chapter_id)


class DocumentMentionsJob:  # pylint: disable=too-few-public-methods
    """The evaluation of every manuscript chapter of one document.

    A character save that changed the identity properties triggers it: the
    ambiguity set is document-wide, so a rename re-judges the whole book. It
    evaluates one manuscript chapter at a time, checking *cancel* between
    chapters, and shares the scheduler's cooperative stop signal.
    """

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        *,
        mentions_repo: Any,
        chapter_repo: Any,
        owner: str,
        document_id: str,
        sentence_repo: Any | None = None,
        cancel: threading.Event | None = None,
        refresh_markup: MarkupRefresh | None = None,
        nlp: Any = None,
    ) -> None:
        self.document_id = document_id
        self._repos = (mentions_repo, chapter_repo)
        self._sentence_repo = sentence_repo
        self._owner = owner
        self.cancel = cancel
        self._refresh_markup = refresh_markup
        self._nlp = nlp

    def run(self) -> None:
        """Evaluate every manuscript chapter of the document, both tiers."""
        mentions_repo, chapter_repo = self._repos
        _evaluate_document(
            self.document_id,
            owner=self._owner,
            mentions_repo=mentions_repo,
            chapter_repo=chapter_repo,
            sentence_repo=self._sentence_repo,
            cancel=self.cancel,
            refresh_markup=self._refresh_markup,
            nlp=self._nlp,
        )


def _evaluate_document(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    document_id: str,
    *,
    owner: str,
    mentions_repo: Any,
    chapter_repo: Any,
    sentence_repo: Any | None = None,
    cancel: threading.Event | None = None,
    refresh_markup: MarkupRefresh | None = None,
    nlp: Any = None,
) -> None:
    """Both tiers for every manuscript chapter of *document_id*, in order.

    *cancel* is checked between chapters — a superseded evaluation stops and
    leaves the rest to its successor run.
    """
    for row in chapter_repo.list_by_document(document_id, owner):
        if _stop_requested(cancel):
            return
        if row.get("category") != "Chapter":
            continue
        _evaluate_chapter(
            row["id"],
            owner=owner,
            mentions_repo=mentions_repo,
            chapter_repo=chapter_repo,
            sentence_repo=sentence_repo,
            cancel=cancel,
            nlp=nlp,
        )
        if refresh_markup is not None and not _stop_requested(cancel):
            refresh_markup(row["id"])


def judge_document_mentions(  # pylint: disable=too-many-arguments
    document_id: str,
    *,
    owner: str,
    mentions_repo: Any,
    chapter_repo: Any,
    refresh_markup: MarkupRefresh | None = None,
    nlp: Any = None,
) -> None:
    """Ask the model about the ambiguous names left in each manuscript chapter of *document_id*."""
    for row in chapter_repo.list_by_document(document_id, owner):
        chapter_id = row["id"]
        if row.get("category") != "Chapter" or not pending_paragraph_ids(chapter_id, owner=owner, mentions_repo=mentions_repo):
            continue
        try:
            evaluate_chapter_tier2(chapter_id, owner=owner, mentions_repo=mentions_repo, chapter_repo=chapter_repo, nlp=nlp)
            if refresh_markup is not None:
                refresh_markup(chapter_id)
        except Exception:  # pylint: disable=broad-exception-caught
            logger.exception("Judging the ambiguous mentions failed for chapter %s", chapter_id)


def _evaluate_chapter(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    chapter_id: str,
    *,
    owner: str,
    mentions_repo: Any,
    chapter_repo: Any,
    sentence_repo: Any | None = None,
    cancel: threading.Event | None = None,
    nlp: Any = None,
) -> None:
    """Both tiers for one chapter's pending paragraphs, then the chapter rollup.

    It runs on every save, so it never calls the model: an ambiguous candidate
    that NER cannot settle stays pending. *cancel* is checked at the pipeline's
    own checkpoints — a superseded evaluation stops stamping and leaves the
    rest to its successor run. *nlp* is the spaCy model tier 2's NER step runs
    on; without it every ambiguous candidate stays pending.
    """
    if _stop_requested(cancel):
        return
    if sentence_repo is not None:
        evaluate_chapter_dialogue(
            chapter_id,
            owner=owner,
            chapter_repo=chapter_repo,
            sentence_repo=sentence_repo,
            cancel=cancel,
        )
    if _stop_requested(cancel):
        return
    evaluate_chapter_tier1(
        chapter_id,
        owner=owner,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        cancel=cancel,
    )
    if _stop_requested(cancel):
        return
    evaluate_chapter_tier2(
        chapter_id,
        owner=owner,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        nlp=nlp,
        ask_model=False,
        cancel=cancel,
    )
    if _stop_requested(cancel):
        return
    _refresh_rollup(chapter_id, owner=owner, mentions_repo=mentions_repo, chapter_repo=chapter_repo)


def _refresh_rollup(
    chapter_id: str,
    *,
    owner: str,
    mentions_repo: Any,
    chapter_repo: Any,
    chapter_title: str | None = None,
) -> None:
    """The chapter's own MENTIONS: the characters its paragraphs' valid verdicts name.

    A view, never a judgement — rebuilt from the paragraph verdicts after every
    evaluation, and marked stale by the same invalidation that marks them.
    """
    document_id = chapter_repo.find_document_id(chapter_id, owner)
    if document_id is None:
        return
    characters = chapter_repo.list_characters(document_id, owner)
    character_titles = {chapter.id: chapter.title for chapter in characters}
    mentioned: set[str] = set()
    total = 0
    for state in mentions_repo.paragraph_states(owner, chapter_id=chapter_id):
        if state["state"] != 3:
            continue
        for character_id in state["mentions"]:
            if character_id in character_titles:
                total += 1
                mentioned.add(character_id)
    mentions_repo.stamp_chapter(chapter_id, sorted(mentioned), owner=owner)
    logger.info("Mentions for chapter '%s': %d", chapter_title or chapter_id, total)


def refresh_chapter_rollup(
    chapter_id: str,
    *,
    owner: str,
    mentions_repo: Any,
    chapter_repo: Any,
    chapter_title: str | None = None,
) -> None:
    """Refresh a chapter's MENTIONS rollup from its paragraph verdicts."""
    _refresh_rollup(
        chapter_id,
        owner=owner,
        mentions_repo=mentions_repo,
        chapter_repo=chapter_repo,
        chapter_title=chapter_title,
    )


def mentions_titles_by_paragraph(
    document_id: str,
    *,
    owner: str,
    mentions_repo: Any,
    chapter_repo: Any,
) -> dict[str, str]:
    """Map paragraph ids to the comma-separated titles of their valid MENTIONS."""
    titles = {character.id: character.title for character in chapter_repo.list_characters(document_id, owner) if character.title}
    markup: dict[str, str] = {}
    for paragraph_id, character_ids in mentions_repo.document_mentions(document_id, owner).items():
        names = sorted({titles[character_id] for character_id in character_ids if character_id in titles})
        if names:
            markup[paragraph_id] = ",".join(names)
    return markup
