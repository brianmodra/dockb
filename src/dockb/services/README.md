# Design of the service to do edits on the models

## Executive Summary

This note is for anyone changing DockB's services, the layer between the editor's requests and the
stored manuscript. It explains what happens after a chapter is saved: sentences are split and
tokenized in a background queue, deleting a chapter, paragraph or sentence removes everything
beneath it, and a chapter's front matter keeps a character's identity and a chapter's point of
view in step with the graph. Renaming and renumbering move both the files and the graph, which
cannot share a transaction, so each move is written to a journal first and finished on the next
start if it was interrupted; a lock per document stops these moves from overlapping a save. Every
service method is told which account it acts for.

The services also check the writer's spelling, grammar and style, one paragraph at a time, through
a shared LanguageTool server in the writer's chosen language. Each document's accepted words and
character names are not flagged, and a double quote that opens inside a quotation still open is
reported as a warning. They mark actions turned into things, and ask a language model which sentences break the document's
narrative perspective or are weakened by an -ing word, telling it where each scene starts; its answers are kept, so the same text is not paid for twice. How character mentions and the speakers of quotes are worked out is in
[README_mentions.md](README_mentions.md) and [README_utterances.md](README_utterances.md).
A manuscript is exported as a Word file with the writer's own template; `Character` chapters are never
exported.

### Shell loads

Chapter-level paths (open, save, create, rename, delete, and the store export) load the owning
document through `DocumentRepository.load_shell` — attrs and chapter ids only — because they read
the title, never the hierarchy. The full load is reserved for document-level paths.

### Journaled renames and recovery

A document title change moves two stores that cannot share a transaction: the
account's git tree (`git mv`) and the graph. `DocumentService.update` writes an
intent-journal record naming the old and new titles before anything moves, then
moves the tree, commits the graph, refreshes metadata, and removes the record.
A crash in between leaves the record behind; the next boot replays it. An
author-only update, or one with no document store configured, has no cross-store
state to repair and commits the graph directly.

`DocumentService.recover` drains every account's journal (`journal_accounts` →
`journal_for` → `pending`) before the listeners serve: each rename is driven to
its recorded end state, the git mv being a no-op when the source is already gone,
and the graph title only written when it still differs. A recorded operation that
cannot be applied — an unknown op, a missing payload, two existing directories, a
failing graph write — is moved to the journal's `quarantine/` and reported as a
warning, and the remaining records still replay. `composition.wire` runs
`recover` once per process, so a restart repairs an interrupted rename before any
request can see the half-finished pair.

Chapter rename and renumber use the same journal: `ChapterService.update` and
`ChapterService.renumber` write `chapter-rename` / `chapter-renumber` records
carrying the on-disk document title, the move list, and the graph retitle entries,
and `DocumentService.recover` hands those records to `ChapterService.recover_record`
to drive the store and the graph (`ChapterRepository.retitle`) to the recorded end
state. A chapter record names the document it belongs to, so the drain can replay
it even after the document itself moved. When no document store is configured, a
chapter rename or renumber only touches the graph — one transaction — and never
journaled.

### Per-document locking

Structural edits and saves of one document must not interleave: a chapter file
being moved and one being written cannot race. Each document has a
writer-preferring read/write lock in `services/document_locks.py` (`DocumentLocks`,
one per document id, evicted when idle). Structural mutations — document and
chapter rename, renumber, and delete — hold the lock **exclusively**; chapter saves
and reads (`save_document`, `open_document`) hold it **shared**, nested under the
existing per-chapter save lock. Distinct documents stay independent, and the
writer preference means a pending rename is never starved by a stream of saves.

### Chapter front matter: character properties and POV

`services/chapter_front_matter.py` owns the sync between a chapter file's YAML
front matter and the graph for the hand-maintained side: a `Character`
chapter's identity properties (first name, surname, middle names, nicknames,
age, location, gender) and a manuscript chapter's `pov` — the character chapter whose
point of view it is written from. The file carries the character's **title**;
the graph stores the character chapter's **id**, so renaming a character does
not break a POV, and a deleted one warns on read and clears on the next save.
`set_pov` matches a typed name ignoring case and accents in one precedence order —
each nickname, then the first name, then the surname, then the full joined name
(first name, middle names, surname). Words are compared after splitting
hyphens, and, failing a match, it suggests a character whose name contains the
typed text (at least three characters) without applying it.

### Renumbering chapters

`ChapterService.renumber(document_id, owner)` renumbers every act chapter of one
document, from a requested start (1 by default, 0 on request), in the display order
(`PART_OF.index`) — the order the editor
lists, which drifts out of step with the title numbers once chapters are moved.
`Character` chapters carry no number and are untouched, but their titles count when the
new titles are checked: a case-insensitive duplicate raises `DuplicateTitleError` before
anything is written, so a renumber can never walk over a character. The new number is
rewritten in place in the title, by the same rule the import walker uses to order files
(`dockb/chapter_numbers.py`); the letter suffix goes, and a title with no number gains
one at the end. The plan is computed before anything is written; the graph titles then
change in one transaction (`ChapterRepository.retitle`) — the renumbered chapters' title
keys clear to their ids first, so renumbering through each other cannot trip the
(`document_id`, `title_key`) uniqueness constraint — and
the files move through the store's `renumber_chapters` and its single git commit. The
route is `POST /api/chapters/renumber` with the document id, answering the
`{id, old_title, new_title}` list of what changed.

### Proofreading

`ProofreadingService` (`services/proofreading.py`) answers `POST /api/check` for one paragraph
with LanguageTool spelling, grammar and style diagnostics. One LanguageTool server starts lazily on
the first check and is stopped on `unwire`; each language gets a thin client pointed at that same
server, so switching languages reuses one engine instead of downloading another. The server is
reached only here, so the manuscript text never leaves the process unless an operator points
`DOCKB_LANGUAGETOOL_URL` at an external server, which every language then uses. Checks are cached briefly, serialized on one lock because the LanguageTool client is not
thread-safe, and never write the graph, the file, or a snapshot. Diagnostics carry
paragraph-relative offsets, the rule, category, severity, message and replacements; the route
maps an empty or oversized paragraph and an unsupported language to `422`, a disabled or
unreachable engine to `503`, and a failed check to `502`. `DOCKB_PROOFREADING_LANGUAGE` is only the
fallback: the route first uses the writer's stored choice (the `app_state.proofreading_language`
they last set in the editor), returns that as `default` from `GET /api/check/languages`, and falls
back to the environment value when they have not chosen yet or their choice is no longer supported.
A check that names its own language still wins over both.

The route hands the service the paragraph text, the focused sentence's offsets, and the
document's effective glossary, so accepted character names are filtered out of spelling
diagnostics instead of being added to LanguageTool's shared user dictionary. A quote diagnostic
(`EN_QUOTES`, `EN_UNPAIRED_BRACKETS`) whose partner sits in the same paragraph also carries a
`pair` naming the partner's offsets and the correction for both quotes, so the editor can offer a
single click that turns a mismatched or straight pair into matching curly quotes. The partner is
re-found by a same-paragraph scan (apostrophes are skipped), so it is best-effort and absent when
no partner exists.

Every check also adds a `NESTED_DOUBLE_QUOTE` warning (`services/nested_quotes.py`) over each
double quote that opens inside a quotation that is still open. It judges a quote by the characters
beside it rather than its shape, because the dialogue pass pairs quotes by position and can turn
the quotes after a quote within a quote, or after a quotation left open, the wrong way round. In a
document whose dialogue is in single quotes, the warning is `NESTED_SINGLE_QUOTE` and covers single
quotes, told from apostrophes as [README_dialogue_quotes.md](README_dialogue_quotes.md) says.

### Word notes

`WordNotesService` (`services/word_notes.py`) answers `POST /api/word-notes` with the words of a
chapter that the editor marks for a second look. Each note is a range, a kind and the sentence shown
to the writer. Nothing is stored, because the notes must describe text that is not saved yet, and
because parsing a chapter takes well under a second. A new kind is one more finder in `_FINDERS`.

The one kind, `gerund`, marks an action turned into a thing, which reads less directly than a verb with
the person who acts as its subject. Most gerunds are fine ("he hated waiting", "she left without looking
back"), so only two shapes are marked, and the rules are cautious: a false alarm teaches the writer to
ignore the marks, while a missed case is left to the point-of-view analysis, which looks for the same fault.

- An owned action with an object of its own: "**His approaching** the door made her nervous", "**Her
  continuing** to argue annoyed him". Without the object, an owned -ing word is usually a sound or a habit
  that reads naturally ("his breathing slowed"), so "his constant complaining" is missed.
- An abstract noun as the subject, followed by "of" and an -ing word: "The **prospect of fighting**
  frightened him", "His **way of speaking** irritated her". The nouns are listed, because "the smell of
  cooking" has the same shape, and the noun must be the subject, because "he could not bear the thought of
  leaving" reads naturally.

Text in any language but English gets no notes, because the model is English.

### Point-of-view analysis

`PovAnalysisService` (`services/pov_analysis.py`) answers `POST /api/ai/analyse-pov`. The model is given
the document's narrative perspective with a definition of it, the chapter's POV character when one is
set, and the paragraphs as numbered sentences. The definitions are ours, one for each code in
`narrative_perspectives.py`, so that the model judges by one fixed meaning of, say, "Third Person Deep
POV". A paragraph that comes straight after a scene break is marked `opens_scene`, so that a change of viewpoint
character there is allowed where the definition allows it, as under "limited, multiple", and reported under every
other perspective. The editor says which paragraphs those are; the after-hours analysis reads them from the chapter's
breaks. The same request makes a second check, whatever the perspective: an -ing word that turns an action into a
thing, adds nothing, or dangles from the wrong subject. It catches what the cautious word notes leave unmarked, and
it comes back as a problem like any other, under one of three fixed names. The instructions describe each fault
and list the ordinary uses of -ing words that are never faults, because most -ing words are fine. Spoken dialogue is exempt, and so is the perspective's
own pronoun for the viewpoint character, because the text may leave them unnamed on purpose. The model
is asked to test every sentence and report small breaks too, and then to check each problem and take back those it got
wrong. It is told which complaints are false alarms rather than to hold back, because it finds almost nothing when it is
told to doubt itself. A complaint about phrasing alone has two tests to pass, and the model writes both down before its
verdict: the sentence must sound unnatural with the viewpoint character put in the first person, and a replacement must
read better than the original. Examples of a fix must sound natural in the first person too. For the same reason a chapter is sent in batches of about 2,000 characters: in a long batch it passes
over most problems. The model is told to report problems without suggesting
fixes, unless the document asks for suggestions (`pov_suggestions`, off by default): then `suggestion` holds a
short note on which words to change and what could replace them. `examples` holds up
to five replacements for the words at fault, each short and in the voice of the text. Neither brings
in a name the paragraphs sent do not use, because the reader may not have been told it yet. Both are kept with the
analysis, and shown only while the setting is on. Turning the
setting on or off makes no analysis stale, because the judgement is the same and asking again costs money; a
paragraph gets its suggestions when it is next analysed.

The server splits the sentences and turns the numbers in the answer into offsets, because the editor
cannot tell where the sentences of unsaved text end. The model also copies the words at fault, because it can
give the number of one sentence and explain another: when the numbered sentence does not hold those words,
the problem goes to the nearest sentence that does. A problem naming a paragraph or sentence that was not
sent is dropped. An answer that cannot be read is an error, so that it is never shown as "no problems".
The call uses `DOCKB_POV_MODEL`, and its usage is logged with purpose `pov`. The reasons for its model, and how it
runs at half the price after hours, are in [`README_model_costs.md`](README_model_costs.md).

Every answer is kept in the account store's `pov_analyses` table, one row per paragraph, so that
reopening a chapter shows its problems without paying for them again. A paragraph without problems has
a row too, because it counts as analysed. The store is a cache: losing it costs model calls, not the
writer's work, so a failed write is only logged. `remembered` compares a chapter's paragraphs with it:

- A row is found by the paragraph's exact text, so unsaved text can have one, and undoing an edit finds
  the old one again.
- It counts only while the document's perspective and the chapter's POV character are those it was
  judged by.
- An edited paragraph counts as not analysed. It takes after the newest analysis of text that has
  left the chapter and that it resembles, and keeps that analysis's problems whose sentences are
  still there word for word.
- A row goes when its chapter or document is deleted, or 180 days after it was last shown.

A document can have its saved chapters analysed after hours (`nightly_pov_analysis`, off by default).
Every save of a manuscript chapter schedules `analyse_saved_chapter` beside the chapter's attribution,
under its own key. The job reads the setting when it runs, so turning it on covers the chapters already
saved that day. Chapters not saved since are left to `/analyse-chapter-pov`. Unlike that command, which
asks about every paragraph again, the job asks only about paragraphs not analysed. It reads the text as the editor shows it, with a plain newline for a hard line
break, because an analysis is found again by that text. After a failed call the rest of the chapter
waits for its next save.

Both settings are kept on the `Document` node and not in `document_metadata.yaml`: they decide what the
account pays for and are no part of the manuscript, so an imported copy starts with them off.

The writer can ignore a sentence (`set_ignored`). That is kept apart from the analyses, in
`ignored_pov_sentences`, by chapter and the sentence's exact words, so it holds through a new analysis,
an edit elsewhere in the paragraph and a change of perspective, and ends when the sentence is edited.
It never expires, because it is the writer's decision and not a cache. Ignored problems are still
returned, with `ignored` set, so that the editor can offer to stop ignoring them.

### Glossary

`GlossaryService` (`services/glossary_service.py`) owns the per-document accepted-word list and
the merge used by checks. The stored words live in SQLite under the signed-in username and the
document id (`AccountStore.get_glossary`/`set_glossary`); every operation first confirms the
account owns the document through `DocumentRepository.load_shell`, so another account's document
is indistinguishable from a missing one. `set_words` trims blanks and removes case-insensitive
duplicates, and GET returns only what was stored. `add_word` and `remove_word` edit one word at a
time — the single-word editing surface that `POST`/`DELETE` expose, so two editor windows cannot
race by reading the list, mutating it, and putting it back. `effective_words` merges those stored words with
the document's character names from `ChapterRepository.list_character_names` at check time; the
names are never persisted into the glossary, so editing a character name cannot leave a stale
word behind. The routes are `GET`/`PUT`/`POST /api/documents/{document_id}/glossary` and
`DELETE /api/documents/{document_id}/glossary/{word}`.

### Export

`ExportService` (`services/export_service.py`) builds exported files and template previews, and
`ExportTemplateService` (`services/export_templates.py`) keeps templates and contact details. Chapter
files are read through `ChapterService.read_manuscript_files`, never through `open_document`, which
takes the document's lock for each chapter and changes the graph when a file was edited by hand.

## Character mentions

The paragraph-to-character mention pipeline (candidates, the model's judgement,
the MENTIONS cache and its four paragraph states) is designed in
[README_mentions.md](README_mentions.md).

## Context

JobQueue and DocCache objects are specific to a user's OAuth logged in session.
The JobQueue and DocCache, and other things, will be stored in a session context object.

### Session context

The session context (in a class SessionContext) will store the JobQueue, the DocCache,
and a queue of pending notifications for the FE (see **Async Notifications** in
controllers/README_API.md).

### Session manager

This will be in a class SessionManager, and it will persist the SessionContext, and provide methods
to put/get/remove a SessionContext.

The SessionManager maintains the SessionContext object associated with the user's account ID.
When the user's logged in session is either logged out, or times out due to inactivity,
then the SessionManager will clean up that user's SessionContext.
The SessionManager will have a method for getting a user's SessionContext object, given
user's account ID.

## ...Controller and ...Service

This document uses "...Controller" and "...Service" to mean the DocumentController and associated DocumentService,
ChapterController, ChapterService, ParagraphController, ParagraphService, SentenceController and SentenceService.

The API (FastAPI) will be responding to change requests which come from the FE.

**Every service method names the account it acts for, as a required keyword
argument `owner`.** There is one rule for reads, writes and deletes alike, and no
default: an account is something a caller states, not something it can drop in as
another positional argument and have a service guess. A service that could read for
"nobody" would quietly answer "not found" for everything — a failure that looks like
missing data — so the argument is required rather than optional.

The account id comes from the session at the route, and the service passes it to the
repository, which scopes the Cypher to `(:Document {owner: $owner})`. See
`../repositories/README.md` for what that means for the query itself.

## Models

At the point of writing this, the models (which all inherit from DockbModel), have a lot of
editing functions which I will replace with just a handful, because when I started designing
these classes I was thinking that the FE would be calling the BE with fairly fine-grained
edits. The FE could send fine grained edits, but the truth of it is that it is pointless to try
to make it "more efficient" by sending smaller edits. Every time a sentence is edited, it
will need to be re-tokenized, so the FE may as well just send the whole sentence each time.

The following methods in DockbModel will be removed (and all the associated tests)
- apply\_edit\_text
- apply\_append\_text
- apply\_insert\_text

The models will need to also gain a method:
- delete\_child(id: str) -> bool
(Which will return false if the child did not exist.)
This probably also implies that the children will need to be indexed by id in DockbCollection
rather than just a list.
A Document's children are the chapters.
A Chapter's children are the paragraphs.
A Paragraph's children are the sentences.
A Sentence's children are the tokens.

### Cascade deletion

The repositories remove a node together with everything below it in one Cypher query, so the model
layer never iterates children to delete them. This holds both for a node that is itself deleted and
for one that its parent no longer lists when the parent is saved. The second is what every edit does:
an edited paragraph is saved with new sentences, and its old ones go with their tokens.
A sentence or paragraph that already belongs to another parent by then has moved, so it only loses
its link to the old one. `tests/integration/test_cascade_deletion.py` covers each case against a real
database, because a test of the query's text cannot show what the query leaves behind.

`model.delete_child(id)` removes a child from the parent's DockbCollection.
The child's data state becomes `DELETED` (or `_` if the child was previously `NEW`).
If the child is subsequently inserted into another parent via `insert_child`
(reparenting), its state changes to `CHANGED`. If not re-inserted, it stays
`DELETED` and will be cleaned up by the repository.
`delete_child` does not handle token-level deletion — that is the repository's job.

| Scenario | Mechanism |
|---|---|
| `DELETE /api/sentences/{id}` | Repo Cypher cascade: all tokens |
| `DELETE /api/paragraphs/{id}` | Repo Cypher cascade: all sentences + tokens + utterances |
| `DELETE /api/chapters/{id}` | Repo Cypher cascade: all paragraphs + sentences + tokens + utterances |
| `DELETE /api/documents/{id}` | Repo Cypher cascade: entire hierarchy |
| Re-parent a sentence to another paragraph | `paragraph_a.delete_child(s_id)` + `paragraph_b.insert_child(s, after=...)` |

## DocumentHydrator, ChapterHydrator, ParagraphHydrator

Note there is not SentenceHydrator, because that's the SentenceTokenizer.
In the other three model types, the children are not tokens, they can be referred to as
"children" and it is obvious that a Document's children are the chapters. In the case of a
Sentence, if we refer to its "children", that would be ambiguous. It could mean phrases,
or tripples, or words, or characters - but they are actually tokens.

These hydrators will use the model's text, and split it up into the constituent parts.
They depend upon some rules:

- chapters are delimited by a double page break character
- paragraphs are delimited by double newlines.
- sentences are delimited by punctuation, but rather than specify what characters are
used in which context (e.g. the dot after "Dr" is not a sentence delimiter) the
SentenceHydrator will use spaCy's mechanism, e.g.
```
doc = nlp(text)
for i, sentence in enumerate(doc.sents, 1):
```

### Scope: import only

These hydrators run only during **initial bulk import** of raw text (e.g. pasting a manuscript).
They are not used during normal editing — the structured JSON API (controllers/README_API.md)
receives already-delimited chapters, paragraphs, and sentences in ProseMirror format.
During normal PUT/POST editing, only the SentenceTokenizer runs (via DeleteJob/ReconstructJob) to
tokenize sentence text into Token objects. The Document/Chapter/Paragraph hydrators are unused.

## How the hydration and tokenization happens

A service function will directly call model class(es) to do quick
changes. These make quick changes and leave the model
object in a "dirty" state - meaning that it as yet needs more work.

By "more work", this means tokenization or hydration, which is slow.
This sort of slow work is done in a queue (JobQueue).
The queue will have only one worker thread, and jobs added to the queue will be processed
in a FIFO manner.

When a model is edited and becomes "dirty", its dirty flag will be set to True.
Then the service function will create two jobs.
The first job added to the queue will be to delete the existing semantics associated with
the model object.
The second job will be to re-create the semantics.

This second job could potentially have a problem, because the ...Service
functions will be called in response to async calls from the front end as the user is typing away
and creating lots of edit requests in fairly quick succession.
Any jobs currently queued for the same sentence, or in progress, could be creating semantics which will be
invalidated by the latest edit.
So if they are queued, they should be cancelled, and if one is currently running, it should be stopped.

### Sentence split detection during ReconstructJob

The second job (ReconstructJob) does more than tokenization. It also detects
sentence splits. For a sentence whose dirty flag is set, spaCy is run on the
text to identify linguistic sentence boundaries. If the text contains multiple
sentences, the ReconstructJob:

1. Creates new Sentence model objects for each split
2. Updates the parent paragraph's children list to include the new sentences
3. Sets each new sentence's data state to `NEW`
4. Truncates the original sentence's text to its portion
5. Queues a `sentence_split` notification in the SessionContext

The notification is delivered to the FE via piggy-back or poll (see **Async
Notifications** in controllers/README_API.md).

## Jobs, worker tasks, and the JobQueue

See the file @src/dockb/services/semantics/README.md

## Editing Design

See the file @src/dockb/services/README_editing.md
