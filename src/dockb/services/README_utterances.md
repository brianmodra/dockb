# Utterances and Their Speakers

## Executive Summary

This note specifies a planned design. It attaches each line of dialogue to the character who speaks it, with a stored confidence, instead of attaching speakers to whole sentences. The line of dialogue becomes its own graph node, an utterance, which is also where the voice labels in [README_voice.md](README_voice.md) are stored.

Today the model's attribution pass credits every speaker in a paragraph with every quote in it. A two-person exchange in one paragraph therefore credits both people with both lines, so any question about what a character said returns the other character's lines too. Attaching the speaker to the quote itself removes that error. The editor shows the speaker of the quote at the caret and lets the writer correct it; corrections are kept in the chapter's markdown so that rebuilding the graph from the files never loses them.

## The utterance

An utterance is one logical quote: the dialogue group that `find_dialogue` returns as the spans sharing a `DialogueSpan.group`. It may be part of a sentence, or run across several sentences, and across paragraphs when one paragraph's quote continues into the next. It is the unit a person actually says, so it is the unit that carries a speaker.

```
(:Utterance {id, paragraph_id, ordinal, text, text_hash, checked_at})-[:SPANS {start_token, end_token}]->(:Sentence)
(:Utterance)-[:PART_OF]->(:Paragraph)
(:Utterance)-[:SPOKEN_BY {method, confidence, reference}]->(:Chapter)
```

- An utterance belongs to the paragraph where it starts, `paragraph_id`. Its `ordinal` counts, from 1, the utterances that start in that paragraph, in reading order.
- Its `text` is the words between its quote marks, without the marks: the paragraph text between them with surrounding whitespace removed, and, for a quote continued into following paragraphs, each paragraph's part so trimmed and joined by a single space. Its `text_hash` is the first four hex digits of the SHA-256 of that text in UTF-8.
- Its `id` is `{paragraph_id}:{h}:{n}`, where `h` is the first twelve hex digits of the same SHA-256 and `n` counts, from 1, the earlier utterances starting in the paragraph with the same text, so two identical "No." lines differ. Sentence ids cannot be used, because any change to a paragraph splits its sentences afresh with new ids, and `group` cannot be used, because every dialogue pass renumbers it. An unchanged quote therefore keeps its id, and everything attached to it, across passes and edits to the rest of its paragraph. An edited quote gets a new id, and the utterance under the old id is deleted, because what was attached to it described text that no longer exists.
- `SPANS` carries the inclusive token range of the quote inside each sentence it touches.
- `PART_OF` links the utterance to the paragraph where it starts. Paragraph ids survive edits while sentence ids do not, so this is how a chapter's utterances are found, and deleting a paragraph, chapter or document deletes the utterances that are part of it, so no utterance outlives its text.
- An interrupted quote ("I think," she said, "we should go.") is two utterances, because quote pairing makes it two groups. Each resolves its speaker separately.

## Speaker verdicts and confidence

`SPOKEN_BY` keeps the existing properties:

- `method` is `name` (confidence 1.0), `pronoun` (0.8), `gender` (0.8), `unresolved` (0.0), `model` (the model's own confidence), or `manual` (1.0).
- `reference` keeps the raw name or pronoun the deterministic pass found.

A `manual` verdict is the writer's own correction of a speaker, made in the editor or through a `set_speaker(utterance_id, character)` tool. Its source is the chapter's markdown (see [Manual corrections in the markdown](#manual-corrections-in-the-markdown)), and the graph edge is a copy of it. No pass writes one, and only the model may override one, under the rules in [When the model may override a correction](#when-the-model-may-override-a-correction).

An utterance may hold one `SPOKEN_BY` edge per method, so passes never delete each other's edges. A reader takes the speaker from the edge whose method comes first in this order:

1. `manual`
2. `model`
3. superseded `manual`
4. `name`
5. `pronoun`, `gender`
6. `unresolved`

The order is by method, not by confidence. The deterministic confidences are fixed per method rather than measured accuracy, so comparing them with the model's own confidence would compare two different scales. The model outranks a name tag because "nearest name beside the speech verb" misreads lines such as `"Come here," Mary told John`. Confidence is kept for filtering, such as the threshold a voice profile applies, not for choosing between methods.

An utterance is `disputed` when its `model` verdict names a different character from its `name` verdict or from a `manual` verdict that is not superseded; its `dispute_reason` is the `reason` the model gave, if any. It is worked out from the edges whenever the utterance is read, never stored, so it cannot fall out of step with them. Disputed utterances are the short list for the writer to check.

An edited quote is a new utterance, so after a save it shows its deterministic speaker, or its manual one, at once, and gains a `model` verdict when the structured attribution pass runs. An unchanged quote keeps its `model` verdict until that pass replaces it. Each dialogue pass replaces every utterance's deterministic edge, because a change to the narration around an unchanged quote, such as "she said" becoming "he said", can change it.

## Manual corrections in the markdown

Every graph fact except a manual correction can be rebuilt from the chapter files. Manual corrections are the writer's decisions, so they are kept in the markdown, where an import, a reconstruct or a reset cannot lose them.

- A paragraph with corrections writes `data-speakers` on its `data-par-id` span: a comma-separated list of `ordinal:Title@hash` entries, such as `data-speakers="1:Mary@3fa2,3:Jeremiah Adams@9c01"`.
  - The ordinal counts, from 1, the utterances that start in that paragraph; an utterance continued from the previous paragraph belongs to the paragraph where it starts.
  - The title is the character chapter's title, as the front matter's `pov` names a character, matched without regard to case. A title cannot contain a comma, because the comma separates entries.
  - The hash is the utterance's `text_hash` as it stood when the correction was made. It records which words the writer was looking at.
- Unlike `data-mentions`, the attribute is source data. Readers parse it into the paragraph's `manual_speakers` property, a list of the entries as written, and every write-back writes it back from that property, so it survives every rewrite of the file. An entry that does not parse is kept and never applied.
- The dialogue pass never rewrites an entry. The editor does not reload a chapter after a background write-back, so a rewritten attribute would disagree with the open buffer, and each save would then count the paragraph as changed, split it again and re-judge its mentions.
- A change to a paragraph's `data-speakers` alone counts as a change to that paragraph and clears its sentences' `dialogue_checked_at`, so the dialogue pass runs and applies it.
- The editor writes the attribute into its buffer, and the next save carries it. The `set_speaker` tool writes it to the chapter file through the server's chapter save path, under the chapter's lock. Both take the hash from the utterance as the server last returned it.

### Applying a correction

Every dialogue pass works out afresh which utterance each entry of a paragraph applies to, before any model is asked, and writes that utterance's `manual` edge. The edge carries `text_changed`, true for a stale correction:

- **Current**: the nth utterance's text still has the entry's hash. The edge goes on that utterance, with `text_changed: false`.
- **Re-homed**: the nth utterance's text no longer has the hash, but exactly one other utterance in the paragraph does, and no entry of that ordinal is current. The edge goes on that utterance, with `text_changed: false`. This repairs the common case of a quote added or removed earlier in the paragraph, with no model call.
- **Stale**: no utterance in the paragraph has the hash. The edge goes on the nth utterance, with `text_changed: true`, which the model may override. An edited quote, a typo fix included, makes its correction stale.
- Not applied: an entry whose ordinal the paragraph no longer has, and whose hash no utterance has, or whose title names no character. It stays in the file, so restoring the quote, renaming the character back, or correcting the title brings it back into force.
- When two entries resolve to the same utterance, the current or re-homed one wins over a stale one, and otherwise the later entry wins.

### When the model may override a correction

The structured attribution payload gives each utterance its manual speaker, if any, and `changed_since_manual`, the `text_changed` of its `manual` edge. The prompt tells the model to treat a manual speaker as authoritative, and to override it only when it is clearly wrong. Each answer may carry `overrides_manual: true` and a `reason`.

- **A current correction is never overridden.** The writer chose a speaker for exactly these words, and when the model disagrees it is most often a deliberate choice the model cannot see, such as one character imitating another. A model answer that names someone else marks the utterance `disputed` with its reason instead.
- **A stale correction may be overridden** only when the answer has `overrides_manual: true`, a `reason`, and confidence of at least 0.9. Any other disagreement marks the utterance `disputed`, and the correction stands.
- An accepted override writes the `model` edge with `overrides_manual: true` and the `reason`. A refused one writes the `model` edge without `overrides_manual`, keeping any `reason`, so the disagreement shows as a dispute.
- A `manual` edge is superseded when its `text_changed` is true and the utterance's `model` edge has `overrides_manual`. Superseded is worked out whenever the utterance is read, and nothing about it is written to the file: the server never rewrites the writer's entries, and a graph rebuilt from the files reaches the same answer at the next model pass.
- A superseded correction stays as evidence, ranked below the model verdict that replaced it. The writer resolves it in the editor by writing a fresh entry against the quote's present text: keeping the model's speaker writes that speaker, and restoring their own writes theirs. Either way the new entry is current, so the model can no longer override it unless the text changes.

## Speakers in the editor

The write-back that refreshes `data-mentions` and the `character` name spans also wraps each quote in `<span speaker="Title" utterance="ID">`: the title of its chosen speaker, and the utterance's id.

- The span covers the tokens between the quote marks. The file writes one sentence per line, so a quote that runs over several sentences, or into the next paragraph, is written as one span per sentence, each with the same `utterance`. That id is how the editor knows which quote the caret is in.
- `speaker` is empty when the chosen speaker is unresolved, or when the utterance has no verdict, so the quote still carries a span and can still be corrected.
- Like the name spans, it is derived from the graph, ignored by every reader, and dropped by the editor on save. It carries no method or confidence, so a model pass that changes only a confidence does not rewrite the file.
- A paragraph that a save changed is written without speaker spans, as it is without name spans, because its tokens were just re-read; the write-back after the passes the save schedules writes them again.
- A `character` span inside a quote nests inside the speaker span, and formatting nests inside both.

The editor shows the span's name for the quote at the caret, and asks for the rest only when the writer opens the speaker dialog, from `GET /api/utterances/{utterance_id}`:

```json
{
  "id": "p-42:9b3e07c51a2d:1", "paragraph_id": "p-42", "ordinal": 2,
  "text": "Why?", "text_hash": "e07c",
  "speaker": {"character_id": "c-john", "title": "John", "method": "model", "confidence": 0.95,
              "overrides_manual": true, "reason": "John answers Mary's order"},
  "superseded_manual": {"character_id": "c-mary", "title": "Mary"},
  "other_verdicts": [{"character_id": "c-john", "title": "John", "method": "pronoun", "confidence": 0.8, "reference": "he"}],
  "disputed": false,
  "dispute_reason": null
}
```

- `speaker` is the verdict chosen by method order. `superseded_manual` is null unless the model has overridden a correction of this quote. `other_verdicts` are the rest of its edges, in method order, leaving out the superseded correction, which `superseded_manual` already reports.
- An `unresolved` verdict has `character_id` `unresolved` and `title` null, because the sentinel is not a character.
- Each verdict carries `character_id`, `title`, `method` and `confidence`; `reference` only when the deterministic pass kept one, and `overrides_manual` and `reason` only when the model gave them. `superseded_manual` carries only `character_id` and `title`.
- `text` lets the editor refuse a correction on a quote with unsaved edits, and `text_hash` is the hash it writes into a new correction.
- An utterance the account does not own, or one that no longer exists, answers 404. `paragraph_id`, `ordinal` and `text_hash` are what a new `data-speakers` entry is written from.

## Changes to the passes

- **`speakers.find_speakers`**: already resolves one speaker per group, then copies it onto each sentence. It returns one verdict per utterance instead.
- **`dialogue_pipeline`**: whenever any sentence lacks `dialogue_checked_at`, writes every utterance of the chapter, with its `SPANS` and deterministic `SPOKEN_BY` edges, and deletes the chapter's utterances whose ids the pass no longer produces. Sentence stamps are still written only for sentences without `dialogue_checked_at`, but utterances are written for the whole chapter: one added or removed quote mark changes how every later quote pairs, and new sentence ids change the `SPANS` of unchanged quotes. When no sentence lacks the stamp, no text has changed since the last pass, so the pass does nothing.
- **`structured_attribution`**:
  - `build_payload` gives each paragraph an `utterances` list, in reading order, of the quotes starting in it: `id`, `text`, `deterministic_speaker` (a character id, or null when unresolved), `manual_speaker` (a character id, or null) and `changed_since_manual`. The model confirms or corrects those verdicts rather than judging blind.
  - The answer gains a top-level `utterances` object, `{id: {speaker_id, confidence, overrides_manual?, reason?}}`, beside the paragraph roles. Each entry is accepted or refused on its own: `speaker_id` must be a supplied character, `confidence` a number from 0 to 1, `overrides_manual` a boolean and `reason` a string when present. Ids the payload did not supply are ignored.
  - `apply_response` writes one `model` edge per answered utterance, replacing the utterance's previous one, and no longer writes any speaker onto sentences. It accepts or refuses each override of a manual correction by the rules above. An utterance the answer leaves out keeps its previous `model` edge, as a paragraph the answer leaves out keeps its verdicts.
  - A paragraph's `speaking` role still counts as a mention of that character, as before.
  - The model sees the quotes in order with their ids, so it can follow who speaks in an exchange with no speech tags, which the deterministic pass cannot do.
- **`sentence_repository`**: sentences no longer carry `SPOKEN_BY`. A chapter reset deletes the chapter's utterances and any sentence-level `SPOKEN_BY` edges left from before utterances existed.

## Migration

Existing chapters have sentence-level speakers and no utterances. They are rebuilt by the existing sweep, with no separate migration command:

```
dockb mentions sweep <document-title-or-id> --owner <username-or-user-id> --full
```

- `--full` clears every sentence's `dialogue_checked_at`, deletes the chapter's utterances and the old sentence-level `SPOKEN_BY` edges. The dialogue pass then builds each chapter's utterances and their deterministic speakers.
- The structured attribution pass in the same sweep writes the model's speaker for each utterance. Old sentence-level model verdicts are not converted, because a paragraph with several speakers cannot be split between its quotes without asking the model again.
- `--full` also re-judges every paragraph's mentions, so the sweep makes a model call per ambiguous paragraph as well as one per chapter. `--no-ai` rebuilds only the utterances and deterministic speakers, and a later run without it adds the model's verdicts.
- Like any sweep, it writes chapter files outside the server's per-chapter locks, so run it while the document is not being edited.
