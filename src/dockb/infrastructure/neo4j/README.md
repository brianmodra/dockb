# Database sessions

## Executive Summary

This note explains how DockB talks to its Neo4j graph database — for someone changing the storage layer. Every repository shares one serialized session (a Neo4j session is not thread-safe), and a UnitOfWork collects the models a request changed and commits them together as a single transaction — grouping like-typed models so the paragraph and sentence writes go out as a few batched queries, and rolling everything back together if any write fails.

A base repository class carries the shared save dispatch — which query runs for a new, changed, or deleted model — leaving each repository to supply only its own Cypher and how it serializes its children. The note walks through the session, the factory, and the unit of work, including how the strict commit path differs from the lenient flush that recovers after a cancelled reconstruction.

This package has a SessionFactory, a UnitOfWork class, a SerializedSession, and a Repository
base class/mixin for repository classes in @src/dockb/repositories

## SerializedSession

The application shares one session between every repository of the process — FastAPI's request
threads, MCP tool calls, and the daemon-thread mentions jobs run through it at the same time —
and a neo4j session is not thread-safe: two threads interleave the bolt protocol and corrupt the
connection. `SerializedSession` shells the shared session in a re-entrant lock: one query runs
start-to-finish (its rows buffered into a list) at a time, `begin_transaction` holds the lock
across the whole with-block, and unknown attributes reach the raw session unchanged
(`SessionLike` is what repository annotations accept, so a bare or a serialized session both
pass). A slow process between two queries — an LLM evaluation, say — holds no lock:
the lock belongs to each query, never to the caller.

## SessionFactory

This owns the neo4j.Driver and produces Session instances, hiding connection details.
It will be created once at app startup with graphite:// URI, auth, and pool config.
It provides a create_session() method returning a context manager so callers get automatic return-to-pool:
The factory creates real sessions. The repository layer never touches the driver.

The SessionFactory will be constructed soon after startup of the app, and it will be closed when
the app shuts down.
The SessionFactory will be passed to the ...Service class which services incoming requests from the
FE via ...Controller, so that when the AsyncReconstructor is run, the UnitOfWork can gets a Session. 

## ...Controller and ...Service

This document uses "...Controller" and "...Service" to mean the DocumentController and associated DocumentService,
ChapterController, ChapterService, ParagraphController, ParagraphService, SentenceController and SentenceService.

## Repository Base Class / Mixin

Avoids repeating the same save() dispatch if dirty → raise logic.
In the repository classes then the only things that vary are:
- The concrete model type
- Whether a parent ID is required (Document: none; Sentence/Paragraph/Chapter: one)
- The Cypher query strings (\_NEW_CYPHER, \_CHANGED_CYPHER, \_DELETE_CYPHER)
- The child serialization method (\_child_to_dict vs \_token_to_dict)
- Whether `save_many()` batches: `ParagraphRepository` and `SentenceRepository`
  override it to write a whole commit's worth of models in one `UNWIND $rows` query
  (three queries per commit — NEW, CHANGED, DELETED — chunked at 500 rows), while
  `DocumentRepository` and `ChapterRepository` inherit the default of one `save()` per
  model.

`save()`, `save_many()`, and the batching `_run_batched()` all take an optional keyword
`session`. When the unit of work is committing, it passes the open transaction here, so
every statement — including each chunk of a batched `UNWIND` — runs inside that one
transaction; when it is absent, a statement runs through the repository's own session.

## UnitOfWork

Groups model saves into a single Neo4j transaction, so partial failure rolls everything back.
Maps model type → repository instance (e.g. {Sentence: SentenceRepository(...)}).
The register(model) adds a model to the unit of work.

At commit the UoW opens **one** transaction on the shared session and runs every batch's writes through it, so
the whole commit lands or none of it does. It finds that session from the repositories it was built with — the
first one exposing a `session` — or takes one passed to its constructor; a repository that has none (a test
double) is written to directly. Each `save`/`save_many` accepts an optional `session`, and the UoW passes the
open transaction down so a batch never opens a transaction of its own. The managed transaction commits on a
clean exit and rolls back when any write raises; only after it commits are the tracking lists cleared, so a
failed commit keeps every model for the next attempt.
The UoW holds a list of models whose state == DELETED, ensuring they aren't garbage-collected before the Cypher runs.

At commit time the UoW partitions each state list (`_new`, `_changed`, `_deleted`) by model type and
dispatches each type's batch through that repository's `save_many()` rather than one `save()` per model.
The `_new` and `_changed` batches run parent type first (Document, Chapter, Paragraph, Sentence), because
each child's Cypher MATCHes its parent and writes nothing when the parent does not exist yet. Registration
order is not enough: a save registers a changed paragraph's NEW sentences before an added NEW paragraph.
The `_deleted` batches keep first-appearance order. This lets the paragraph and
sentence repositories collapse dozens of round trips into a handful of `UNWIND` queries.

During re-parenting, if a Sentence moves from Paragraph A to Paragraph B, the UoW must save both paragraphs
(A loses a child, B gains one) and the sentence itself (its parent changed). Each paragraph is registered with
its own chapter\_id. The sentence is registered with the new paragraph\_id.
This all happens in one transaction, ensuring consistency.

A UnitOfWork will effectively delimit the start and end/commit of a transaction, and the granularity of
that will match a single request from the ...Controller via the ...Service.

### UnitOfWork combined with AsynchronousReconstructor and the dirty flag

Things get complicated because the reconstruction must be done before saving to the database, and:
- reconstruction takes time
- saving to database takes time
(This is done asynchronously on purpose because these time-consuming things should not block the editor,
and editing requests should return quickly back to the FE.)

Due to these asynchronous jobs not being super-quick, it's quite likely that another editing request will
come in for the same model objects while in progress. This could make one of the models dirty again.
If this happens during a reconstruct, that is OK - the reconstruct is interrupted and stopped, replaced with
a new reconstruct job.
However, if it happens while saving to the database, then it will throw.

Each save has its own UnitOfWork. Requests save different documents on different threads at the same
time, so a shared one would let one save write, or clear, another's models. `UnitOfWorkFactory`'s
`get_unit_of_work()` therefore returns a new UnitOfWork on every call, and the caller keeps it from
`register()` to `commit()`. A failed save leaves its models in its own UnitOfWork, where no later save
can pick them up.

The factory gives each UnitOfWork the SyncReconstructor that `flush_pending()` uses.

The ...Service function will synchronously:
1. modify the models, which makes them dirty, and add their reconstruction jobs to the JobQueue
2. construct a CommitJob and add the modified models to it
3. add the CommitJob to the queue, and return

The queue then runs the reconstruction jobs, and the CommitJob after them. The CommitJob registers its
models with a UnitOfWork of its own and commits them in one transaction. If another edit has made one of
them dirty again, it calls `flush_pending()`, which reconstructs that model before saving. It does not
leave the save to a later job, because no other job can reach its UnitOfWork. When the save raises, the
JobQueue marks the CommitJob as failed and continues with the next job.

### Deleted-model validation in commit() vs flush_pending()

The following rules apply to the `UnitOfWork` class only.

`commit()` applies **strict** validation to the `_deleted` list — if a model's
state has changed since `register()` was called, or if it is still dirty, the
commit raises `ValueError`. This ensures the caller (e.g. a `CommitJob`) catches
stale registrations early.

`flush_pending()` applies **lenient** rules: it skips models whose state no
longer matches `DELETED` (they may have been resurrected by a subsequent edit),
and saves even dirty models to the database (deletion is unconditional). When a
model is skipped from `_deleted` because its state has changed, `flush_pending()`
**auto-promotes** it to the correct list (`_new` or `_changed`) based on its
current `DataState`, ensuring it is not silently dropped.

`flush_pending()` never calls the reconstructor on DELETED models — reconstruction
is meaningless for deletion. It skips the resurrected, writes the surviving deletions
one at a time (so a dirty model can still be removed), and commits `_new`, `_changed`,
and `_deleted` together in one transaction through the same path `commit()` uses.

| Scenario | `commit()` | `flush_pending()` |
|---|---|---|
| DELETED, not dirty | Saves via repo | Saves via repo |
| DELETED, dirty | Raises `ValueError` | Saves via repo (lenient) |
| State changed to CHANGED | Raises `ValueError` | Skips, auto-promotes to `_changed` |
| State changed to NEW | Raises `ValueError` | Skips, auto-promotes to `_new` |
