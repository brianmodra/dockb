# Utterances and Their Speakers

## Executive Summary

This note specifies how DockB records who speaks each line of dialogue. Every quote in a chapter is stored as its own graph node, an utterance, linked to the character who speaks it. A quote can carry several verdicts, one per way of deciding: a speech-tag rule, the model, and the writer's own correction. A fixed order of methods picks the speaker, and a confidence is kept beside each verdict. Attaching the speaker to the quote, rather than to the sentence or paragraph, means two people talking in one paragraph are not credited with each other's lines.

The writer's corrections are kept in the chapter's markdown, as `data-speakers`, so rebuilding the graph from the files never loses them. Each correction records the words it was made on, which lets it follow its quote when quotes are added around it. The model may only override a correction once those words have changed; otherwise it can only mark the quote as disputed. The writer can also mark quoted text that nobody says as not dialogue, or a quote's speaker as unknown, and the model then never gives it a speaker. Chapter files mark each quote with its speaker, and the editor uses that mark to show who speaks the quote at the caret, to open a dialog for correcting it, and to highlight a character's words while the chapter list is filtered to the chapters where that character speaks.

## The utterance

An utterance is one logical quote: the dialogue group that `find_dialogue` returns as the spans sharing a `DialogueSpan.group`. It may be part of a sentence, or run across several sentences, and across paragraphs when one paragraph's quote continues into the next. It is the unit a person actually says, so it is the unit that carries a speaker.

```
(:Utterance {id, paragraph_id, ordinal, text, text_hash, checked_at})-[:SPANS {start_token, end_token}]->(:Sentence)
(:Utterance)-[:PART_OF]->(:Paragraph)
(:Utterance)-[:SPOKEN_BY {method, confidence, reference}]->(:Chapter)
```

- An utterance belongs to the paragraph where it starts, `paragraph_id`. Its `ordinal` counts, from 1, the utterances that start in that paragraph, in reading order.
- Its `text` is the words between its quote marks, without the marks: each sentence's part with surrounding whitespace removed, the parts joined by a single space, including the parts of a quote continued into following paragraphs. The space between sentences comes from this join because a sentence's last token may store no whitespace after it. Its `text_hash` is the first four hex digits of the SHA-256 of that text in UTF-8, with each `…` hashed as `...`, so a quote keeps its speakers when a save [tidies its ellipses](README_editing.md#ellipses).
- Its `id` is `{paragraph_id}:{h}:{n}`, where `h` is the first twelve hex digits of the same SHA-256 and `n` counts, from 1, the earlier utterances starting in the paragraph with the same text, so two identical "No." lines differ. Sentence ids cannot be used, because any change to a paragraph splits its sentences afresh with new ids, and `group` cannot be used, because every dialogue pass renumbers it. An unchanged quote therefore keeps its id, and everything attached to it, across passes and edits to the rest of its paragraph. An edited quote gets a new id, and the utterance under the old id is deleted, because what was attached to it described text that no longer exists.
- `SPANS` carries the inclusive token range of the quote inside each sentence it touches.
- `PART_OF` links the utterance to the paragraph where it starts. Paragraph ids survive edits while sentence ids do not, so this is how a chapter's utterances are found, and deleting a paragraph, chapter or document deletes the utterances that are part of it, so no utterance outlives its text.
- An interrupted quote ("I think," she said, "we should go.") is two utterances, because quote pairing makes it two groups. Each resolves its speaker separately.

## Speaker verdicts and confidence

`SPOKEN_BY` carries:

- `method` is `name` (confidence 1.0), `pronoun` (0.8), `gender` (0.8), `unresolved` (0.0), `model` (the model's own confidence), or `manual` (1.0).
- `reference` keeps the raw name or pronoun the deterministic pass found.

A `manual` verdict is the writer's own correction of a speaker, made in the editor's speaker dialog. Its source is the chapter's markdown (see [Manual corrections in the markdown](#manual-corrections-in-the-markdown)), and the graph edge is a copy of it. No pass writes one, and only the model may override one, under the rules in [When the model may override a correction](#when-the-model-may-override-a-correction).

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
- The editor writes the attribute into its buffer, and the next save carries it. It takes the hash from the utterance as the server last returned it.

### Applying a correction

Every dialogue pass works out afresh which utterance each entry of a paragraph applies to, before any model is asked, and writes that utterance's `manual` edge. The edge carries `text_changed`, true for a stale correction:

- **Current**: the nth utterance's text still has the entry's hash. The edge goes on that utterance, with `text_changed: false`.
- **Re-homed**: the nth utterance's text no longer has the hash, but exactly one other utterance in the paragraph does, and no entry of that ordinal is current. The edge goes on that utterance, with `text_changed: false`. This repairs the common case of a quote added or removed earlier in the paragraph, with no model call.
- **Stale**: no utterance in the paragraph has the hash. The edge goes on the nth utterance, with `text_changed: true`, which the model may override. An edited quote, a typo fix included, makes its correction stale.
- Not applied: an entry whose ordinal the paragraph no longer has, and whose hash no utterance has, or whose title names no character and is neither `-` nor `?`. It stays in the file, so restoring the quote, renaming the character back, or correcting the title brings it back into force.
- When two entries resolve to the same utterance, the current or re-homed one wins over a stale one, and otherwise the later entry wins.

### Quoted text that nobody says

An entry whose title is `-`, such as `2:-@3fa2`, says that the quote is not dialogue: a sign, a title, or a word in scare quotes. It is an entry like any other, so it is applied and kept by the same rules, and choosing a speaker for the quote replaces it.

- Its `manual` edge points at the `unresolved` sentinel, so the quote has no speaker and counts for nobody.
- It is never superseded, even when its words have changed, and the utterance is never `disputed`. The structured attribution payload leaves the quote out, so the model is not asked who speaks it. A `model` edge from before the writer's choice stays, and takes effect again if the entry is removed.
- The quote keeps its speaker span, with an empty `speaker`, so the writer can still open its dialog.

### A speaker the writer says is unknown

An entry whose title is `?`, such as `2:?@3fa2`, says that somebody speaks the quote but that the writer gives it no character. It follows every rule of a `-` entry above. Its `manual` edge also carries `speaker_unknown: true`, and so does its verdict in the dialog's record, so that the dialog can tell the two choices apart.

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
- A save's reply carries the spans of every quote, changed or not, because the editor shows that reply and does not reload after the background passes. `expected_speaker_marks` works them out as the dialogue pass will, without writing to the graph, so the save does not race a pass already running. A changed quote's record answers 404 until the pass has stored it, moments later.
- A paragraph changed by a hand edit of the file is written without speaker spans when the chapter is opened; the write-back after its next passes writes them.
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
- Each verdict carries `character_id`, `title`, `method` and `confidence`; `reference` only when the deterministic pass kept one, `overrides_manual` and `reason` only when the model gave them, and `speaker_unknown` only when the writer chose it. `superseded_manual` carries only `character_id` and `title`.
- `text` lets the editor refuse a correction on a quote with unsaved edits, and `text_hash` is the hash it writes into a new correction.
- An utterance the account does not own, or one that no longer exists, answers 404. `paragraph_id`, `ordinal` and `text_hash` are what a new `data-speakers` entry is written from.

Each row of the editor's chapter list (`GET /api/chapters?document=…`) carries `spoken`: the sorted ids of the characters chosen as the speaker of at least one of the chapter's quotes. It uses the same choice as the speaker span, so the chapter list's **Spoken** filter finds a chapter exactly when one of its quotes is shown as the character's. An unresolved or unattributed quote counts for nobody, and a verdict the choice passed over does not count. It is read on every list fetch, so it reflects the passes that have finished by then.

## The passes

- **The dialogue pass** (`dialogue_pipeline`) runs whenever a sentence of the chapter lacks `dialogue_checked_at`, and then writes every utterance of the chapter, not only those of the changed sentences: one added or removed quote mark changes how every later quote pairs, and re-split sentences change the `SPANS` of unchanged quotes. It deletes the chapter's utterances whose ids it no longer produces. When no sentence lacks the stamp, no text has changed since the last pass, so it does nothing.
- **The structured attribution pass** sends each paragraph's quotes, in reading order, with their `id` and `text`, and in its trailing `hints` block each quote's `deterministic_speaker` (null when unresolved), `manual_speaker` and `changed_since_manual`, so the model confirms or corrects those verdicts rather than judging blind, and can follow who speaks in an exchange with no speech tags, which the deterministic pass cannot. The answer's top-level `utterances` object, `{id: {speaker_id, confidence, overrides_manual?, reason?}}`, sits beside the paragraphs' characters; each entry is accepted or refused on its own, and ids the payload did not supply are ignored. In the prompt, utterance and character ids are the short aliases `README_mentions.md` describes. It writes one `model` edge per answered utterance, replacing that utterance's previous one; an utterance the answer leaves out, or one outside the paragraphs the pass judges (README_mentions.md §2), keeps its `model` edge, as a paragraph the answer leaves out keeps its verdicts. A quote's speaker is listed among its paragraph's characters, so speaking counts as a mention.
- **A model speaker the chapter never names is refused** (`split_unnamed_speakers`). A speaker is named when a mention anywhere in the chapter resolves to them, when a deterministic or `manual` edge of that quote already gives them the quote, or when they are the chapter's point-of-view character. Model mentions count, both those stored and those in the same answer, except a model mention in a paragraph where the answer has the character speak: the model lists a quote's speaker among its paragraph's characters, so that mention may be there only because they speak, and the guess would confirm itself. Otherwise the model has given the quote to someone the character database lacks, such as an officer whose name is spelt differently in the chapter, and picked the nearest character it was offered. A refused answer deletes the quote's previous `model` edge, because that edge is likely the same guess, and logs an INFO line naming the quote, the character and the model's reason. The refused speaker is also left out of the paragraph's mentions, unless the paragraph already mentioned them, so the guess leaves no mention that would name them on a later pass. The quote then shows its deterministic speaker.
- **Sentences carry no `SPOKEN_BY`.** A chapter reset deletes the chapter's utterances along with any sentence-level `SPOKEN_BY` edges written before utterances existed.

## Migration

A chapter written before utterances existed has sentence-level speakers and no utterances. The sweep rebuilds it; there is no separate migration command:

```
dockb mentions sweep <document-title-or-id> --owner <username-or-user-id> --full
```

- `--full` clears every sentence's `dialogue_checked_at`, deletes the chapter's utterances and the old sentence-level `SPOKEN_BY` edges. The dialogue pass then builds each chapter's utterances and their deterministic speakers.
- The structured attribution pass in the same sweep writes the model's speaker for each utterance. Old sentence-level model verdicts are not converted, because a paragraph with several speakers cannot be split between its quotes without asking the model again.
- `--full` also re-judges every paragraph's mentions, so the sweep makes a model call per ambiguous paragraph as well as one per chapter. `--no-ai` rebuilds only the utterances and deterministic speakers, and a later run without it adds the model's verdicts.
- Like any sweep, it writes chapter files outside the server's per-chapter locks, so run it while the document is not being edited.
