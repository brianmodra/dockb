# Character Mentions

## Executive Summary

This note describes how DockB decides which paragraphs mention which characters, and keeps the answer in the graph so that a search reads stored verdicts instead of judging text each time. Each paragraph is in one of four states, from never checked to checked with a verdict that a later edit has made stale. Simple name rules settle the clear cases at once. Named-entity recognition settles more of them in the background straight after a save, which never calls the model. The model settles the rest when the writer or an operator asks for it, or, in a document whose writer has turned that on, after hours, once a night for each chapter saved that day. The verdicts are mirrored into the chapter's markdown as `data-mentions` and name spans, which readers ignore.

The need comes from questions like "which paragraphs involve Karakas?", where one name can belong to two people and one person can go by several names. The same background work runs the dialogue pass, which records each quote as an utterance with its speaker, as README_utterances.md specifies. A separate whole-chapter model pass, run on request or after hours (from 10pm in the writer's time zone unless they choose another time), confirms mentions and names each quote's speaker. Because that pass is the main model cost, it orders its prompt so the model's cache can reuse everything before the first edit, sends short aliases instead of ids, and asks only about the paragraphs an edit may have changed, and only which characters each mentions; a save that changed nothing calls no model, and every model call logs the tokens it was billed.

## 1. The graph: a MENTIONS relationship, and four paragraph states

A mention is stored as a relationship from the paragraph to the character chapter's node, never as a property list:

```
(:Paragraph)-[:MENTIONS {method: "name" | "model", confidence: float}]->(:Chapter)
```

- **A relationship**, because a paragraph can mention several characters and because the search then is a one-hop query.
- **Paragraph granularity**, the unit the tools return, even when a judgement was made from a sentence's context.
- `method` says how the verdict was reached: a deterministic name match, or the model's judgement.

Each quote is an utterance that carries its speakers beside the paragraph verdicts; the graph shape is specified in [README_utterances.md](README_utterances.md):

```
(:Utterance)-[:SPOKEN_BY {method, confidence, reference}]->(:Chapter)
```

- The dialogue pass writes the deterministic `method`, `name`, `gender`, or `unresolved`, with `confidence` 1.0, 0.8, or 0.0 respectively.
- `reference` keeps the raw name or pronoun that was found, even when no character resolved.
- Unresolved speakers point at a sentinel Chapter with `id: 'unresolved'`, so no utterance is left without an edge.
- The structured attribution pass writes its `model` speaker on each quote it answers for, and the writer's corrections become `manual` edges, as README_utterances.md specifies.

The tokens of a character's actual name link to that character:

```
(:Token)-[:NAMES]->(:Chapter)
```

- A name is one winning tier-1 match: every token of it, whether or not spaCy tagged it `PROPN`, plus a hyphen joining its words, so "Jer-bear" links three tokens. Pronouns and descriptions ("he", "the older man") are never name matches, so they are never linked, even when a verdict names their character.
- A name is linked when exactly one of the characters it could name is among the paragraph's verdicts. A unique name is linked as soon as tier 1 matches it; a name several characters share ("Mordecai") is linked once tier 2 or structured attribution picks one of them, and stays unlinked while two remain.
- Each pass writes the paragraph's links with its verdicts and replaces the old ones, so a name that is removed or no longer resolves loses its link. A changed sentence drops its tokens' links at save, because a kept token id can hold new text, and a reset drops them with the verdicts.

A "he" or "she" word that the model has settled links to the character it means:

```
(:Token)-[:REFERS_TO]->(:Chapter)
```

- It is a relationship of its own, so that counts of a character's names leave pronouns out.
- The markdown wraps the word in the same `<span character="Title">` as a name, so the editor highlights and finds both alike.
- A pronoun that means somebody outside the cast, or that the model is unsure of, has no link.
- Structured attribution replaces a paragraph's links when it writes its verdicts. A changed sentence and a reset drop them, as they drop the name links.

Each paragraph is in exactly one of four states, and every part of the pipeline asks for paragraphs by state:

| State | Meaning | Encoding |
|---|---|---|
| 1 | never evaluated, or sent back | no `mentions_checked_at` property; any MENTIONS are from an unfinished evaluation, or were kept when a character's names changed |
| 2 | evaluated, no mentions | `mentions_checked_at` set, no MENTIONS |
| 3 | valid MENTIONS | `mentions_checked_at` set, MENTIONS with `stale` absent or false |
| 4 | invalidated | `mentions_checked_at` set, MENTIONS with `stale: true` |

A paragraph that turns out to mention nobody carries its verdict as **state 2**— the absence of MENTIONS with the stamp set means "checked and none", which is different from "never asked". Stale verdicts are **kept** (marked `stale`) rather than deleted, so state 4 is visible and the old verdict survives until re-judgement replaces it.

**Chapters carry the rollup.** The same MENTIONS relationship runs one level
up, chapter to character — a chapter mentions a character when any of its
paragraphs' valid verdicts do — and is maintained at the same time as the
paragraphs: each paragraph evaluation refreshes its chapter's rollup from the
chapter's valid verdicts, and invalidation (which marks the paragraphs) marks
the chapter's rollup stale with them. The rollup is a view, not a separate
judgement: nothing about a chapter is ever judged that its paragraphs did
not.

**The markdown file carries the same view.** A canonical paragraph span may
have `data-mentions`, a comma-separated, HTML-escaped list of the character
chapter titles named by that paragraph's valid MENTIONS. The graph supplies the
list; save, open reconciliation, materialization, and the asynchronous
mention/structured passes refresh the attribute. Readers ignore it, so it never
becomes paragraph text and a hand edit of it never creates a graph change.
The NAMES links are mirrored the same way: each character name is wrapped in a
`<span character="Title">`, the title of the character the tokens name. The
same writes refresh it, readers ignore it, and the editor drops it on save.
A paragraph the save itself changed or added is written without name spans,
because its tokens were just re-read; the mention passes that the save
schedules link them again and their markup refresh writes the spans. The same
writes, under the same rule, wrap each quote in a derived
`<span speaker="Title" utterance="ID">`, specified in README_utterances.md.

## 2. The name set, and the two judgement tiers

A character's **name set** is every string that can count as naming them, in precedence order: each nickname, `first_name`, `surname`, then the full name (`first_name`, `middle_names`, `surname` joined with spaces). For Jeremiah Edgar Adams (nicknames: Adams, Jer, Jer-bear) that is: *Adams*, *Jer*, *Jer-bear*, *Jeremiah*, *Jeremiah Edgar Adams*. A hyphenated entry matches its PROPN token run when the hyphen is a `punct` token between `compound`/`nsubj` name tokens.

When the only evidence is **ambiguous** — the same name shared by two or more of the document's characters at the same precedence ("Mordecai" could be Tobias or Ian; "Adams" could be two characters' nickname) — then after using Tier 1 logic, Tier 2 will be tried, and if it is still not 100% certain, then Tier 3. A nickname outranks another character's surname, so that case is not ambiguous.

**Tier 1 — deterministic.** A paragraph mentions a character when one of the name set's entries appears in it as whole words, matched against the graph's dependency-labelled token runs. A match starts at a `PROPN` token, or at a capitalised noun, adjective, interjection or `X`, because spaCy often takes an uncommon name such as "Dafydd" for one of those. A capitalised verb counts only inside a sentence, and a grammatical word never does, so "Mark my words" and "Will he come?" name nobody. This settles every unambiguous case and never calls the model.

**Tier 2 — deterministic context.** Within a candidate sentence, the token
sequence may complete a *longer* name-set entry of another character: "Jael"
before "Adams", or "Jeremiah Edgar" before it. At each position of the
sentence, the **longest adjacent-run match** wins, and the defeated shorter
match (the nickname "Adams") creates no verdict for the character it would
have named. A name shared at the same precedence with no longer run to complete
it stays unresolved.
Possessive clitics are ignored when matching ("Jael's" names Jael).

A capitalised title with a gender (Mr, Miss, Aunt; `titles.py`) directly before
a surname names only the characters with that surname whose `gender` is the
title's or is not set. This comes before name precedence, so "Miss Adams" is
Jael although "Adams" is Jeremiah's nickname. When several characters fit, the
name is ambiguous between them; when none does, as in "Miss Karakas", it names
nobody. A title without a gender (Dr, Inspector) does not disambiguate a shared
surname.

**Pronouns — the model only.** No rule reads a pronoun as a mention. The nearest
earlier name of the right gender is often not the person meant, and the cast does
not hold every guard and waiter who can be "he".

Structured attribution asks about pronouns first, in a model call of its own
(`pronoun_attribution.py`), because a single answer holding both kept leaving out the
speakers of quotes that name nobody. The question numbers each "he" and "she" word of
the chapter by paragraph and place, as in `She{4.1}`, and the answer gives each number
of the judged paragraphs a character, `other` for somebody outside the cast, or
`unsure`. The number holds the paragraph's because the model loses its place when
each paragraph counts from one. An answer whose character has the other gender
counts as unsure. The second question shows each settled pronoun with its answer,
as in `She{C4}` or `him{other}`, and every character a paragraph's pronouns mean is
among its mentions with a confidence of at least 0.9. When the first call fails or its
answer is unusable, the second is not made and nothing is written. A chapter with no
such pronoun to judge skips the first call. "They", "I" and "you" are not asked about.

**Structured attribution — whole chapter.** A separate pass sends the entire
chapter as JSON: paragraphs in order with `id`, `text`, and the character ids
of their valid `name` MENTIONS, plus a character map keyed by id with
`first_name`, `middle_names`, `surname`, `nicknames`, and `gender`, and `role` and
`occupation` when the character chapter has them. Each is the text after the label of the
first paragraph that starts with "Role in Story:" or "Occupation:", ignoring case
(`ChapterRepository.character_descriptions`). The model needs them to resolve a description
such as "the sergeant", because names and gender alone do not say who is a police officer.
Only these two lines are sent, because a whole character chapter can be long. The instructions go in the system message and the
input in the user message, ordered from what changes least to what changes
most: the character map, then each paragraph's id, text and quotes (id and
words), then one `hints` block with each paragraph's existing mentions and each
quote's speakers. OpenAI caches a prompt by its exact prefix, so this order lets
a pass reuse the cached instructions, characters and every paragraph before the
first edit, while the hints, which a save changes most often, sit after them.
The call carries `prompt_cache_key` `dockb-attribution-<document id>`, so the
passes of one book are routed to the same cache. It sends no cache-retention
setting, because the accepted parameter differs between models and a refused one
fails the call; the `cached_tokens` of the usage log shows how much the cache
serves. The prompt
replaces every id with a short alias (`P1`, `C1`, `U1`; `prompt_aliases`),
because a UUID costs about twenty tokens and the answer repeats one for every
character of every paragraph. The answer is mapped back to real ids before it
is validated, and an alias the prompt did not use, or a real id, counts as an
unknown id. The model
answers with a JSON object whose `paragraphs` object maps each supplied
paragraph alias to an object from character alias to confidence, `{"C3": 0.95}`,
and `{}` for a paragraph that names nobody. The prompt asks for every paragraph,
even an empty one, so a paragraph the model skipped is told apart from one it
judged empty; with aliases an empty paragraph costs a few tokens. The answer
lists the characters a paragraph names, refers to through a pronoun or
description, refers to in passing, or gives a quote to. A listener is listed only
when the words refer to them, by name ("Pleased to meet you Mr Mordecai") or with
a word such as "you" or "we", because otherwise every line of a conversation
would mention everyone in it. It leaves out a character who is only present. When a
name the name rules matched means something else there, such as a card game, the
answer gives that character exactly 0, and the match and its NAMES links are
dropped. Leaving the character out, or any other confidence, keeps the match, so
that a slip by the model cannot lose a real name. The paragraph's stored hash is
the one without the dropped match, so the paragraph is judged again if the name
rules find the match again, and not otherwise. It gives no roles, because only
whether a character is mentioned is written. Only an answer that is not such an object is rejected whole; otherwise
each paragraph is validated on its own (`parse_response`), so one malformed
entry costs that paragraph and not the chapter. Rejected and missing paragraphs
keep their verdicts and stamps; the accepted ones are written. The writer can save while
the model is answering, so the pass reads the chapter again before it writes, and
discards the answer for each paragraph, and its quotes, whose hash is no longer the one it sent. Writing it would put
the old text's name matches back and mark the paragraph checked, and no later
pass removes a name match from a checked paragraph. The save that changed the
paragraph has put the chapter back on the dirty list, so it is judged again. Whenever a paragraph is skipped, or the whole answer is
rejected, the warning names the chapter and any skipped ids. The answer itself is never logged, because
the log is outside the access checks that protect a manuscript. The speaker
of each quote comes from the answer's separate `utterances` object, one per
quote, as README_utterances.md specifies. A character the answer gives below
`0.5` is omitted. An accepted paragraph keeps its `name` verdicts
unchanged, whatever the answer says about those characters, and takes the
answer's other mentions in place of every earlier `model` verdict, tier 3's
included, so a character the answer no longer names loses the mention. A name
verdict never becomes a `model` one, because a later answer that
omitted the character would then remove it, and the name rules re-check a
paragraph only when its text changes. An earlier guess
is never sent back as an existing mention, because the prompt calls those
explicit and the guess would confirm itself on every later pass.
The pass refreshes the chapter rollup after writing.
The model answers only for the paragraphs that may have changed, and sees the
whole chapter as context, because output costs four times as much as input and
the cache serves most of the context. Each Paragraph node keeps an
`attribution_hash` of what the pass sent for it (`paragraph_hashes`). The
model's own verdicts are not in it, so it changes only when what the model reads
changes. A paragraph is judged when its hash differs from the stored one, or
none is stored, and so are its neighbours (`paragraphs_to_judge`), because an
edit can move a pronoun's referent or the turns of a conversation around it,
mostly forwards. The input ends with a `judge`
list of those paragraphs. The answer is required, and read, only for them; an
answer for any other paragraph or its quotes is ignored, and the others keep
their verdicts and speakers. A hash is stored only for an accepted paragraph, so
a rejected or missing one is judged again by the next pass. A paragraph still in state 1 or 4 is
judged as well, even with an unchanged hash: an edit that is undone restores the
old hash but leaves the paragraph's verdicts stale. A pass with no
paragraph to judge calls no model, which is why an unchanged save costs
nothing. A change of attribution model, either prompt or any character, its role and occupation lines
included, changes every hash, so the
next pass judges the whole chapter. The sweep's `--full` judges every
paragraph.

**Tier 3 — NER, then the model.** First a NER pass (spaCy's entity spans, from
the `en_core_web_sm` model that `ChapterService` hands each MentionsJob and that
the sweep loads itself) runs on the candidate paragraph's text: a `PERSON` span
whose text exactly equals one candidate's name-set entry resolves that
character — deterministically, with no model call. Without a spaCy model the
step settles nothing and every candidate goes to OpenAI. NER is
never a rejector: a name the small model fails to tag as a person ("Tobi",
"Jer-bear" — fiction is exactly where it misses) must not conclude "not a
mention", so everything else falls through. A save stops here: it writes what NER settled and
leaves the remainder — shared names with no completing span — to the structured
pass, whose answer would replace the judge's anyway. After a character's
identity change, and in a sweep, the remainder is sent to OpenAI in one batched prompt
(numbered sentences, the character's names stated once, JSON verdicts back:
`{"1": true, "2": false, ...}`); one surrounding JSON code fence is accepted,
and each verdict is written as `method: "model"`. The key is
`OPENAI_API_KEY` from the environment; a missing key, a network failure, or an
unparseable answer is **benign**: the paragraph
simply stays un-evaluated and is retried by the next trigger. A rejected answer
is reported in a warning that leaves out its text. An answer is discarded for a paragraph that
was edited or settled while the model was answering, and for every paragraph
when a character's names or gender changed.

## 3. What invalidates a verdict

| Event | Effect |
|---|---|
| A save changes a paragraph's text | The save's diff already names the changed paragraphs, and the paragraph repository's CHANGED write invalidates them: their MENTIONS become stale (state 4), or a "mentions nobody" stamp is cleared (state 1), so the mention passes and the structured pass re-judge them from the new text. Deleted paragraphs' MENTIONS die with the node. |
| A save changes a sentence's text | `dialogue_checked_at` is cleared; the next evaluation re-finds the chapter's dialogue, fixes quote marks on the graph tokens, and rewrites the chapter's utterances with fresh deterministic speakers. Canonical markdown is untouched. |
| A character's identity changes (name parts, nicknames, gender) | The save sends back for evaluation every manuscript paragraph that contains one of the character's old or new names (`mark_character_mentions_outdated`). Its verdicts on that character, and on every character who shares a word of the name, become stale: Jeremiah losing the nickname "Adams" changes whom "Adams" names for Jael too. If none of its verdicts do, its stamp is cleared (state 1). The model's verdicts on other characters stay valid and the evaluation keeps them, because it calls no model that could infer them again. A paragraph without the name is not re-checked, so a "she" that a new gender would now settle waits for its chapter's next save. |
| A character chapter is deleted | Its node dies; MENTIONS pointing at it die with it. Nothing dangles. |
| A save that changed nothing relevant, or a restart | Nothing: the verdict is in the database and survives. |

## 4. What triggers an evaluation

A search never evaluates. The deterministic/dialogue triggers are chapter saves, the `/analyse-chapter-mentions` command and the sweep CLI. Those auto triggers go through **`mentions_scheduler.py`**, which runs evaluations on a single worker thread in FIFO order and, per triggering chapter, keeps at most one running evaluation and one pending — freshest — factory: a save that lands while that chapter's evaluation is running cancels it (cooperatively) and queues the latest state next, and a burst of saves queues the fresh state once, not once per save (its module docstring carries the coalescing and cancellation semantics; an already-sent model batch may finish, but its verdicts are discarded).

Every scheduled evaluation first **tags the names**: each capitalised word in a name that can mean only one character becomes `PROPN` in the graph, because the speaker rules look for names only among `PROPN` tokens and spaCy misses uncommon ones. A name several characters share keeps spaCy's tag. A rewritten sentence gets spaCy's tags back, and the evaluation its save schedules corrects them again.

The evaluation then runs one **dialogue pass** for the chapter: it pairs the document's dialogue quotes across paragraphs, writes the normalized marks and dialogue spans to the graph, resolves the speaker of each quote, and writes the chapter's utterances with their deterministic SPOKEN_BY verdicts. Paragraph mentions are then evaluated against the same chapter, so both kinds of cached verdict come from one background job and one cancel signal.

The **structured attribution pass** is scheduled by every manuscript chapter save, after the MentionsJob, and run by the `/analyse-chapter-mentions` command and the sweep CLI (below). **`attribution_scheduler.py`** keeps a dirty list, with one entry per chapter: the account it belongs to and when it was last saved. One worker thread runs the entries one at a time. An entry is due once the clock passes the first after-hours start following its last save, by the account's own start time and time zone, so a day's editing of a chapter ends in one model call that night. Each save moves the entry to the start after that save, so a chapter saved after a night's run has begun waits for the next night. The model costs money per call and its answers are needed only for searching and reading back speakers, so it runs once the writer's day is over rather than while they write. A `/analyse-chapter-mentions` entry is due at once, because the writer asked for it, and when it leaves paragraphs unjudged their retry waits for after hours as an entry of its own (`chapter_retry`). The worker starts nothing while `mentions_scheduler.py` has work queued or running, because the attribution pass sends the model the mentions and quotes that work writes. A day's work waits hours for its run, so the list is kept in the account store's `pending_model_work` table, one row per saved chapter or changed character, and rebuilt when the server starts; a `/analyse-chapter-mentions` entry is never written, because it runs at once and its caller is waiting on it. A row is removed when its job has finished or failed, unless the chapter was saved again meanwhile, so a server that stops mid-job runs the job again after its restart, while a job that fails leaves that chapter for its next save, a request or a sweep.

After-hours model work that a save causes runs only in a document whose `nightly_attribution` is on. It is off by default, because these calls cost money and nobody asked for them. Every save still puts its entry on the list, and the job reads the setting when it runs: turning it on covers the chapters already saved that day, and turning it off stops what waits. The setting covers the structured pass, with its pronouns, and the tier-3 judge of a changed character. With it off, a paragraph the free passes leave in state 1 or 4 stays there until the writer or an operator asks the model.

A server with no account store keeps the list in memory only. A character chapter save schedules no structured pass. Each pass has its own model setting, because their tasks differ in difficulty. The tier-3 judge calls `DOCKB_MENTION_JUDGE_MODEL`, default `gpt-6-luna`, and asks it short yes-or-no questions about one sentence each. This pass calls `DOCKB_ATTRIBUTION_MODEL`, default `gpt-6-luna`, and waits up to 300 seconds for the answer, because it lists every paragraph of the chapter. A call leaves out `temperature` for a model that refuses it. The reasons for these models are in [`README_model_costs.md`](README_model_costs.md).

Each OpenAI call writes one INFO line, `OpenAI usage purpose=… model=… prompt_tokens=… cached_tokens=… completion_tokens=… reasoning_tokens=… seconds=… service_tier=… chapter=…`, so the cost of each pass and how much of its prompt the cache served can be read from the log. The tier-3 judge's purpose is `mention-judge`, and the structured pass makes two calls, `pronouns` and `attribution`. A call about no chapter leaves `chapter` out, and a reply without a `usage` object writes no line. A call that times out writes a warning instead, because OpenAI may still bill it, and so does an answer that took more than half its timeout, because the timeout needs raising before answers are lost. Each call also adds a row to the account store, as [`README_token_usage.md`](../../../README_token_usage.md) §2 describes.

Both passes ask OpenAI for JSON mode (`response_format` `json_object`), so an
answer is always parseable JSON. They do not use strict schemas: a strict schema
cannot describe objects keyed by alias, and the arrays it would need cost about
40% more output tokens, so the shape and ids are still checked by the code. A
reply the model refused, which has no content, and one cut off at the token
limit (`finish_reason` `length`) each fail the call with that cause in the
logged error, and the paragraphs stay as they were, for the next trigger to retry.

- **A manuscript chapter save** schedules one **MentionsJob** for that chapter: it runs the dialogue pass, then evaluates the chapter's state 1 and state 4 paragraphs without calling the model.
- **A character chapter save that changed the identity properties** (name parts, nicknames, or the gender, which decides whom "Miss Adams" names) schedules one **document-wide MentionsJob** — it evaluates every manuscript chapter of the document (the ambiguity set is document-wide, so the scope is too). It is coalesced by the *character* chapter, so saving that same character again while its document-wide evaluation is still running cancels the superseded run and queues the fresh state. It calls no model either. The names it leaves ambiguous go to the tier-3 judge through an entry on the dirty list, under the character chapter, which judges every manuscript chapter that still has a state 1 or 4 paragraph. The judge does this rather than the structured pass, because a changed character changes every paragraph's hash and the structured pass would re-judge the whole book.
- **The writer's `/analyse-chapter-mentions` command** (`POST /api/chapters/{id}/analyse`, `chapter_analysis.py`) judges one manuscript chapter afresh, as `--full` does. It deletes the chapter's mentions, utterances and attribution hashes, runs a MentionsJob on the mentions worker, then a structured pass over every paragraph on the attribution worker. It skips the tier-3 judge, because the structured pass replaces the judge's answers. It takes the place of the chapter's entry on the dirty list, so one request makes one structured call. When the structured pass does not judge every paragraph, a retry goes on the dirty list. It ignores `nightly_attribution`, because the command has already deleted the chapter's verdicts, and has its own key, so that a later save cannot replace it with an entry that obeys the setting. Another request for the same chapter takes the place of the retry as well. The hashes are deleted because a paragraph whose hash still matched would never be sent again, and its deleted verdicts would stay lost. The writer's `data-speakers` corrections are in the chapter file, so they survive.
- **The sweep CLI** — `dockb mentions sweep <document-title-or-id>` — is the operator's manual, once-per-book backfill (and the retry after an outage).
  Default: the document's state 1 and 4 paragraphs, resumable by construction (each paragraph is stamped as it is judged, so an interrupted sweep just continues). `--full`: re-evaluate every paragraph, ignoring existing MENTIONS, and clear every sentence's `dialogue_checked_at`, deleting the chapter's utterances and sentence-level SPOKEN_BY edges, so the dialogue pass re-checks the whole chapter. Each manuscript chapter first gets the name tags and the dialogue pass a save runs (also under `--no-ai`, since neither calls a model), and tier 2 is given the spaCy model for its NER step. After the two tiers, every manuscript chapter gets one structured attribution pass, run synchronously over the paragraphs that may have changed (§2), or every paragraph under `--full` (skipped, with a log line, under `--no-ai`), and then its file is rewritten so its `data-mentions` match the verdicts — the same write-back a save's refresh does, committed as `mentions: chapter <id>`. Character chapters get neither. The sweep writes the files from its own process, outside the server's per-chapter locks, so run it while the chapter is not being edited. It prints per-chapter state counts before, and anything left **pending** after — pending meaning still state 1 or 4, i.e. no verdict was reached. A complete sweep leaves nothing pending except when the model could not answer (`OPENAI_API_KEY` missing, a network failure, or `--no-ai`), which those paragraphs are retried by the next sweep; it does not run at startup and is never automatic.

## 5. How a search uses it

`find_paragraphs` (the MCP tool; it also takes `include_characters`, which
brings the character chapters' own paragraphs into the search) compiles its
whole criteria tree into one Cypher query (`services/criteria_cypher.py` and
`repositories/paragraph_search_repository.py`): every paragraph's text is
reconstructed in the database, and a character criterion is answered there —
state 2 and 3 paragraphs from their cached verdicts (the MENTIONS
relationships), state 1 and 4 paragraphs by **tier 1 inline** whole-word name
matching. The search is read-only over the verdicts and never evaluates, so
an ambiguous name stays unsettled in search answers until a save trigger or
a sweep computes it.

`get_character_name` (the MCP tool) answers the other half of a character
criterion: for the same reference — a character-chapter id, chapter title, or
proper name — it returns the person's `first_name`, `middle_names`, `surname`,
and `nicknames`, so a caller knows every way that person is named before it
searches.

Matches come back in reading order: `chapter.index` is the chapter's position
in the document and `paragraph.index` the paragraph's position within it, and every
match carries both, plus `mentions` — the ids and titles of the characters whose valid,
stale-free MENTIONS verdicts name the paragraph, so the caller can treat the
people as if they were written into the text.

## 6. Dialogue and speaker resolution

A dialogue pass reads each paragraph as its sentences' reconstructed text. The document's `dialogue_quotes` says which kind of quote mark its dialogue uses. With double quotes, any of the supported double-quote characters may open or close a span; position, not glyph, decides which. With single quotes, [README_dialogue_quotes.md](README_dialogue_quotes.md) says how a mark is told from an apostrophe. A leading quote in the following paragraph continues the same logical dialogue as another span of that group, while an unclosed quote without such a leader produces no span and leaves its mark alone. Opening marks become `“` and closing marks `”`, or `‘` and `’` for single quotes; the rewritten text is stored on Token nodes only, never in the canonical markdown.

Each sentence records `is_dialogue`, `dialogue_checked_at`, the first span's `dialogue_start_token`/`dialogue_end_token`, and every inclusive token range in `dialogue_spans` (stored flat on the graph node). Speaker detection looks for a speech verb near the span and takes the nearest proper name or pronoun beside it: names are resolved through `ChapterRepository.find_character_by_name`. A pronoun names the speaker only when `ChapterRepository.list_characters` holds a single character of its gender. Zero, several, or no candidates resolve to the `unresolved` sentinel while keeping the raw `reference` on the edge. Each quote's speaker is written to its utterance, as [README_utterances.md](README_utterances.md) specifies; the voice labels planned on utterances are in [README_voice.md](README_voice.md).

## 7. Phase 2 work for later

- **Precision on homographs**: a character nicknamed "Rose" matches the flower. Tier 3 weeds out the obvious ones; a real person-resolution (spaCy NER or the model with the whole document's cast in context) is a later refinement and only touches the pipeline's judgement step.
- **Sentence-level MENTIONS** if a caller ever needs to know *which sentence* of a paragraph carries the mention; the pipeline judges sentences already.
